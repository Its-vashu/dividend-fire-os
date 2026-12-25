// Pure parsing tests for lib/src/models/answer_pack.dart — no widget pumping needed.
//
// These exist because the real producer (engines/advisor/answer_pack.py) carries fields
// the original design summary didn't mention: a BLOCKED status, `sources` as {file,field}
// objects rather than plain strings, and a top-level `pack_freshness`/`counts` block.
// Verified against the actual Python source, not the paraphrase — these tests pin that.
import 'package:flutter_test/flutter_test.dart';
import 'package:wealth_os/src/models/answer_pack.dart';

void main() {
  group('SourceRef', () {
    test('parses a {file, field} object', () {
      final s = SourceRef.fromJson({'file': 'outputs/reports/networth.json', 'field': 'total'});
      expect(s.file, 'outputs/reports/networth.json');
      expect(s.field, 'total');
      expect(s.display, 'outputs/reports/networth.json · total');
    });

    test('display degrades gracefully with a missing field', () {
      final s = SourceRef.fromJson({'file': 'x.json'});
      expect(s.display, 'x.json');
    });
  });

  group('Answer.status', () {
    Answer withStatus(String status) => Answer.fromJson({
          'id': 'x',
          'q_hi': 'q',
          'q_en': 'q',
          'short': 'short',
          'detail': [],
          'sources': [],
          'freshness': {'status': 'MISSING'},
          'status': status,
        });

    test('OK carries a number (not gap, not blocked)', () {
      final a = withStatus('OK');
      expect(a.isGap, false);
      expect(a.isBlocked, false);
      expect(a.carriesNoNumber, false);
    });

    test('GAP carries no number', () {
      final a = withStatus('GAP');
      expect(a.isGap, true);
      expect(a.carriesNoNumber, true);
    });

    test('BLOCKED carries no number, and is distinct from GAP', () {
      final a = withStatus('BLOCKED');
      expect(a.isBlocked, true);
      expect(a.isGap, false, reason: 'BLOCKED is a different reason than GAP');
      expect(a.carriesNoNumber, true);
    });

    test('sources parse as SourceRef objects, matching the real producer shape', () {
      final a = Answer.fromJson({
        'id': 'networth',
        'q_hi': 'q',
        'q_en': 'q',
        'short': 's',
        'detail': [],
        'sources': [
          {'file': 'outputs/reports/networth.json', 'field': 'total'},
          {'file': 'outputs/reports/networth.json', 'field': 'breakdown'},
        ],
        'freshness': {'status': 'FRESH'},
        'status': 'OK',
      });
      expect(a.sources.length, 2);
      expect(a.sources[0].display, 'outputs/reports/networth.json · total');
    });
  });

  group('AnswerPack top-level fields', () {
    test('parses pack_freshness, counts, and blocked_ids', () {
      final pack = AnswerPack.fromJson({
        'generated': '2026-08-28 12:00',
        'pack_freshness': {'generated': '2026-08-28 12:00', 'note': 'n'},
        'counts': {'total': 3, 'ok': 1, 'stale': 1, 'gap': 1, 'blocked': 0},
        'answers': [],
        'gap_ids': ['a'],
        'stale_ids': ['b'],
        'blocked_ids': ['c'],
        'sources': {'networth': 'outputs/reports/networth.json'},
      });
      expect(pack.packFreshness.generated, '2026-08-28 12:00');
      expect(pack.counts.total, 3);
      expect(pack.counts.gap, 1);
      expect(pack.blockedIds, ['c']);
      expect(pack.sourceFiles['networth'], 'outputs/reports/networth.json');
    });

    test('missing top-level fields degrade to safe defaults, never throw', () {
      final pack = AnswerPack.fromJson({'answers': [], 'gap_ids': [], 'stale_ids': []});
      expect(pack.packFreshness.generated, isNull);
      expect(pack.counts.total, 0);
      expect(pack.blockedIds, isEmpty);
      expect(pack.sourceFiles, isEmpty);
    });

    test('byId / byIds look up answers by id, dropping unmatched ids silently', () {
      final pack = AnswerPack.fromJson({
        'answers': [
          {'id': 'networth', 'q_hi': 'q', 'q_en': 'q', 'short': 's', 'detail': [],
           'sources': [], 'freshness': {'status': 'FRESH'}, 'status': 'OK'},
        ],
        'gap_ids': [],
        'stale_ids': [],
      });
      expect(pack.byId('networth')?.id, 'networth');
      expect(pack.byId('nope'), isNull);
      expect(pack.byIds(['networth', 'nope']).length, 1);
    });
  });
}
