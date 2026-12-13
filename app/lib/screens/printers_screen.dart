import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../main.dart';
import '../printing/printers.dart';
import '../state.dart';
import '../theme.dart';

/// This device's printers (managers only): the receipt printer beside the
/// till and the kitchen printer, both network (Ethernet/Wi-Fi) printers.
class PrintersScreen extends StatefulWidget {
  const PrintersScreen({super.key, required this.state});
  final AppState state;

  @override
  State<PrintersScreen> createState() => _PrintersScreenState();
}

class _Slot {
  _Slot(PrinterConfig? c)
      : host = TextEditingController(text: c?.host ?? ''),
        port = TextEditingController(text: '${c?.port ?? 9100}'),
        width = c?.width ?? 576;
  final TextEditingController host;
  final TextEditingController port;
  int width;

  PrinterConfig? get config => host.text.trim().isEmpty
      ? null
      : PrinterConfig(host: host.text.trim(), port: int.tryParse(port.text) ?? 9100, width: width);
}

class _PrintersScreenState extends State<PrintersScreen> {
  Printers get p => widget.state.printers;
  late final _receipt = _Slot(p.receipt);
  late final _kitchen = _Slot(p.kitchen);
  late final _footer = TextEditingController(text: p.footer);
  late bool _auto = p.autoReceipt;
  late bool _drawer = p.openDrawer;
  bool _busy = false;

  Future<void> _save() async {
    p
      ..receipt = _receipt.config
      ..kitchen = _kitchen.config
      ..autoReceipt = _auto
      ..openDrawer = _drawer
      ..footer = _footer.text.trim();
    await p.save();
    if (mounted) {
      toast(context, 'انحفظت إعدادات الطابعات');
      Navigator.pop(context);
    }
  }

  Future<void> _test(_Slot slot, String name) async {
    final c = slot.config;
    if (c == null) return toast(context, 'اكتب عنوان الطابعة أولاً');
    setState(() => _busy = true);
    try {
      await p.test(c, name);
      if (mounted) toast(context, 'انبعتت ورقة تجربة لـ $name');
    } catch (e) {
      if (mounted) toast(context, '$e'.replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        backgroundColor: K.ink,
        foregroundColor: K.cream,
        title: const Text('الطابعات', style: TextStyle(fontWeight: FontWeight.w700)),
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 640),
          child: ListView(padding: const EdgeInsets.all(16), children: [
            if (!Printers.supported)
              Card(
                color: K.accent.withValues(alpha: .12),
                child: const Padding(
                  padding: EdgeInsets.all(14),
                  child: Text('الطباعة بتشتغل من تطبيق أندرويد أو ويندوز. من المتصفح فيك تحفظ الإعدادات بس.',
                      style: TextStyle(color: K.ink)),
                ),
              ),
            _slot('طابعة الفواتير', 'جنب الكاشير', _receipt),
            _slot('طابعة المطبخ', 'بتطبع كل طلب جديد بخط كبير، بدون أسعار', _kitchen),
            Card(
              color: Colors.white,
              child: Column(children: [
                SwitchListTile(
                  title: const Text('اطبع الفاتورة تلقائياً بعد الدفع'),
                  value: _auto,
                  onChanged: (v) => setState(() => _auto = v),
                ),
                SwitchListTile(
                  title: const Text('افتح درج المصاري مع الدفع النقدي'),
                  subtitle: const Text('للدرج الموصول بطابعة الفواتير'),
                  value: _drawer,
                  onChanged: (v) => setState(() => _drawer = v),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
                  child: TextField(controller: _footer, decoration: const InputDecoration(labelText: 'سطر آخر الفاتورة')),
                ),
              ]),
            ),
            const SizedBox(height: 12),
            FilledButton(onPressed: _save, child: const Text('حفظ')),
          ]),
        ),
      ),
    );
  }

  Widget _slot(String title, String hint, _Slot slot) => Card(
        color: Colors.white,
        margin: const EdgeInsets.only(bottom: 12),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(title, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
            Text(hint, style: const TextStyle(color: K.muted)),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(
                flex: 3,
                child: TextField(
                  controller: slot.host,
                  textDirection: TextDirection.ltr,
                  decoration: const InputDecoration(labelText: 'عنوان IP', hintText: '192.168.1.100'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: TextField(
                  controller: slot.port,
                  textDirection: TextDirection.ltr,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: const InputDecoration(labelText: 'المنفذ'),
                ),
              ),
            ]),
            const SizedBox(height: 10),
            Row(children: [
              SegmentedButton<int>(
                segments: const [
                  ButtonSegment(value: 576, label: Text('ورق 80 مم')),
                  ButtonSegment(value: 384, label: Text('ورق 58 مم')),
                ],
                selected: {slot.width},
                onSelectionChanged: (v) => setState(() => slot.width = v.first),
              ),
              const Spacer(),
              OutlinedButton.icon(
                onPressed: _busy ? null : () => _test(slot, title),
                icon: const Icon(Icons.print_outlined),
                label: const Text('تجربة'),
              ),
            ]),
          ]),
        ),
      );
}
