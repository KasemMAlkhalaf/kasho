import 'dart:math';

import 'package:flutter/material.dart';

import '../models.dart';
import '../theme.dart';

/// Colours of a table by what is happening at it.
class TableLook {
  const TableLook(this.fill, this.text, this.label);
  final Color fill;
  final Color text;
  final String label;

  static const free = TableLook(Colors.white, K.ink, 'فاضية');
  static const cooking = TableLook(K.accent, Colors.white, 'عم يتحضّر');
  static const ready = TableLook(K.ok, Colors.white, 'الأكل جاهز');
  static const eating = TableLook(K.ink, K.cream, 'عم ياكلوا');
  static const local = TableLook(Color(0xFFB7791F), Colors.white, 'بالجهاز، ما انبعت');

  static const all = [free, cooking, ready, eating, local];

  static TableLook of(TableStatus? s) {
    if (s == null) return free;
    if (s.local) return local;
    return switch (s.kitchen) {
      'ready' => ready,
      'done' => eating,
      _ => cooking,
    };
  }
}

/// Lays a floor out to fit the space it gets, keeping the plan's shape.
class PlanCanvas extends StatelessWidget {
  const PlanCanvas({super.key, required this.tables, required this.itemBuilder, this.grid = false, this.onBackgroundTap});

  final List<FloorTable> tables;
  final Widget Function(FloorTable t, double scale) itemBuilder;
  final bool grid;
  final VoidCallback? onBackgroundTap;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, c) {
      final scale = min(c.maxWidth / planW, c.maxHeight / planH);
      // Walls and the like first, so tables sit on top of them.
      final ordered = [...tables.where((t) => !t.isTable), ...tables.where((t) => t.isTable)];
      return Center(
        child: Directionality(
          textDirection: TextDirection.ltr, // the plan is a picture: left is left
          child: SizedBox(
            width: planW * scale,
            height: planH * scale,
            child: Stack(clipBehavior: Clip.none, children: [
              Positioned.fill(
                child: GestureDetector(
                  onTap: onBackgroundTap,
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      color: K.paper,
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: K.line),
                    ),
                    child: grid ? CustomPaint(painter: _GridPainter(scale)) : null,
                  ),
                ),
              ),
              for (final t in ordered)
                Positioned(
                  key: ObjectKey(t),
                  left: t.x * scale,
                  top: t.y * scale,
                  width: t.w * scale,
                  height: t.h * scale,
                  child: itemBuilder(t, scale),
                ),
            ]),
          ),
        ),
      );
    });
  }
}

class _GridPainter extends CustomPainter {
  _GridPainter(this.scale);
  final double scale;

  @override
  void paint(Canvas canvas, Size size) {
    final p = Paint()
      ..color = K.line.withValues(alpha: .6)
      ..strokeWidth = 1;
    for (double x = 0; x <= planW; x += 40) {
      canvas.drawLine(Offset(x * scale, 0), Offset(x * scale, size.height), p);
    }
    for (double y = 0; y <= planH; y += 40) {
      canvas.drawLine(Offset(0, y * scale), Offset(size.width, y * scale), p);
    }
  }

  @override
  bool shouldRepaint(_GridPainter old) => old.scale != scale;
}

/// One thing on the floor. A table shows its chairs, its name and, when
/// busy, the bill so far and how long the people have been sitting.
class PlanItem extends StatelessWidget {
  const PlanItem({super.key, required this.t, required this.scale, this.status, this.selected = false});

  final FloorTable t;
  final double scale;
  final TableStatus? status;
  final bool selected;

  @override
  Widget build(BuildContext context) {
    final ring = selected ? Border.all(color: K.accent, width: 3) : null;
    switch (t.kind) {
      case 'wall':
        return Container(decoration: BoxDecoration(color: K.ink, border: ring));
      case 'counter':
        return Container(
          decoration: BoxDecoration(color: K.muted, borderRadius: BorderRadius.circular(6 * scale + 2), border: ring),
          alignment: Alignment.center,
          child: _label(t.name.isEmpty ? 'كاونتر' : t.name, K.cream),
        );
      case 'door':
        return Container(
          decoration: BoxDecoration(
            border: ring ?? const Border(bottom: BorderSide(color: K.accent, width: 4)),
          ),
          alignment: Alignment.center,
          child: FittedBox(
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              const Icon(Icons.door_front_door_outlined, color: K.accent),
              if (t.name.isNotEmpty) Text(' ${t.name}', style: const TextStyle(color: K.accent, fontWeight: FontWeight.w700)),
            ]),
          ),
        );
      case 'plant':
        return Container(
          decoration: BoxDecoration(color: const Color(0xFFDDEBD9), shape: BoxShape.circle, border: ring),
          child: const FittedBox(child: Padding(padding: EdgeInsets.all(6), child: Icon(Icons.eco, color: Color(0xFF4F7A4A)))),
        );
    }
    return _table();
  }

  Widget _label(String text, Color color) => Padding(
        padding: const EdgeInsets.all(4),
        child: FittedBox(
          child: Text(text, textDirection: TextDirection.rtl, style: TextStyle(color: color, fontWeight: FontWeight.w700)),
        ),
      );

  Widget _table() {
    final look = TableLook.of(status);
    final chair = 16.0 * scale; // room left around the table for the chairs
    final body = Container(
      margin: EdgeInsets.all(chair),
      decoration: BoxDecoration(
        color: look.fill,
        shape: t.round ? BoxShape.circle : BoxShape.rectangle,
        borderRadius: t.round ? null : BorderRadius.circular(10 * scale + 2),
        border: Border.all(color: selected ? K.accent : (status == null ? K.line : look.fill), width: selected ? 3 : 2),
        boxShadow: [BoxShadow(color: K.ink.withValues(alpha: .08), blurRadius: 6 * scale, offset: Offset(0, 2 * scale))],
      ),
      padding: EdgeInsets.all(6 * scale),
      child: FittedBox(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(t.name, style: TextStyle(color: look.text, fontWeight: FontWeight.w800, fontSize: 26, height: 1.1)),
          if (status == null)
            Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(Icons.person_outline, size: 15, color: look.text.withValues(alpha: .55)),
              Text('${t.seats}', style: TextStyle(color: look.text.withValues(alpha: .55), fontSize: 14)),
            ])
          else ...[
            Text(syp(status!.total), textDirection: TextDirection.rtl,
                style: TextStyle(color: look.text, fontSize: 14, fontWeight: FontWeight.w700)),
            Text(_since(status!.since), textDirection: TextDirection.rtl,
                style: TextStyle(color: look.text.withValues(alpha: .8), fontSize: 12)),
          ],
        ]),
      ),
    );
    return Stack(children: [
      Positioned.fill(child: CustomPaint(painter: _ChairsPainter(t, chair, status == null ? K.line : look.fill))),
      Positioned.fill(child: body),
    ]);
  }

  static String _since(DateTime at) {
    final m = DateTime.now().difference(at).inMinutes;
    if (m < 1) return 'هلق';
    if (m < 60) return 'من $m د';
    return 'من ${m ~/ 60} س ${m % 60} د';
  }
}

/// Small chairs around a table: around the circle, or along the long sides.
class _ChairsPainter extends CustomPainter {
  _ChairsPainter(this.t, this.gap, this.color);
  final FloorTable t;
  final double gap;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final n = t.seats;
    if (n <= 0) return;
    final p = Paint()..color = color.withValues(alpha: .55);
    final cw = gap * 1.4, ch = gap * .8;
    void chairAt(Offset c, double angle) {
      canvas.save();
      canvas.translate(c.dx, c.dy);
      canvas.rotate(angle);
      canvas.drawRRect(
          RRect.fromRectAndRadius(Rect.fromCenter(center: Offset.zero, width: cw, height: ch), Radius.circular(ch / 2)), p);
      canvas.restore();
    }

    if (t.round) {
      final center = size.center(Offset.zero);
      final r = min(size.width, size.height) / 2 - ch / 2;
      for (var i = 0; i < n; i++) {
        final a = -pi / 2 + 2 * pi * i / n;
        chairAt(center + Offset(cos(a) * r, sin(a) * r), a + pi / 2);
      }
      return;
    }
    final wide = size.width >= size.height;
    final perSide = [(n / 2).ceil(), n ~/ 2];
    for (var side = 0; side < 2; side++) {
      final k = perSide[side];
      for (var i = 0; i < k; i++) {
        final f = (i + 1) / (k + 1);
        if (wide) {
          final x = gap + (size.width - 2 * gap) * f;
          chairAt(Offset(x, side == 0 ? ch / 2 : size.height - ch / 2), 0);
        } else {
          final y = gap + (size.height - 2 * gap) * f;
          chairAt(Offset(side == 0 ? ch / 2 : size.width - ch / 2, y), pi / 2);
        }
      }
    }
  }

  @override
  bool shouldRepaint(_ChairsPainter old) =>
      old.t.seats != t.seats || old.t.shape != t.shape || old.color != color || old.gap != gap;
}
