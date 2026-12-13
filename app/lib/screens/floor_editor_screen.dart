import 'dart:math';

import 'package:flutter/material.dart';

import '../main.dart';
import '../models.dart';
import '../state.dart';
import '../theme.dart';
import 'floor_plan.dart';

/// The owner or a manager draws the restaurant: floors, tables (dragged into
/// place, resized from the corner), and walls, the counter, doors and plants.
class FloorEditorScreen extends StatefulWidget {
  const FloorEditorScreen({super.key, required this.state});
  final AppState state;

  @override
  State<FloorEditorScreen> createState() => _FloorEditorScreenState();
}

class _EdFloor {
  _EdFloor(this.id, this.name, this.tables);
  final int id;
  String name;
  List<FloorTable> tables;
  bool dirty = false;
}

class _FloorEditorScreenState extends State<FloorEditorScreen> {
  late List<_EdFloor> _floors;
  int _i = 0;
  FloorTable? _sel;
  bool _saving = false;
  final _name = TextEditingController();

  AppState get s => widget.state;
  _EdFloor? get _f => _floors.isEmpty ? null : _floors[_i.clamp(0, _floors.length - 1)];
  bool get _dirty => _floors.any((f) => f.dirty);

  @override
  void initState() {
    super.initState();
    _floors = [for (final f in s.floors) _EdFloor(f.id, f.name, [for (final t in f.tables) t.copy()])];
  }

  void _changed() => setState(() => _f!.dirty = true);

  void _select(FloorTable? t) {
    setState(() => _sel = t);
    _name.text = t?.name ?? '';
  }

  // ---- adding things ----

  String _nextName() {
    var n = 0;
    for (final f in _floors) {
      for (final t in f.tables) {
        if (t.isTable) n = max(n, int.tryParse(t.name) ?? 0);
      }
    }
    return '${n + 1}';
  }

  void _add(String kind, {String shape = 'rect'}) {
    final f = _f;
    if (f == null) return;
    final (w, h, seats) = switch (kind) {
      'wall' => (300.0, 16.0, 0),
      'counter' => (240.0, 80.0, 0),
      'door' => (140.0, 30.0, 0),
      'plant' => (50.0, 50.0, 0),
      _ => shape == 'round' ? (110.0, 110.0, 4) : (130.0, 100.0, 4),
    };
    // a little apart from the last thing added, so new ones don't stack exactly
    final k = f.tables.length % 6;
    final t = FloorTable(
      kind: kind,
      shape: shape,
      seats: seats,
      name: kind == 'table' ? _nextName() : '',
      x: (planW - w) / 2 + k * 20,
      y: (planH - h) / 2 + k * 20,
      w: w,
      h: h,
    );
    f.tables.add(t);
    _changed();
    _select(t);
  }

  // ---- moving & sizing ----

  void _setSeats(FloorTable t, int n) {
    t.seats = n;
    _changed();
  }

  double _snap(double v) => (v / 10).round() * 10;

  void _move(FloorTable t, Offset d, double scale) {
    t.x = (t.x + d.dx / scale).clamp(0, planW - t.w);
    t.y = (t.y + d.dy / scale).clamp(0, planH - t.h);
    _changed();
  }

  void _resize(FloorTable t, Offset d, double scale) {
    t.w = (t.w + d.dx / scale).clamp(t.kind == 'wall' ? 10 : 30, planW - t.x);
    t.h = (t.h + d.dy / scale).clamp(t.kind == 'wall' ? 10 : 30, planH - t.y);
    if (t.round && t.isTable) t.h = t.w = max(t.w, t.h).clamp(30, min(planW - t.x, planH - t.y));
    _changed();
  }

  void _snapAll(FloorTable t) {
    t
      ..x = _snap(t.x)
      ..y = _snap(t.y)
      ..w = max(10, _snap(t.w))
      ..h = max(10, _snap(t.h));
    _changed();
  }

  // ---- floors ----

  Future<String?> _askName(String title, [String initial = '']) {
    final c = TextEditingController(text: initial);
    return showDialog<String>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(title),
        content: TextField(controller: c, autofocus: true, decoration: const InputDecoration(hintText: 'مثلاً: الطابق الأول')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('إلغاء')),
          FilledButton(onPressed: () => Navigator.pop(context, c.text.trim()), child: const Text('حفظ')),
        ],
      ),
    );
  }

  Future<void> _addFloor() async {
    final name = await _askName('طابق جديد', _floors.isEmpty ? 'الصالة' : '');
    if (name == null || name.isEmpty) return;
    try {
      final f = await s.addFloor(name);
      setState(() {
        _floors.add(_EdFloor(f.id, f.name, []));
        _i = _floors.length - 1;
        _sel = null;
      });
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  Future<void> _renameFloor() async {
    final f = _f!;
    final name = await _askName('اسم الطابق', f.name);
    if (name == null || name.isEmpty || name == f.name) return;
    try {
      await s.renameFloor(f.id, name);
      setState(() => f.name = name);
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  Future<void> _deleteFloor() async {
    final f = _f!;
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text('حذف «${f.name}»؟'),
        content: const Text('رح تنحذف كل الطاولات يلي فيه. الطلبات القديمة بتضل.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('لا')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('حذف')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await s.deleteFloor(f.id);
      setState(() {
        _floors.remove(f);
        _i = 0;
        _sel = null;
      });
    } catch (e) {
      if (mounted) toast(context, e);
    }
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    try {
      for (final f in _floors.where((f) => f.dirty)) {
        await s.saveLayout(f.id, f.tables);
        f.dirty = false;
      }
      await s.loadFloors();
      // keep editing the saved copy (new tables now have ids)
      final selIndex = _sel == null ? -1 : _f!.tables.indexOf(_sel!);
      setState(() {
        _floors = [for (final f in s.floors) _EdFloor(f.id, f.name, [for (final t in f.tables) t.copy()])];
        _sel = null;
      });
      if (selIndex >= 0 && selIndex < (_f?.tables.length ?? 0)) _select(_f!.tables[selIndex]);
      if (mounted) toast(context, 'انحفظ شكل الصالة ✓');
    } catch (e) {
      if (mounted) toast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<bool> _confirmLeave() async {
    if (!_dirty) return true;
    final r = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('في تعديلات ما انحفظت'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('اطلع بدون حفظ')),
          FilledButton(onPressed: () => Navigator.pop(context, false), child: const Text('خليني')),
        ],
      ),
    );
    return r == true;
  }

  // ---- UI ----

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final panel = _panel();
    final canvas = Padding(padding: const EdgeInsets.all(12), child: _canvas());
    return PopScope(
      canPop: !_dirty,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        if (await _confirmLeave() && context.mounted) Navigator.of(context).pop();
      },
      child: Scaffold(
        appBar: AppBar(
          backgroundColor: K.ink,
          foregroundColor: K.cream,
          title: const Text('تعديل شكل الصالة', style: TextStyle(fontWeight: FontWeight.w700)),
          actions: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: FilledButton.icon(
                style: FilledButton.styleFrom(minimumSize: const Size(100, 40)),
                onPressed: _saving || !_dirty ? null : _save,
                icon: const Icon(Icons.save_outlined),
                label: Text(_dirty ? 'حفظ' : 'محفوظ'),
              ),
            ),
          ],
        ),
        body: wide
            ? Row(children: [SizedBox(width: 280, child: panel), Expanded(child: canvas)])
            : Column(children: [Expanded(child: canvas), SizedBox(height: 300, child: panel)]),
      ),
    );
  }

  Widget _canvas() {
    final f = _f;
    if (f == null) {
      return Center(
        child: FilledButton.icon(onPressed: _addFloor, icon: const Icon(Icons.add), label: const Text('أول طابق')),
      );
    }
    return PlanCanvas(
      tables: f.tables,
      grid: true,
      onBackgroundTap: () => _select(null),
      itemBuilder: (t, scale) {
        final sel = identical(t, _sel);
        return GestureDetector(
          onTap: () => _select(t),
          onPanStart: (_) => _select(t),
          onPanUpdate: (d) => _move(t, d.delta, scale),
          onPanEnd: (_) => _snapAll(t),
          child: MouseRegion(
            cursor: SystemMouseCursors.move,
            child: Stack(children: [
              Positioned.fill(child: PlanItem(t: t, scale: scale, selected: sel)),
              if (sel)
                Positioned(
                  right: 0,
                  bottom: 0,
                  child: GestureDetector(
                    onPanUpdate: (d) => _resize(t, d.delta, scale),
                    onPanEnd: (_) => _snapAll(t),
                    child: MouseRegion(
                      cursor: SystemMouseCursors.resizeDownRight,
                      child: Container(
                        width: 20,
                        height: 20,
                        decoration: BoxDecoration(
                          color: K.accent,
                          borderRadius: BorderRadius.circular(5),
                          border: Border.all(color: Colors.white, width: 2),
                        ),
                        child: const Icon(Icons.open_in_full, size: 11, color: Colors.white),
                      ),
                    ),
                  ),
                ),
            ]),
          ),
        );
      },
    );
  }

  Widget _panel() {
    final f = _f;
    final t = _sel;
    Widget tool(IconData icon, String label, VoidCallback onTap) => SizedBox(
          width: 118,
          child: OutlinedButton.icon(
            style: OutlinedButton.styleFrom(minimumSize: const Size(0, 42), padding: const EdgeInsets.symmetric(horizontal: 8)),
            onPressed: f == null ? null : onTap,
            icon: Icon(icon, size: 18),
            label: Text(label, style: const TextStyle(fontSize: 13)),
          ),
        );
    return Container(
      color: K.paper,
      child: ListView(padding: const EdgeInsets.all(14), children: [
        const Text('الطوابق', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
        const SizedBox(height: 6),
        Wrap(spacing: 6, runSpacing: 6, children: [
          for (var k = 0; k < _floors.length; k++)
            ChoiceChip(
              label: Text(_floors[k].name + (_floors[k].dirty ? ' •' : '')),
              selected: k == _i,
              showCheckmark: false,
              selectedColor: K.ink,
              labelStyle: TextStyle(fontFamily: 'Cairo', fontWeight: FontWeight.w700, color: k == _i ? K.cream : K.ink),
              onSelected: (_) => setState(() {
                _i = k;
                _sel = null;
              }),
            ),
          ActionChip(avatar: const Icon(Icons.add, size: 18), label: const Text('طابق'), onPressed: _addFloor),
        ]),
        if (f != null)
          Row(children: [
            TextButton.icon(onPressed: _renameFloor, icon: const Icon(Icons.edit, size: 16), label: const Text('تسمية')),
            TextButton.icon(
              onPressed: _deleteFloor,
              icon: const Icon(Icons.delete_outline, size: 16, color: K.accent),
              label: const Text('حذف الطابق', style: TextStyle(color: K.accent)),
            ),
          ]),
        const Divider(color: K.line, height: 24),
        const Text('إضافة', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
        const SizedBox(height: 8),
        Wrap(spacing: 8, runSpacing: 8, children: [
          tool(Icons.crop_square, 'طاولة مربعة', () => _add('table')),
          tool(Icons.circle_outlined, 'طاولة مدوّرة', () => _add('table', shape: 'round')),
          tool(Icons.horizontal_rule, 'حيط', () => _add('wall')),
          tool(Icons.countertops_outlined, 'كاونتر', () => _add('counter')),
          tool(Icons.door_front_door_outlined, 'باب / درج', () => _add('door')),
          tool(Icons.eco_outlined, 'زرع', () => _add('plant', shape: 'round')),
        ]),
        const Divider(color: K.line, height: 24),
        if (t == null)
          const Text('اضغط على شي بالمخطط لتعدّلو. اسحبو لتحرّكو، واسحب المربع الصغير بالزاوية لتكبّرو.',
              style: TextStyle(color: K.muted))
        else ...[
          Text(t.isTable ? 'الطاولة' : const {'wall': 'حيط', 'counter': 'كاونتر', 'door': 'باب', 'plant': 'زرع'}[t.kind]!,
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
          const SizedBox(height: 8),
          if (t.kind != 'wall' && t.kind != 'plant')
            TextField(
              controller: _name,
              decoration: InputDecoration(labelText: t.isTable ? 'اسم أو رقم الطاولة' : 'الاسم (اختياري)', isDense: true),
              onChanged: (v) {
                t.name = v.trim();
                _changed();
              },
            ),
          if (t.isTable) ...[
            const SizedBox(height: 10),
            Row(children: [
              const Text('الكراسي', style: TextStyle(fontWeight: FontWeight.w700)),
              const Spacer(),
              IconButton.outlined(
                onPressed: t.seats > 0 ? () => _setSeats(t, t.seats - 1) : null,
                icon: const Icon(Icons.remove),
              ),
              SizedBox(width: 36, child: Text('${t.seats}', textAlign: TextAlign.center, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800))),
              IconButton.outlined(
                onPressed: t.seats < 20 ? () => _setSeats(t, t.seats + 1) : null,
                icon: const Icon(Icons.add),
              ),
            ]),
            const SizedBox(height: 6),
            SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'rect', label: Text('مربعة'), icon: Icon(Icons.crop_square)),
                ButtonSegment(value: 'round', label: Text('مدوّرة'), icon: Icon(Icons.circle_outlined)),
              ],
              selected: {t.shape},
              onSelectionChanged: (v) {
                t.shape = v.first;
                if (t.round) t.h = t.w = max(t.w, t.h).clamp(30, min(planW - t.x, planH - t.y));
                _changed();
              },
            ),
          ],
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 8, children: [
            OutlinedButton.icon(
              onPressed: () {
                final w = t.w;
                t.w = t.h.clamp(10, planW - t.x);
                t.h = w.clamp(10, planH - t.y);
                _changed();
              },
              icon: const Icon(Icons.rotate_90_degrees_ccw, size: 18),
              label: const Text('تدوير'),
            ),
            OutlinedButton.icon(
              onPressed: () {
                final c = t.copy()
                  ..id = null
                  ..x = min(t.x + 30, planW - t.w)
                  ..y = min(t.y + 30, planH - t.h);
                if (c.isTable) c.name = _nextName();
                f!.tables.add(c);
                _changed();
                _select(c);
              },
              icon: const Icon(Icons.copy, size: 18),
              label: const Text('نسخة'),
            ),
            OutlinedButton.icon(
              style: OutlinedButton.styleFrom(foregroundColor: K.accent),
              onPressed: () {
                f!.tables.remove(t);
                _changed();
                _select(null);
              },
              icon: const Icon(Icons.delete_outline, size: 18),
              label: const Text('حذف'),
            ),
          ]),
        ],
      ]),
    );
  }
}
