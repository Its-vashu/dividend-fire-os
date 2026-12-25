import 'dart:convert';
import 'package:flutter/services.dart' show rootBundle;
import '../models/answer_pack.dart';

/// Loads the BUNDLED snapshot. v1 has no network and no token, by design:
/// the phone holds a read-only copy, so a lost phone leaks a stale snapshot and
/// nothing more — no credential, no live account access.
///
/// TWO CLOCKS, and both must reach the screen:
///   1. each answer's own `freshness.age_days`  — how old that artifact was when packed
///   2. `generated`                             — how old the whole bundle is
/// A number can be fresh inside a bundle that is itself weeks old. Showing only one
/// clock would hide exactly that case.
class PackLoadResult {
  final AnswerPack? pack;
  final String? error;

  const PackLoadResult({this.pack, this.error});

  bool get ok => pack != null;
}

/// Reads `path` as a string. Production always uses [rootBundle.loadString]; tests
/// inject a fake so they can exercise "missing" / "empty" / "malformed" WITHOUT needing
/// a real Flutter asset bundle on disk for each case.
typedef StringLoader = Future<String> Function(String path);

class PackLoader {
  static const assetPath = 'assets/pack/answer_pack.json';

  /// Never throws. A missing or unparseable bundle returns an error the UI SHOWS —
  /// it must never fall back to placeholder numbers (Rule #30: unknown is never zero).
  static Future<PackLoadResult> load({StringLoader? loadString}) async {
    final loader = loadString ?? rootBundle.loadString;
    String raw;
    try {
      raw = await loader(assetPath);
    } catch (_) {
      return const PackLoadResult(
        error: 'No data bundled yet.\n\n'
            'This build shipped without $assetPath. Nothing is being estimated in its '
            'place — a made-up number here would be worse than an empty screen.',
      );
    }

    if (raw.trim().isEmpty) {
      return const PackLoadResult(error: 'The bundled data file is empty.');
    }

    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic>) {
        return const PackLoadResult(error: 'The bundled data file is not a JSON object.');
      }
      return PackLoadResult(pack: AnswerPack.fromJson(decoded));
    } on FormatException catch (e) {
      return PackLoadResult(error: 'The bundled data file is not valid JSON: ${e.message}');
    }
  }
}
