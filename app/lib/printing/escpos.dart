import 'dart:typed_data';

/// ESC/POS commands for thermal receipt printers.
///
/// Arabic text is not printed with the printer's own fonts (most cheap
/// printers have no Arabic code page, or print letters unjoined). Instead
/// the ticket is drawn as an image on the device and sent as a raster
/// bitmap (GS v 0), which every ESC/POS printer understands.
class EscPos {
  static const init = [0x1B, 0x40];
  static const feedAndCut = [0x1B, 0x64, 0x04, 0x1D, 0x56, 0x42, 0x00]; // feed 4 lines, partial cut
  static const openDrawer = [0x1B, 0x70, 0x00, 0x19, 0xFA]; // pulse pin 2: the cash drawer
  static const beep = [0x1B, 0x42, 0x03, 0x02]; // kitchen printers with a buzzer

  /// Turns RGBA pixels into GS v 0 raster commands, in bands so printers
  /// with a small buffer keep up. Dark pixels (luminance < 160) print.
  static List<int> raster(Uint8List rgba, int width, int height, {int band = 128}) {
    final bytesPerRow = (width + 7) >> 3;
    final out = <int>[];
    for (var top = 0; top < height; top += band) {
      final rows = (height - top) < band ? height - top : band;
      out.addAll([0x1D, 0x76, 0x30, 0x00, bytesPerRow & 0xFF, bytesPerRow >> 8, rows & 0xFF, rows >> 8]);
      for (var y = top; y < top + rows; y++) {
        for (var bx = 0; bx < bytesPerRow; bx++) {
          var byte = 0;
          for (var bit = 0; bit < 8; bit++) {
            final x = bx * 8 + bit;
            if (x >= width) continue;
            final i = (y * width + x) * 4;
            final a = rgba[i + 3];
            // Transparent counts as white paper.
            final lum = a == 0 ? 255 : (rgba[i] * 299 + rgba[i + 1] * 587 + rgba[i + 2] * 114) ~/ 1000;
            if (lum < 160) byte |= 0x80 >> bit;
          }
          out.add(byte);
        }
      }
    }
    return out;
  }

  static Uint8List job(List<int> rasterBytes, {bool drawer = false, bool buzz = false}) => Uint8List.fromList([
        ...init,
        if (buzz) ...beep,
        ...rasterBytes,
        ...feedAndCut,
        if (drawer) ...openDrawer,
      ]);
}
