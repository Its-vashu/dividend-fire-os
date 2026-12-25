/// The local holdings-EDIT QUEUE — requests to change holdings.json, not a second copy
/// of it (Rule #66/#67: holdings.json on the laptop stays the ONE source of truth).
///
/// Every entry here is a REQUEST, never a fact. The app does not know the current qty or
/// buy_avg of any lot — the bundle only ever showed an already-AGGREGATED "12 shares"
/// figure that may sum several lots across brokers, so pretending to edit "the" current
/// value would be inventing structure that was never actually there (Rule #30). An
/// `update`/`delete` entry therefore names WHICH position to act on (symbol, optionally
/// broker to disambiguate) and, for `update`, WHAT it should become — resolving that
/// against the real lots is `mobile/tool/apply_edit_queue.py`'s job, on the laptop, where
/// the real data lives. If the request is ambiguous there (two lots match, no broker
/// given), the applier REFUSES rather than guessing (Rule #1 spirit extended to edits).
///
/// The validation here is ORDINARY FORM validation (is this a positive integer, is this
/// field non-empty) — the same thing any input form does. It is not the kind of financial
/// computation `answer_pack.dart`'s banner forbids (deriving a net worth, a dividend %, a
/// years-to-goal). The applier's own `shared/holdings_store.py` re-validates everything
/// from scratch and is the ONLY authority — this layer only catches a typo before it
/// reaches the export file, it never decides what is actually correct.
library;

const kQueueSchemaVersion = 1;

/// One of the three requests a phone can queue.
enum EditOp { add, update, delete }

extension EditOpJson on EditOp {
  String get wire => name; // 'add' | 'update' | 'delete'

  static EditOp fromWire(String s) => switch (s) {
        'add' => EditOp.add,
        'update' => EditOp.update,
        'delete' => EditOp.delete,
        _ => throw FormatException('unknown op "$s"'),
      };
}

/// Thrown by [EditEntry.validated] — the message is shown to the user verbatim, in
/// Hinglish, so it must already read as a sentence to act on.
class EditEntryError implements Exception {
  final String message;
  const EditEntryError(this.message);
  @override
  String toString() => message;
}

class EditEntry {
  final String localId; // for the on-screen list only; never leaves this device's UI
  final EditOp op;
  final String symbol;
  final String? broker; // disambiguates update/delete when a symbol has >1 lot
  final int? qty; // required for add/update
  final double? buyAvg; // required for add/update
  final String? buyDate; // optional, YYYY-MM-DD
  final String reason; // required — the human "why", shown back on the laptop
  final String queuedAt; // ISO-ish local timestamp, set once, never edited after

  const EditEntry({
    required this.localId,
    required this.op,
    required this.symbol,
    this.broker,
    this.qty,
    this.buyAvg,
    this.buyDate,
    required this.reason,
    required this.queuedAt,
  });

  Map<String, dynamic> toJson() => {
        'op': op.wire,
        'symbol': symbol,
        'broker': broker,
        'qty': qty,
        'buy_avg': buyAvg,
        'buy_date': buyDate,
        'reason': reason,
        'queued_at': queuedAt,
      };

  factory EditEntry.fromJson(Map<String, dynamic> j, {required String localId}) => EditEntry(
        localId: localId,
        op: EditOpJson.fromWire(j['op'] as String),
        symbol: (j['symbol'] as String?) ?? '',
        broker: j['broker'] as String?,
        qty: j['qty'] is num ? (j['qty'] as num).toInt() : null,
        buyAvg: j['buy_avg'] is num ? (j['buy_avg'] as num).toDouble() : null,
        buyDate: j['buy_date'] as String?,
        reason: (j['reason'] as String?) ?? '',
        queuedAt: (j['queued_at'] as String?) ?? '',
      );

  /// One line for the pending-edits panel — Hinglish, matches the app's own voice.
  String get summary {
    final sym = symbol.toUpperCase();
    switch (op) {
      case EditOp.add:
        return 'NAYA: $sym × $qty @ Rs $buyAvg${broker != null ? ' ($broker)' : ''}';
      case EditOp.update:
        return 'BADLO: $sym${broker != null ? ' ($broker)' : ''} -> $qty × Rs $buyAvg';
      case EditOp.delete:
        return 'HATAO: $sym${broker != null ? ' ($broker)' : ''}';
    }
  }

  /// Ordinary form validation (see the file banner) — throws [EditEntryError] with a
  /// Hinglish message ready to show under the offending field.
  static EditEntry build({
    required EditOp op,
    required String symbol,
    String? broker,
    String? qtyText,
    String? buyAvgText,
    String? buyDate,
    required String reason,
  }) {
    final sym = symbol.trim();
    if (sym.isEmpty) {
      throw const EditEntryError('Symbol likhna zaroori hai.');
    }
    final reasonTrim = reason.trim();
    if (reasonTrim.isEmpty) {
      throw const EditEntryError('Reason likhna zaroori hai — laptop pe yehi dikhega.');
    }
    final brokerTrim = (broker ?? '').trim();

    int? qty;
    double? buyAvg;
    if (op == EditOp.add || op == EditOp.update) {
      qty = int.tryParse((qtyText ?? '').trim());
      if (qty == null || qty <= 0) {
        throw const EditEntryError('Qty ek positive number honi chahiye.');
      }
      buyAvg = double.tryParse((buyAvgText ?? '').trim());
      if (buyAvg == null || buyAvg < 0) {
        throw const EditEntryError('Buy price 0 ya usse zyada number honi chahiye.');
      }
    }

    String? date;
    final dateTrim = (buyDate ?? '').trim();
    if (dateTrim.isNotEmpty) {
      if (!RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(dateTrim)) {
        throw const EditEntryError('Buy date YYYY-MM-DD format mein likho (ya khaali chhodo).');
      }
      date = dateTrim;
    }

    final now = DateTime.now();
    return EditEntry(
      localId: '${now.microsecondsSinceEpoch}',
      op: op,
      symbol: sym.toUpperCase(),
      broker: brokerTrim.isEmpty ? null : brokerTrim,
      qty: qty,
      buyAvg: buyAvg,
      buyDate: date,
      reason: reasonTrim,
      queuedAt: now.toIso8601String(),
    );
  }
}

/// The whole on-device file: a small header plus the queue itself.
class EditQueue {
  final List<EditEntry> entries;

  const EditQueue(this.entries);

  static const empty = EditQueue([]);

  bool get isEmpty => entries.isEmpty;

  Map<String, dynamic> toJson() => {
        'app': 'wealth_os',
        'schema_version': kQueueSchemaVersion,
        'exported_at': DateTime.now().toIso8601String(),
        'entries': entries.map((e) => e.toJson()).toList(),
      };

  factory EditQueue.fromJson(Map<String, dynamic>? j) {
    if (j == null) return EditQueue.empty;
    final raw = j['entries'];
    if (raw is! List) return EditQueue.empty;
    final out = <EditEntry>[];
    for (var i = 0; i < raw.length; i++) {
      final row = raw[i];
      if (row is Map) {
        try {
          out.add(EditEntry.fromJson(Map<String, dynamic>.from(row), localId: 'q$i'));
        } catch (_) {
          // A row this file itself can't parse is dropped from the IN-APP list rather
          // than crashing the screen — it stays on disk untouched, so the export the
          // laptop reads is never quietly smaller than what is actually saved.
        }
      }
    }
    return EditQueue(out);
  }

  EditQueue withAdded(EditEntry e) => EditQueue([...entries, e]);

  EditQueue withRemoved(String localId) =>
      EditQueue(entries.where((e) => e.localId != localId).toList());
}
