import 'dart:async';

import 'package:flutter/material.dart';

import '../main.dart';
import '../models.dart';
import '../state.dart';
import '../theme.dart';
import 'floor_editor_screen.dart';
import 'floor_plan.dart';
import 'pay_dialog.dart';
import 'receipt_dialog.dart';
import 'shift_dialogs.dart';
import 'teryaq_dialog.dart';

/// The restaurant as a plan: one tab per floor, every table coloured by
/// what is happening at it. Tap a free table to start its order; tap a busy
/// one to see its bill, add a round, pay or move it.
class FloorView extends StatefulWidget {
  const FloorView({super.key, required this.state, required this.onOrder});
  final AppState state;

  /// The cart is now for a table: show the menu.
  final VoidCallback onOrder;

  @override
  State<FloorView> createState() => _FloorViewState();
}

class _FloorViewState extends State<FloorView> {
  int _floor = 0;
  Timer? _timer;

  AppState get s => widget.state;

  @override
  void initState() {
    super.initState();
    s.refreshTables().catchError((_) {});
    _timer = Timer.periodic(const Duration(seconds: 10), (_) => s.refreshTables().catchError((_) {}));
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _tap(FloorTable t) async {
    if (!t.isTable || t.id == null) return;
    final st = s.tableStatus[t.id];
    if (st == null) {
      s.startTableOrder(t);
      widget.onOrder();
      return;
    }
    final add = await showDialog<bool>(context: context, builder: (_) => TableSheet(state: s, table: t, status: st));
    if (add == true) {
      s.startTableOrder(t);
      widget.onOrder();
    }
  }

  @override
  Widget build(BuildContext context) {
    final floors = s.floors;
    if (floors.isEmpty) {
      return Center(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const Icon(Icons.table_restaurant_outlined, size: 56, color: K.muted),
          const SizedBox(height: 8),
          const Text('ما في مخطط للصالة لسا', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
          if (s.isManager) ...[
            const SizedBox(height: 12),
            FilledButton.icon(onPressed: _edit, icon: const Icon(Icons.edit_outlined), label: const Text('ارسم الصالة')),
          ] else
            const Text('المدير بيرسمها من حسابو', style: TextStyle(color: K.muted)),
        ]),
      );
    }
    final i = _floor.clamp(0, floors.length - 1);
    final floor = floors[i];
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
        child: Row(children: [
          Expanded(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(children: [
                for (var k = 0; k < floors.length; k++)
                  Padding(
                    padding: const EdgeInsetsDirectional.only(end: 6),
                    child: ChoiceChip(
                      label: Text('${floors[k].name}  ${_busy(floors[k])}'),
                      selected: k == i,
                      onSelected: (_) => setState(() => _floor = k),
                      selectedColor: K.ink,
                      labelStyle: TextStyle(
                          fontFamily: 'Cairo', fontWeight: FontWeight.w700, color: k == i ? K.cream : K.ink),
                      showCheckmark: false,
                    ),
                  ),
              ]),
            ),
          ),
          if (!s.online)
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 6),
              child: Tooltip(
                message: 'بلا نت: بتبين بس الطلبات يلي انعملت على هالجهاز',
                child: Icon(Icons.cloud_off, color: K.accent),
              ),
            ),
          IconButton(tooltip: 'تحديث', onPressed: _refresh, icon: const Icon(Icons.refresh)),
          if (s.isManager) IconButton(tooltip: 'تعديل شكل الصالة', onPressed: _edit, icon: const Icon(Icons.edit_outlined)),
        ]),
      ),
      Expanded(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 4, 12, 4),
          child: PlanCanvas(
            tables: floor.tables,
            itemBuilder: (t, scale) => t.isTable
                ? MouseRegion(
                    cursor: SystemMouseCursors.click,
                    child: GestureDetector(
                      onTap: () => _tap(t),
                      child: PlanItem(t: t, scale: scale, status: s.tableStatus[t.id]),
                    ),
                  )
                : PlanItem(t: t, scale: scale),
          ),
        ),
      ),
      Padding(
        padding: const EdgeInsets.fromLTRB(12, 0, 12, 10),
        child: Wrap(spacing: 16, runSpacing: 4, alignment: WrapAlignment.center, children: [
          for (final look in TableLook.all)
            Row(mainAxisSize: MainAxisSize.min, children: [
              Container(
                width: 14,
                height: 14,
                decoration: BoxDecoration(
                    color: look.fill, borderRadius: BorderRadius.circular(4), border: Border.all(color: K.line)),
              ),
              const SizedBox(width: 6),
              Text(look.label, style: const TextStyle(fontSize: 13, color: K.muted)),
            ]),
        ]),
      ),
    ]);
  }

  Future<void> _refresh() async {
    try {
      await s.refreshTables();
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  String _busy(Floor f) {
    final tables = f.tables.where((t) => t.isTable).toList();
    final busy = tables.where((t) => s.tableStatus.containsKey(t.id)).length;
    return '$busy/${tables.length}';
  }

  Future<void> _edit() async {
    if (!s.online) return toast(context, 'تعديل الصالة بدو نت');
    await Navigator.of(context).push(MaterialPageRoute(builder: (_) => FloorEditorScreen(state: s)));
    await s.loadFloors().catchError((e) {
      if (mounted) toast(context, e);
    });
  }
}

/// A busy table: its rounds, the bill, and what can be done with it.
/// Pops true when the user wants to add another round.
class TableSheet extends StatefulWidget {
  const TableSheet({super.key, required this.state, required this.table, required this.status});
  final AppState state;
  final FloorTable table;
  final TableStatus status;

  @override
  State<TableSheet> createState() => _TableSheetState();
}

class _TableSheetState extends State<TableSheet> {
  List<Map<String, dynamic>>? _orders;
  String? _error;
  bool _busy = false;

  AppState get s => widget.state;
  FloorTable get t => widget.table;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (widget.status.local) {
      setState(() => _orders = [
            for (final q in s.queuedViews)
              if (s.queue.any((x) => x['request']['client_uuid'] == q['client_uuid'] && x['request']['table_id'] == t.id)) q,
          ]);
      return;
    }
    try {
      final d = await s.tableDetail(t.id!);
      if (mounted) setState(() => _orders = [for (final o in d['orders']) Map<String, dynamic>.from(o)]);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  num get _total => (_orders ?? []).fold<num>(0, (a, o) => a + parseNum(o['total']));

  /// All rounds as one bill, for the receipt.
  Map<String, dynamic> _bill(List<Map<String, dynamic>> orders) => {
        ...orders.first,
        'number': orders.map((o) => o['number'] ?? o['device_ref']).join(' + '),
        'lines': [for (final o in orders) ...o['lines'] as List],
        'payments': [for (final o in orders) ...(o['payments'] ?? []) as List],
        'total': '${orders.fold<num>(0, (a, o) => a + parseNum(o['total']))}',
        'discount': '${orders.fold<num>(0, (a, o) => a + parseNum(o['discount']))}',
        'change_due': '${orders.fold<num>(0, (a, o) => a + parseNum(o['change_due']))}',
      };

  Future<void> _pay() async {
    if (s.shift == null) {
      final opened = await showOpenShiftDialog(context, s);
      if (!opened || !mounted) return;
    }
    final payments = await showDialog<List<Map<String, dynamic>>>(
      context: context,
      builder: (_) => PayDialog(total: _total, usdRate: s.menu?.usdRate ?? 0, teryaq: s.teryaqReady),
    );
    if (payments == null || !mounted) return;
    setState(() => _busy = true);
    try {
      final List<Map<String, dynamic>> paid;
      if (PayDialog.isTeryaq(payments)) {
        final orders = await payWithTeryaq(context, s, tableId: t.id);
        if (orders == null || orders.isEmpty) {
          if (mounted) setState(() => _busy = false);
          return;
        }
        paid = orders;
        unawaited(s.refreshTables().catchError((_) {}));
      } else {
        paid = await s.payTable(t.id!, payments);
      }
      final bill = _bill(paid);
      final printError = await s.printFor(bill, receipt: true);
      if (!mounted) return;
      Navigator.pop(context);
      if (printError != null) toast(context, printError);
      await showDialog(context: context, builder: (_) => ReceiptDialog(order: bill, restaurant: s.menu?.restaurantName ?? ''));
    } catch (e) {
      if (mounted) {
        toast(context, e);
        setState(() => _busy = false);
      }
    }
  }

  Future<void> _move() async {
    final choices = [
      for (final f in s.floors)
        for (final x in f.tables)
          if (x.isTable && x.id != t.id) (f, x),
    ];
    final to = await showDialog<FloorTable>(
      context: context,
      builder: (_) => SimpleDialog(
        title: Text('نقل طاولة ${t.name} إلى…'),
        children: [
          SizedBox(
            width: 380,
            height: 420,
            child: ListView(children: [
              for (final (f, x) in choices)
                ListTile(
                  leading: Icon(Icons.circle, size: 14, color: TableLook.of(s.tableStatus[x.id]).fill == Colors.white
                      ? K.line : TableLook.of(s.tableStatus[x.id]).fill),
                  title: Text('طاولة ${x.name}', style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('${f.name} · ${x.seats} كراسي${s.tableStatus.containsKey(x.id) ? ' · مشغولة (رح ينضمّوا)' : ''}'),
                  onTap: () => Navigator.pop(context, x),
                ),
            ]),
          ),
        ],
      ),
    );
    if (to == null || !mounted) return;
    setState(() => _busy = true);
    try {
      await s.moveTable(t.id!, to.id!);
      if (!mounted) return;
      Navigator.pop(context);
      toast(context, 'انتقلت طاولة ${t.name} لطاولة ${to.name}');
    } catch (e) {
      if (mounted) {
        toast(context, e);
        setState(() => _busy = false);
      }
    }
  }

  Future<void> _printBill() async {
    final orders = _orders;
    if (orders == null || orders.isEmpty) return;
    try {
      await s.printers.printReceipt(_bill(orders), restaurant: s.menu?.restaurantName ?? '');
      if (mounted) toast(context, s.printers.receipt == null ? 'ما في طابعة فواتير معرّفة' : 'انطبع الحساب');
    } catch (e) {
      if (mounted) toast(context, 'طابعة الفواتير: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final st = widget.status;
    final look = TableLook.of(st);
    final local = st.local;
    return AlertDialog(
      titlePadding: EdgeInsets.zero,
      title: Container(
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 14),
        decoration: BoxDecoration(color: look.fill, borderRadius: const BorderRadius.vertical(top: Radius.circular(20))),
        child: Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('طاولة ${t.name}', style: TextStyle(color: look.text, fontWeight: FontWeight.w800, fontSize: 22)),
              Text('${s.floorOf(t)} · ${look.label}${st.waiter.isNotEmpty ? ' · ${st.waiter}' : ''}',
                  style: TextStyle(color: look.text.withValues(alpha: .8), fontSize: 13)),
            ]),
          ),
          IconButton(onPressed: () => Navigator.pop(context), icon: Icon(Icons.close, color: look.text)),
        ]),
      ),
      content: SizedBox(
        width: 440,
        child: _error != null
            ? Text(_error!, style: const TextStyle(color: K.accent))
            : _orders == null
                ? const SizedBox(height: 120, child: Center(child: CircularProgressIndicator(color: K.accent)))
                : Column(mainAxisSize: MainAxisSize.min, children: [
                    Flexible(
                      child: ListView(shrinkWrap: true, children: [
                        for (final o in _orders!) _round(o),
                      ]),
                    ),
                    const Divider(color: K.line),
                    Row(children: [
                      const Text('الحساب', style: TextStyle(fontSize: 16, color: K.muted)),
                      const Spacer(),
                      Text(syp(_total), style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800)),
                    ]),
                    if ((s.menu?.usdRate ?? 0) > 0)
                      Align(
                        alignment: AlignmentDirectional.centerEnd,
                        child: Text('≈ ${usd(_total / s.menu!.usdRate)}', style: const TextStyle(color: K.muted)),
                      ),
                    if (local)
                      const Padding(
                        padding: EdgeInsets.only(top: 8),
                        child: Text('هالطلبات لسا على الجهاز. الدفع والنقل بعد ما يرجع النت.',
                            style: TextStyle(color: Color(0xFFB7791F), fontWeight: FontWeight.w700)),
                      ),
                  ]),
      ),
      actionsPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
      actions: [
        Wrap(spacing: 8, runSpacing: 8, alignment: WrapAlignment.end, children: [
          if (!local) ...[
            OutlinedButton.icon(onPressed: _busy ? null : _move, icon: const Icon(Icons.swap_horiz), label: const Text('نقل')),
            OutlinedButton.icon(onPressed: _busy ? null : _printBill, icon: const Icon(Icons.print_outlined), label: const Text('طباعة الحساب')),
          ],
          OutlinedButton.icon(
            onPressed: _busy ? null : () => Navigator.pop(context, true),
            icon: const Icon(Icons.add),
            label: const Text('إضافة طلب'),
          ),
          if (s.canTakeMoney && !local)
            FilledButton.icon(
              onPressed: _busy || (_orders?.isEmpty ?? true) ? null : _pay,
              icon: const Icon(Icons.payments_outlined),
              label: const Text('دفع الحساب'),
            ),
        ]),
      ],
    );
  }

  Widget _round(Map<String, dynamic> o) {
    final at = DateTime.tryParse('${o['created_at']}')?.toLocal();
    const kitchen = {'new': 'جديد', 'preparing': 'عم يتحضّر', 'ready': 'جاهز', 'done': 'انسلّم'};
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Text('#${o['number'] ?? o['device_ref']}', style: const TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(width: 8),
          if (at != null)
            Text('${at.hour.toString().padLeft(2, '0')}:${at.minute.toString().padLeft(2, '0')}',
                style: const TextStyle(color: K.muted)),
          const Spacer(),
          if (o['kitchen_status'] != null)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 1),
              decoration: BoxDecoration(color: K.cream, borderRadius: BorderRadius.circular(99)),
              child: Text(kitchen[o['kitchen_status']] ?? '', style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
            ),
        ]),
        for (final l in o['lines'] as List)
          Padding(
            padding: const EdgeInsetsDirectional.only(start: 8, top: 2),
            child: Row(children: [
              Expanded(
                child: Text(
                  '${l['qty']}× ${l['name']}${(l['size_name'] ?? '') != '' ? ' (${l['size_name']})' : ''}',
                  style: const TextStyle(fontSize: 14),
                ),
              ),
              Text(syp(parseNum(l['line_total'])), style: const TextStyle(fontSize: 13, color: K.muted)),
            ]),
          ),
      ]),
    );
  }
}
