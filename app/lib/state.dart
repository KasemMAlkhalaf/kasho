import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

import 'api.dart';
import 'models.dart';
import 'offline.dart';
import 'printing/printers.dart';
import 'theme.dart';

enum Stage { loading, setup, pin, pos, kitchen }

/// Everything the cashier app knows.
///
/// Offline-first: the menu, the open shift and staff who signed in here
/// before are kept on the device. When the server can't be reached, new
/// orders go into a queue (with a temporary number like م-3) and are sent
/// by [sync] as soon as the connection is back. The device key stays on
/// the device; a staff token and PIN live only in memory.
class AppState extends ChangeNotifier {
  AppState({SharedPreferences? prefs, Api? api, this.autoSync = true, Send? printerSend})
      : _prefsOverride = prefs,
        _apiOverride = api,
        _printerSend = printerSend; // ignore: prefer_initializing_formals

  final Send? _printerSend;
  late Printers printers;

  final SharedPreferences? _prefsOverride;
  final Api? _apiOverride;
  final bool autoSync;
  late SharedPreferences _prefs;
  late OfflineStore store;
  late Api api;
  Timer? _timer;

  Stage stage = Stage.loading;
  int? restaurantId;
  String deviceName = '';

  // Signed-in staff member.
  int? membershipId;
  String staffName = '';
  String role = '';
  String branchName = '';
  String? _pin; // memory only: lets the app get a token again when the internet returns

  bool online = true;
  bool syncing = false;

  /// Customers' orders (table QR, the restaurant's link) waiting for someone here to accept them.
  int customerOrdersPending = 0;

  /// The restaurant takes Teryaq Bank payments (it put its merchant key in the dashboard).
  bool teryaq = false;
  List<Map<String, dynamic>> queue = [];

  Map<String, dynamic>? subscription; // {status, label, warning, blocked, blocks_at, …}

  Menu? menu;
  List<Floor> floors = [];
  Map<int, TableStatus> tableStatus = {};
  FloorTable? tableRef; // the table the cart is for, picked on the floor plan
  Map<String, dynamic>? shift; // the branch's open shift, or null
  final List<CartLine> cart = [];
  String orderType = 'takeaway';
  String table = '';

  static const defaultServer = String.fromEnvironment('KASHO_SERVER', defaultValue: 'http://localhost:8000');

  String get server => api.baseUrl;
  bool get canTakeMoney => const {'owner', 'manager', 'cashier'}.contains(role);
  bool get isManager => const {'owner', 'manager'}.contains(role);
  String get _r => '/api/restaurants/$restaurantId';
  int get pendingCount => queue.length;
  int get failedCount => queue.where((q) => q['error'] != null).length;

  /// What the cashier should read about the subscription now, or ''.
  String get subscriptionWarning => (subscription?['warning'] as String?) ?? '';
  bool get subscriptionBlocked => subscription?['blocked'] == true;

  /// Offline, the device trusts the last cut-off the server gave it.
  bool get _pastCutOff {
    if (subscriptionBlocked) return true;
    final at = DateTime.tryParse('${subscription?['blocks_at'] ?? ''}');
    return at != null && DateTime.now().isAfter(at);
  }

  static const _blockedText = 'اشتراك المطعم خلص حسب آخر مرة اتصل فيها الجهاز. وصّل النت ليتأكد، أو تواصل مع كاشو.';

  Future<void> _keepSubscription(dynamic j) async {
    if (j is! Map) return;
    subscription = Map<String, dynamic>.from(j);
    await store.saveSubscription(subscription!);
  }

  num get cartTotal => cart.fold<num>(0, (a, l) => a + l.total);
  int get cartCount => cart.fold<int>(0, (a, l) => a + l.qty);

  Future<void> load() async {
    _prefs = _prefsOverride ?? await SharedPreferences.getInstance();
    store = OfflineStore(_prefs);
    printers = Printers(_prefs, send: _printerSend);
    api = _apiOverride ??
        Api(baseUrl: _prefs.getString('server') ?? defaultServer, deviceKey: _prefs.getString('device_key'));
    restaurantId = _prefs.getInt('restaurant_id');
    deviceName = _prefs.getString('device_name') ?? '';
    queue = store.queue;
    subscription = store.subscription;
    stage = api.deviceKey == null || restaurantId == null ? Stage.setup : Stage.pin;
    notifyListeners();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  static bool _isNetwork(Object e) => e is ApiError && e.status == 0;

  void _setOnline(bool v) {
    if (online == v) return;
    online = v;
    notifyListeners();
  }

  // ---- Device setup (done once, by the owner or a manager) ----

  /// Signs the owner in and returns the restaurants they manage.
  Future<List<Map<String, dynamic>>> ownerLogin(String server, String phone, String password) async {
    api
      ..baseUrl = server.trim()
      ..deviceKey = null
      ..token = null;
    final res = await api.post('/api/auth/login', {'phone': phone, 'password': password});
    api.token = res['token'];
    final list = [
      for (final m in res['memberships'])
        if (m['role'] == 'owner' || m['role'] == 'manager') Map<String, dynamic>.from(m),
    ];
    if (list.isEmpty) {
      await _dropToken();
      throw ApiError('هذا الحساب ليس مالكاً أو مديراً لأي مطعم.');
    }
    return list;
  }

  Future<List<Map<String, dynamic>>> branches(int restaurant) async => [
        for (final b in await api.get('/api/restaurants/$restaurant/branches'))
          if (b['is_active'] == true) Map<String, dynamic>.from(b),
      ];

  Future<void> registerDevice({required int restaurant, required int branch, required String name}) async {
    final res = await api.post('/api/restaurants/$restaurant/devices', {'branch': branch, 'name': name});
    await _dropToken();
    await store.clearAll();
    queue = [];
    api.deviceKey = res['device_key'];
    restaurantId = restaurant;
    deviceName = name;
    await _prefs.setString('server', api.baseUrl);
    await _prefs.setString('device_key', api.deviceKey!);
    await _prefs.setInt('restaurant_id', restaurant);
    await _prefs.setString('device_name', name);
    stage = Stage.pin;
    notifyListeners();
  }

  Future<void> _dropToken() async {
    try {
      if (api.token != null) await api.post('/api/auth/logout');
    } catch (_) {}
    api.token = null;
  }

  Future<void> forgetDevice() async {
    if (queue.isNotEmpty) throw ApiError('في ${queue.length} طلبات ما انبعتت للسيرفر لسا.');
    await store.clearAll();
    await _prefs.remove('device_key');
    await _prefs.remove('restaurant_id');
    api
      ..deviceKey = null
      ..token = null;
    restaurantId = null;
    stage = Stage.setup;
    notifyListeners();
  }

  // ---- Staff sign-in ----

  Future<void> pinLogin(String pin) async {
    Map<String, dynamic> member, branch;
    try {
      final res = await api.post('/api/auth/pin', {'pin': pin});
      api.token = res['token'];
      member = Map<String, dynamic>.from(res['membership']);
      branch = Map<String, dynamic>.from(res['branch']);
      _setOnline(true);
      await store.rememberStaff(member, branch, pin);
      await _keepSubscription(res['subscription']);
    } catch (e) {
      if (e is ApiError && e.status == 402) {
        await _keepSubscription({...?subscription, 'blocked': true, 'warning': e.message});
        notifyListeners();
      }
      if (!_isNetwork(e)) rethrow;
      _setOnline(false);
      if (_pastCutOff) throw ApiError(_blockedText);
      final known = store.checkPin(pin);
      if (known == null) {
        throw ApiError('ما في نت، وهذا الرمز ما دخل على هالجهاز من قبل.');
      }
      api.token = null;
      member = known;
      branch = Map<String, dynamic>.from(known['branch']);
    }
    _pin = pin;
    membershipId = member['id'];
    staffName = member['display_name'];
    role = member['role'];
    branchName = branch['name'];
    if (role == 'kitchen') {
      stage = Stage.kitchen; // the kitchen screen polls the server itself
      notifyListeners();
      return;
    }
    await loadMenu();
    await loadShift().catchError((_) {});
    await loadFloors().catchError((_) {});
    stage = Stage.pos;
    notifyListeners();
    if (autoSync) {
      _timer?.cancel();
      _timer = Timer.periodic(const Duration(seconds: 15), (_) => sync());
    }
    unawaited(sync());
  }

  /// Check in or out with a PIN, without signing in. Needs the server (the
  /// time must come from it). Returns the line to show the person.
  Future<String> attendance(String pin) async {
    try {
      final res = await api.post('/api/device/attendance', {'pin': pin});
      _setOnline(true);
      final name = res['name'];
      if (res['action'] == 'in') return 'أهلاً $name، انسجل حضورك ✓';
      final h = num.tryParse('${res['hours']}') ?? 0;
      return 'يعطيك العافية $name، انسجل انصرافك ✓ (${h.toStringAsFixed(h == h.roundToDouble() ? 0 : 1)} ساعة)';
    } catch (e) {
      if (!_isNetwork(e)) rethrow;
      _setOnline(false);
      throw ApiError('الحضور والانصراف بدو نت. جرّب كمان شوي.');
    }
  }

  Future<void> logout() async {
    _timer?.cancel();
    await _dropToken();
    _pin = null;
    membershipId = null;
    cart.clear();
    shift = null;
    stage = Stage.pin;
    notifyListeners();
  }

  /// A token for the signed-in person, getting a new one with the PIN kept
  /// in memory if they signed in while offline.
  Future<void> _ensureToken() async {
    if (api.token != null) return;
    if (_pin == null) throw ApiError('سجّل دخولك من جديد.');
    try {
      final res = await api.post('/api/auth/pin', {'pin': _pin});
      api.token = res['token'];
      _setOnline(true);
    } on ApiError catch (e) {
      if (e.status == 400 || e.status == 403) {
        if (membershipId != null) await store.forgetStaff(membershipId!);
        await logout();
        throw ApiError('رمزك تغيّر أو انوقف، ادخل من جديد.');
      }
      rethrow;
    }
  }

  /// Calls the server as the signed-in person. Network errors mark the app
  /// offline; a dead token (PIN changed, person stopped) means sign in again.
  Future<dynamic> _call(Future<dynamic> Function() f) async {
    try {
      await _ensureToken();
      final res = await f();
      _setOnline(true);
      return res;
    } on ApiError catch (e) {
      if (e.status == 0) {
        _setOnline(false);
        throw ApiError('ما في نت هلق، هالشي بدو اتصال.');
      }
      if (e.unauthorized && (stage == Stage.pos || stage == Stage.kitchen)) {
        api.token = null;
        _pin = null;
        stage = Stage.pin;
        notifyListeners();
      }
      rethrow;
    }
  }

  Future<void> loadMenu() async {
    try {
      final m = Map<String, dynamic>.from(await _call(() => api.get('$_r/menu')));
      await store.saveMenu(m);
      menu = Menu.fromJson(m);
    } catch (e) {
      final cached = store.menu;
      if (cached == null) {
        throw _isNetwork(e) || !online ? ApiError('ما في نت وما في منيو محفوظ على الجهاز.') : e;
      }
      menu = Menu.fromJson(cached); // keep selling with the last menu we had
    }
    notifyListeners();
  }

  // ---- Floor plan & tables ----

  bool get hasFloors => floors.any((f) => f.tables.any((t) => t.isTable));

  FloorTable? tableById(int id) {
    for (final f in floors) {
      for (final t in f.tables) {
        if (t.id == id) return t;
      }
    }
    return null;
  }

  String floorOf(FloorTable t) => floors.firstWhere((f) => f.tables.contains(t), orElse: () => floors.first).name;

  Future<void> loadFloors() async {
    Map<String, dynamic>? data;
    try {
      data = Map<String, dynamic>.from(await _call(() => api.get('$_r/floors')));
      await store.saveFloors(data);
    } catch (e) {
      data = store.floors;
      if (data == null) rethrow;
    }
    floors = [for (final f in data['floors']) Floor.fromJson(Map<String, dynamic>.from(f))];
    notifyListeners();
    await refreshTables().catchError((_) {});
  }

  /// Which tables are busy. Without internet only this device's own unsent
  /// orders are known.
  Future<void> refreshTables() async {
    final map = <int, TableStatus>{};
    try {
      for (final j in await _call(() => api.get('$_r/tables/status'))) {
        final st = TableStatus.fromJson(Map<String, dynamic>.from(j));
        map[st.table] = st;
      }
    } catch (_) {
      if (online) rethrow;
    }
    for (final q in queue) {
      final id = q['request']['table_id'];
      if (id is int && !map.containsKey(id)) {
        final v = q['view'];
        map[id] = TableStatus(
          table: id,
          orders: 1,
          total: parseNum(v['total']),
          since: DateTime.tryParse('${v['created_at']}')?.toLocal() ?? DateTime.now(),
          waiter: '${v['created_by_name'] ?? ''}',
          local: true,
        );
      }
    }
    tableStatus = map;
    notifyListeners();
  }

  Future<Map<String, dynamic>> tableDetail(int id) async =>
      Map<String, dynamic>.from(await _call(() => api.get('$_r/tables/$id')));

  /// Pays every open order at the table; returns them, paid.
  Future<List<Map<String, dynamic>>> payTable(int id, List<Map<String, dynamic>> payments) async {
    final res = await _call(() => api.post('$_r/tables/$id/pay', {'payments': payments}));
    await loadShift().catchError((_) {});
    await refreshTables().catchError((_) {});
    return [for (final o in res) Map<String, dynamic>.from(o)];
  }

  Future<void> moveTable(int from, int to) async {
    await _call(() => api.post('$_r/tables/$from/move', {'to': to}));
    await refreshTables();
  }

  // Layout editing (owner / manager).

  Future<void> saveLayout(int floorId, List<FloorTable> tables) async {
    await _call(() => api.put('$_r/floors/$floorId/layout', {'tables': [for (final t in tables) t.toJson()]}));
  }

  Future<Floor> addFloor(String name) async =>
      Floor.fromJson(Map<String, dynamic>.from(await _call(() => api.post('$_r/floors', {'name': name}))));

  Future<void> renameFloor(int id, String name) async {
    await _call(() => api.patch('$_r/floors/$id', {'name': name}));
  }

  Future<void> deleteFloor(int id) async {
    await _call(() => api.delete('$_r/floors/$id'));
  }

  // ---- Shift ----

  Future<void> loadShift() async {
    if (!canTakeMoney) return;
    try {
      final s = await _call(() => api.get('$_r/shifts/current'));
      shift = s == null ? null : Map<String, dynamic>.from(s);
      await store.saveShift(shift);
    } catch (e) {
      if (online) rethrow;
      shift = store.shift;
    }
    notifyListeners();
  }

  Future<void> openShift(num syp, num usdAmount) async {
    shift = Map<String, dynamic>.from(
        await _call(() => api.post('$_r/shifts/open', {'opening_syp': '$syp', 'opening_usd': '$usdAmount'})));
    await store.saveShift(shift);
    notifyListeners();
  }

  Future<Map<String, dynamic>> closeShift(num syp, num usdAmount, String note) async {
    await sync();
    if (queue.isNotEmpty) {
      throw ApiError('في ${queue.length} طلبات ما انبعتت لسا. لازم يوصلوا للسيرفر قبل تسكير الوردية.');
    }
    final res = await _call(() => api.post(
        '$_r/shifts/${shift!['id']}/close', {'counted_syp': '$syp', 'counted_usd': '$usdAmount', 'note': note}));
    shift = null;
    await store.saveShift(null);
    notifyListeners();
    return Map<String, dynamic>.from(res);
  }

  // ---- Cart ----

  void addToCart(CartLine line) {
    _pendingUuid = null; // a changed cart is a new order
    final same = cart.where((l) => l.sameAs(line)).firstOrNull;
    if (same != null) {
      same.qty += line.qty;
    } else {
      cart.add(line);
    }
    notifyListeners();
  }

  void changeQty(CartLine line, int delta) {
    _pendingUuid = null;
    line.qty += delta;
    if (line.qty <= 0) cart.remove(line);
    notifyListeners();
  }

  void setType(String t) {
    orderType = t;
    if (t != 'dine_in') {
      table = '';
      tableRef = null;
    }
    notifyListeners();
  }

  void setTable(String t) {
    table = t;
    tableRef = null;
    notifyListeners();
  }

  /// A new order (or another round) for a table on the floor plan.
  void startTableOrder(FloorTable t) {
    _pendingUuid = null;
    cart.clear();
    orderType = 'dine_in';
    table = t.name;
    tableRef = t;
    notifyListeners();
  }

  void clearCart() {
    _pendingUuid = null;
    cart.clear();
    orderType = 'takeaway';
    table = '';
    tableRef = null;
    notifyListeners();
  }

  // ---- Orders ----

  String? _pendingUuid; // reused if the same cart is retried, so it is never sold twice

  /// Sends the cart, or keeps it for later when there is no internet.
  /// With [payments] the order is paid at once.
  Future<Map<String, dynamic>> submitOrder({List<Map<String, dynamic>>? payments, String note = ''}) async {
    final uuid = _pendingUuid ??= const Uuid().v4();
    final body = {
      'client_uuid': uuid,
      'type': orderType,
      if (table.isNotEmpty) 'table': table,
      if (tableRef?.id != null) 'table_id': tableRef!.id,
      if (note.isNotEmpty) 'note': note,
      'lines': [for (final l in cart) l.toJson()],
      'payments': ?payments,
    };
    if (online) {
      try {
        final res = await _call(() => api.post('$_r/orders', body));
        final hadTable = tableRef != null;
        clearCart();
        if (payments != null) unawaited(loadShift().catchError((_) {}));
        if (hadTable) unawaited(refreshTables().catchError((_) {}));
        return Map<String, dynamic>.from(res);
      } on ApiError {
        if (online) rethrow; // a real refusal from the server
      }
    }
    if (_pastCutOff) throw ApiError(_blockedText);
    if (payments != null && shift == null) {
      throw ApiError('ما في نت وما في وردية مفتوحة على الجهاز. ابعت الطلب بدون دفع.');
    }
    final view = await _queueOrder(body, payments);
    clearCart();
    return view;
  }

  /// Keeps an order on the device. Returns what the receipt shows meanwhile.
  Future<Map<String, dynamic>> _queueOrder(Map<String, dynamic> body, List<Map<String, dynamic>>? payments) async {
    final now = DateTime.now();
    final day = now.subtract(const Duration(hours: 4)).toIso8601String().substring(0, 10);
    final ref = await store.nextRef(day);
    final rate = menu?.usdRate ?? 0;
    final paidSyp = (payments ?? []).fold<num>(
        0, (a, p) => a + num.parse(p['amount']) * (p['currency'] == 'USD' ? rate : 1));
    final view = {
      'client_uuid': body['client_uuid'],
      'number': null,
      'device_ref': ref,
      'branch_name': branchName,
      'type': body['type'],
      'table': body['table'] ?? '',
      'status': payments == null ? 'open' : 'paid',
      'discount': '0',
      'total': '$cartTotal',
      'change_due': '${payments == null || paidSyp < cartTotal ? 0 : paidSyp - cartTotal}',
      'created_at': now.toUtc().toIso8601String(),
      'created_by_name': staffName,
      'offline': true,
      'lines': [
        for (final l in cart)
          {
            'qty': l.qty,
            'name': l.item.name,
            'size_name': l.size?.name ?? '',
            'modifiers': [for (final m in l.modifiers) {'name': m.name}],
            'line_total': '${l.total}',
            'note': l.note,
          },
      ],
      'payments': payments ?? [],
    };
    queue = [
      ...queue,
      {
        'request': {
          ...body,
          'membership': membershipId,
          'created_at': now.toUtc().toIso8601String(),
          'device_ref': ref,
          if (payments != null) 'shift': shift!['id'],
        },
        'view': view,
        'error': null,
      },
    ];
    await store.saveQueue(queue);
    notifyListeners();
    return view;
  }

  /// Checks the connection, refreshes who may sign in, and sends queued
  /// orders. Runs every 15 seconds while someone is signed in.
  Future<void> sync() async {
    // One at a time; a call made during a run waits and then runs fresh.
    final before = _syncing;
    final done = Completer<void>();
    _syncing = done.future;
    try {
      await before;
      await _syncOnce();
    } finally {
      done.complete();
    }
  }

  Future<void> _syncing = Future.value();

  Future<void> _syncOnce() async {
    if (api.deviceKey == null) return;
    syncing = true;
    try {
      final st = await api.get('/api/device/status');
      _setOnline(true);
      await _keepSubscription(st['subscription']);
      if (subscriptionBlocked && (stage == Stage.pos || stage == Stage.kitchen)) {
        await logout(); // the PIN screen then says why
        return;
      }
      teryaq = st['teryaq'] == true;
      final waiting = (st['customer_orders'] as num?)?.toInt() ?? 0;
      if (waiting > customerOrdersPending && stage == Stage.pos) {
        unawaited(SystemSound.play(SystemSoundType.alert));
      }
      customerOrdersPending = waiting;
      await store.keepOnlyStaff([for (final i in st['active_staff']) i as int]);
      if (membershipId != null && !(st['active_staff'] as List).contains(membershipId)) {
        await logout();
        return;
      }
      final openId = st['open_shift'];
      if (stage != Stage.pos) {
        if (openId != store.shift?['id']) await store.saveShift(null); // closed or replaced elsewhere
      } else if (canTakeMoney && openId != shift?['id']) {
        shift = null; // closed or opened on another device
        await store.saveShift(null);
        if (openId != null) await loadShift().catchError((_) {});
      }
      if (queue.isNotEmpty) await _flush();
    } catch (e) {
      if (_isNetwork(e)) _setOnline(false);
    } finally {
      syncing = false;
      notifyListeners();
    }
  }

  Future<void> _flush() async {
    final batch = queue.take(50).toList();
    final res = await api.post('/api/device/sync/orders', {
      'orders': [for (final q in batch) q['request']],
    });
    final byUuid = {for (final r in res['results']) r['client_uuid']: r};
    final left = <Map<String, dynamic>>[];
    for (final q in queue) {
      final r = byUuid[q['request']['client_uuid']];
      if (r == null) {
        left.add(q);
      } else if (r['ok'] != true) {
        left.add({...q, 'error': r['error'] ?? 'رفضه السيرفر'});
      }
    }
    queue = left;
    await store.saveQueue(queue);
    notifyListeners();
  }

  /// Drops a queued order the server refused (after a manager checks it).
  Future<void> discardQueued(String clientUuid) async {
    queue = [for (final q in queue) if (q['request']['client_uuid'] != clientUuid) q];
    await store.saveQueue(queue);
    notifyListeners();
  }

  /// Prints what an order needs: the kitchen ticket when it's new, the
  /// receipt when it's paid. A printer problem never stops the sale; the
  /// message comes back for the screen to show.
  Future<String?> printFor(Map<String, dynamic> order, {bool kitchen = false, bool receipt = false}) async {
    final errors = <String>[];
    if (kitchen) {
      try {
        await printers.printKitchen(order);
      } catch (e) {
        errors.add('طابعة المطبخ: ${'$e'.replaceFirst('Exception: ', '')}');
      }
    }
    if (receipt && printers.autoReceipt) {
      try {
        await printers.printReceipt(order, restaurant: menu?.restaurantName ?? '');
      } catch (e) {
        errors.add('طابعة الفواتير: ${'$e'.replaceFirst('Exception: ', '')}');
      }
    }
    return errors.isEmpty ? null : errors.join('\n');
  }

  /// Kitchen screen: orders not yet handed over.
  Future<List<Map<String, dynamic>>> kitchenOrders() async => [
        for (final o in await _call(() => api.get('$_r/orders/kitchen'))) Map<String, dynamic>.from(o),
      ];

  Future<void> setKitchenStatus(int id, String status) async {
    await _call(() => api.post('$_r/orders/$id/kitchen', {'status': status}));
  }

  List<Map<String, dynamic>> get queuedViews => [
        for (final q in queue.reversed) {...Map<String, dynamic>.from(q['view']), 'sync_error': q['error']},
      ];

  Future<List<Map<String, dynamic>>> orders({String? status}) async => [
        for (final o in await _call(() => api.get('$_r/orders', {'status': ?status}))) Map<String, dynamic>.from(o),
      ];

  Future<Map<String, dynamic>> payOrder(int id, List<Map<String, dynamic>> payments) async {
    final res = await _call(() => api.post('$_r/orders/$id/pay', {'payments': payments}));
    await loadShift();
    return Map<String, dynamic>.from(res);
  }

  // ---- Customers' orders ----

  Future<List<Map<String, dynamic>>> customerOrders() async {
    final list = [for (final o in await _call(() => api.get('$_r/customer-orders'))) Map<String, dynamic>.from(o)];
    customerOrdersPending = list.length;
    notifyListeners();
    return list;
  }

  Future<Map<String, dynamic>> decideCustomerOrder(int id, {required bool accept, String reason = ''}) async {
    final res = Map<String, dynamic>.from(await _call(() =>
        api.post('$_r/customer-orders/$id/${accept ? 'accept' : 'reject'}', accept ? {} : {'reason': reason})));
    customerOrdersPending = customerOrdersPending > 0 ? customerOrdersPending - 1 : 0;
    notifyListeners();
    if (accept) unawaited(refreshTables().catchError((_) {}));
    return res;
  }

  // ---- Teryaq Bank ----

  bool get teryaqReady => teryaq && online;

  /// A payment request for an open order, or for a table's whole bill.
  Future<Map<String, dynamic>> startTeryaq({int? orderId, int? tableId}) async => Map<String, dynamic>.from(
      await _call(() => api.post(orderId != null ? '$_r/orders/$orderId/teryaq' : '$_r/tables/$tableId/teryaq')));

  Future<Map<String, dynamic>> teryaqState(String id) async =>
      Map<String, dynamic>.from(await _call(() => api.get('$_r/teryaq/$id')));

  Future<Map<String, dynamic>> cancelTeryaq(String id) async =>
      Map<String, dynamic>.from(await _call(() => api.post('$_r/teryaq/$id/cancel')));

  /// The QR picture the customer scans with the Teryaq Bank app.
  String teryaqQrUrl(String payload) => '$server/api/public/qr.svg?fmt=png&d=${Uri.encodeQueryComponent(payload)}';

  Future<Map<String, dynamic>> cancelOrder(int id, String reason) async {
    final res = await _call(() => api.post('$_r/orders/$id/cancel', {'reason': reason}));
    await loadShift();
    return Map<String, dynamic>.from(res);
  }
}
