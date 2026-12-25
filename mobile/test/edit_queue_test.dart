// Tests for the holdings-EDIT QUEUE.
//
// Three things are locked here, in order of how much they matter:
//   1. An invalid entry is rejected at the form-validation layer with a clear message —
//      it never reaches the queue file at all.
//   2. The queue round-trips through JSON exactly, and the store's add/remove/clear are
//      real file-shaped operations (proven against an in-memory fake, so no real device
//      storage is needed to run this suite).
//   3. THE ONE THAT MATTERS MOST: a pending edit renders as pending on the Holdings
//      screen and is NEVER folded into the totals above it — those numbers come from the
//      laptop's own engines and a queued-but-unapplied edit must not silently change what
//      they say (Rule #66/#67).
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:wealth_os/src/data/edit_queue_store.dart';
import 'package:wealth_os/src/models/answer_pack.dart';
import 'package:wealth_os/src/models/edit_queue.dart';
import 'package:wealth_os/src/models/pack_view.dart';
import 'package:wealth_os/src/screens/holdings_screen.dart';

/// An in-memory stand-in for device storage — no real file I/O, no path_provider
/// platform channel, so this runs in plain `flutter test` with nothing mocked out.
EditQueueStore fakeStore({String? initial}) {
  String? stored = initial;
  return EditQueueStore(
    resolveDir: () async => '/fake/device/path',
    read: (path) async => stored,
    write: (path, contents) async => stored = contents,
  );
}

AnswerPack packWithHoldings({int holdingCount = 2}) {
  final items = List.generate(
      holdingCount,
      (i) => {
            'symbol': 'SYM$i',
            'verdict': 'No flags',
            'qty': '${i + 1}',
            'cmp': 'Rs 100',
            'value': 'Rs ${(i + 1) * 100}',
            'weight': '10%',
            'why': '',
          });
  return AnswerPack(
    answers: const [],
    gapIds: const [],
    staleIds: const [],
    view: PackView.fromJson({
      'holdings': {
        'n': holdingCount,
        'status': 'OK',
        'age': 'aaj',
        'disclaimer': 'Broker ki qty (Rule #66).',
        'groups': [
          {'verdict': 'No flags', 'note': '', 'n': holdingCount, 'items': items},
        ],
      },
    }),
  );
}

void main() {
  group('EditEntry.build — validation', () {
    test('rejects an empty symbol', () {
      expect(
        () => EditEntry.build(op: EditOp.add, symbol: '', qtyText: '5', buyAvgText: '10', reason: 'x'),
        throwsA(isA<EditEntryError>()),
      );
    });

    test('rejects a non-positive qty on add', () {
      expect(
        () => EditEntry.build(
            op: EditOp.add, symbol: 'RECLTD', qtyText: '0', buyAvgText: '10', reason: 'x'),
        throwsA(isA<EditEntryError>()),
      );
      expect(
        () => EditEntry.build(
            op: EditOp.add, symbol: 'RECLTD', qtyText: 'abc', buyAvgText: '10', reason: 'x'),
        throwsA(isA<EditEntryError>()),
      );
    });

    test('rejects a negative buy_avg', () {
      expect(
        () => EditEntry.build(
            op: EditOp.add, symbol: 'RECLTD', qtyText: '5', buyAvgText: '-1', reason: 'x'),
        throwsA(isA<EditEntryError>()),
      );
    });

    test('accepts buy_avg of exactly 0 (bonus/free shares)', () {
      final e = EditEntry.build(
          op: EditOp.add, symbol: 'RECLTD', qtyText: '5', buyAvgText: '0', reason: 'bonus issue');
      expect(e.buyAvg, 0.0);
    });

    test('rejects an empty reason', () {
      expect(
        () => EditEntry.build(op: EditOp.delete, symbol: 'RECLTD', reason: ''),
        throwsA(isA<EditEntryError>()),
      );
    });

    test('rejects a malformed buy_date', () {
      expect(
        () => EditEntry.build(
          op: EditOp.add,
          symbol: 'RECLTD',
          qtyText: '5',
          buyAvgText: '10',
          buyDate: '21-05-2026',
          reason: 'x',
        ),
        throwsA(isA<EditEntryError>()),
      );
    });

    test('delete needs no qty/buy_avg at all', () {
      final e = EditEntry.build(op: EditOp.delete, symbol: 'recltd', reason: 'sold everything');
      expect(e.qty, isNull);
      expect(e.buyAvg, isNull);
      expect(e.symbol, 'RECLTD'); // normalised uppercase
    });

    test('a valid update carries an optional broker through untouched', () {
      final e = EditEntry.build(
        op: EditOp.update,
        symbol: 'recltd',
        broker: ' Groww ',
        qtyText: '15',
        buyAvgText: '340',
        reason: 'galat qty daali thi',
      );
      expect(e.broker, 'Groww');
      expect(e.qty, 15);
      expect(e.buyAvg, 340.0);
    });
  });

  group('EditQueue JSON round-trip', () {
    test('toJson -> fromJson preserves every field', () {
      final e = EditEntry.build(
        op: EditOp.add,
        symbol: 'RECLTD',
        broker: 'Paytm',
        qtyText: '8',
        buyAvgText: '325.50',
        buyDate: '2026-02-10',
        reason: 'naya buy',
      );
      final q = EditQueue.empty.withAdded(e);
      final decoded = jsonDecode(jsonEncode(q.toJson())) as Map<String, dynamic>;
      final back = EditQueue.fromJson(decoded);
      expect(back.entries.length, 1);
      final r = back.entries.single;
      expect(r.op, EditOp.add);
      expect(r.symbol, 'RECLTD');
      expect(r.broker, 'Paytm');
      expect(r.qty, 8);
      expect(r.buyAvg, 325.5);
      expect(r.buyDate, '2026-02-10');
      expect(r.reason, 'naya buy');
    });

    test('a genuinely corrupt file loads as an empty queue, never throws', () async {
      final store = fakeStore(initial: '{ not json');
      final q = await store.load();
      expect(q.isEmpty, true);
    });

    test('a missing file loads as an empty queue', () async {
      final store = fakeStore(initial: null);
      final q = await store.load();
      expect(q.isEmpty, true);
    });
  });

  group('EditQueueStore — add / remove / clear', () {
    test('add persists and is visible on the next load', () async {
      final store = fakeStore();
      final e = EditEntry.build(
          op: EditOp.add, symbol: 'ITC', qtyText: '10', buyAvgText: '400', reason: 'naya buy');
      await store.add(e);
      final reloaded = await store.load();
      expect(reloaded.entries.length, 1);
      expect(reloaded.entries.single.symbol, 'ITC');
    });

    test('remove drops exactly the matching entry, keeps the rest', () async {
      final store = fakeStore();
      final a = EditEntry.build(
          op: EditOp.add, symbol: 'ITC', qtyText: '10', buyAvgText: '400', reason: 'x');
      final b = EditEntry.build(op: EditOp.delete, symbol: 'HDFCBANK', reason: 'y');
      await store.add(a);
      final afterB = await store.add(b);
      final target = afterB.entries.firstWhere((e) => e.symbol == 'ITC');
      await store.remove(target.localId);
      final left = await store.load();
      expect(left.entries.length, 1);
      expect(left.entries.single.symbol, 'HDFCBANK');
    });

    test('clear empties the queue', () async {
      final store = fakeStore();
      await store.add(EditEntry.build(
          op: EditOp.add, symbol: 'ITC', qtyText: '10', buyAvgText: '400', reason: 'x'));
      await store.clear();
      final q = await store.load();
      expect(q.isEmpty, true);
    });

    test('filePath names the file under the resolved device directory', () async {
      final store = fakeStore();
      expect(await store.filePath(), '/fake/device/path/wealth_os_edit_queue.json');
    });
  });

  group('HoldingsScreen — pending edits render but NEVER change the totals', () {
    testWidgets('with an empty queue, the header shows the bundle count and no pending panel',
        (tester) async {
      final pack = packWithHoldings(holdingCount: 2);
      await tester.pumpWidget(MaterialApp(
        home: HoldingsScreen(pack: pack, store: fakeStore()),
      ));
      await tester.pumpAndSettle();

      expect(find.text('2 holdings'), findsOneWidget);
      // EditQueuePanel is always in the tree (it renders SizedBox.shrink() when empty) —
      // the real assertion is that it produces no visible "pending" text, not that the
      // widget type itself is absent.
      expect(find.textContaining('PENDING EDITS'), findsNothing);
    });

    testWidgets(
        'queuing a NEW holding (add) leaves "2 holdings" exactly as the bundle says, '
        'and shows the entry marked pending', (tester) async {
      final pack = packWithHoldings(holdingCount: 2);
      final store = fakeStore();
      await store.add(EditEntry.build(
        op: EditOp.add,
        symbol: 'NEWSTOCK',
        qtyText: '50',
        buyAvgText: '120',
        reason: 'naya buy kiya Groww pe',
      ));

      await tester.pumpWidget(MaterialApp(
        home: HoldingsScreen(pack: pack, store: store),
      ));
      await tester.pumpAndSettle();

      // The bundle's own count is UNCHANGED — the pending add is not folded in.
      expect(find.text('2 holdings'), findsOneWidget);
      expect(find.textContaining('3 holdings'), findsNothing);

      // But the pending edit itself is visible, marked as not yet applied.
      // (SectionLabel upper-cases its text, hence "PENDING EDITS", not "Pending edits".)
      expect(find.textContaining('PENDING EDITS · 1'), findsOneWidget);
      expect(find.textContaining('NEWSTOCK'), findsWidgets);
      expect(find.textContaining('naya buy kiya Groww pe'), findsOneWidget);
      expect(find.textContaining('Abhi laptop pe apply NAHI hua'), findsOneWidget);
    });

    testWidgets('removing a pending entry from the panel clears it and hides the panel',
        (tester) async {
      final pack = packWithHoldings(holdingCount: 1);
      final store = fakeStore();
      await store.add(
          EditEntry.build(op: EditOp.delete, symbol: 'SYM0', reason: 'sold on Groww'));

      await tester.pumpWidget(MaterialApp(home: HoldingsScreen(pack: pack, store: store)));
      await tester.pumpAndSettle();
      expect(find.textContaining('PENDING EDITS · 1'), findsOneWidget);

      await tester.tap(find.byIcon(Icons.close));
      await tester.pumpAndSettle();

      expect(find.textContaining('PENDING EDITS'), findsNothing);
      final reloaded = await store.load();
      expect(reloaded.isEmpty, true);
    });

    testWidgets('a queued edit for a symbol NOT in the bundle still renders '
        '(the applier resolves it against the real file, not the bundle)', (tester) async {
      final pack = packWithHoldings(holdingCount: 1);
      final store = fakeStore();
      await store.add(EditEntry.build(
        op: EditOp.update,
        symbol: 'SOMETHINGELSE',
        qtyText: '4',
        buyAvgText: '10',
        reason: 'correction',
      ));

      await tester.pumpWidget(MaterialApp(home: HoldingsScreen(pack: pack, store: store)));
      await tester.pumpAndSettle();

      expect(find.textContaining('SOMETHINGELSE'), findsWidgets);
      expect(find.text('1 holdings'), findsOneWidget); // still the bundle's own number
    });
  });
}
