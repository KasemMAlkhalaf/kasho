import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/painting.dart';

import '../models.dart';
import '../theme.dart';

/// One row on a paper ticket: a right-aligned text, optionally with an
/// amount on the left (RTL), or a divider.
class TicketRow {
  const TicketRow(this.text, {this.end = '', this.size = 22, this.bold = false, this.center = false, this.boxed = false});
  const TicketRow.divider()
      : text = '',
        end = '',
        size = 0,
        bold = false,
        center = false,
        boxed = false;

  final String text;
  final String end;
  final double size;
  final bool bold;
  final bool center;
  final bool boxed; // white text on black, e.g. the order number
  bool get isDivider => size == 0;
}

class TicketImage {
  TicketImage(this.width, this.height, this.rgba);
  final int width;
  final int height;
  final Uint8List rgba;
}

/// Draws rows onto a white strip as wide as the paper (384 px for 58 mm,
/// 576 px for 80 mm).
Future<TicketImage> renderTicket(List<TicketRow> rows, {int width = 576}) async {
  const pad = 12.0;
  final inner = width - pad * 2;
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  const black = Color(0xFF000000);
  var y = 10.0;
  final ops = <void Function()>[];

  TextPainter painter(String t, double size, bool bold, Color color, double maxWidth, TextAlign align) =>
      TextPainter(
        text: TextSpan(
          text: t,
          style: TextStyle(
              fontFamily: 'Cairo', fontSize: size, fontWeight: bold ? FontWeight.w800 : FontWeight.w600, color: color, height: 1.25),
        ),
        textDirection: TextDirection.rtl,
        textAlign: align,
      )..layout(maxWidth: maxWidth);

  for (final r in rows) {
    if (r.isDivider) {
      final yy = y + 6;
      ops.add(() {
        for (var x = pad; x < width - pad; x += 10) {
          canvas.drawLine(Offset(x, yy), Offset(x + 5, yy), Paint()..color = black..strokeWidth = 2);
        }
      });
      y += 14;
      continue;
    }
    if (r.boxed) {
      final tp = painter(r.text, r.size, true, const Color(0xFFFFFFFF), inner, TextAlign.center);
      final box = Rect.fromCenter(center: Offset(width / 2, y + tp.height / 2 + 6), width: tp.width + 48, height: tp.height + 12);
      final yy = y;
      ops.add(() {
        canvas.drawRRect(RRect.fromRectAndRadius(box, const Radius.circular(10)), Paint()..color = black);
        tp.paint(canvas, Offset((width - tp.width) / 2, yy + 6));
      });
      y += tp.height + 18;
      continue;
    }
    final endTp = r.end.isEmpty ? null : painter(r.end, r.size, r.bold, black, inner * .45, TextAlign.left);
    final textWidth = inner - (endTp == null ? 0 : endTp.width + 12);
    final tp = painter(r.text, r.size, r.bold, black, textWidth, r.center ? TextAlign.center : TextAlign.right);
    final yy = y;
    ops.add(() {
      final x = r.center ? (width - tp.width) / 2 : width - pad - tp.width;
      tp.paint(canvas, Offset(x, yy));
      endTp?.paint(canvas, Offset(pad, yy));
    });
    y += tp.height > (endTp?.height ?? 0) ? tp.height : endTp!.height;
    y += 2;
  }
  final height = (y + 10).ceil();
  canvas.drawRect(Rect.fromLTWH(0, 0, width.toDouble(), height.toDouble()), Paint()..color = const Color(0xFFFFFFFF));
  for (final op in ops) {
    op();
  }
  final image = await recorder.endRecording().toImage(width, height);
  final data = await image.toByteData(format: ui.ImageByteFormat.rawRgba);
  image.dispose();
  return TicketImage(width, height, data!.buffer.asUint8List());
}

String _time(Object? iso) {
  final t = DateTime.tryParse('$iso')?.toLocal() ?? DateTime.now();
  String two(int n) => n.toString().padLeft(2, '0');
  return '${t.year}/${two(t.month)}/${two(t.day)}  ${two(t.hour)}:${two(t.minute)}';
}

String _number(Map<String, dynamic> o) => '#${o['number'] ?? o['device_ref']}';

String _where(Map<String, dynamic> o) =>
    [orderTypes[o['type']] ?? '', if ((o['table'] ?? '') != '') 'طاولة ${o['table']}'].join(' · ');

/// The customer's receipt.
List<TicketRow> receiptRows(Map<String, dynamic> o, {required String restaurant, String footer = 'شكراً لزيارتكم'}) => [
      TicketRow(restaurant, size: 32, bold: true, center: true),
      TicketRow('${o['branch_name'] ?? ''} · ${_where(o)}', size: 20, center: true),
      TicketRow(_number(o), size: 40, boxed: true),
      TicketRow(_time(o['created_at']), size: 18, center: true),
      if (o['offline'] == true) const TicketRow('رقم مؤقت (بدون نت)', size: 18, center: true),
      const TicketRow.divider(),
      for (final l in o['lines'] as List) ...[
        TicketRow('${l['qty']}× ${l['name']}${(l['size_name'] ?? '') != '' ? ' · ${l['size_name']}' : ''}',
            end: syp(parseNum(l['line_total']))),
        if ((l['modifiers'] as List).isNotEmpty)
          TicketRow('   + ${(l['modifiers'] as List).map((m) => m['name']).join('، ')}', size: 18),
      ],
      const TicketRow.divider(),
      if (parseNum(o['discount']) > 0) TicketRow('الخصم', end: '- ${syp(parseNum(o['discount']))}'),
      TicketRow('المجموع', end: syp(parseNum(o['total'])), size: 28, bold: true),
      for (final p in (o['payments'] ?? []) as List)
        TicketRow(p['method'] == 'card' ? 'بطاقة' : (p['currency'] == 'USD' ? 'نقدي دولار' : 'نقدي'),
            end: p['currency'] == 'USD' ? usd(parseNum(p['amount'])) : syp(parseNum(p['amount']))),
      if (parseNum(o['change_due']) > 0) TicketRow('الباقي', end: syp(parseNum(o['change_due'])), bold: true),
      const TicketRow.divider(),
      TicketRow(footer, size: 20, center: true),
      const TicketRow('Kasho · كاشو', size: 16, center: true),
    ];

/// The kitchen's ticket: big, no prices, notes stand out.
List<TicketRow> kitchenRows(Map<String, dynamic> o) => [
      TicketRow(_number(o), size: 48, boxed: true),
      TicketRow(_where(o), size: 30, bold: true, center: true),
      TicketRow('${_time(o['created_at'])} · ${o['created_by_name'] ?? ''}', size: 18, center: true),
      const TicketRow.divider(),
      for (final l in o['lines'] as List) ...[
        TicketRow('${l['qty']} × ${l['name']}${(l['size_name'] ?? '') != '' ? ' (${l['size_name']})' : ''}',
            size: 30, bold: true),
        for (final m in l['modifiers'] as List) TicketRow('   + ${m['name']}', size: 24),
        if ((l['note'] ?? '') != '') TicketRow('   ملاحظة: ${l['note']}', size: 24, bold: true),
      ],
      if ((o['note'] ?? '') != '') ...[const TicketRow.divider(), TicketRow('ملاحظة: ${o['note']}', size: 24, bold: true)],
    ];
