import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:kasho_pos/api.dart';
import 'package:kasho_pos/main.dart';
import 'package:kasho_pos/models.dart';
import 'package:kasho_pos/state.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'app_test.dart' show menuJson;

const table1 = {'id': 11, 'kind': 'table', 'name': '1', 'seats': 4, 'shape': 'rect', 'x': 100, 'y': 100, 'w': 200, 'h': 160};

final floorsJson = {
  'width': 1200,
  'height': 800,
  'floors': [
    {
      'id': 1,
      'name': 'الصالة',
      'tables': [
        {'id': 10, 'kind': 'wall', 'name': '', 'seats': 0, 'shape': 'rect', 'x': 0, 'y': 0, 'w': 1200, 'h': 16},
        table1,
        {'id': 12, 'kind': 'table', 'name': '2', 'seats': 2, 'shape': 'round', 'x': 500, 'y': 100, 'w': 180, 'h': 180},
      ],
    },
    {'id': 2, 'name': 'التراس', 'tables': []},
  ],
};

void main() {
  test('floor table JSON keeps the plan in bounds', () {
    final t = FloorTable(x: -5, y: 790, w: 2000, h: 30.4, name: '7');
    expect(t.toJson(), {'kind': 'table', 'name': '7', 'seats': 4, 'shape': 'rect', 'x': 0, 'y': 790, 'w': 1200, 'h': 30});
  });

  testWidgets('hall: tap a free table → order goes out with its table; busy table shows its bill', (tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    final sent = <Map<String, dynamic>>[];
    var busy = false;
    final client = MockClient((req) async {
      http.Response json(Object o, [int status = 200]) =>
          http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});
      final body = req.body.isEmpty ? null : jsonDecode(req.body);
      switch (req.url.path) {
        case '/api/auth/pin':
          return json({
            'token': 'tok',
            'membership': {'id': 3, 'display_name': 'رامي', 'role': 'waiter', 'restaurant': {'id': 1, 'name': 'x'}},
            'branch': {'id': 1, 'name': 'الفرع الرئيسي'},
          });
        case '/api/restaurants/1/menu':
          return json(menuJson);
        case '/api/restaurants/1/floors':
          return json(floorsJson);
        case '/api/restaurants/1/tables/status':
          return json(busy
              ? [
                  {'table': 11, 'orders': 1, 'total': '12000.00', 'since': DateTime.now().toUtc().toIso8601String(),
                   'waiter': 'رامي', 'kitchen': 'ready'}
                ]
              : []);
        case '/api/restaurants/1/tables/11':
          return json({
            'table': table1,
            'floor': 'الصالة',
            'orders': [
              {'id': 5, 'number': 4, 'created_at': DateTime.now().toUtc().toIso8601String(), 'kitchen_status': 'ready',
               'total': '12000.00', 'lines': [{'qty': 2, 'name': 'قهوة', 'size_name': '', 'line_total': '12000.00'}]}
            ],
          });
        case '/api/restaurants/1/orders':
          sent.add(Map<String, dynamic>.from(body));
          busy = true;
          return json({'id': 5, 'number': 4, 'status': 'open', 'total': '12000.00', 'lines': [], 'payments': [],
                       'type': 'dine_in', 'table': '1'}, 201);
        case '/api/device/status':
          return json({'active_staff': [3], 'open_shift': null});
      }
      return json({'detail': 'not found'}, 404);
    });
    SharedPreferences.setMockInitialValues({'server': 'http://test', 'device_key': 'kd_test', 'restaurant_id': 1});
    final state = AppState(
        prefs: await SharedPreferences.getInstance(),
        api: Api(baseUrl: 'http://test', deviceKey: 'kd_test', client: client),
        autoSync: false);
    await state.load();
    await state.pinLogin('2222');
    await tester.pumpWidget(KashoApp(state: state));
    await tester.pumpAndSettle();

    // A plan exists, so the waiter starts on the hall.
    expect(find.text('الصالة  0/2'), findsOneWidget);
    await tester.tap(find.text('1'));
    await tester.pumpAndSettle();
    expect(find.text('طاولة 1'), findsOneWidget); // the cart is for table 1, menu showing
    await tester.tap(find.text('قهوة'));
    await tester.tap(find.text('قهوة'));
    await tester.pump();
    await tester.tap(find.text('إرسال بدون دفع'));
    await tester.pumpAndSettle();
    expect(sent.single['table_id'], 11);
    expect(sent.single['type'], 'dine_in');
    expect(sent.single['lines'], [{'item': 12, 'qty': 2}]);

    // Back on the hall: table 1 is busy, ready to serve; tapping it shows the bill.
    expect(find.text('الصالة  1/2'), findsOneWidget);
    await tester.tap(find.text('1'));
    await tester.pumpAndSettle();
    expect(find.text('الصالة · الأكل جاهز · رامي'), findsOneWidget);
    expect(find.text('2× قهوة'), findsOneWidget);
    expect(find.text('دفع الحساب'), findsNothing); // a waiter doesn't take money
    await tester.tap(find.text('إضافة طلب'));
    await tester.pumpAndSettle();
    expect(find.text('الصالة · طلب إضافي'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    state.dispose();
  });
}
