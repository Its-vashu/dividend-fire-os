import 'package:flutter/material.dart';

/// Colour carries exactly ONE meaning here: how much you can trust a number.
///
/// It is never used to say a holding is good or bad. This app renders measurements, not
/// verdicts, and a green share price would quietly become advice (Rules #57/#65).
class Trust {
  static const ok = Color(0xFF15803D); // green — fresh
  static const stale = Color(0xFFB45309); // amber — real, but old
  static const gap = Color(0xFF64748B); // slate — not known (deliberately NOT red:
  //                                       "unknown" is not "bad")

  static Color forStatus(String status) {
    switch (status) {
      case 'OK':
        return ok;
      case 'STALE':
      case 'FLAG':
        return stale;
      default: // GAP, BLOCKED, anything unrecognised — fail toward "not known"
        return gap;
    }
  }
}

/// Neutral surface palette. Deliberately quiet: the numbers should be the only thing
/// with contrast on the screen.
class Tone {
  static const bg = Color(0xFFF6F7F6);
  static const card = Colors.white;
  static const line = Color(0xFFE3E6E3);
  static const strong = Color(0xFF111827); // headline numbers
  static const body = Color(0xFF374151);
  static const muted = Color(0xFF6B7280); // labels, ages, captions
}

const _tabular = [FontFeature.tabularFigures()];

ThemeData buildTheme() {
  final base = ThemeData(
    colorScheme: ColorScheme.fromSeed(
      seedColor: const Color(0xFF0F766E),
      surface: Tone.bg,
    ),
    scaffoldBackgroundColor: Tone.bg,
    useMaterial3: true,
  );

  return base.copyWith(
    appBarTheme: const AppBarTheme(
      backgroundColor: Tone.bg,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(
        color: Tone.strong,
        fontSize: 20,
        fontWeight: FontWeight.w700,
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.white,
      surfaceTintColor: Colors.transparent,
      indicatorColor: const Color(0xFF0F766E).withValues(alpha: 0.12),
      height: 64,
      labelTextStyle: WidgetStateProperty.all(
        const TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
      ),
    ),
    dividerTheme: const DividerThemeData(color: Tone.line, thickness: 1, space: 1),
    textTheme: base.textTheme.copyWith(
      // Every money figure uses tabular figures so columns line up and digits stop
      // jittering between screens.
      displaySmall: base.textTheme.displaySmall?.copyWith(
        fontFeatures: _tabular,
        fontWeight: FontWeight.w700,
        color: Tone.strong,
        letterSpacing: -1,
      ),
      titleLarge: base.textTheme.titleLarge?.copyWith(
        fontFeatures: _tabular,
        fontWeight: FontWeight.w700,
        color: Tone.strong,
      ),
      titleMedium: base.textTheme.titleMedium?.copyWith(
        fontWeight: FontWeight.w600,
        color: Tone.strong,
      ),
      bodyMedium: base.textTheme.bodyMedium?.copyWith(color: Tone.body, height: 1.35),
      bodySmall: base.textTheme.bodySmall?.copyWith(color: Tone.muted),
    ),
  );
}
