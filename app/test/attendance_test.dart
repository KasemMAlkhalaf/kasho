import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:kasho_pos/api.dart';
import 'package:kasho_pos/main.dart';
import 'package:kasho_pos/state.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  testWidgets('PIN screen: check in, then out, without signing in', (tester) async {
    var inside = false;
    var netUp = true;
    final client = MockClient((req) async {
      if (!netUp) throw Exception('no network');
      http.Response json(Object o, [int status = 200]) =>
          http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});
      if (req.url.path == '/api/device/attendance') {
        final pin = jsonDecode(req.body)['pin'];
        if (pin != '2222') return json({'detail': 'الرمز السري غير صحيح.'}, 400);
        inside = !inside;
        return json({'name': 'رامي', 'action': inside ? 'in' : 'out', 'at': '2026-12-13T09:00:00Z',
                     'hours': inside ? null : '8.50'});
      }
      return json({'detail': 'not found'}, 404);
    });
    SharedPreferences.setMockInitialValues({'server': 'http://test', 'device_key': 'kd_test', 'restaurant_id': 1});
    final state = AppState(
        prefs: await SharedPreferences.getInstance(),
        api: Api(baseUrl: 'http://test', deviceKey: 'kd_test', client: client),
        autoSync: false);
    await state.load();
    expect(state.stage, Stage.pin);

    tester.view.physicalSize = const Size(900, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(KashoApp(state: state));
    await tester.pumpAndSettle();

    Future<void> typeAndPunch(String pin) async {
      for (final d in pin.split('')) {
        await tester.tap(find.text(d));
      }
      await tester.pump();
      await tester.tap(find.byKey(const Key('attendance')));
      await tester.pumpAndSettle();
    }

    await typeAndPunch('2222');
    expect(find.textContaining('أهلاً رامي'), findsOneWidget);
    expect(state.stage, Stage.pin); // still on the PIN screen: nobody signed in
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();

    await typeAndPunch('2222');
    expect(find.textContaining('8.5 ساعة'), findsOneWidget);
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();

    netUp = false;
    await expectLater(state.attendance('2222'), throwsA(isA<ApiError>().having((e) => e.message, 'message', contains('بدو نت'))));
  });
}
