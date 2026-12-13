import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

/// Kasho brand colours (see kasho/brand/README.md).
class K {
  static const ink = Color(0xFF141416);
  static const ink2 = Color(0xFF232327);
  static const cream = Color(0xFFF2EFEA);
  static const paper = Color(0xFFFBFAF8);
  static const accent = Color(0xFFE2563B);
  static const muted = Color(0xFF50423F);
  static const line = Color(0xFFE2DDD5);
  static const ok = Color(0xFF2E7D4F);
  static const teryaq = Color(0xFF0F6E5C); // Teryaq Bank's green
}

ThemeData kashoTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: K.accent,
    primary: K.accent,
    onPrimary: Colors.white,
    secondary: K.ink,
    surface: K.paper,
    onSurface: K.ink,
  );
  final base = ThemeData(colorScheme: scheme, useMaterial3: true, fontFamily: 'Cairo');
  return base.copyWith(
    scaffoldBackgroundColor: K.cream,
    textTheme: base.textTheme.apply(bodyColor: K.ink, displayColor: K.ink),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(64, 52),
        textStyle: const TextStyle(fontFamily: 'Cairo', fontSize: 17, fontWeight: FontWeight.w700),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(64, 48),
        foregroundColor: K.ink,
        side: const BorderSide(color: K.line, width: 1.5),
        textStyle: const TextStyle(fontFamily: 'Cairo', fontSize: 15, fontWeight: FontWeight.w600),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: K.line)),
      enabledBorder:
          OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: K.line)),
      focusedBorder:
          OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: K.accent, width: 2)),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: K.paper,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
    ),
    snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating, backgroundColor: K.ink),
  );
}

final _syp = NumberFormat('#,##0', 'en');
final _usd = NumberFormat('#,##0.##', 'en');

/// 45000 → "45,000 ل.س"
String syp(num v) => '${_syp.format(v)} ل.س';
String usd(num v) => '\$${_usd.format(v)}';
num parseNum(Object? v) => v is num ? v : num.tryParse('${v ?? 0}') ?? 0;
