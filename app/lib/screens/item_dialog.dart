import 'package:flutter/material.dart';

import '../models.dart';
import '../theme.dart';
import 'item_photo.dart';

/// Choose size, add-ons and quantity for one item.
class ItemDialog extends StatefulWidget {
  const ItemDialog({super.key, required this.item});
  final MenuItem item;

  @override
  State<ItemDialog> createState() => _ItemDialogState();
}

class _ItemDialogState extends State<ItemDialog> {
  ItemSize? _size;
  final Map<int, Set<int>> _picked = {}; // group id → modifier ids
  int _qty = 1;
  final _note = TextEditingController();

  MenuItem get item => widget.item;

  @override
  void initState() {
    super.initState();
    if (item.sizes.length == 1) _size = item.sizes.first;
    for (final g in item.groups) {
      _picked[g.id] = {};
    }
  }

  void _toggle(ModifierGroup g, Modifier m) {
    final set = _picked[g.id]!;
    setState(() {
      if (set.contains(m.id)) {
        set.remove(m.id);
      } else if (g.max == 1) {
        set
          ..clear()
          ..add(m.id);
      } else if (set.length < g.max) {
        set.add(m.id);
      }
    });
  }

  List<Modifier> get _mods => [
        for (final g in item.groups)
          for (final m in g.modifiers)
            if (_picked[g.id]!.contains(m.id)) m,
      ];

  String? get _problem {
    if (item.sizes.isNotEmpty && _size == null) return 'اختر الحجم';
    for (final g in item.groups) {
      if (_picked[g.id]!.length < g.min) return 'اختر من «${g.name}»';
    }
    return null;
  }

  CartLine get _line => CartLine(item: item, size: _size, modifiers: _mods, qty: _qty, note: _note.text.trim());

  @override
  Widget build(BuildContext context) {
    final problem = _problem;
    return AlertDialog(
      titlePadding: item.image == null ? null : EdgeInsets.zero,
      title: item.image == null
          ? Text(item.name, style: const TextStyle(fontWeight: FontWeight.w800))
          : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              ClipRRect(
                borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
                child: SizedBox(height: 170, child: ItemPhoto(item: item, letterSize: 60)),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(24, 14, 24, 0),
                child: Text(item.name, style: const TextStyle(fontWeight: FontWeight.w800)),
              ),
            ]),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (item.sizes.isNotEmpty) ...[
                _heading('الحجم', required: true),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final sz in item.sizes)
                    _option('${sz.name}  ${syp(sz.price)}', _size?.id == sz.id, () => setState(() => _size = sz)),
                ]),
                const SizedBox(height: 16),
              ],
              for (final g in item.groups) ...[
                _heading(g.name,
                    required: g.min > 0,
                    hint: g.max == 1 ? 'واحد' : (g.min > 0 ? '${g.min} إلى ${g.max}' : 'حتى ${g.max}')),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final m in g.modifiers)
                    _option(m.price > 0 ? '${m.name}  +${syp(m.price)}' : m.name, _picked[g.id]!.contains(m.id),
                        () => _toggle(g, m)),
                ]),
                const SizedBox(height: 16),
              ],
              TextField(controller: _note, decoration: const InputDecoration(labelText: 'ملاحظة للمطبخ', isDense: true)),
              const SizedBox(height: 16),
              Row(children: [
                const Text('الكمية', style: TextStyle(fontWeight: FontWeight.w700)),
                const Spacer(),
                IconButton.filledTonal(
                    onPressed: _qty > 1 ? () => setState(() => _qty--) : null, icon: const Icon(Icons.remove)),
                SizedBox(
                    width: 44,
                    child: Text('$_qty',
                        textAlign: TextAlign.center, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800))),
                IconButton.filledTonal(onPressed: () => setState(() => _qty++), icon: const Icon(Icons.add)),
              ]),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('إلغاء')),
        FilledButton(
          onPressed: problem == null ? () => Navigator.pop(context, _line) : null,
          child: Text(problem ?? 'إضافة · ${syp(_line.total)}'),
        ),
      ],
    );
  }

  Widget _heading(String text, {bool required = false, String? hint}) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Row(children: [
          Text(text, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
          if (required) const Text(' *', style: TextStyle(color: K.accent, fontWeight: FontWeight.w800)),
          if (hint != null) Text('  ($hint)', style: const TextStyle(color: K.muted, fontSize: 12)),
        ]),
      );

  Widget _option(String label, bool selected, VoidCallback onTap) => ChoiceChip(
        label: Text(label),
        selected: selected,
        onSelected: (_) => onTap(),
        showCheckmark: false,
        selectedColor: K.ink,
        backgroundColor: Colors.white,
        side: BorderSide(color: selected ? K.ink : K.line),
        labelStyle: TextStyle(
            fontFamily: 'Cairo', color: selected ? K.cream : K.ink, fontWeight: FontWeight.w600, fontSize: 15),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 8),
      );
}
