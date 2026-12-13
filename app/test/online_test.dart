import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:kasho_pos/api.dart';
import 'package:kasho_pos/screens/customer_orders_screen.dart';
import 'package:kasho_pos/screens/pay_dialog.dart';
import 'package:kasho_pos/screens/teryaq_dialog.dart';
import 'package:kasho_pos/state.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'app_test.dart' show menuJson;

http.Response _json(Object o, [int status = 200]) =>
    http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});

final _paidOrder = {
  'id': 5, 'number': 4, 'status': 'paid', 'total': '45000.00', 'type': 'takeaway', 'table': '', 'change_due': '0',
  'discount': '0', 'created_at': '2026-12-13T10:00:00Z', 'created_by_name': 'سامر',
  'lines': [{'qty': 1, 'name': 'شيش', 'size_name': '', 'modifiers': [], 'unit_price': '45000', 'line_total': '45000.00'}],
  'payments': [{'method': 'teryaq', 'currency': 'SYP', 'amount': '45000.00', 'amount_syp': '45000.00'}],
};

Future<AppState> _signedIn(MockClient client) async {
  SharedPreferences.setMockInitialValues({'server': 'http://test', 'device_key': 'kd_test', 'restaurant_id': 1});
  final s = AppState(
      prefs: await SharedPreferences.getInstance(),
      api: Api(baseUrl: 'http://test', deviceKey: 'kd_test', client: client),
      autoSync: false);
  await s.load();
  await s.pinLogin('1111');
  return s;
}

http.Response? _common(http.Request req) => switch (req.url.path) {
      '/api/auth/pin' => _json({
          'token': 'tok',
          'membership': {'id': 2, 'display_name': 'سامر', 'role': 'cashier', 'restaurant': {'id': 1, 'name': 'x'}},
          'branch': {'id': 1, 'name': 'الفرع الرئيسي'},
        }),
      '/api/restaurants/1/menu' => _json(menuJson),
      '/api/restaurants/1/shifts/current' => _json({'id': 7, 'totals': {}}),
      '/api/restaurants/1/floors' => _json({'width': 1200, 'height': 800, 'floors': []}),
      '/api/device/status' => _json({'active_staff': [2], 'open_shift': 7, 'customer_orders': 1, 'teryaq': true}),
      _ => null,
    };

void main() {
  testWidgets('device status brings the waiting customer orders and Teryaq', (tester) async {
    final s = await _signedIn(MockClient((req) async => _common(req) ?? _json({}, 404)));
    await s.sync();
    expect(s.customerOrdersPending, 1);
    expect(s.teryaqReady, isTrue);
  });

  testWidgets('customer orders: accept sends it to the kitchen, reject asks why', (tester) async {
    tester.view.physicalSize = const Size(900, 1200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final decided = <String, Object?>{};
    var pending = [
      {'id': 1, 'kind': 'table', 'kind_label': 'على الطاولة', 'table': '3', 'name': '', 'phone': '', 'address': '',
       'note': 'بلا بصل', 'pay': 'restaurant', 'pay_label': 'بالمطعم', 'total': '45000.00', 'delivery_fee': '0',
       'lines': [{'qty': 1, 'name': 'شيش طاووق', 'size': '', 'modifiers': ['ثوم زيادة'], 'note': ''}]},
      {'id': 2, 'kind': 'delivery', 'kind_label': 'توصيل', 'table': '', 'name': 'سارة', 'phone': '0944123456',
       'address': 'المزة', 'note': '', 'pay': 'restaurant', 'pay_label': 'عند الاستلام', 'total': '60000.00',
       'delivery_fee': '15000', 'lines': [{'qty': 1, 'name': 'شيش طاووق', 'size': '', 'modifiers': [], 'note': ''}]},
    ];
    final client = MockClient((req) async {
      final c = _common(req);
      if (c != null) return c;
      final p = req.url.path;
      if (p == '/api/restaurants/1/customer-orders') return _json(pending);
      if (p.startsWith('/api/restaurants/1/customer-orders/')) {
        final id = int.parse(p.split('/')[5]);
        decided['$id'] = p.endsWith('accept') ? 'accept' : jsonDecode(req.body)['reason'];
        pending = pending.where((x) => x['id'] != id).toList();
        return _json({'id': id, 'status': 'accepted', 'number': 9});
      }
      return _json({}, 404);
    });
    final s = await _signedIn(client);
    await tester.pumpWidget(MaterialApp(
        home: Directionality(textDirection: TextDirection.rtl, child: CustomerOrdersScreen(state: s, every: const Duration(hours: 1)))));
    await tester.pumpAndSettle();
    expect(find.text('طاولة 3'), findsOneWidget);
    expect(find.textContaining('سارة'), findsOneWidget);
    expect(find.textContaining('ثوم زيادة'), findsOneWidget);

    await tester.tap(find.byKey(const Key('accept-1')));
    await tester.pumpAndSettle();
    expect(decided['1'], 'accept');
    expect(find.text('طاولة 3'), findsNothing);

    await tester.tap(find.text('رفض'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'ما منوصل للمزة');
    await tester.tap(find.widgetWithText(FilledButton, 'رفض'));
    await tester.pumpAndSettle();
    expect(decided['2'], 'ما منوصل للمزة');
    expect(find.text('ما في طلبات بتستنى'), findsOneWidget);
    expect(s.customerOrdersPending, 0);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('pay dialog offers Teryaq Bank only when the restaurant has it', (tester) async {
    List<Map<String, dynamic>>? picked;
    Future<void> open(bool teryaq) async {
      await tester.pumpWidget(MaterialApp(home: Builder(builder: (c) => Scaffold(body: TextButton(
          onPressed: () async => picked = await showDialog(context: c, builder: (_) => PayDialog(total: 45000, usdRate: 0, teryaq: teryaq)),
          child: const Text('ادفع'))))));
      await tester.tap(find.text('ادفع'));
      await tester.pumpAndSettle();
    }

    await open(false);
    expect(find.text('ترياق بنك'), findsNothing);
    await tester.tap(find.text('رجوع'));
    await tester.pumpAndSettle();
    await open(true);
    await tester.tap(find.text('ترياق بنك'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('اعرض QR الدفع'));
    await tester.pumpAndSettle();
    expect(PayDialog.isTeryaq(picked), isTrue);
  });

  testWidgets('Teryaq dialog shows the QR and closes with the paid order', (tester) async {
    var asks = 0;
    final client = MockClient((req) async {
      final c = _common(req);
      if (c != null) return c;
      switch (req.url.path) {
        case '/api/restaurants/1/orders/5/teryaq':
          return _json({'id': 'pi_1', 'status': 'pending', 'amount': '45000.00', 'qr_payload': 'teryaqpay://pay/pi_1',
                        'expires_at': '2026-12-13T10:15:00Z'}, 201);
        case '/api/restaurants/1/teryaq/pi_1':
          asks++;
          return _json({'id': 'pi_1', 'status': asks < 2 ? 'pending' : 'succeeded', 'amount': '45000.00',
                        'qr_payload': 'teryaqpay://pay/pi_1', 'orders': asks < 2 ? [] : [_paidOrder]});
      }
      return _json({}, 404);
    });
    final s = await _signedIn(client);
    expect(s.teryaqQrUrl('teryaqpay://pay/pi_1'), 'http://test/api/public/qr.svg?fmt=png&d=teryaqpay%3A%2F%2Fpay%2Fpi_1');
    List<Map<String, dynamic>>? result;
    await tester.pumpWidget(MaterialApp(home: Builder(builder: (c) => Scaffold(body: TextButton(
        onPressed: () async => result = await showDialog(context: c, builder: (_) =>
            TeryaqDialog(state: s, orderId: 5, every: const Duration(milliseconds: 100))),
        child: const Text('ادفع'))))));
    await tester.tap(find.text('ادفع'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('45,000 ل.س'), findsOneWidget);
    expect(find.byKey(const Key('teryaq-qr')), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 120));
    await tester.pump(const Duration(milliseconds: 120));
    await tester.pumpAndSettle();
    expect(result?.single['status'], 'paid');
    expect(asks, 2);
  });
}
