import 'package:flutter/material.dart';

/// Colori di Alfred, come nell'app Android.
class AlfredColors {
  static const orange = Color(0xFFE8772E);
  static const orangeDark = Color(0xFFC85F1C);
  static const orangeSoft = Color(0xFFFFF1E6);
  static const online = Color(0xFF2E9B57);
  static const warning = Color(0xFFE0A100);
  static const danger = Color(0xFFD33B2C);
  static const muted = Color(0xFF7A716A);
}

ThemeData alfredTheme(Brightness brightness) {
  final scheme = ColorScheme.fromSeed(
    seedColor: AlfredColors.orange,
    brightness: brightness,
    primary: brightness == Brightness.light
        ? AlfredColors.orange
        : const Color(0xFFFFA463),
  );
  final light = brightness == Brightness.light;
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: light
        ? const Color(0xFFFAF8F6)
        : const Color(0xFF17151A),
    visualDensity: VisualDensity.standard,
    cardTheme: CardThemeData(
      elevation: 0,
      margin: EdgeInsets.zero,
      color: light ? Colors.white : const Color(0xFF221F24),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: BorderSide(color: scheme.outlineVariant.withValues(alpha: 0.6)),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
      isDense: true,
    ),
    dividerTheme: DividerThemeData(
      color: scheme.outlineVariant.withValues(alpha: 0.6),
      space: 1,
    ),
    tooltipTheme: const TooltipThemeData(
      waitDuration: Duration(milliseconds: 500),
    ),
  );
}
