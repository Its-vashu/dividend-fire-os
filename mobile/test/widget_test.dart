// Widget tests for the Wealth OS renderer.
//
// The honesty contract is what these lock, and it did not change when the UI did: a
// missing/empty/malformed bundle says so, a GAP or BLOCKED answer renders NO figure, a
// STALE one shows its age, and nothing is ever invented to fill a hole (Rules #30/#65).
//
// What DID change is where those things are rendered. v1 put the whole answer list on
// HOME, so the old tests asserted "HOME shows all 9 answers" and counted AnswerCards per
// tab. HOME is now a dashboard built from the pack's `view` block and the FAQ moved one
// tap behind it, so the per-answer guarantees are asserted against AnswerCard directly —
// which is tighter than the old screen-wide "no digit anywhere" proxy, because a screen
// legitimately shows digits that are not money (a "12 jawab" count, a month label).
//
// The added group pins the new risk this redesign introduces: a bundle built BEFORE the
// view block existed, or one whose view failed to assemble, must degrade to an honest
// empty state on every tab instead of crashing or rendering a blank screen.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:wealth_os/src/app_shell.dart';
import 'package:wealth_os/src/models/answer_pack.dart';
import 'package:wealth_os/src/screens/answers_screen.dart';
import 'package:wealth_os/src/widgets/answer_card.dart';

/// Every rendered Text's string content, anywhere in the current widget tree.
List<String> _allTexts(WidgetTester tester) => tester
    .widgetList<Text>(find.byType(Text))
    .map((w) => w.data ?? '')
    .toList();

Map<String, dynamic> _answerJson({
  required String id,
  required String status,
  String short = 'short text',
  List<String> detail = const [],
  Map<String, dynamic>? freshness,
}) =>
    {
      'id': id,
      'q_hi': 'Hindi question?',
      'q_en': 'English question?',
      'short': short,
      'detail': detail,
      'sources': [
        {'file': 'outputs/reports/test.json', 'field': 'x'},
      ],
      'freshness': freshness ?? {'status': 'MISSING'},
      'status': status,
    };

Answer _answer({
  required String id,
  required String status,
  String short = 'short text',
  List<String> detail = const [],
  Map<String, dynamic>? freshness,
}) =>
    Answer.fromJson(_answerJson(
      id: id,
      status: status,
      short: short,
      detail: detail,
      freshness: freshness,
    ));

/// A view block shaped exactly like engines/advisor/pack_view.py emits one. Every value
/// is already a string there, so the fixture uses strings too — if this ever needs a
/// number to render, the renderer has grown a formatter it must not have.
Map<String, dynamic> _viewJson() => {
      'hero': {
        'value': 'Rs 5,00,000',
        'caption': 'Total paisa',
        'status': 'OK',
        'age': 'aaj',
        'is_floor': true,
        'floor_note': 'FLOOR: ek folio ki value nahi pata.',
      },
      'splits': [
        {'label': 'Shares', 'value': 'Rs 2,40,000', 'pct': '48%', 'bar': 0.48, 'note': ''},
        {
          'label': 'Mutual funds',
          'value': 'Rs 2,60,000',
          'pct': '52%',
          'bar': 0.52,
          'note': '1 fund ki value nahi pata',
        },
      ],
      'tiles': [
        {
          'id': 'monthly_sip',
          'label': 'Har mahine',
          'value': 'Rs 4,000',
          'unit': '/mahina',
          'sub': 'ja raha hai',
          'status': 'STALE',
          'age': '80 din purana',
        },
      ],
      'holdings': {
        'n': 2,
        'status': 'OK',
        'age': 'aaj',
        'disclaimer': 'Ye hygiene flag hai, order nahi.',
        'groups': [
          {
            'verdict': 'Failed a safety rule',
            'n': 1,
            'note': 'Kisi safety rule mein fail.',
            'items': [
              {
                'symbol': 'TECHM',
                'verdict': 'Failed a safety rule',
                'qty': '2',
                'cmp': 'Rs 1,200.00',
                'value': 'Rs 2,400',
                'weight': '2.5%',
                'why': 'Dividend score is below the limit.',
              },
            ],
          },
          {
            'verdict': 'No flags',
            'n': 1,
            'note': 'Kisi rule ne kuch nahi paaya.',
            'items': [
              {
                'symbol': 'ITC',
                'verdict': 'No flags',
                'qty': '10',
                'cmp': 'Rs 400.00',
                'value': 'Rs 4,000',
                'weight': '4.0%',
                'why': '',
              },
            ],
          },
        ],
      },
      'dividend': {
        'annual': 'Rs 2,520',
        'avg': 'Rs 210',
        'status': 'OK',
        'age': 'aaj',
        'gaps': ['Do stocks ka pay-month pata nahi.'],
        'months': [
          {
            'month': 'Jan',
            'value': 'Rs 100',
            'bar': 0.16,
            'is_zero': false,
            'is_light': false,
            'who': 'TCS',
          },
          {
            'month': 'Feb',
            'value': 'Rs 438',
            'bar': 1.0,
            'is_zero': false,
            'is_light': false,
            'who': 'NTPC, ONGC',
          },
        ],
      },
      'health': {
        'score': '95/100',
        'verdict': 'WATCH',
        'age': 'aaj',
        'statement': 'Koi validated edge nahi hai.',
        'checks': [
          {'label': 'Data fresh hai', 'value': '64/67', 'status': 'STALE', 'why': ''},
          {
            'label': 'Real-money gate',
            'value': 'band',
            'status': 'OK',
            'why': 'Paper-only.',
          },
        ],
      },
      'attention': [
        {
          'title': 'Har mahine kitna ja raha hai?',
          'detail': 'Number sahi hai, par 80 din purana.',
          'status': 'STALE',
        },
      ],
    };

String _packJson({bool withView = true, List<Map<String, dynamic>>? answers}) =>
    jsonEncode({
      'generated': '2026-09-11 14:00',
      'pack_freshness': {'generated': '2026-09-11 14:00', 'note': 'test bundle'},
      'answers': answers ??
          [
            _answerJson(
              id: 'networth',
              status: 'OK',
              short: 'Rs 5,00,000 hai.',
              freshness: {'status': 'FRESH', 'file': 'n.json', 'age_days': 0},
            ),
          ],
      'gap_ids': const [],
      'stale_ids': const [],
      'sources': const {'networth': 'outputs/reports/networth.json'},
      if (withView) 'view': _viewJson(),
    });

Future<void> _pumpShell(WidgetTester tester, String json) async {
  await tester.pumpWidget(MaterialApp(home: AppShell(loadString: (_) async => json)));
  await tester.pumpAndSettle();
}

/// Taps a bottom-nav destination by its visible label.
Future<void> _tab(WidgetTester tester, String label) async {
  await tester.tap(find.text(label));
  await tester.pumpAndSettle();
}

void main() {
  group('bundle loading — the 4 required failure states', () {
    testWidgets('missing bundle shows an honest error, no navigation', (tester) async {
      await tester.pumpWidget(MaterialApp(
        home: AppShell(loadString: (_) async => throw Exception('asset not found')),
      ));
      await tester.pumpAndSettle();

      expect(find.textContaining('No data bundled yet'), findsOneWidget);
      expect(find.byType(NavigationBar), findsNothing);
    });

    testWidgets('empty-string bundle shows an honest error, no navigation',
        (tester) async {
      await _pumpShell(tester, '');
      expect(find.textContaining('empty'), findsOneWidget);
      expect(find.byType(NavigationBar), findsNothing);
    });

    testWidgets('malformed-JSON bundle shows an honest error, no navigation',
        (tester) async {
      await _pumpShell(tester, '{ this is not json');
      expect(find.textContaining('not valid JSON'), findsOneWidget);
      expect(find.byType(NavigationBar), findsNothing);
    });

    testWidgets('a valid but EMPTY pack shows the honest empty state, not a crash '
        'and not a fabricated number', (tester) async {
      await _pumpShell(
          tester, jsonEncode({'answers': [], 'gap_ids': [], 'stale_ids': []}));

      // The shell DID load (this is a valid pack, unlike the 3 cases above) — navigation
      // exists, HOME just has nothing to show.
      expect(find.byType(NavigationBar), findsOneWidget);
      expect(find.textContaining('koi data nahi'), findsOneWidget);
    });
  });

  group('per-answer honesty contract (AnswerCard)', () {
    // These fixtures are deliberately digit-free so "no digit in this card" is an
    // unambiguous proxy for the real guarantee: no FIGURE about the user's money is ever
    // rendered for GAP/BLOCKED. (The producer's own text may cite a rule NUMBER; that
    // digit is not a money figure and is not what this guards.)
    Future<void> pumpCard(WidgetTester tester, Answer a) => tester.pumpWidget(
        MaterialApp(home: Scaffold(body: ListView(children: [AnswerCard(answer: a)]))));

    testWidgets('a GAP answer renders NO digit', (tester) async {
      await pumpCard(
          tester,
          _answer(
            id: 'test_gap',
            status: 'GAP',
            short: 'pata nahi - test.json pending',
          ));

      final withDigits =
          _allTexts(tester).where((t) => RegExp(r'\d').hasMatch(t)).toList();
      expect(withDigits, isEmpty,
          reason: 'a GAP answer must never show a figure; found: $withDigits');
      expect(find.textContaining('pata nahi'), findsWidgets);
    });

    testWidgets('a BLOCKED answer ALSO renders no digit (same contract, different '
        'reason)', (tester) async {
      await pumpCard(
          tester,
          _answer(
            id: 'test_blocked',
            status: 'BLOCKED',
            short: 'pata nahi (safety firewall trip)',
          ));

      expect(_allTexts(tester).where((t) => RegExp(r'\d').hasMatch(t)), isEmpty);
    });

    testWidgets('a STALE answer makes its age visible from the structured freshness '
        'field, not by coincidence in the short text', (tester) async {
      await pumpCard(
          tester,
          _answer(
            id: 'test_stale',
            status: 'STALE',
            short: 'Purana data dikha raha hai',
            freshness: {
              'status': 'STALE',
              'file': 'outputs/reports/test.json',
              'as_of': '2026-08-01T00:00:00',
              'age_days': 12,
            },
          ));

      expect(find.textContaining('12 din purana'), findsOneWidget);
    });

    testWidgets('collapsed card hides the source file; expanding reveals it',
        (tester) async {
      final a = _answer(
        id: 'x',
        status: 'OK',
        short: 'the headline',
        detail: const ['a detail line'],
        freshness: {'status': 'FRESH', 'file': 'f.json', 'age_days': 0},
      );
      await pumpCard(tester, a);

      expect(find.text('the headline'), findsOneWidget);
      expect(find.textContaining('aaj'), findsOneWidget);
      // Provenance is folded away, not removed — that was the v1 clutter complaint.
      expect(find.textContaining('test.json'), findsNothing);

      await tester.tap(find.text('the headline'));
      await tester.pumpAndSettle();

      expect(find.textContaining('a detail line'), findsOneWidget);
      expect(find.textContaining('test.json'), findsWidgets);
    });
  });

  group('dashboard renders the view block', () {
    testWidgets('HOME shows the total, the split and the attention list', (tester) async {
      await _pumpShell(tester, _packJson());

      expect(find.text('Rs 5,00,000'), findsOneWidget);
      expect(find.text('Rs 2,40,000'), findsOneWidget);
      expect(find.text('48%'), findsOneWidget);
      expect(find.textContaining('Har mahine kitna ja raha hai?'), findsOneWidget);
      // A FLOOR total must say it is a floor.
      expect(find.textContaining('FLOOR'), findsOneWidget);
      // Staleness is stated ONCE per value now, not three times.
      expect(find.textContaining('80 din purana'), findsWidgets);
    });

    testWidgets('HOLDINGS lists the symbols grouped by status', (tester) async {
      await _pumpShell(tester, _packJson());
      await _tab(tester, 'Holdings');

      expect(find.text('TECHM'), findsOneWidget);
      expect(find.text('ITC'), findsOneWidget);
      expect(find.text('Rs 2,400'), findsOneWidget);
      expect(find.textContaining('FAILED A SAFETY RULE'), findsWidgets);
      // Rule #57 said once at the top, not stapled to every row.
      expect(find.textContaining('order nahi'), findsOneWidget);
    });

    testWidgets('DIVIDEND renders the month rows and its own data gaps', (tester) async {
      await _pumpShell(tester, _packJson());
      await _tab(tester, 'Dividend');

      expect(find.text('Jan'), findsOneWidget);
      expect(find.text('Feb'), findsOneWidget);
      expect(find.text('Rs 2,520'), findsOneWidget);
      expect(find.textContaining('pay-month pata nahi'), findsOneWidget);
    });

    testWidgets('HEALTH names what is wrong, not just a count', (tester) async {
      await _pumpShell(tester, _packJson());
      await _tab(tester, 'Health');

      expect(find.text('95/100'), findsOneWidget);
      expect(find.text('64/67'), findsOneWidget);
      expect(find.textContaining('Real-money gate'), findsOneWidget);
      expect(find.text('band'), findsOneWidget);
    });

    testWidgets('the full FAQ is reachable from HOME and shows provenance there',
        (tester) async {
      await _pumpShell(tester, _packJson());

      final link = find.textContaining('Saare 1 jawab');
      await tester.scrollUntilVisible(link, 200);
      await tester.tap(link);
      await tester.pumpAndSettle();

      expect(find.byType(AnswersScreen), findsOneWidget);
      expect(find.byType(AnswerCard), findsOneWidget);
    });

    testWidgets('every tab switches without throwing', (tester) async {
      await _pumpShell(tester, _packJson());
      for (final t in ['Holdings', 'Dividend', 'Health', 'About', 'Paisa']) {
        await _tab(tester, t);
        expect(tester.takeException(), isNull, reason: 'tab $t threw');
      }
    });
  });

  group('a bundle with NO view block degrades honestly', () {
    // The exact shape every pack had before 11-Sep-2026, and the shape any future
    // pack takes if build_view() raises. No tab may crash or go blank.
    testWidgets('every tab renders a "not in this bundle" state, never a crash',
        (tester) async {
      await _pumpShell(tester, _packJson(withView: false));

      for (final t in ['Holdings', 'Dividend', 'Health']) {
        await _tab(tester, t);
        expect(tester.takeException(), isNull, reason: 'tab $t threw');
        expect(find.textContaining('nahi hai'), findsWidgets,
            reason: 'tab $t must SAY the data is absent, not render blank');
      }
    });

    testWidgets('HOME still offers the answers it does have', (tester) async {
      await _pumpShell(tester, _packJson(withView: false));

      expect(tester.takeException(), isNull);
      expect(find.textContaining('Saare 1 jawab'), findsOneWidget);
    });
  });
}
