import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../main.dart';
import '../state.dart';
import '../theme.dart';

/// Shows the Teryaq Bank QR for an order or a table's bill and waits until
/// the bank says it's paid. Returns the paid orders, or null (cancelled or
/// the time ran out: nothing was taken from the customer).
Future<List<Map<String, dynamic>>?> payWithTeryaq(BuildContext context, AppState s, {int? orderId, int? tableId}) =>
    showDialog<List<Map<String, dynamic>>>(
      context: context,
      barrierDismissible: false,
      builder: (_) => TeryaqDialog(state: s, orderId: orderId, tableId: tableId),
    );

class TeryaqDialog extends StatefulWidget {
  const TeryaqDialog({super.key, required this.state, this.orderId, this.tableId, this.every = const Duration(seconds: 2)});
  final AppState state;
  final int? orderId;
  final int? tableId;
  final Duration every;

  @override
  State<TeryaqDialog> createState() => _TeryaqDialogState();
}

class _TeryaqDialogState extends State<TeryaqDialog> {
  Map<String, dynamic>? _p;
  String? _error;
  Timer? _timer;
  bool _closing = false;

  AppState get s => widget.state;

  @override
  void initState() {
    super.initState();
    _start();
  }

  Future<void> _start() async {
    try {
      final p = await s.startTeryaq(orderId: widget.orderId, tableId: widget.tableId);
      if (!mounted) return;
      setState(() => _p = p);
      _timer = Timer.periodic(widget.every, (_) => _check());
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _check() async {
    final p = _p;
    if (p == null || _closing) return;
    try {
      final now = await s.teryaqState(p['id']);
      if (!mounted) return;
      setState(() => _p = now);
      if (now['status'] == 'succeeded') {
        _timer?.cancel();
        await s.loadShift().catchError((_) {});
        if (mounted) Navigator.pop(context, [for (final o in now['orders'] as List) Map<String, dynamic>.from(o)]);
      } else if (now['status'] != 'pending') {
        _timer?.cancel();
      }
    } catch (_) {
      // the next tick tries again
    }
  }

  Future<void> _cancel() async {
    _closing = true;
    _timer?.cancel();
    final p = _p;
    if (p != null && p['status'] == 'pending') {
      try {
        final now = await s.cancelTeryaq(p['id']);
        if (now['status'] == 'succeeded' && mounted) {
          // paid in the very last second
          return Navigator.pop(context, [for (final o in now['orders'] as List) Map<String, dynamic>.from(o)]);
        }
      } catch (e) {
        if (mounted) toast(context, e);
      }
    }
    if (mounted) Navigator.pop(context);
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = _p;
    final status = p?['status'];
    Widget body;
    if (_error != null) {
      body = Text(_error!, style: const TextStyle(color: K.accent, fontWeight: FontWeight.w600));
    } else if (p == null) {
      body = const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator()));
    } else if (status == 'pending') {
      body = Column(mainAxisSize: MainAxisSize.min, children: [
        Text(syp(parseNum(p['amount'])), style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w800)),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16), border: Border.all(color: K.line)),
          child: Image.network(s.teryaqQrUrl(p['qr_payload']), width: 230, height: 230, key: const Key('teryaq-qr'),
              errorBuilder: (_, _, _) => SizedBox(
                  width: 230, height: 230, child: Center(child: SelectableText(p['qr_payload'], textAlign: TextAlign.center)))),
        ),
        const SizedBox(height: 10),
        _PayCode(code: '${p['qr_payload']}'.split('/').last),
        const SizedBox(height: 8),
        const Text('خلّي الزبون يمسح الرمز من تطبيق ترياق بنك، أو يكتب رمز الدفع بـ «دفع QR».',
            textAlign: TextAlign.center),
        const SizedBox(height: 8),
        const Row(mainAxisSize: MainAxisSize.min, children: [
          SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2.5, color: K.teryaq)),
          SizedBox(width: 8),
          Text('عم نستنى الدفع…', style: TextStyle(color: K.teryaq, fontWeight: FontWeight.w700)),
        ]),
      ]);
    } else {
      body = Column(mainAxisSize: MainAxisSize.min, children: [
        const Icon(Icons.timer_off_outlined, size: 48, color: K.muted),
        const SizedBox(height: 8),
        Text(status == 'expired' ? 'خلصت مهلة الدفع' : 'انلغى طلب الدفع',
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
        const Text('ما انسحب شي من الزبون. فيك تجرّب كمان مرة أو تاخد كاش.'),
      ]);
    }
    return AlertDialog(
      title: const Row(children: [
        Icon(Icons.qr_code_2_rounded, color: K.teryaq),
        SizedBox(width: 8),
        Text('الدفع بترياق بنك', style: TextStyle(fontWeight: FontWeight.w800, color: K.teryaq)),
      ]),
      content: SingleChildScrollView(child: SizedBox(width: 340, child: body)),
      actions: [
        if (status != null && status != 'pending' && status != 'succeeded')
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: K.teryaq),
            onPressed: () {
              setState(() {
                _p = null;
                _error = null;
              });
              _start();
            },
            child: const Text('جرّب كمان مرة'),
          ),
        TextButton(onPressed: _cancel, child: Text(status == 'pending' ? 'إلغاء' : 'سكّر')),
      ],
    );
  }
}

/// The bank's payment id (pi_…), for a customer whose phone can't scan.
class _PayCode extends StatelessWidget {
  const _PayCode({required this.code});

  final String code;

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        const Text('رمز الدفع: ', style: TextStyle(color: K.muted)),
        Directionality(
          textDirection: TextDirection.ltr,
          child: SelectableText(code, key: const Key('teryaq-code'),
              style: const TextStyle(fontFamily: 'monospace', fontWeight: FontWeight.w700)),
        ),
        IconButton(
          tooltip: 'نسخ',
          icon: const Icon(Icons.copy_rounded, size: 18, color: K.teryaq),
          onPressed: () async {
            await Clipboard.setData(ClipboardData(text: code));
            if (context.mounted) {
              ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(content: Text('انسخ رمز الدفع')));
            }
          },
        ),
      ]);
}
