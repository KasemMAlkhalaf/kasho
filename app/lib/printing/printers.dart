import 'dart:convert';
import 'dart:typed_data';

import 'package:shared_preferences/shared_preferences.dart';

import 'escpos.dart';
import 'ticket.dart';
import 'transport.dart' as transport;

class PrinterConfig {
  PrinterConfig({required this.host, this.port = 9100, this.width = 576});
  final String host;
  final int port;
  final int width; // 576 px = 80 mm paper, 384 px = 58 mm

  Map<String, dynamic> toJson() => {'host': host, 'port': port, 'width': width};
  static PrinterConfig? fromJson(Object? j) => j is Map && (j['host'] ?? '') != ''
      ? PrinterConfig(host: j['host'], port: j['port'] ?? 9100, width: j['width'] ?? 576)
      : null;
}

typedef Send = Future<void> Function(String host, int port, Uint8List bytes);

/// This device's printers. Kept on the device: each till knows the printer
/// beside it, and which one is in the kitchen.
class Printers {
  Printers(this._prefs, {Send? send}) : _send = send ?? transport.sendToPrinter {
    final j = jsonDecode(_prefs.getString('printers') ?? '{}') as Map;
    receipt = PrinterConfig.fromJson(j['receipt']);
    kitchen = PrinterConfig.fromJson(j['kitchen']);
    autoReceipt = j['auto_receipt'] ?? true;
    openDrawer = j['open_drawer'] ?? true;
    footer = j['footer'] ?? 'شكراً لزيارتكم';
  }

  final SharedPreferences _prefs;
  final Send _send;
  PrinterConfig? receipt;
  PrinterConfig? kitchen;
  bool autoReceipt = true;
  bool openDrawer = true;
  String footer = 'شكراً لزيارتكم';

  static bool get supported => transport.printingSupported;

  Future<void> save() => _prefs.setString(
      'printers',
      jsonEncode({
        'receipt': receipt?.toJson(),
        'kitchen': kitchen?.toJson(),
        'auto_receipt': autoReceipt,
        'open_drawer': openDrawer,
        'footer': footer,
      }));

  Future<Uint8List> _job(List<TicketRow> rows, PrinterConfig p, {bool drawer = false, bool buzz = false}) async {
    final img = await renderTicket(rows, width: p.width);
    return EscPos.job(EscPos.raster(img.rgba, img.width, img.height), drawer: drawer, buzz: buzz);
  }

  bool _paidCash(Map<String, dynamic> o) => ((o['payments'] ?? []) as List).any((p) => p['method'] == 'cash');

  Future<void> printReceipt(Map<String, dynamic> order, {required String restaurant}) async {
    final p = receipt;
    if (p == null) return;
    await _send(p.host, p.port,
        await _job(receiptRows(order, restaurant: restaurant, footer: footer), p, drawer: openDrawer && _paidCash(order)));
  }

  Future<void> printKitchen(Map<String, dynamic> order) async {
    final p = kitchen;
    if (p == null) return;
    await _send(p.host, p.port, await _job(kitchenRows(order), p, buzz: true));
  }

  Future<void> test(PrinterConfig p, String name) => _job([
        const TicketRow('كاشو · Kasho', size: 34, bold: true, center: true),
        TicketRow('تجربة طابعة: $name', size: 24, center: true),
        const TicketRow.divider(),
        const TicketRow('شيش طاووق', end: '45,000 ل.س'),
        const TicketRow('المجموع', end: '45,000 ل.س', size: 28, bold: true),
        const TicketRow('إذا الأحرف العربية متصلة ومقروءة، الطابعة جاهزة ✓', size: 18, center: true),
      ], p)
          .then((b) => _send(p.host, p.port, b));
}
