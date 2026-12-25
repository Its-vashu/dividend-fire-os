import 'pack_view.dart';

// Typed view of outputs/reports/answer_pack.json (engines/advisor/answer_pack.py).
//
// THE ONE RULE THIS FILE EXISTS TO ENFORCE: Dart never computes anything about money.
// Python pre-renders every string, including the "STALE: N days old" prefix. This layer
// only parses. If you ever feel the urge to add arithmetic here, the number belongs in
// the Python engine instead — a second place that computes a figure can disagree
// with the first.
//
// Notes on the producer format:
//   - `status` can be "BLOCKED", not just OK/STALE/GAP: the module's own Rule #65
//     honesty firewall can withhold one answer's `short` text without withholding the
//     rest of the pack. It renders like GAP (no number), but for a different reason.
//   - each answer's `sources` entries are {"file", "field"} OBJECTS, not plain strings.
//   - the pack carries a SECOND clock at the top level (`pack_freshness`), distinct from
//     any individual answer's `freshness` — see the class doc below.

/// One {"file": ..., "field": ...} entry from an answer's `sources` list — literally the
/// "which file+field did this number come from".
class SourceRef {
  final String? file;
  final String? field;

  const SourceRef({this.file, this.field});

  factory SourceRef.fromJson(Map<String, dynamic> j) => SourceRef(
        file: j['file'] as String?,
        field: j['field'] as String?,
      );

  /// "file.json · field.path" — the exact pair a screen renders under a number.
  String get display =>
      [file, field].where((s) => s != null && s.isNotEmpty).join(' · ');
}

class Freshness {
  final String? file;
  final String? asOf;
  final int? ageDays;
  final String status; // FRESH | WARNING | STALE | MISSING

  const Freshness({this.file, this.asOf, this.ageDays, required this.status});

  factory Freshness.fromJson(Map<String, dynamic>? j) {
    if (j == null) return const Freshness(status: 'MISSING');
    return Freshness(
      file: j['file'] as String?,
      asOf: j['as_of'] as String?,
      ageDays: (j['age_days'] as num?)?.toInt(),
      status: (j['status'] as String?) ?? 'MISSING',
    );
  }

  bool get isMissing => status == 'MISSING';
  bool get isStale => status == 'STALE' || status == 'MISSING';
}

class Answer {
  final String id;
  final String questionHi;
  final String questionEn;
  final String short;
  final List<String> detail;
  final List<SourceRef> sources;
  final Freshness freshness;
  final String status; // OK | STALE | GAP | BLOCKED

  const Answer({
    required this.id,
    required this.questionHi,
    required this.questionEn,
    required this.short,
    required this.detail,
    required this.sources,
    required this.freshness,
    required this.status,
  });

  factory Answer.fromJson(Map<String, dynamic> j) => Answer(
        id: (j['id'] as String?) ?? '',
        questionHi: (j['q_hi'] as String?) ?? '',
        questionEn: (j['q_en'] as String?) ?? '',
        short: (j['short'] as String?) ?? '',
        detail: ((j['detail'] as List?) ?? const []).map((e) => '$e').toList(),
        sources: ((j['sources'] as List?) ?? const [])
            .whereType<Map>()
            .map((e) => SourceRef.fromJson(e.cast<String, dynamic>()))
            .toList(),
        freshness: Freshness.fromJson(j['freshness'] as Map<String, dynamic>?),
        status: (j['status'] as String?) ?? 'GAP',
      );

  /// GAP means Python could not find the artifact or field. It deliberately carries NO
  /// number — the `short` text says what is pending. Never substitute a zero here.
  bool get isGap => status == 'GAP';
  bool get isStale => status == 'STALE';

  /// BLOCKED means the data existed but the producer's own Rule #65 firewall withheld
  /// it (a source string tripped an honesty guard). Different reason from GAP, same
  /// screen contract: no number is shown, `short` says why.
  bool get isBlocked => status == 'BLOCKED';

  /// GAP and BLOCKED both render as "nothing to show" — only OK/STALE carry a real figure.
  bool get carriesNoNumber => isGap || isBlocked;
}

/// The pack's OWN build clock — distinct from any individual answer's `freshness`.
///
/// A number can be fresh *inside* a bundle that is itself weeks old (every source
/// artifact was fine the day this pack last built, but the daily cron then stopped
/// running). Showing only per-answer freshness hides exactly that case, so this is the
/// second, separately-rendered clock every screen must carry.
///
/// NOTE: the producer does not (yet) compute an `age_days` for the pack itself — only a
/// raw timestamp string. This layer does NOT compute one either (see the file banner
/// above): screens show `generated` verbatim rather than a Dart-derived "N days ago".
class PackFreshness {
  final String? generated;
  final String? note;

  const PackFreshness({this.generated, this.note});

  factory PackFreshness.fromJson(Map<String, dynamic>? j) {
    if (j == null) return const PackFreshness();
    return PackFreshness(
      generated: j['generated'] as String?,
      note: j['note'] as String?,
    );
  }
}

class AnswerCounts {
  final int total, ok, stale, gap, blocked;

  const AnswerCounts({
    this.total = 0,
    this.ok = 0,
    this.stale = 0,
    this.gap = 0,
    this.blocked = 0,
  });

  factory AnswerCounts.fromJson(Map<String, dynamic>? j) {
    if (j == null) return const AnswerCounts();
    int n(String k) => (j[k] as num?)?.toInt() ?? 0;
    return AnswerCounts(
        total: n('total'), ok: n('ok'), stale: n('stale'), gap: n('gap'), blocked: n('blocked'));
  }
}

class AnswerPack {
  final String? generated;
  final PackFreshness packFreshness;
  final List<Answer> answers;
  final AnswerCounts counts;
  final List<String> gapIds;
  final List<String> staleIds;
  final List<String> blockedIds;
  final String? note;
  final Map<String, String> sourceFiles; // top-level {primary_key: file path}

  /// Structured render-layer (the `view` block). Older bundles do not have it; then
  /// [PackView.isEmpty] is true and the screens fall back to the flat answers list.
  final PackView view;

  const AnswerPack({
    this.generated,
    this.packFreshness = const PackFreshness(),
    required this.answers,
    this.counts = const AnswerCounts(),
    required this.gapIds,
    required this.staleIds,
    this.blockedIds = const [],
    this.note,
    this.sourceFiles = const {},
    this.view = PackView.empty,
  });

  factory AnswerPack.fromJson(Map<String, dynamic> j) => AnswerPack(
        generated: j['generated'] as String?,
        packFreshness: PackFreshness.fromJson(j['pack_freshness'] as Map<String, dynamic>?),
        answers: ((j['answers'] as List?) ?? const [])
            .whereType<Map>()
            .map((e) => Answer.fromJson(e.cast<String, dynamic>()))
            .toList(),
        counts: AnswerCounts.fromJson(j['counts'] as Map<String, dynamic>?),
        gapIds: ((j['gap_ids'] as List?) ?? const []).map((e) => '$e').toList(),
        staleIds: ((j['stale_ids'] as List?) ?? const []).map((e) => '$e').toList(),
        blockedIds: ((j['blocked_ids'] as List?) ?? const []).map((e) => '$e').toList(),
        note: j['note'] as String?,
        sourceFiles: ((j['sources'] as Map?) ?? const {})
            .map((k, v) => MapEntry('$k', '$v')),
        view: PackView.fromJson(j['view'] as Map<String, dynamic>?),
      );

  bool get isEmpty => answers.isEmpty;

  Answer? byId(String id) {
    for (final a in answers) {
      if (a.id == id) return a;
    }
    return null;
  }

  /// Answers whose id is in `ids`, in the order `ids` lists them — used by the themed
  /// screens (Holdings, Dividend Calendar, ...) to pick a subset of the SAME flat list.
  /// v1 has exactly one data source; a screen with nothing to show here says so plainly
  /// rather than inventing a number (Rule #30).
  List<Answer> byIds(List<String> ids) =>
      ids.map(byId).whereType<Answer>().toList();
}
