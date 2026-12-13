import 'package:flutter/material.dart';

import '../models.dart';
import '../theme.dart';

/// An item's photo. Without one (or without internet to load it) the card
/// shows the item's first letter, so the grid keeps its shape.
class ItemPhoto extends StatelessWidget {
  const ItemPhoto({super.key, required this.item, this.letterSize = 34});
  final MenuItem item;
  final double letterSize;

  @override
  Widget build(BuildContext context) {
    final letter = Container(
      color: K.cream,
      alignment: Alignment.center,
      child: Text(item.name.isEmpty ? '' : item.name.characters.first,
          style: TextStyle(fontSize: letterSize, fontWeight: FontWeight.w800, color: K.muted.withValues(alpha: .35))),
    );
    final url = item.image;
    if (url == null) return letter;
    return Image.network(
      url,
      fit: BoxFit.cover,
      gaplessPlayback: true,
      loadingBuilder: (_, child, progress) => progress == null ? child : Container(color: K.cream),
      errorBuilder: (_, _, _) => letter,
    );
  }
}
