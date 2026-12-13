import 'theme.dart';

class Modifier {
  Modifier(this.id, this.name, this.price);
  final int id;
  final String name;
  final num price;
}

class ModifierGroup {
  ModifierGroup(this.id, this.name, this.min, this.max, this.modifiers);
  final int id;
  final String name;
  final int min;
  final int max;
  final List<Modifier> modifiers;

  factory ModifierGroup.fromJson(Map<String, dynamic> j) => ModifierGroup(
        j['id'],
        j['name'],
        j['min_select'],
        j['max_select'],
        [for (final m in j['modifiers']) Modifier(m['id'], m['name'], parseNum(m['price']))],
      );
}

class ItemSize {
  ItemSize(this.id, this.name, this.price);
  final int id;
  final String name;
  final num price;
}

class MenuItem {
  MenuItem({
    required this.id,
    required this.name,
    required this.price,
    required this.available,
    required this.sizes,
    required this.groups,
    this.image,
  });
  final int id;
  final String name;
  final num price;
  final bool available;
  final String? image; // photo URL, or null
  final List<ItemSize> sizes;
  final List<ModifierGroup> groups;

  /// Needs a choice before it can go in the cart.
  bool get needsOptions => sizes.isNotEmpty || groups.isNotEmpty;
  num get fromPrice => sizes.isEmpty ? price : sizes.map((s) => s.price).reduce((a, b) => a < b ? a : b);
}

class MenuCategory {
  MenuCategory(this.id, this.name, this.items);
  final int id;
  final String name;
  final List<MenuItem> items;
}

class Menu {
  Menu(this.restaurantName, this.usdRate, this.categories);
  final String restaurantName;
  final num usdRate;
  final List<MenuCategory> categories;

  /// Any item has a photo: the menu grid then shows photo cards.
  bool get hasPhotos => categories.any((c) => c.items.any((i) => i.image != null));

  factory Menu.fromJson(Map<String, dynamic> j) {
    final groups = {
      for (final g in j['modifier_groups']) g['id'] as int: ModifierGroup.fromJson(g),
    };
    return Menu(
      j['restaurant']['name'],
      parseNum(j['restaurant']['usd_rate']),
      [
        for (final c in j['categories'])
          MenuCategory(c['id'], c['name'], [
            for (final i in c['items'])
              MenuItem(
                id: i['id'],
                name: i['name'],
                price: parseNum(i['price']),
                available: i['is_available'],
                image: (i['image'] as String?)?.isNotEmpty == true ? i['image'] : null,
                sizes: [for (final s in i['sizes']) ItemSize(s['id'], s['name'], parseNum(s['price']))],
                groups: [
                  for (final gid in i['modifier_groups'])
                    if (groups[gid] != null) groups[gid]!,
                ],
              ),
          ]),
      ],
    );
  }
}

/// One line in the cart. Prices here are for display; the server prices the order.
class CartLine {
  CartLine({required this.item, this.size, List<Modifier>? modifiers, this.qty = 1, this.note = ''})
      : modifiers = modifiers ?? [];
  final MenuItem item;
  final ItemSize? size;
  final List<Modifier> modifiers;
  int qty;
  String note;

  num get unitPrice => (size?.price ?? item.price) + modifiers.fold<num>(0, (a, m) => a + m.price);
  num get total => unitPrice * qty;

  String get title => size == null ? item.name : '${item.name} · ${size!.name}';
  String get subtitle => modifiers.map((m) => m.name).join('، ');

  /// Same item with the same choices stacks into one line.
  bool sameAs(CartLine o) =>
      o.item.id == item.id &&
      o.size?.id == size?.id &&
      o.note == note &&
      o.modifiers.map((m) => m.id).toSet().containsAll(modifiers.map((m) => m.id)) &&
      o.modifiers.length == modifiers.length;

  Map<String, dynamic> toJson() => {
        'item': item.id,
        if (size != null) 'size': size!.id,
        if (modifiers.isNotEmpty) 'modifiers': [for (final m in modifiers) m.id],
        'qty': qty,
        if (note.isNotEmpty) 'note': note,
      };
}

const orderTypes = {'takeaway': 'سفري', 'dine_in': 'صالة', 'delivery': 'توصيل'};
const orderStatuses = {'open': 'مفتوح', 'paid': 'مدفوع', 'cancelled': 'ملغى'};

// ---- Floor plan ----

/// A table or a fixed thing (wall, counter, door, plant) on a floor, in plan
/// units: the floor is [planW] × [planH]; the screen scales it.
const planW = 1200.0, planH = 800.0;

class FloorTable {
  FloorTable({
    this.id,
    this.kind = 'table',
    this.name = '',
    this.seats = 4,
    this.shape = 'rect',
    required this.x,
    required this.y,
    required this.w,
    required this.h,
  });

  int? id; // null until saved
  String kind; // table | wall | counter | door | plant
  String name;
  int seats;
  String shape; // rect | round
  double x, y, w, h;

  bool get isTable => kind == 'table';
  bool get round => shape == 'round';

  factory FloorTable.fromJson(Map<String, dynamic> j) => FloorTable(
        id: j['id'],
        kind: j['kind'] ?? 'table',
        name: j['name'] ?? '',
        seats: j['seats'] ?? 0,
        shape: j['shape'] ?? 'rect',
        x: parseNum(j['x']).toDouble(),
        y: parseNum(j['y']).toDouble(),
        w: parseNum(j['w']).toDouble(),
        h: parseNum(j['h']).toDouble(),
      );

  Map<String, dynamic> toJson() => {
        'id': ?id,
        'kind': kind,
        'name': name,
        'seats': seats,
        'shape': shape,
        'x': x.round().clamp(0, planW.toInt()),
        'y': y.round().clamp(0, planH.toInt()),
        'w': w.round().clamp(10, planW.toInt()),
        'h': h.round().clamp(10, planH.toInt()),
      };

  FloorTable copy() => FloorTable.fromJson({...toJson(), 'id': id});
}

class Floor {
  Floor({required this.id, required this.name, required this.tables});
  final int id;
  String name;
  List<FloorTable> tables;

  factory Floor.fromJson(Map<String, dynamic> j) => Floor(
        id: j['id'],
        name: j['name'] ?? '',
        tables: [for (final t in j['tables'] ?? []) FloorTable.fromJson(Map<String, dynamic>.from(t))],
      );
}

/// A busy table right now: its open orders (rounds), their total, since when.
class TableStatus {
  TableStatus({
    required this.table,
    required this.orders,
    required this.total,
    required this.since,
    this.waiter = '',
    this.kitchen = 'new',
    this.local = false,
  });

  final int table;
  final int orders;
  final num total;
  final DateTime since;
  final String waiter;
  final String kitchen; // new | preparing | ready | done — the least advanced round
  final bool local; // only orders kept on this device, not sent yet

  factory TableStatus.fromJson(Map<String, dynamic> j) => TableStatus(
        table: j['table'],
        orders: j['orders'] ?? 0,
        total: parseNum(j['total']),
        since: DateTime.tryParse('${j['since']}')?.toLocal() ?? DateTime.now(),
        waiter: j['waiter'] ?? '',
        kitchen: j['kitchen'] ?? 'new',
      );
}
