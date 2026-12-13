import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:kasho_pos/api.dart';
import 'package:kasho_pos/main.dart';
import 'package:kasho_pos/models.dart';
import 'package:kasho_pos/state.dart';
import 'package:kasho_pos/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

final menuJson = {
  'restaurant': {'id': 1, 'name': 'مطعم الياسمين', 'currency': 'SYP', 'usd_rate': '13000.00'},
  'version': 'v1',
  'categories': [
    {
      'id': 1,
      'name': 'مشروبات',
      'items': [
        {'id': 10, 'name': 'شاي', 'price': '4000.00', 'is_available': true, 'sizes': [], 'modifier_groups': [5]},
        {
          'id': 11,
          'name': 'عصير برتقال',
          'price': '12000.00',
          'is_available': true,
          'sizes': [
            {'id': 1, 'name': 'وسط', 'price': '12000.00'},
            {'id': 2, 'name': 'كبير', 'price': '16000.00'},
          ],
          'modifier_groups': [],
        },
        {'id': 12, 'name': 'قهوة', 'price': '6000.00', 'is_available': true, 'sizes': [], 'modifier_groups': []},
      ],
    },
  ],
  'modifier_groups': [
    {
      'id': 5,
      'name': 'السكر',
      'min_select': 1,
      'max_select': 1,
      'modifiers': [
        {'id': 50, 'name': 'وسط', 'price': '0.00'},
        {'id': 51, 'name': 'عسل', 'price': '1500.00'},
      ],
    },
  ],
};

void main() {
  group('models', () {
    final menu = Menu.fromJson(menuJson);
    final tea = menu.categories.first.items[0];
    final juice = menu.categories.first.items[1];

    test('parses menu and links modifier groups', () {
      expect(menu.usdRate, 13000);
      expect(tea.groups.single.name, 'السكر');
      expect(tea.needsOptions, isTrue);
      expect(juice.fromPrice, 12000);
    });

    test('cart line prices and stacking', () {
      final honey = tea.groups.single.modifiers[1];
      final a = CartLine(item: tea, modifiers: [honey], qty: 2);
      expect(a.unitPrice, 5500);
      expect(a.total, 11000);
      expect(a.sameAs(CartLine(item: tea, modifiers: [honey])), isTrue);
      expect(a.sameAs(CartLine(item: tea)), isFalse);
      expect(CartLine(item: juice, size: juice.sizes[1]).toJson(), {'item': 11, 'size': 2, 'qty': 1});
    });

    test('photos: menus without photos keep the plain grid', () {
      expect(menu.hasPhotos, isFalse);
      expect(tea.image, isNull);
      final cats = menuJson['categories'] as List;
      final first = Map<String, dynamic>.from(cats.first as Map);
      final items = [for (final i in first['items'] as List) Map<String, dynamic>.from(i as Map)];
      items[0]['image'] = 'http://x/media/items/1/10-abc.jpg';
      final withPhoto = Menu.fromJson({...menuJson, 'categories': [{...first, 'items': items}]});
      expect(withPhoto.hasPhotos, isTrue);
      expect(withPhoto.categories.first.items.first.image, 'http://x/media/items/1/10-abc.jpg');
    });

    test('server errors become one readable message', () {
      expect(Api.errorText({'detail': 'خطأ'}), 'خطأ');
      expect(Api.errorText({'lines': ['السطر 1'], 'pin': ['قصير']}), 'السطر 1\nقصير');
      expect(Api.errorText(['أ', 'ب']), 'أ\nب');
    });
  });

  testWidgets('cashier: PIN → add items → pay cash → receipt', (tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    final requests = <http.Request>[];
    final client = MockClient((req) async {
      requests.add(req);
      Map<String, dynamic>? body = req.body.isEmpty ? null : jsonDecode(req.body);
      http.Response json(Object o, [int status = 200]) =>
          http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});
      switch (req.url.path) {
        case '/api/auth/pin':
          if (body!['pin'] != '1111') return json({'detail': 'الرمز السري غير صحيح.'}, 400);
          expect(req.headers['X-Device-Key'], 'kd_test');
          return json({
            'token': 'tok',
            'membership': {'id': 2, 'display_name': 'سامر', 'role': 'cashier', 'restaurant': {'id': 1, 'name': 'x'}},
            'branch': {'id': 1, 'name': 'الفرع الرئيسي'},
          });
        case '/api/restaurants/1/menu':
          return json(menuJson);
        case '/api/device/status':
          return json({'active_staff': [2], 'open_shift': 7});
        case '/api/restaurants/1/shifts/current':
          return json({'id': 7, 'totals': {}});
        case '/api/restaurants/1/orders':
          expect(req.headers['Authorization'], 'Bearer tok');
          return json({
            'id': 100,
            'number': 3,
            'branch_name': 'الفرع الرئيسي',
            'type': body!['type'],
            'table': '',
            'status': 'paid',
            'discount': '0.00',
            'total': '14000.00',
            'change_due': '6000.00',
            'created_at': '2026-12-12T10:00:00Z',
            'lines': [
              {'qty': 2, 'name': 'شاي', 'size_name': '', 'modifiers': [{'name': 'وسط'}], 'line_total': '8000.00'},
              {'qty': 1, 'name': 'قهوة', 'size_name': '', 'modifiers': [], 'line_total': '6000.00'},
            ],
            'payments': [
              {'method': 'cash', 'currency': 'SYP', 'amount': '20000.00'},
            ],
          }, 201);
      }
      return json({'detail': 'not found'}, 404);
    });

    SharedPreferences.setMockInitialValues({
      'server': 'http://test',
      'device_key': 'kd_test',
      'restaurant_id': 1,
      'device_name': 'كاشير 1',
    });
    final prefs = await SharedPreferences.getInstance();
    final state = AppState(
        prefs: prefs, api: Api(baseUrl: 'http://test', deviceKey: 'kd_test', client: client), autoSync: false);
    await state.load();
    await tester.pumpWidget(KashoApp(state: state));
    await tester.pumpAndSettle();
    expect(find.text('أدخل رمزك السري'), findsOneWidget);

    for (final d in '1111'.split('')) {
      await tester.tap(find.text(d).first);
      await tester.pump();
    }
    await tester.tap(find.byIcon(Icons.arrow_forward_rounded));
    await tester.pumpAndSettle();
    expect(state.stage, Stage.pos);
    expect(find.text('الوردية مفتوحة'), findsOneWidget);

    // Tea needs a sugar choice.
    await tester.tap(find.text('شاي'));
    await tester.pumpAndSettle();
    expect(find.text('اختر من «السكر»'), findsOneWidget);
    await tester.tap(find.widgetWithText(ChoiceChip, 'وسط'));
    await tester.pump();
    await tester.tap(find.byIcon(Icons.add).last);
    await tester.pump();
    await tester.tap(find.textContaining('إضافة ·'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('قهوة'));
    await tester.pumpAndSettle();
    expect(state.cartTotal, 14000);
    expect(find.text('14,000 ل.س'), findsWidgets);

    await tester.tap(find.widgetWithText(FilledButton, 'دفع'));
    await tester.pumpAndSettle();
    await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)).first, '20000');
    await tester.pump();
    expect(find.text('الباقي للزبون'), findsOneWidget);
    expect(find.descendant(of: find.byType(AlertDialog), matching: find.text('6,000 ل.س')), findsOneWidget);
    await tester.tap(find.text('تأكيد الدفع'));
    await tester.pumpAndSettle();

    final sent = jsonDecode(requests.lastWhere((r) => r.url.path.endsWith('/orders')).body);
    expect(sent['lines'], [
      {'item': 10, 'modifiers': [50], 'qty': 2},
      {'item': 12, 'qty': 1},
    ]);
    expect(sent['payments'], [
      {'method': 'cash', 'currency': 'SYP', 'amount': '20000'},
    ]);
    expect(sent['client_uuid'], isNotEmpty);
    expect(find.text('#3'), findsOneWidget);
    expect(state.cart, isEmpty);

    await tester.tap(find.text('طلب جديد'));
    await tester.pumpAndSettle();
    expect(find.text('اختار أصناف من المنيو'), findsOneWidget);
  });

  test('offline: cached PIN, queued order with temporary number, sent when the internet returns', () async {
    var netUp = true;
    final synced = <Map<String, dynamic>>[];
    final client = MockClient((req) async {
      if (!netUp) throw Exception('no network');
      final body = req.body.isEmpty ? null : jsonDecode(req.body);
      http.Response json(Object o, [int status = 200]) =>
          http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});
      switch (req.url.path) {
        case '/api/auth/pin':
          return json({
            'token': 'tok',
            'membership': {'id': 2, 'display_name': 'سامر', 'role': 'cashier', 'restaurant': {'id': 1, 'name': 'x'}},
            'branch': {'id': 1, 'name': 'الفرع الرئيسي'},
          });
        case '/api/auth/logout':
          return http.Response('', 204);
        case '/api/restaurants/1/menu':
          return json(menuJson);
        case '/api/restaurants/1/shifts/current':
          return json({'id': 7, 'totals': {}});
        case '/api/device/status':
          return json({'active_staff': [2], 'open_shift': 7});
        case '/api/device/sync/orders':
          final orders = List<Map<String, dynamic>>.from(body['orders']);
          synced.addAll(orders);
          return json({
            'results': [
              for (final o in orders) {'client_uuid': o['client_uuid'], 'ok': true, 'order': {'number': 9}},
            ],
          });
      }
      return json({'detail': 'not found'}, 404);
    });
    SharedPreferences.setMockInitialValues({'server': 'http://test', 'device_key': 'kd_test', 'restaurant_id': 1});
    final prefs = await SharedPreferences.getInstance();
    AppState fresh() => AppState(
        prefs: prefs, api: Api(baseUrl: 'http://test', deviceKey: 'kd_test', client: client), autoSync: false);

    // Online once: the PIN, menu and shift are remembered.
    final s = fresh();
    await s.load();
    await s.pinLogin('1111');
    await s.logout();

    // The internet drops and the app restarts.
    netUp = false;
    final off = fresh();
    await off.load();
    await expectLater(off.pinLogin('9999'), throwsA(isA<ApiError>()));
    await off.pinLogin('1111');
    expect(off.online, isFalse);
    expect(off.staffName, 'سامر');
    expect(off.menu!.categories.first.items.length, 3);
    expect(off.shift!['id'], 7);

    final coffee = off.menu!.categories.first.items[2];
    off.addToCart(CartLine(item: coffee, qty: 2));
    final receipt = await off.submitOrder(payments: [
      {'method': 'cash', 'currency': 'SYP', 'amount': '20000'},
    ]);
    expect(receipt['device_ref'], 'م-1');
    expect(parseNum(receipt['change_due']), 8000);
    expect(off.pendingCount, 1);
    expect(off.cart, isEmpty);
    off.addToCart(CartLine(item: coffee));
    expect((await off.submitOrder())['device_ref'], 'م-2');

    // Still kept after another restart.
    final again = fresh();
    await again.load();
    expect(again.pendingCount, 2);

    // The internet is back: everything goes up in one batch.
    netUp = true;
    await again.sync();
    expect(again.online, isTrue);
    expect(again.pendingCount, 0);
    expect(synced.length, 2);
    expect(synced.first['membership'], 2);
    expect(synced.first['shift'], 7);
    expect(synced.first['device_ref'], 'م-1');
    expect(synced.first['lines'], [
      {'item': 12, 'qty': 2},
    ]);
    expect(synced[1].containsKey('payments'), isFalse);
  });

  test('subscription: warning from the server, refused offline after the cut-off', () async {
    var netUp = true;
    var sub = <String, dynamic>{
      'status': 'overdue',
      'blocked': false,
      'warning': 'انتهى الاشتراك. النظام رح يوقف بعد 3 يوم إذا ما تجدد.',
      'blocks_at': DateTime.now().add(const Duration(days: 3)).toUtc().toIso8601String(),
    };
    final client = MockClient((req) async {
      if (!netUp) throw Exception('no network');
      http.Response json(Object o, [int status = 200]) =>
          http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});
      switch (req.url.path) {
        case '/api/auth/pin':
          if (sub['blocked'] == true) return json({'detail': 'انتهى اشتراك المطعم. تواصل مع كاشو للتجديد.'}, 402);
          return json({
            'token': 'tok',
            'membership': {'id': 2, 'display_name': 'سامر', 'role': 'cashier', 'restaurant': {'id': 1, 'name': 'x'}},
            'branch': {'id': 1, 'name': 'الفرع الرئيسي'},
            'subscription': sub,
          });
        case '/api/auth/logout':
          return http.Response('', 204);
        case '/api/restaurants/1/menu':
          return json(menuJson);
        case '/api/restaurants/1/shifts/current':
          return json({'id': 7, 'totals': {}});
        case '/api/device/status':
          return json({'active_staff': [2], 'open_shift': 7, 'subscription': sub});
      }
      return json({'detail': 'not found'}, 404);
    });
    SharedPreferences.setMockInitialValues({'server': 'http://test', 'device_key': 'kd_test', 'restaurant_id': 1});
    final prefs = await SharedPreferences.getInstance();
    AppState fresh() => AppState(
        prefs: prefs, api: Api(baseUrl: 'http://test', deviceKey: 'kd_test', client: client), autoSync: false);

    final s = fresh();
    await s.load();
    await s.pinLogin('1111');
    expect(s.subscriptionWarning, contains('رح يوقف'));

    // The server says it's over: whoever is signed in is sent back to the PIN screen.
    sub = {...sub, 'status': 'expired', 'blocked': true, 'warning': 'انتهى اشتراك المطعم.'};
    await s.sync();
    expect(s.stage, Stage.pin);
    await expectLater(s.pinLogin('1111'), throwsA(isA<ApiError>().having((e) => e.status, 'status', 402)));

    // Renewed, but this device then goes offline past the last cut-off it knew.
    sub = {
      'status': 'active',
      'blocked': false,
      'warning': '',
      'blocks_at': DateTime.now().subtract(const Duration(minutes: 1)).toUtc().toIso8601String(),
    };
    await s.pinLogin('1111');
    await s.logout();
    netUp = false;
    final off = fresh();
    await off.load();
    await expectLater(off.pinLogin('1111'), throwsA(isA<ApiError>().having((e) => e.message, 'message', contains('وصّل النت'))));
  });
}
