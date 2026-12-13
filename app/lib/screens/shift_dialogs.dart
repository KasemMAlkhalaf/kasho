import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../main.dart';
import '../state.dart';
import '../theme.dart';

Widget _moneyField(TextEditingController c, String label, String suffix, {bool autofocus = false}) => TextField(
      controller: c,
      autofocus: autofocus,
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
      textDirection: TextDirection.ltr,
      style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
      decoration: InputDecoration(labelText: label, suffixText: suffix),
    );

num _n(TextEditingController c) => num.tryParse(c.text) ?? 0;

/// Opens the drawer. Returns true when a shift is open afterwards.
Future<bool> showOpenShiftDialog(BuildContext context, AppState s) async {
  final sypC = TextEditingController(), usdC = TextEditingController();
  final ok = await showDialog<bool>(
    context: context,
    builder: (c) => AlertDialog(
      title: const Text('فتح الوردية', style: TextStyle(fontWeight: FontWeight.w800)),
      content: SizedBox(
        width: 380,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const Text('كم في بالدرج هلق؟ (فراطة البداية)', style: TextStyle(color: K.muted)),
          const SizedBox(height: 14),
          _moneyField(sypC, 'ليرة سورية', 'ل.س', autofocus: true),
          const SizedBox(height: 10),
          _moneyField(usdC, 'دولار', '\$'),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('إلغاء')),
        FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('فتح')),
      ],
    ),
  );
  if (ok != true) return false;
  try {
    await s.openShift(_n(sypC), _n(usdC));
    if (context.mounted) toast(context, 'انفتحت الوردية');
    return true;
  } catch (e) {
    if (context.mounted) toast(context, e);
    await s.loadShift().catchError((_) {});
    return s.shift != null;
  }
}

Future<void> showCloseShiftDialog(BuildContext context, AppState s) async {
  try {
    await s.loadShift();
  } catch (_) {}
  if (s.shift == null || !context.mounted) return;
  final t = s.shift!['totals'] as Map;
  final sypC = TextEditingController(), usdC = TextEditingController();
  final ok = await showDialog<bool>(
    context: context,
    builder: (c) => AlertDialog(
      title: const Text('تسكير الوردية', style: TextStyle(fontWeight: FontWeight.w800)),
      content: SizedBox(
        width: 400,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          _line('عدد الطلبات المدفوعة', '${t['orders']}'),
          _line('المبيعات', syp(parseNum(t['sales_syp']))),
          _line('منها بطاقة', syp(parseNum(t['card_syp']))),
          const Divider(color: K.line),
          const Text('عدّ النقود بالدرج واكتبها:', style: TextStyle(color: K.muted)),
          const SizedBox(height: 10),
          _moneyField(sypC, 'ليرة سورية', 'ل.س', autofocus: true),
          const SizedBox(height: 10),
          _moneyField(usdC, 'دولار', '\$'),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('إلغاء')),
        FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('تسكير')),
      ],
    ),
  );
  if (ok != true || !context.mounted) return;
  try {
    final res = await s.closeShift(_n(sypC), _n(usdC), '');
    if (!context.mounted) return;
    final r = res['totals'] as Map;
    await showDialog(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('انسكرت الوردية', style: TextStyle(fontWeight: FontWeight.w800)),
        content: SizedBox(
          width: 380,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            _line('المفروض بالدرج', '${syp(parseNum(r['expected_syp']))}  +  ${usd(parseNum(r['expected_usd']))}'),
            _line('المعدود', '${syp(parseNum(res['counted_syp']))}  +  ${usd(parseNum(res['counted_usd']))}'),
            const Divider(color: K.line),
            _diff('فرق الليرة', parseNum(r['diff_syp']), syp),
            _diff('فرق الدولار', parseNum(r['diff_usd']), usd),
          ]),
        ),
        actions: [FilledButton(onPressed: () => Navigator.pop(c), child: const Text('تمام'))],
      ),
    );
  } catch (e) {
    if (context.mounted) toast(context, e);
  }
}

Widget _line(String a, String b) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(children: [
        Text(a, style: const TextStyle(color: K.muted)),
        const Spacer(),
        Text(b, style: const TextStyle(fontWeight: FontWeight.w700)),
      ]),
    );

Widget _diff(String label, num v, String Function(num) fmt) {
  final color = v == 0 ? K.ok : (v < 0 ? K.accent : K.muted);
  final text = v == 0 ? 'مضبوط ✓' : (v < 0 ? 'ناقص ${fmt(-v)}' : 'زايد ${fmt(v)}');
  return Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(children: [
      Text(label),
      const Spacer(),
      Text(text, style: TextStyle(fontWeight: FontWeight.w800, color: color, fontSize: 16)),
    ]),
  );
}
