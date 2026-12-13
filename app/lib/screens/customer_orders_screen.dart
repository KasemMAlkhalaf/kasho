import 'dart:async';

import 'package:flutter/material.dart';

import '../main.dart';
import '../state.dart';
import '../theme.dart';

/// Orders customers sent from their phones (table QR, the restaurant's
/// link) waiting for someone here to accept them. Accepted ones go to the
/// kitchen like any order; rejected ones show the reason to the customer.
class CustomerOrdersScreen extends StatefulWidget {
  const CustomerOrdersScreen({super.key, required this.state, this.every = const Duration(seconds: 10)});
  final AppState state;
  final Duration every;

  @override
  State<CustomerOrdersScreen> createState() => _CustomerOrdersScreenState();
}

class _CustomerOrdersScreenState extends State<CustomerOrdersScreen> {
  List<Map<String, dynamic>>? _list;
  String? _error;
  final _busy = <int>{};
  Timer? _timer;

  AppState get s => widget.state;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(widget.every, (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final list = await s.customerOrders();
      if (mounted) {
        setState(() {
          _list = list;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _decide(Map<String, dynamic> o, bool accept) async {
    String reason = '';
    if (!accept) {
      final c = TextEditingController();
      final ok = await showDialog<bool>(
        context: context,
        builder: (d) => AlertDialog(
          title: const Text('رفض الطلب؟'),
          content: TextField(
            controller: c,
            autofocus: true,
            decoration: const InputDecoration(labelText: 'السبب (بيشوفو الزبون)', hintText: 'مثلاً: خلص الصنف'),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('رجوع')),
            FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('رفض')),
          ],
        ),
      );
      if (ok != true) return;
      reason = c.text.trim();
    }
    setState(() => _busy.add(o['id']));
    try {
      final res = await s.decideCustomerOrder(o['id'], accept: accept, reason: reason);
      if (!mounted) return;
      if (accept) {
        final order = res['order_data'];
        if (order != null) {
          final err = await s.printFor(Map<String, dynamic>.from(order), kitchen: true);
          if (err != null && mounted) toast(context, err);
        }
        if (mounted) toast(context, 'انقبل ودخل عالمطبخ: طلب #${res['number']}');
      }
      setState(() => _list?.removeWhere((x) => x['id'] == o['id']));
    } catch (e) {
      if (mounted) toast(context, e);
      _load();
    } finally {
      if (mounted) setState(() => _busy.remove(o['id']));
    }
  }

  @override
  Widget build(BuildContext context) {
    final list = _list;
    return Scaffold(
      backgroundColor: K.cream,
      appBar: AppBar(
        backgroundColor: K.ink,
        foregroundColor: K.cream,
        title: const Text('طلبات الزبائن'),
        actions: [IconButton(onPressed: _load, icon: const Icon(Icons.refresh), tooltip: 'تحديث')],
      ),
      body: _error != null && list == null
          ? Center(child: Text(_error!, style: const TextStyle(color: K.accent)))
          : list == null
          ? const Center(child: CircularProgressIndicator())
          : list.isEmpty
          ? const Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.phone_iphone_rounded, size: 56, color: K.muted),
                SizedBox(height: 8),
                Text('ما في طلبات بتستنى', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
                Text('لما زبون يطلب من QR الطاولة أو من رابط المطعم، بيطلع هون.', style: TextStyle(color: K.muted)),
              ]),
            )
          : ListView(padding: const EdgeInsets.all(14), children: [for (final o in list) _card(o)]),
    );
  }

  Widget _card(Map<String, dynamic> o) {
    final busy = _busy.contains(o['id']);
    final kind = o['kind'] == 'table' ? 'طاولة ${o['table']}' : o['kind_label'];
    final who = [o['name'], o['phone'], o['address']].where((x) => (x ?? '').toString().isNotEmpty).join(' · ');
    return Card(
      color: K.paper,
      margin: const EdgeInsets.only(bottom: 12),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16), side: const BorderSide(color: K.line)),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(color: K.ink, borderRadius: BorderRadius.circular(10)),
              child: Text('$kind', style: const TextStyle(color: K.cream, fontWeight: FontWeight.w800)),
            ),
            const SizedBox(width: 8),
            Text(o['pay_label'] ?? '', style: const TextStyle(color: K.muted)),
            const Spacer(),
            Text(syp(parseNum(o['total'])), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
          ]),
          if (who.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 6), child: Text(who, style: const TextStyle(color: K.muted))),
          const SizedBox(height: 8),
          for (final l in o['lines'] as List)
            Text('${l['qty']} × ${l['name']}${(l['size'] ?? '') != '' ? ' (${l['size']})' : ''}'
                '${(l['modifiers'] as List? ?? []).isNotEmpty ? ' + ${(l['modifiers'] as List).join('، ')}' : ''}'
                '${(l['note'] ?? '') != '' ? ' — ${l['note']}' : ''}'),
          if ((o['note'] ?? '') != '')
            Padding(padding: const EdgeInsets.only(top: 4), child: Text('ملاحظة: ${o['note']}', style: const TextStyle(fontStyle: FontStyle.italic))),
          if (parseNum(o['delivery_fee']) > 0) Text('توصيل: ${syp(parseNum(o['delivery_fee']))}', style: const TextStyle(color: K.muted)),
          const SizedBox(height: 10),
          Row(children: [
            Expanded(
              child: FilledButton.icon(
                key: Key('accept-${o['id']}'),
                onPressed: busy ? null : () => _decide(o, true),
                icon: const Icon(Icons.check),
                label: const Text('قبول وإرسال للمطبخ'),
              ),
            ),
            const SizedBox(width: 8),
            OutlinedButton(onPressed: busy ? null : () => _decide(o, false), child: const Text('رفض')),
          ]),
        ]),
      ),
    );
  }
}
