import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../theme.dart';

/// Returns the payments list for the server, or null if cancelled.
/// Cash can be SYP, USD or both; change is always given in SYP.
/// [teryaqPick] (a list with one `{'method': 'teryaq'}`) means: the customer
/// pays from their Teryaq Bank wallet; the caller then shows the QR.
class PayDialog extends StatefulWidget {
  const PayDialog({super.key, required this.total, required this.usdRate, this.teryaq = false});
  final num total;
  final num usdRate;

  /// Offer Teryaq Bank (the restaurant has it and the device is online).
  final bool teryaq;

  static const teryaqPick = [
    {'method': 'teryaq'}
  ];

  static bool isTeryaq(List<Map<String, dynamic>>? p) => p != null && p.length == 1 && p.first['method'] == 'teryaq';

  @override
  State<PayDialog> createState() => _PayDialogState();
}

class _PayDialogState extends State<PayDialog> {
  String _method = 'cash';
  bool get _card => _method != 'cash'; // card and Teryaq both pay the exact total
  final _syp = TextEditingController();
  final _usd = TextEditingController();

  num get _sypIn => num.tryParse(_syp.text.replaceAll(',', '')) ?? 0;
  num get _usdIn => num.tryParse(_usd.text.replaceAll(',', '')) ?? 0;
  num get _paid => _card ? widget.total : _sypIn + _usdIn * widget.usdRate;
  num get _left => widget.total - _paid;

  @override
  void initState() {
    super.initState();
    _syp.text = '${widget.total.round()}';
  }

  List<num> get _quick {
    final t = widget.total;
    final out = <num>{t};
    for (final step in [5000, 10000, 50000, 100000]) {
      final up = (t / step).ceil() * step;
      if (up > t) out.add(up);
    }
    return out.take(4).toList();
  }

  void _setSyp(num v) => setState(() => _syp.text = '${v.round()}');

  List<Map<String, dynamic>> get _payments => _method == 'teryaq'
      ? [...PayDialog.teryaqPick]
      : _card
      ? [
          {'method': 'card', 'currency': 'SYP', 'amount': '${widget.total}'}
        ]
      : [
          if (_sypIn > 0) {'method': 'cash', 'currency': 'SYP', 'amount': '$_sypIn'},
          if (_usdIn > 0) {'method': 'cash', 'currency': 'USD', 'amount': '$_usdIn'},
        ];

  @override
  Widget build(BuildContext context) {
    final ok = _left <= 0 && _payments.isNotEmpty;
    return AlertDialog(
      title: Row(children: [
        const Text('الدفع', style: TextStyle(fontWeight: FontWeight.w800)),
        const Spacer(),
        Text(syp(widget.total), style: const TextStyle(fontWeight: FontWeight.w800, color: K.accent)),
      ]),
      content: SizedBox(
        width: 440,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SegmentedButton<String>(
              segments: [
                const ButtonSegment(value: 'cash', label: Text('نقدي'), icon: Icon(Icons.payments_outlined)),
                const ButtonSegment(value: 'card', label: Text('بطاقة / تحويل'), icon: Icon(Icons.credit_card)),
                if (widget.teryaq)
                  const ButtonSegment(
                      value: 'teryaq', label: Text('ترياق بنك'), icon: Icon(Icons.qr_code_2_rounded)),
              ],
              selected: {_method},
              onSelectionChanged: (v) => setState(() => _method = v.first),
            ),
            const SizedBox(height: 16),
            if (_method == 'teryaq')
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: K.teryaq.withValues(alpha: .08), borderRadius: BorderRadius.circular(12)),
                child: const Text('بيطلع QR على الشاشة، الزبون بيمسحو من تطبيق ترياق بنك وبيدفع من محفظتو.',
                    style: TextStyle(color: K.teryaq, fontWeight: FontWeight.w600)),
              ),
            if (!_card) ...[
              _field(_syp, 'المبلغ بالليرة', 'ل.س'),
              const SizedBox(height: 8),
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final q in _quick)
                  ActionChip(label: Text(q == widget.total ? 'المبلغ بالضبط' : syp(q)), onPressed: () => _setSyp(q)),
                ActionChip(label: const Text('صفر'), onPressed: () => setState(() => _syp.clear())),
              ]),
              if (widget.usdRate > 0) ...[
                const SizedBox(height: 14),
                _field(_usd, 'بالدولار (سعر ${syp(widget.usdRate)})', '\$'),
              ],
            ],
            const SizedBox(height: 18),
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: _left > 0 ? K.cream : K.ok.withValues(alpha: .1),
                borderRadius: BorderRadius.circular(14),
              ),
              child: Row(children: [
                Text(_left > 0 ? 'باقي عليه' : 'الباقي للزبون',
                    style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                const SizedBox(width: 8),
                Expanded(
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: AlignmentDirectional.centerEnd,
                    child: Text(syp(_left.abs()),
                        style: TextStyle(
                            fontSize: 24, fontWeight: FontWeight.w800, color: _left > 0 ? K.accent : K.ok)),
                  ),
                ),
              ]),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('رجوع')),
        FilledButton(
          onPressed: ok ? () => Navigator.pop(context, _payments) : null,
          child: Text(_method == 'teryaq' ? 'اعرض QR الدفع' : 'تأكيد الدفع'),
        ),
      ],
    );
  }

  Widget _field(TextEditingController c, String label, String suffix) => TextField(
        controller: c,
        autofocus: c == _syp,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
        textDirection: TextDirection.ltr,
        style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
        decoration: InputDecoration(labelText: label, suffixText: suffix),
        onChanged: (_) => setState(() {}),
        onTap: () => c.selection = TextSelection(baseOffset: 0, extentOffset: c.text.length),
      );
}
