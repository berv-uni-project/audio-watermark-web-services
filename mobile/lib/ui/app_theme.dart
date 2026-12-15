import 'package:material_ui/material_ui.dart';

const _seed = Color(0xFF1F5FBF);

ThemeData _build(Brightness brightness) {
  final scheme = ColorScheme.fromSeed(seedColor: _seed, brightness: brightness);
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    // Keep tap targets at the 48 dp accessibility minimum.
    materialTapTargetSize: MaterialTapTargetSize.padded,
    visualDensity: VisualDensity.standard,
  );
}

/// Light theme (Requirement 11.14).
ThemeData buildLightTheme() => _build(Brightness.light);

/// Dark theme (Requirement 11.14).
ThemeData buildDarkTheme() => _build(Brightness.dark);
