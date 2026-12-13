// Runs the app's logic against a real Kasho server with the seed_demo data.
//   KASHO_LIVE=http://127.0.0.1:8000 flutter test test/live_server_test.dart
// Registers its own device with the demo owner account, so it needs no key.
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'package:flutter_test/flutter_test.dart';
import 'package:kasho_pos/models.dart';
import 'package:kasho_pos/state.dart';
import 'package:kasho_pos/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  final server = Platform.environment['KASHO_LIVE'];

  // Each test registers a device; retire them after, so the plan's device limit isn't used up.
  tearDown(() async {
    if (server != null) await retireTestDevices(server);
  });

  test('full cashier day against the live server', () async {
    SharedPreferences.setMockInitialValues({});
    final s = AppState(prefs: await SharedPreferences.getInstance());
    await s.load();
    expect(s.stage, Stage.setup);

    final restaurants = await s.ownerLogin(server!, '0933000000', 'kasho-demo-2026');
    final rid = restaurants.first['restaurant']['id'] as int;
    final branches = await s.branches(rid);
    final main = branches.firstWhere((b) => b['name'] == 'الفرع الرئيسي');
    await s.registerDevice(restaurant: rid, branch: main['id'], name: 'اختبار');
    expect(s.stage, Stage.pin);

    await s.pinLogin('1111');
    expect(s.stage, Stage.pos);
    expect(s.staffName, 'سامر');
    expect(s.menu!.categories.map((c) => c.name), contains('مشاوي'));

    if (s.shift == null) await s.openShift(50000, 0);
    final items = {for (final c in s.menu!.categories) for (final i in c.items) i.name: i};
    final shish = items['شيش طاووق']!;
    final juice = items['عصير برتقال']!;
    s.addToCart(CartLine(item: shish, modifiers: [shish.groups.first.modifiers.first], qty: 2));
    s.addToCart(CartLine(item: juice, size: juice.sizes.last));
    final expected = s.cartTotal;

    final order = await s.submitOrder(payments: [
      {'method': 'cash', 'currency': 'USD', 'amount': '10'},
    ]);
    expect(order['status'], 'paid');
    expect(parseNum(order['total']), expected); // server and app agree on the price
    expect(parseNum(order['change_due']), 10 * s.menu!.usdRate - expected);

    // An open order paid later from the orders list.
    s.addToCart(CartLine(item: items['حمص']!));
    final open = await s.submitOrder();
    expect(open['status'], 'open');
    final paid = await s.payOrder(open['id'], [
      {'method': 'card', 'currency': 'SYP', 'amount': open['total']},
    ]);
    expect(paid['status'], 'paid');
    expect((await s.orders(status: 'paid')).map((o) => o['id']), containsAll([order['id'], paid['id']]));

    final closed = await s.closeShift(50000, 10, 'اختبار');
    expect(closed['closed_at'], isNotNull);
    stdout.writeln('shift totals: ${closed['totals']}');
    await s.logout();
    await s.forgetDevice();
  }, skip: server == null ? 'set KASHO_LIVE to run' : false);

  test('internet cut mid-shift: orders wait on the device, then reach the server', () async {
    SharedPreferences.setMockInitialValues({});
    final s = AppState(prefs: await SharedPreferences.getInstance(), autoSync: false);
    await s.load();
    final rid = (await s.ownerLogin(server!, '0933000000', 'kasho-demo-2026')).first['restaurant']['id'] as int;
    final main = (await s.branches(rid)).firstWhere((b) => b['name'] == 'الفرع الرئيسي');
    await s.registerDevice(restaurant: rid, branch: main['id'], name: 'اختبار انقطاع');
    await s.pinLogin('1111');
    if (s.shift == null) await s.openShift(0, 0);
    await s.logout();

    s.api.baseUrl = 'http://127.0.0.1:9'; // nothing listens here: the internet is "down"
    await s.pinLogin('1111');
    expect(s.online, isFalse);
    final items = {for (final c in s.menu!.categories) for (final i in c.items) i.name: i};
    s.addToCart(CartLine(item: items['فلافل']!, qty: 3));
    final r = await s.submitOrder(payments: [
      {'method': 'cash', 'currency': 'SYP', 'amount': '30000'},
    ]);
    expect(r['device_ref'], startsWith('م-'));
    expect(s.pendingCount, 1);

    s.api.baseUrl = server; // back
    await s.sync();
    expect(s.pendingCount, 0);
    expect(s.online, isTrue);
    final paid = await s.orders(status: 'paid');
    final mine = paid.firstWhere((o) => o['device_ref'] == r['device_ref']);
    expect(parseNum(mine['total']), 24000);
    expect(parseNum(mine['change_due']), 6000);
    await s.closeShift(0, 0, '');
    await s.logout();
    await s.forgetDevice();
  }, skip: server == null ? 'set KASHO_LIVE to run' : false);

  test('kitchen: the cashier sends, the kitchen sees it and moves it along', () async {
    SharedPreferences.setMockInitialValues({});
    final s = AppState(prefs: await SharedPreferences.getInstance(), autoSync: false);
    await s.load();
    final rid = (await s.ownerLogin(server!, '0933000000', 'kasho-demo-2026')).first['restaurant']['id'] as int;
    final main = (await s.branches(rid)).firstWhere((b) => b['name'] == 'الفرع الرئيسي');
    await s.registerDevice(restaurant: rid, branch: main['id'], name: 'اختبار مطبخ');
    await s.pinLogin('2222'); // waiter
    final items = {for (final c in s.menu!.categories) for (final i in c.items) i.name: i};
    s.setType('dine_in');
    s.setTable('7');
    s.addToCart(CartLine(item: items['متبل']!, note: 'زيت زيتون زيادة'));
    final sent = await s.submitOrder();
    await s.logout();

    await s.pinLogin('3333');
    expect(s.stage, Stage.kitchen);
    var board = await s.kitchenOrders();
    final mine = board.firstWhere((o) => o['id'] == sent['id']);
    expect(mine['table'], '7');
    expect(mine['lines'][0]['note'], 'زيت زيتون زيادة');
    await s.setKitchenStatus(sent['id'], 'ready');
    board = await s.kitchenOrders();
    expect(board.firstWhere((o) => o['id'] == sent['id'])['kitchen_status'], 'ready');
    await s.setKitchenStatus(sent['id'], 'done');
    expect((await s.kitchenOrders()).any((o) => o['id'] == sent['id']), isFalse);
    await s.logout();
    await s.forgetDevice();
  }, skip: server == null ? 'set KASHO_LIVE to run' : false);
}

Future<void> retireTestDevices(String server) async {
  final login = await http.post(Uri.parse('$server/api/auth/login'),
      headers: {'Content-Type': 'application/json'}, body: jsonEncode({'phone': '0933000000', 'password': 'kasho-demo-2026'}));
  final token = jsonDecode(login.body)['token'];
  final h = {'Authorization': 'Bearer $token'};
  for (final m in jsonDecode(utf8.decode(login.bodyBytes))['memberships']) {
    final rid = m['restaurant']['id'];
    final devices = jsonDecode(utf8.decode((await http.get(Uri.parse('$server/api/restaurants/$rid/devices'), headers: h)).bodyBytes));
    for (final d in devices) {
      if (d['is_active'] == true && '${d['name']}'.startsWith('اختبار')) {
        await http.post(Uri.parse('$server/api/restaurants/$rid/devices/${d['id']}/deactivate'), headers: h);
      }
    }
  }
}
