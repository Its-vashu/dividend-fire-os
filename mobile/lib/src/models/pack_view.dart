/// The structured render-layer of the bundle (`view` in answer_pack.json).
///
/// Every field here is ALREADY A STRING, formatted by engines/advisor/pack_view.py. This
/// file deliberately contains no formatting, no arithmetic, no rounding and no currency
/// symbol: if a number is wrong, it is wrong in one Python function that has tests, not
/// in a phone build nobody can re-run. The only doubles that cross over are `bar` values
/// in 0..1, which are widths — never money.
///
/// Anything missing parses to a safe empty value and the screen shows its own "nahi hai"
/// state. A renderer must never invent a figure to fill a hole (Rule #30).
library;

double _bar(dynamic v) {
  if (v is num) {
    final d = v.toDouble();
    if (d.isNaN) return 0;
    return d < 0 ? 0 : (d > 1 ? 1 : d);
  }
  return 0;
}

String _str(dynamic v) => v is String ? v : '';

List<Map<String, dynamic>> _maps(dynamic v) => v is List
    ? v.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
    : const [];

/// Trust status of one rendered value: OK | STALE | GAP | BLOCKED | FLAG.
class HeroStat {
  final String value, caption, status, age, floorNote;
  final bool isFloor;

  const HeroStat({
    required this.value,
    required this.caption,
    required this.status,
    required this.age,
    required this.isFloor,
    required this.floorNote,
  });

  factory HeroStat.fromJson(Map<String, dynamic>? j) {
    j ??= const {};
    return HeroStat(
      value: _str(j['value']),
      caption: _str(j['caption']),
      status: _str(j['status']),
      age: _str(j['age']),
      isFloor: j['is_floor'] == true,
      floorNote: _str(j['floor_note']),
    );
  }

  bool get hasValue => value.isNotEmpty;
}

class Sleeve {
  final String label, value, pct, note;
  final double bar;

  const Sleeve({
    required this.label,
    required this.value,
    required this.pct,
    required this.note,
    required this.bar,
  });

  factory Sleeve.fromJson(Map<String, dynamic> j) => Sleeve(
        label: _str(j['label']),
        value: _str(j['value']),
        pct: _str(j['pct']),
        note: _str(j['note']),
        bar: _bar(j['bar']),
      );
}

class Tile {
  final String id, label, value, unit, sub, status, age;

  const Tile({
    required this.id,
    required this.label,
    required this.value,
    required this.unit,
    required this.sub,
    required this.status,
    required this.age,
  });

  factory Tile.fromJson(Map<String, dynamic> j) => Tile(
        id: _str(j['id']),
        label: _str(j['label']),
        value: _str(j['value']),
        unit: _str(j['unit']),
        sub: _str(j['sub']),
        status: _str(j['status']),
        age: _str(j['age']),
      );
}

class HoldingRow {
  final String symbol, verdict, qty, cmp, value, weight, why;

  const HoldingRow({
    required this.symbol,
    required this.verdict,
    required this.qty,
    required this.cmp,
    required this.value,
    required this.weight,
    required this.why,
  });

  factory HoldingRow.fromJson(Map<String, dynamic> j) => HoldingRow(
        symbol: _str(j['symbol']),
        verdict: _str(j['verdict']),
        qty: _str(j['qty']),
        cmp: _str(j['cmp']),
        value: _str(j['value']),
        weight: _str(j['weight']),
        why: _str(j['why']),
      );
}

class HoldingGroup {
  final String verdict, note;
  final int n;
  final List<HoldingRow> items;

  const HoldingGroup({
    required this.verdict,
    required this.note,
    required this.n,
    required this.items,
  });

  factory HoldingGroup.fromJson(Map<String, dynamic> j) => HoldingGroup(
        verdict: _str(j['verdict']),
        note: _str(j['note']),
        n: j['n'] is int ? j['n'] as int : 0,
        items: _maps(j['items']).map(HoldingRow.fromJson).toList(),
      );
}

class HoldingsView {
  final List<HoldingGroup> groups;
  final int n;
  final String status, age, disclaimer;

  const HoldingsView({
    required this.groups,
    required this.n,
    required this.status,
    required this.age,
    required this.disclaimer,
  });

  factory HoldingsView.fromJson(Map<String, dynamic>? j) {
    j ??= const {};
    return HoldingsView(
      groups: _maps(j['groups']).map(HoldingGroup.fromJson).toList(),
      n: j['n'] is int ? j['n'] as int : 0,
      status: _str(j['status']),
      age: _str(j['age']),
      disclaimer: _str(j['disclaimer']),
    );
  }
}

class MonthRow {
  final String month, value, who;
  final double bar;
  final bool isZero, isLight;

  const MonthRow({
    required this.month,
    required this.value,
    required this.who,
    required this.bar,
    required this.isZero,
    required this.isLight,
  });

  factory MonthRow.fromJson(Map<String, dynamic> j) => MonthRow(
        month: _str(j['month']),
        value: _str(j['value']),
        who: _str(j['who']),
        bar: _bar(j['bar']),
        isZero: j['is_zero'] == true,
        isLight: j['is_light'] == true,
      );
}

class DividendView {
  final List<MonthRow> months;
  final String annual, avg, status, age;
  final List<String> gaps;

  const DividendView({
    required this.months,
    required this.annual,
    required this.avg,
    required this.status,
    required this.age,
    required this.gaps,
  });

  factory DividendView.fromJson(Map<String, dynamic>? j) {
    j ??= const {};
    return DividendView(
      months: _maps(j['months']).map(MonthRow.fromJson).toList(),
      annual: _str(j['annual']),
      avg: _str(j['avg']),
      status: _str(j['status']),
      age: _str(j['age']),
      gaps: j['gaps'] is List
          ? (j['gaps'] as List).whereType<String>().toList()
          : const [],
    );
  }
}

class Check {
  final String label, value, status, why;

  const Check({
    required this.label,
    required this.value,
    required this.status,
    required this.why,
  });

  factory Check.fromJson(Map<String, dynamic> j) => Check(
        label: _str(j['label']),
        value: _str(j['value']),
        status: _str(j['status']),
        why: _str(j['why']),
      );
}

class HealthView {
  final String score, verdict, statement, age;
  final List<Check> checks;

  const HealthView({
    required this.score,
    required this.verdict,
    required this.statement,
    required this.age,
    required this.checks,
  });

  factory HealthView.fromJson(Map<String, dynamic>? j) {
    j ??= const {};
    return HealthView(
      score: _str(j['score']),
      verdict: _str(j['verdict']),
      statement: _str(j['statement']),
      age: _str(j['age']),
      checks: _maps(j['checks']).map(Check.fromJson).toList(),
    );
  }
}

class AttentionItem {
  final String title, detail, status;

  const AttentionItem({
    required this.title,
    required this.detail,
    required this.status,
  });

  factory AttentionItem.fromJson(Map<String, dynamic> j) => AttentionItem(
        title: _str(j['title']),
        detail: _str(j['detail']),
        status: _str(j['status']),
      );
}

class PackView {
  final HeroStat hero;
  final List<Sleeve> splits;
  final List<Tile> tiles;
  final HoldingsView holdings;
  final DividendView dividend;
  final HealthView health;
  final List<AttentionItem> attention;

  /// Set when the Python side could not assemble the block at all. The screens show this
  /// verbatim rather than an empty layout that looks like "you own nothing".
  final String? error;

  const PackView({
    required this.hero,
    required this.splits,
    required this.tiles,
    required this.holdings,
    required this.dividend,
    required this.health,
    required this.attention,
    this.error,
  });

  /// The shape a screen sees when the bundle predates this block (or failed to build).
  /// Declared once here so no caller hand-rolls an "empty" that drifts from this one.
  static const empty = PackView(
    hero: HeroStat(
        value: '', caption: '', status: '', age: '', isFloor: false, floorNote: ''),
    splits: [],
    tiles: [],
    holdings: HoldingsView(groups: [], n: 0, status: '', age: '', disclaimer: ''),
    dividend:
        DividendView(months: [], annual: '', avg: '', status: '', age: '', gaps: []),
    health: HealthView(score: '', verdict: '', statement: '', age: '', checks: []),
    attention: [],
  );

  factory PackView.fromJson(Map<String, dynamic>? j) {
    j ??= const {};
    return PackView(
      hero: HeroStat.fromJson(j['hero'] as Map<String, dynamic>?),
      splits: _maps(j['splits']).map(Sleeve.fromJson).toList(),
      tiles: _maps(j['tiles']).map(Tile.fromJson).toList(),
      holdings: HoldingsView.fromJson(j['holdings'] as Map<String, dynamic>?),
      dividend: DividendView.fromJson(j['dividend'] as Map<String, dynamic>?),
      health: HealthView.fromJson(j['health'] as Map<String, dynamic>?),
      attention: _maps(j['attention']).map(AttentionItem.fromJson).toList(),
      error: j['error'] is String ? j['error'] as String : null,
    );
  }

  /// True when the bundle predates the view layer, or it failed to build. Screens then
  /// fall back to the flat answers list rather than showing a blank app.
  bool get isEmpty => !hero.hasValue && tiles.isEmpty && holdings.n == 0;
}
