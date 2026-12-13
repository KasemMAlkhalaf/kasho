import 'package:flutter/material.dart';

import '../main.dart';
import '../models.dart';
import '../state.dart';
import '../theme.dart';
import 'customer_orders_screen.dart';
import 'floor_screen.dart';
import 'item_dialog.dart';
import 'item_photo.dart';
import 'orders_screen.dart';
import 'pay_dialog.dart';
import 'printers_screen.dart';
import 'receipt_dialog.dart';
import 'shift_dialogs.dart';
import 'teryaq_dialog.dart';

class PosScreen extends StatefulWidget {
  const PosScreen({super.key, required this.state});
  final AppState state;

  @override
  State<PosScreen> createState() => _PosScreenState();
}

class _PosScreenState extends State<PosScreen> {
  int _category = 0;
  String _search = '';
  bool _sending = false;
  late bool _floorMode = s.hasFloors; // restaurants with a plan start on the hall

  AppState get s => widget.state;

  List<MenuItem> get _items {
    final menu = s.menu;
    if (menu == null || menu.categories.isEmpty) return [];
    if (_search.isNotEmpty) {
      return [
        for (final c in menu.categories)
          for (final i in c.items)
            if (i.name.contains(_search)) i,
      ];
    }
    return menu.categories[_category.clamp(0, menu.categories.length - 1)].items;
  }

  Future<void> _tapItem(MenuItem item) async {
    if (!item.available) return toast(context, '«${item.name}» غير متوفر الآن');
    if (!item.needsOptions) return s.addToCart(CartLine(item: item));
    final line = await showDialog<CartLine>(context: context, builder: (_) => ItemDialog(item: item));
    if (line != null) s.addToCart(line);
  }

  Future<void> _pay() async {
    if (s.cart.isEmpty) return;
    if (s.shift == null) {
      final opened = await showOpenShiftDialog(context, s);
      if (!opened || !mounted) return;
    }
    final payments = await showDialog<List<Map<String, dynamic>>>(
      context: context,
      builder: (_) => PayDialog(total: s.cartTotal, usdRate: s.menu?.usdRate ?? 0, teryaq: s.teryaqReady),
    );
    if (payments == null) return;
    if (PayDialog.isTeryaq(payments)) return _sendThenTeryaq();
    await _send(payments);
  }

  /// Sends the order unpaid, then the customer pays it from their Teryaq Bank wallet.
  Future<void> _sendThenTeryaq() async {
    if (s.cart.isEmpty || _sending) return;
    setState(() => _sending = true);
    try {
      final order = await s.submitOrder();
      if (!mounted) return;
      final printError = await s.printFor(order, kitchen: true);
      if (printError != null && mounted) toast(context, printError);
      if (order['id'] == null || !mounted) {
        if (mounted) toast(context, 'انبعت الطلب بلا نت، ادفعو كاش أو من «طلبات اليوم» لما يرجع النت.');
        return;
      }
      final paid = await payWithTeryaq(context, s, orderId: order['id']);
      if (!mounted) return;
      if (paid == null || paid.isEmpty) {
        toast(context, 'الطلب ${order['number']} انبعت بلا دفع. فيك تدفعو من «طلبات اليوم».');
        return;
      }
      final receiptError = await s.printFor(paid.first, receipt: true);
      if (!mounted) return;
      if (receiptError != null) toast(context, receiptError);
      await showDialog(context: context, builder: (_) => ReceiptDialog(order: paid.first, restaurant: s.menu!.restaurantName));
    } catch (e) {
      if (mounted) toast(context, e);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _send([List<Map<String, dynamic>>? payments]) async {
    if (s.cart.isEmpty || _sending) return;
    if (s.orderType == 'dine_in' && s.table.isEmpty) {
      return toast(context, s.hasFloors ? 'اختار الطاولة من الصالة' : 'اكتب رقم الطاولة');
    }
    setState(() => _sending = true);
    final forTable = s.tableRef != null;
    try {
      final order = await s.submitOrder(payments: payments);
      if (forTable && mounted) setState(() => _floorMode = true); // back to the hall for the next table
      final printError = await s.printFor(order, kitchen: true, receipt: payments != null);
      if (!mounted) return;
      if (printError != null) toast(context, printError);
      if (payments != null) {
        await showDialog(context: context, builder: (_) => ReceiptDialog(order: order, restaurant: s.menu!.restaurantName));
      } else {
        toast(context, 'انبعت الطلب رقم ${order['number']}');
      }
    } catch (e) {
      if (mounted) toast(context, e);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _refresh() async {
    try {
      await Future.wait([s.loadMenu(), s.loadShift()]);
      if (mounted) toast(context, 'تم تحديث المنيو');
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: s,
      builder: (context, _) {
        final wide = MediaQuery.sizeOf(context).width >= 900;
        final body = _floorMode
            ? FloorView(state: s, onOrder: () => setState(() => _floorMode = false))
            : wide
            ? Row(children: [
                _categories(vertical: true),
                Expanded(child: _grid()),
                SizedBox(width: 380, child: _cartPanel()),
              ])
            : Column(children: [
                _categories(vertical: false),
                Expanded(child: _grid()),
                _cartBar(),
              ]);
        final warning = s.subscriptionWarning;
        return Scaffold(
          appBar: _appBar(wide),
          body: warning.isEmpty
              ? body
              : Column(children: [
                  Material(
                    color: const Color(0xFFFBF0DB),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                      child: Row(children: [
                        const Icon(Icons.schedule, size: 18, color: Color(0xFF7A5212)),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(warning,
                              style: const TextStyle(color: Color(0xFF7A5212), fontWeight: FontWeight.w700)),
                        ),
                      ]),
                    ),
                  ),
                  Expanded(child: body),
                ]),
        );
      },
    );
  }

  PreferredSizeWidget _appBar(bool wide) => AppBar(
        backgroundColor: K.ink,
        foregroundColor: K.cream,
        titleSpacing: 12,
        title: Row(children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(8),
            child: Image.asset('assets/brand/icon.png', width: 34, height: 34),
          ),
          const SizedBox(width: 10),
          Flexible(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(s.menu?.restaurantName ?? '', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                Text('${s.branchName} · ${s.staffName}',
                    style: TextStyle(fontSize: 12, color: K.cream.withValues(alpha: .6))),
              ],
            ),
          ),
        ]),
        actions: [
          if (wide)
            SizedBox(
              width: 220,
              height: 40,
              child: TextField(
                onChanged: (v) => setState(() => _search = v.trim()),
                style: const TextStyle(color: K.ink),
                decoration: const InputDecoration(
                  hintText: 'بحث عن صنف',
                  prefixIcon: Icon(Icons.search),
                  contentPadding: EdgeInsets.zero,
                ),
              ),
            ),
          const SizedBox(width: 8),
          if (s.hasFloors || s.isManager) _modeSwitch(),
          _syncChip(),
          if (s.canTakeMoney) _shiftChip(),
          IconButton(
            key: const Key('customer-orders'),
            tooltip: 'طلبات الزبائن (QR والرابط)',
            icon: Badge(
              isLabelVisible: s.customerOrdersPending > 0,
              label: Text('${s.customerOrdersPending}'),
              backgroundColor: K.accent,
              child: const Icon(Icons.phone_iphone_rounded),
            ),
            onPressed: () =>
                Navigator.of(context).push(MaterialPageRoute(builder: (_) => CustomerOrdersScreen(state: s))),
          ),
          IconButton(
            tooltip: 'طلبات اليوم',
            icon: const Icon(Icons.receipt_long),
            onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => OrdersScreen(state: s))),
          ),
          IconButton(tooltip: 'تحديث المنيو', icon: const Icon(Icons.refresh), onPressed: _refresh),
          if (s.isManager)
            IconButton(
              tooltip: 'الطابعات',
              icon: const Icon(Icons.print_outlined),
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => PrintersScreen(state: s))),
            ),
          IconButton(tooltip: 'خروج', icon: const Icon(Icons.logout), onPressed: s.logout),
          const SizedBox(width: 4),
        ],
      );

  Widget _modeSwitch() => Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4),
        child: SegmentedButton<bool>(
          segments: const [
            ButtonSegment(value: true, icon: Icon(Icons.table_restaurant_outlined), label: Text('الصالة')),
            ButtonSegment(value: false, icon: Icon(Icons.restaurant_menu), label: Text('المنيو')),
          ],
          selected: {_floorMode},
          showSelectedIcon: false,
          onSelectionChanged: (v) => setState(() => _floorMode = v.first),
          style: SegmentedButton.styleFrom(
            backgroundColor: K.ink2,
            foregroundColor: K.cream,
            selectedBackgroundColor: K.accent,
            selectedForegroundColor: Colors.white,
            side: BorderSide.none,
            visualDensity: VisualDensity.compact,
            textStyle: const TextStyle(fontFamily: 'Cairo', fontWeight: FontWeight.w700),
          ),
        ),
      );

  /// Green dot when all is sent; otherwise how many orders wait on the device.
  Widget _syncChip() {
    final waiting = s.pendingCount;
    if (s.online && waiting == 0) {
      return const Tooltip(
        message: 'متصل',
        child: Padding(
          padding: EdgeInsets.symmetric(horizontal: 8),
          child: Icon(Icons.cloud_done_outlined, color: K.ok),
        ),
      );
    }
    final label = !s.online
        ? (waiting > 0 ? 'بدون نت · $waiting بالانتظار' : 'بدون نت')
        : (s.failedCount > 0 ? '${s.failedCount} طلب فيه مشكلة' : 'عم يبعت $waiting');
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: ActionChip(
        avatar: Icon(s.online ? Icons.cloud_upload_outlined : Icons.cloud_off, size: 18, color: K.accent),
        label: Text(label),
        backgroundColor: K.accent.withValues(alpha: .18),
        side: BorderSide.none,
        labelStyle: const TextStyle(color: K.cream, fontFamily: 'Cairo'),
        onPressed: s.failedCount > 0
            ? () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => OrdersScreen(state: s)))
            : s.sync,
      ),
    );
  }

  Widget _shiftChip() {
    final open = s.shift != null;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: ActionChip(
        avatar: Icon(open ? Icons.lock_open : Icons.lock_outline, size: 18, color: open ? K.ok : K.accent),
        label: Text(open ? 'الوردية مفتوحة' : 'الوردية مسكّرة'),
        backgroundColor: K.ink2,
        side: BorderSide.none,
        labelStyle: const TextStyle(color: K.cream, fontFamily: 'Cairo'),
        onPressed: () => open ? showCloseShiftDialog(context, s) : showOpenShiftDialog(context, s),
      ),
    );
  }

  Widget _categories({required bool vertical}) {
    final cats = s.menu?.categories ?? [];
    Widget chip(int i) {
      final sel = _search.isEmpty && i == _category;
      return Padding(
        padding: const EdgeInsets.all(4),
        child: Material(
          color: sel ? K.ink : Colors.white,
          borderRadius: BorderRadius.circular(14),
          child: InkWell(
            borderRadius: BorderRadius.circular(14),
            onTap: () => setState(() {
              _category = i;
              _search = '';
            }),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
              alignment: AlignmentDirectional.centerStart,
              child: Text(cats[i].name,
                  style: TextStyle(
                      color: sel ? K.cream : K.ink, fontWeight: FontWeight.w700, fontSize: 15)),
            ),
          ),
        ),
      );
    }

    if (vertical) {
      return Container(
        width: 150,
        color: K.cream,
        child: ListView(padding: const EdgeInsets.all(8), children: [for (var i = 0; i < cats.length; i++) chip(i)]),
      );
    }
    return SizedBox(
      height: 64,
      child: ListView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
        children: [for (var i = 0; i < cats.length; i++) chip(i)],
      ),
    );
  }

  Widget _grid() {
    final items = _items;
    if (items.isEmpty) {
      return const Center(child: Text('ما في أصناف هون', style: TextStyle(color: K.muted)));
    }
    final photos = s.menu?.hasPhotos ?? false;
    return GridView.builder(
      padding: const EdgeInsets.all(12),
      gridDelegate: SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 190,
        mainAxisExtent: photos ? 200 : 112,
        crossAxisSpacing: 10,
        mainAxisSpacing: 10,
      ),
      itemCount: items.length,
      itemBuilder: (_, i) {
        final item = items[i];
        if (photos) return _photoCard(item);
        return Opacity(
          opacity: item.available ? 1 : .45,
          child: Material(
            color: Colors.white,
            borderRadius: BorderRadius.circular(16),
            child: InkWell(
              borderRadius: BorderRadius.circular(16),
              onTap: () => _tapItem(item),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Text(item.name,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, height: 1.3)),
                    ),
                    Row(children: [
                      Expanded(
                        child: Text(
                          item.available ? (item.sizes.isEmpty ? syp(item.price) : 'من ${syp(item.fromPrice)}') : 'غير متوفر',
                          style: TextStyle(
                              color: item.available ? K.accent : K.muted, fontWeight: FontWeight.w700, fontSize: 13),
                        ),
                      ),
                      if (item.needsOptions) const Icon(Icons.tune, size: 16, color: K.muted),
                    ]),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  /// A menu card with the item's photo on top.
  Widget _photoCard(MenuItem item) => Opacity(
        opacity: item.available ? 1 : .45,
        child: Material(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: () => _tapItem(item),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Expanded(
                child: Stack(fit: StackFit.expand, children: [
                  ItemPhoto(item: item),
                  if (item.needsOptions)
                    PositionedDirectional(
                      top: 6,
                      end: 6,
                      child: CircleAvatar(
                        radius: 13,
                        backgroundColor: Colors.white.withValues(alpha: .9),
                        child: const Icon(Icons.tune, size: 15, color: K.muted),
                      ),
                    ),
                  if (!item.available)
                    Container(
                      color: K.ink.withValues(alpha: .45),
                      alignment: Alignment.center,
                      child: const Text('غير متوفر', style: TextStyle(color: Colors.white, fontWeight: FontWeight.w800)),
                    ),
                ]),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(10, 6, 10, 8),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(item.name,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
                  Text(item.sizes.isEmpty ? syp(item.price) : 'من ${syp(item.fromPrice)}',
                      style: const TextStyle(color: K.accent, fontWeight: FontWeight.w700, fontSize: 13)),
                ]),
              ),
            ]),
          ),
        ),
      );

  Widget _cartBar() => Material(
        color: K.ink,
        child: SafeArea(
          top: false,
          child: InkWell(
            onTap: s.cart.isEmpty
                ? null
                : () => showModalBottomSheet(
                      context: context,
                      isScrollControlled: true,
                      backgroundColor: K.paper,
                      builder: (_) => SizedBox(
                        height: MediaQuery.sizeOf(context).height * .85,
                        child: ListenableBuilder(listenable: s, builder: (_, _) => _cartPanel(sheet: true)),
                      ),
                    ),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
              child: Row(children: [
                const Icon(Icons.shopping_bag_outlined, color: K.cream),
                const SizedBox(width: 10),
                Text('${s.cartCount} صنف', style: const TextStyle(color: K.cream, fontWeight: FontWeight.w600)),
                const Spacer(),
                Text(syp(s.cartTotal),
                    style: const TextStyle(color: K.cream, fontSize: 18, fontWeight: FontWeight.w800)),
              ]),
            ),
          ),
        ),
      );

  Widget _cartPanel({bool sheet = false}) {
    final rate = s.menu?.usdRate ?? 0;
    return Container(
      decoration: const BoxDecoration(
        color: K.paper,
        border: BorderDirectional(start: BorderSide(color: K.line)),
      ),
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 12, 12, 4),
            child: SegmentedButton<String>(
              segments: [
                for (final e in orderTypes.entries) ButtonSegment(value: e.key, label: Text(e.value)),
              ],
              selected: {s.orderType},
              showSelectedIcon: false,
              onSelectionChanged: (v) => s.setType(v.first),
              style: SegmentedButton.styleFrom(
                selectedBackgroundColor: K.ink,
                selectedForegroundColor: K.cream,
                textStyle: const TextStyle(fontFamily: 'Cairo', fontWeight: FontWeight.w700),
              ),
            ),
          ),
          if (s.tableRef != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
              child: Material(
                color: K.ink,
                borderRadius: BorderRadius.circular(12),
                child: ListTile(
                  dense: true,
                  leading: const Icon(Icons.table_restaurant, color: K.cream),
                  title: Text('طاولة ${s.tableRef!.name}',
                      style: const TextStyle(color: K.cream, fontWeight: FontWeight.w800, fontSize: 16)),
                  subtitle: Text(
                      '${s.floorOf(s.tableRef!)}${s.tableStatus.containsKey(s.tableRef!.id) ? ' · طلب إضافي' : ''}',
                      style: TextStyle(color: K.cream.withValues(alpha: .7))),
                  trailing: TextButton(
                    onPressed: () {
                      if (sheet) Navigator.pop(context);
                      setState(() => _floorMode = true);
                    },
                    child: const Text('تغيير', style: TextStyle(color: K.accent, fontWeight: FontWeight.w700)),
                  ),
                ),
              ),
            )
          else if (s.orderType == 'dine_in' && s.hasFloors)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
              child: OutlinedButton.icon(
                onPressed: () {
                  if (sheet) Navigator.pop(context);
                  setState(() => _floorMode = true);
                },
                icon: const Icon(Icons.table_restaurant_outlined),
                label: const Text('اختار الطاولة من الصالة'),
              ),
            )
          else if (s.orderType == 'dine_in')
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
              child: TextFormField(
                key: ValueKey('table-${s.cart.isEmpty}'),
                initialValue: s.table,
                onChanged: s.setTable,
                decoration: const InputDecoration(labelText: 'رقم الطاولة', isDense: true),
              ),
            ),
          Expanded(
            child: s.cart.isEmpty
                ? const Center(child: Text('اختار أصناف من المنيو', style: TextStyle(color: K.muted)))
                : ListView.separated(
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    itemCount: s.cart.length,
                    separatorBuilder: (_, _) => const Divider(height: 1, indent: 16, endIndent: 16, color: K.line),
                    itemBuilder: (_, i) => _cartLine(s.cart[i]),
                  ),
          ),
          Container(
            padding: const EdgeInsets.all(14),
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: K.line))),
            child: Column(
              children: [
                Row(children: [
                  const Text('المجموع', style: TextStyle(fontSize: 16, color: K.muted)),
                  const SizedBox(width: 8),
                  Expanded(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      alignment: AlignmentDirectional.centerEnd,
                      child: Text(syp(s.cartTotal), style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800)),
                    ),
                  ),
                ]),
                if (rate > 0 && s.cartTotal > 0)
                  Align(
                    alignment: AlignmentDirectional.centerEnd,
                    child: Text('≈ ${usd(s.cartTotal / rate)}', style: const TextStyle(color: K.muted)),
                  ),
                const SizedBox(height: 10),
                Row(children: [
                  IconButton.outlined(
                    tooltip: 'تفريغ',
                    onPressed: s.cart.isEmpty ? null : s.clearCart,
                    icon: const Icon(Icons.delete_outline),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: s.cart.isEmpty || _sending ? null : () => _send(),
                      child: const Text('إرسال بدون دفع'),
                    ),
                  ),
                  if (s.canTakeMoney) ...[
                    const SizedBox(width: 8),
                    Expanded(
                      child: FilledButton(
                        onPressed: s.cart.isEmpty || _sending
                            ? null
                            : () async {
                                if (sheet) Navigator.pop(context);
                                await _pay();
                              },
                        child: const Text('دفع'),
                      ),
                    ),
                  ],
                ]),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _cartLine(CartLine l) => Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(l.title, style: const TextStyle(fontWeight: FontWeight.w700)),
                  if (l.subtitle.isNotEmpty)
                    Text(l.subtitle, style: const TextStyle(fontSize: 12, color: K.muted)),
                  Text(syp(l.total), style: const TextStyle(fontSize: 13, color: K.accent, fontWeight: FontWeight.w600)),
                ],
              ),
            ),
            _qtyButton(Icons.remove, () => s.changeQty(l, -1)),
            SizedBox(
              width: 34,
              child: Text('${l.qty}',
                  textAlign: TextAlign.center, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
            ),
            _qtyButton(Icons.add, () => s.changeQty(l, 1)),
          ],
        ),
      );

  Widget _qtyButton(IconData icon, VoidCallback onTap) => Material(
        color: K.cream,
        shape: const CircleBorder(),
        child: InkWell(
          customBorder: const CircleBorder(),
          onTap: onTap,
          child: Padding(padding: const EdgeInsets.all(8), child: Icon(icon, size: 18)),
        ),
      );
}
