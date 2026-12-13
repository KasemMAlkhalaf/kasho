import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:kasho_pos/api.dart';
import 'package:kasho_pos/main.dart';
import 'package:kasho_pos/state.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> order(int id, String kitchen, {String status = 'paid', String note = ''}) => {
      'id': id,
      'number': id,
      'type': 'dine_in',
      'table': '4',
      'status': status,
      'kitchen_status': kitchen,
      'note': '',
      'created_at': DateTime.now().subtract(const Duration(minutes: 12)).toUtc().toIso8601String(),
      'lines': [
        {'qty': 2, 'name': 'شاورما $id', 'size_name': '', 'modifiers': [{'name': 'بطاطا'}], 'note': note},
      ],
    };

void main() {
  testWidgets('kitchen: PIN opens the board; orders move new → preparing; cancelled ones say stop', (tester) async {
    tester.view.physicalSize = const Size(1500, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final orders = [order(1, 'new', note: 'بدون ثوم'), order(2, 'preparing'), order(3, 'preparing', status: 'cancelled')];
    final moves = <String>[];
    final client = MockClient((req) async {
      http.Response json(Object o) =>
          http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});
      final path = req.url.path;
      if (path == '/api/auth/pin') {
        return json({
          'token': 't',
          'membership': {'id': 9, 'display_name': 'أبو خالد', 'role': 'kitchen', 'restaurant': {'id': 1, 'name': 'x'}},
          'branch': {'id': 1, 'name': 'الفرع الرئيسي'},
        });
      }
      if (path == '/api/restaurants/1/orders/kitchen') return json(orders);
      final m = RegExp(r'/orders/(\d+)/kitchen$').firstMatch(path);
      if (m != null) {
        final status = jsonDecode(req.body)['status'];
        moves.add('${m[1]}→$status');
        orders.firstWhere((o) => '${o['id']}' == m[1])['kitchen_status'] = status;
        return json({});
      }
      return json({'active_staff': [9], 'open_shift': null});
    });
    SharedPreferences.setMockInitialValues({'server': 'http://t', 'device_key': 'kd', 'restaurant_id': 1});
    final state = AppState(
        prefs: await SharedPreferences.getInstance(),
        api: Api(baseUrl: 'http://t', deviceKey: 'kd', client: client),
        autoSync: false);
    await state.load();
    await tester.pumpWidget(KashoApp(state: state));
    await tester.pumpAndSettle();
    await state.pinLogin('3333');
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(state.stage, Stage.kitchen);
    expect(find.text('2 × شاورما 1'), findsOneWidget);
    expect(find.textContaining('بدون ثوم'), findsOneWidget);
    expect(find.text('12 د'), findsNWidgets(3));
    expect(find.text('⛔ ملغى، وقّف تحضيره'), findsOneWidget);

    await tester.tap(find.widgetWithText(FilledButton, 'بلّش'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.widgetWithText(FilledButton, 'تمام، شيلو'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(moves, ['1→preparing', '3→done']);
    expect(find.widgetWithText(FilledButton, 'جاهز'), findsNWidgets(2));

    await tester.pumpWidget(const SizedBox()); // dispose the board and its timers
  });
}
