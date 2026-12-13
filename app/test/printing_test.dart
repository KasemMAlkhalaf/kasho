import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kasho_pos/printing/escpos.dart';
import 'package:kasho_pos/printing/printers.dart';
import 'package:kasho_pos/printing/ticket.dart';
import 'package:kasho_pos/printing/transport_io.dart' as io_transport;
import 'package:shared_preferences/shared_preferences.dart';

final order = {
  'number': 27,
  'branch_name': 'الفرع الرئيسي',
  'type': 'dine_in',
  'table': '5',
  'status': 'paid',
  'discount': '0.00',
  'total': '110000.00',
  'change_due': '20000.00',
  'created_at': '2026-12-12T18:40:00Z',
  'created_by_name': 'سامر',
  'note': '',
  'lines': [
    {
      'qty': 2,
      'name': 'شيش طاووق',
      'size_name': '',
      'modifiers': [{'name': 'ثوم زيادة'}],
      'line_total': '94000.00',
      'note': 'بدون مخلل',
    },
    {'qty': 1, 'name': 'عصير برتقال', 'size_name': 'كبير', 'modifiers': [], 'line_total': '16000.00', 'note': ''},
  ],
  'payments': [
    {'method': 'cash', 'currency': 'USD', 'amount': '10.00'},
  ],
};

Future<void> loadCairo() async {
  final loader = FontLoader('Cairo');
  for (final w in ['400Regular', '600SemiBold', '700Bold', '800ExtraBold']) {
    final bytes = File('assets/fonts/Cairo_$w.ttf').readAsBytesSync();
    loader.addFont(Future.value(ByteData.view(bytes.buffer)));
  }
  await loader.load();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('raster: dark pixels become set bits, rows padded to whole bytes', () {
    // 10×2 image: row 0 = black at x=0 and x=9, row 1 = all white.
    final rgba = Uint8List(10 * 2 * 4)..fillRange(0, 10 * 2 * 4, 255);
    for (final x in [0, 9]) {
      rgba[x * 4] = rgba[x * 4 + 1] = rgba[x * 4 + 2] = 0;
    }
    final out = EscPos.raster(rgba, 10, 2);
    expect(out.sublist(0, 8), [0x1D, 0x76, 0x30, 0x00, 2, 0, 2, 0]);
    expect(out.sublist(8), [0x80, 0x40, 0x00, 0x00]);
  });

  test('raster is split into bands for small printer buffers', () {
    final rgba = Uint8List(8 * 300 * 4)..fillRange(0, 8 * 300 * 4, 255);
    final out = EscPos.raster(rgba, 8, 300, band: 128);
    expect(out.length, 3 * 8 + 300); // 3 headers (128+128+44 rows) + 1 byte per row
    expect(out.sublist(8 + 128, 8 + 128 + 8), [0x1D, 0x76, 0x30, 0x00, 1, 0, 128, 0]);
  });

  test('receipt job: init, picture, cut, and the drawer opens for cash', () async {
    SharedPreferences.setMockInitialValues({
      'printers': '{"receipt":{"host":"10.0.0.5","port":9100,"width":384},"kitchen":{"host":"10.0.0.6"}}',
    });
    final sent = <(String, int, Uint8List)>[];
    final p = Printers(await SharedPreferences.getInstance(), send: (h, port, b) async => sent.add((h, port, b)));
    await p.printReceipt(order, restaurant: 'مطعم الياسمين');
    await p.printKitchen(order);
    final (host, port, bytes) = sent[0];
    expect((host, port), ('10.0.0.5', 9100));
    expect(bytes.sublist(0, 2), EscPos.init);
    expect(bytes.sublist(2, 5), [0x1D, 0x76, 0x30]);
    expect(bytes[6], 384 ~/ 8);
    expect(bytes.sublist(bytes.length - 5), EscPos.openDrawer);
    expect(sent[1].$1, '10.0.0.6');
    expect(sent[1].$3.sublist(2, 6), EscPos.beep);
    expect(sent[1].$3.sublist(sent[1].$3.length - 7), EscPos.feedAndCut); // no drawer in the kitchen
  });

  test('bytes really go out over TCP to a network printer', () async {
    final server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    final received = <int>[];
    final done = server.first.then((sock) => sock.listen(received.addAll).asFuture());
    await io_transport.sendToPrinter('127.0.0.1', server.port, Uint8List.fromList([1, 2, 3, ...EscPos.feedAndCut]));
    await done;
    await server.close();
    expect(received, [1, 2, 3, ...EscPos.feedAndCut]);
  });

  test('a printer that is off gives a clear Arabic message', () async {
    final server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    final port = server.port;
    await server.close();
    expect(io_transport.sendToPrinter('127.0.0.1', port, Uint8List(1)),
        throwsA(predicate((e) => '$e'.contains('ما عم ترد'))));
  });

  test('tickets render with the Cairo font (writes PNGs when KASHO_PNG_OUT is set)', () async {
    await loadCairo();
    final receipt = await renderTicket(receiptRows(order, restaurant: 'مطعم الياسمين'), width: 576);
    final kitchen = await renderTicket(kitchenRows(order), width: 576);
    expect(receipt.width, 576);
    expect(receipt.height, greaterThan(400));
    final dark = [for (var i = 0; i < receipt.rgba.length; i += 4) receipt.rgba[i] < 128].where((d) => d).length;
    expect(dark, greaterThan(2000)); // text was drawn

    final out = Platform.environment['KASHO_PNG_OUT'];
    if (out != null) {
      for (final (name, img) in [('receipt', receipt), ('kitchen', kitchen)]) {
        final buffer = await ui.ImmutableBuffer.fromUint8List(img.rgba);
        final desc = ui.ImageDescriptor.raw(buffer, width: img.width, height: img.height, pixelFormat: ui.PixelFormat.rgba8888);
        final frame = await (await desc.instantiateCodec()).getNextFrame();
        final png = await frame.image.toByteData(format: ui.ImageByteFormat.png);
        File('$out/$name.png').writeAsBytesSync(png!.buffer.asUint8List());
      }
    }
  });
}
