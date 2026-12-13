import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../main.dart';
import '../models.dart';
import '../state.dart';
import '../theme.dart';

/// Kitchen display: new → preparing → ready, refreshed every 5 seconds.
class KitchenScreen extends StatefulWidget {
  const KitchenScreen({super.key, required this.state, this.poll = const Duration(seconds: 5)});
  final AppState state;
  final Duration poll;

  @override
  State<KitchenScreen> createState() => _KitchenScreenState();
}

const _columns = {
  'new': ('جديد', 'بلّش', 'preparing'),
  'preparing': ('عم يتحضّر', 'جاهز', 'ready'),
  'ready': ('جاهز للتسليم', 'انسلّم', 'done'),
};

class _KitchenScreenState extends State<KitchenScreen> {
  List<Map<String, dynamic>> _orders = [];
  final Set<int> _seen = {};
  bool _loaded = false;
  String? _error;
  Timer? _timer;
  Timer? _clock;

  AppState get s => widget.state;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(widget.poll, (_) => _load());
    _clock = Timer.periodic(const Duration(seconds: 30), (_) => setState(() {})); // ages tick on
  }

  @override
  void dispose() {
    _timer?.cancel();
    _clock?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final list = await s.kitchenOrders();
      if (!mounted) return;
      final fresh = list.where((o) => !_seen.contains(o['id'])).toList();
      if (_loaded && fresh.isNotEmpty) SystemSound.play(SystemSoundType.alert);
      _seen.addAll(list.map((o) => o['id'] as int));
      setState(() {
        _orders = list;
        _loaded = true;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _move(Map<String, dynamic> o, String to) async {
    setState(() => o['kitchen_status'] = to == 'done' ? 'done' : to); // feels instant
    try {
      await s.setKitchenStatus(o['id'], to);
    } catch (e) {
      if (mounted) toast(context, e);
    }
    _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: K.ink,
      appBar: AppBar(
        backgroundColor: K.ink,
        foregroundColor: K.cream,
        title: Row(children: [
          ClipRRect(borderRadius: BorderRadius.circular(8), child: Image.asset('assets/brand/icon.png', width: 34)),
          const SizedBox(width: 10),
          Text('المطبخ · ${s.branchName}', style: const TextStyle(fontWeight: FontWeight.w700)),
        ]),
        actions: [
          if (_error != null)
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 8),
              child: Chip(
                avatar: Icon(Icons.cloud_off, color: K.accent, size: 18),
                label: Text('ما في اتصال'),
                backgroundColor: K.ink2,
                labelStyle: TextStyle(color: K.cream, fontFamily: 'Cairo'),
                side: BorderSide.none,
              ),
            ),
          Center(child: Text(s.staffName, style: TextStyle(color: K.cream.withValues(alpha: .6)))),
          IconButton(tooltip: 'خروج', icon: const Icon(Icons.logout), onPressed: s.logout),
        ],
      ),
      body: !_loaded && _error == null
          ? const Center(child: CircularProgressIndicator(color: K.accent))
          : Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [for (final c in _columns.entries) Expanded(child: _column(c.key, c.value))],
            ),
    );
  }

  Widget _column(String status, (String, String, String) info) {
    final list = _orders.where((o) => o['kitchen_status'] == status).toList();
    return Container(
      margin: const EdgeInsets.all(6),
      decoration: BoxDecoration(color: K.ink2, borderRadius: BorderRadius.circular(16)),
      child: Column(children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            Text(info.$1, style: const TextStyle(color: K.cream, fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(width: 8),
            CircleAvatar(
              radius: 13,
              backgroundColor: list.isEmpty ? K.ink : K.accent,
              child: Text('${list.length}', style: const TextStyle(color: Colors.white, fontSize: 13)),
            ),
          ]),
        ),
        Expanded(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(8, 0, 8, 8),
            children: [for (final o in list) _card(o, info)],
          ),
        ),
      ]),
    );
  }

  Widget _card(Map<String, dynamic> o, (String, String, String) info) {
    final cancelled = o['status'] == 'cancelled';
    final created = DateTime.tryParse('${o['created_at']}')?.toLocal() ?? DateTime.now();
    final mins = DateTime.now().difference(created).inMinutes;
    final ageColor = mins >= 20 ? K.accent : (mins >= 10 ? const Color(0xFFE0A030) : K.muted);
    return Card(
      color: cancelled ? const Color(0xFFFBE3DD) : K.paper,
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: BorderSide(color: cancelled ? K.accent : Colors.transparent, width: 2),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Text('#${o['number']}', style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w800)),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                [orderTypes[o['type']], if (o['table'] != '') 'طاولة ${o['table']}'].join(' · '),
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            Text('$mins د', style: TextStyle(color: ageColor, fontWeight: FontWeight.w800)),
          ]),
          if (cancelled)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 4),
              child: Text('⛔ ملغى، وقّف تحضيره', style: TextStyle(color: K.accent, fontWeight: FontWeight.w800, fontSize: 16)),
            ),
          const Divider(color: K.line),
          for (final l in o['lines'] as List) ...[
            Text('${l['qty']} × ${l['name']}${l['size_name'] != '' ? ' (${l['size_name']})' : ''}',
                style: TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                    decoration: cancelled ? TextDecoration.lineThrough : null)),
            for (final m in l['modifiers'] as List)
              Text('   + ${m['name']}', style: const TextStyle(color: K.muted)),
            if ((l['note'] ?? '') != '')
              Text('   ⚠ ${l['note']}', style: const TextStyle(color: K.accent, fontWeight: FontWeight.w700)),
          ],
          if ((o['note'] ?? '') != '')
            Text('ملاحظة: ${o['note']}', style: const TextStyle(color: K.accent, fontWeight: FontWeight.w700)),
          const SizedBox(height: 10),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: cancelled ? K.muted : (info.$3 == 'done' ? K.ok : K.accent)),
            onPressed: () => _move(o, cancelled ? 'done' : info.$3),
            child: Text(cancelled ? 'تمام، شيلو' : info.$2),
          ),
        ]),
      ),
    );
  }
}
