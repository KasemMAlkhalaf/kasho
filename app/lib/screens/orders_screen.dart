import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../main.dart';
import '../models.dart';
import '../state.dart';
import '../theme.dart';
import 'pay_dialog.dart';
import 'receipt_dialog.dart';
import 'shift_dialogs.dart';
import 'teryaq_dialog.dart';

/// Today's orders in this branch: pay the open ones, cancel, see receipts.
class OrdersScreen extends StatefulWidget {
  const OrdersScreen({super.key, required this.state});
  final AppState state;

  @override
  State<OrdersScreen> createState() => _OrdersScreenState();
}

class _OrdersScreenState extends State<OrdersScreen> {
  String? _status = 'open';
  List<Map<String, dynamic>>? _orders;
  String? _error;

  AppState get s => widget.state;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final list = await s.orders(status: _status);
      if (mounted) setState(() => _orders = list);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _pay(Map<String, dynamic> o) async {
    if (s.shift == null && !await showOpenShiftDialog(context, s)) return;
    if (!mounted) return;
    final payments = await showDialog<List<Map<String, dynamic>>>(
      context: context,
      builder: (_) => PayDialog(total: parseNum(o['total']), usdRate: s.menu?.usdRate ?? 0, teryaq: s.teryaqReady),
    );
    if (payments == null || !mounted) return;
    try {
      final Map<String, dynamic> paid;
      if (PayDialog.isTeryaq(payments)) {
        final orders = await payWithTeryaq(context, s, orderId: o['id']);
        if (orders == null || orders.isEmpty) return;
        paid = orders.first;
      } else {
        paid = await s.payOrder(o['id'], payments);
      }
      final printError = await s.printFor(paid, receipt: true);
      if (!mounted) return;
      if (printError != null) toast(context, printError);
      await showDialog(context: context, builder: (_) => ReceiptDialog(order: paid, restaurant: s.menu!.restaurantName));
      _load();
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  Future<void> _cancel(Map<String, dynamic> o) async {
    final reason = TextEditingController();
    final paid = o['status'] == 'paid';
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('إلغاء الطلب #${o['number']}؟'),
        content: SizedBox(
          width: 380,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            if (paid)
              const Text('الطلب مدفوع، المصاري بترجع للزبون من الدرج.', style: TextStyle(color: K.accent)),
            const SizedBox(height: 10),
            TextField(controller: reason, decoration: InputDecoration(labelText: paid ? 'السبب (مطلوب)' : 'السبب')),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('رجوع')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('إلغاء الطلب')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await s.cancelOrder(o['id'], reason.text);
      _load();
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        backgroundColor: K.ink,
        foregroundColor: K.cream,
        title: const Text('طلبات اليوم', style: TextStyle(fontWeight: FontWeight.w700)),
        actions: [IconButton(onPressed: _load, icon: const Icon(Icons.refresh))],
      ),
      body: Column(children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: Wrap(spacing: 8, children: [
            for (final e in {null: 'الكل', ...orderStatuses}.entries)
              ChoiceChip(
                label: Text(e.value),
                selected: _status == e.key,
                onSelected: (_) {
                  setState(() {
                    _status = e.key;
                    _orders = null;
                  });
                  _load();
                },
              ),
          ]),
        ),
        Expanded(child: ListenableBuilder(listenable: s, builder: (_, _) => _body())),
      ]),
    );
  }

  Widget _body() {
    final queued = [for (final o in s.queuedViews) if (_status == null || o['status'] == _status) o];
    Widget note(String t, Color c) =>
        Padding(padding: const EdgeInsets.symmetric(vertical: 24), child: Center(child: Text(t, style: TextStyle(color: c))));
    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 0, 12, 24),
      children: [
        if (queued.isNotEmpty) ...[
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(s.online ? 'على الجهاز، عم تنبعت هلق' : 'على الجهاز، بتنبعت لما يرجع النت',
                style: const TextStyle(fontWeight: FontWeight.w700, color: K.accent)),
          ),
          for (final o in queued) Padding(padding: const EdgeInsets.only(bottom: 8), child: _tile(o)),
          const Divider(color: K.line, height: 24),
        ],
        if (_error != null)
          note(_error!, K.accent)
        else if (_orders == null)
          const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()))
        else if (_orders!.isEmpty && queued.isEmpty)
          note('ما في طلبات', K.muted)
        else
          for (final o in _orders!) Padding(padding: const EdgeInsets.only(bottom: 8), child: _tile(o)),
      ],
    );
  }

  Future<void> _reprint(Map<String, dynamic> o) async {
    try {
      await s.printers.printReceipt(o, restaurant: s.menu?.restaurantName ?? '');
      if (mounted) toast(context, 'انبعتت للطابعة');
    } catch (e) {
      if (mounted) toast(context, '$e'.replaceFirst('Exception: ', ''));
    }
  }

  Future<void> _discard(Map<String, dynamic> o) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('حذف الطلب ${o['device_ref']} من الجهاز؟'),
        content: Text('السيرفر رفضه: ${o['sync_error']}\nإذا كان مدفوع، سجّله من جديد يدوياً قبل الحذف.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('رجوع')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('حذف')),
        ],
      ),
    );
    if (ok == true) await s.discardQueued(o['client_uuid']);
  }

  Widget _tile(Map<String, dynamic> o) {
    final status = o['status'] as String;
    final color = {'open': K.accent, 'paid': K.ok, 'cancelled': K.muted}[status]!;
    final at = DateTime.tryParse('${o['created_at']}')?.toLocal();
    final lines = (o['lines'] as List).map((l) => '${l['qty']}× ${l['name']}').join('، ');
    final local = o['offline'] == true;
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: status == 'paid'
            ? () => showDialog(context: context, builder: (_) => ReceiptDialog(order: o, restaurant: s.menu!.restaurantName))
            : null,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(children: [
            Container(
              width: 64,
              padding: const EdgeInsets.symmetric(vertical: 8),
              decoration: BoxDecoration(color: K.cream, borderRadius: BorderRadius.circular(12)),
              child: Text('#${o['number'] ?? o['device_ref']}',
                  textAlign: TextAlign.center, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Text(syp(parseNum(o['total'])), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
                  const SizedBox(width: 8),
                  Text(orderStatuses[status]!, style: TextStyle(color: color, fontWeight: FontWeight.w700)),
                  const SizedBox(width: 8),
                  Text(
                      [
                        orderTypes[o['type']],
                        if (o['table'] != '') 'طاولة ${o['table']}',
                        if (at != null) DateFormat('HH:mm', 'en').format(at),
                        o['created_by_name'],
                      ].join(' · '),
                      style: const TextStyle(color: K.muted, fontSize: 13)),
                ]),
                Text(lines, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: K.muted)),
                if (o['sync_error'] != null)
                  Text('ما انقبل: ${o['sync_error']}', style: const TextStyle(color: K.accent, fontSize: 13)),
              ]),
            ),
            if (local && o['sync_error'] != null && s.isManager) ...[
              const SizedBox(width: 4),
              IconButton(tooltip: 'حذف من الجهاز', onPressed: () => _discard(o), icon: const Icon(Icons.delete_outline)),
            ],
            if (status == 'paid' && s.printers.receipt != null) ...[
              const SizedBox(width: 4),
              IconButton(tooltip: 'طباعة الفاتورة', onPressed: () => _reprint(o), icon: const Icon(Icons.print_outlined)),
            ],
            if (!local && status == 'open' && s.canTakeMoney) ...[
              const SizedBox(width: 8),
              FilledButton(onPressed: () => _pay(o), child: const Text('دفع')),
            ],
            if (!local && (status == 'open' || (status == 'paid' && s.isManager))) ...[
              const SizedBox(width: 4),
              IconButton(tooltip: 'إلغاء', onPressed: () => _cancel(o), icon: const Icon(Icons.close)),
            ],
          ]),
        ),
      ),
    );
  }
}
