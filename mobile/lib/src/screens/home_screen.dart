import 'package:flutter/material.dart';
import '../models/answer_pack.dart';
import '../models/pack_view.dart';
import '../theme/app_theme.dart';
import '../widgets/ui.dart';
import 'answers_screen.dart';

/// HOME — the one screen that answers "mera paisa kitna hai, aur kya dekhna chahiye".
///
/// v1 put the whole twelve-answer FAQ here, so the net worth was a sentence buried in
/// paragraph three and every card shouted STALE. Now: the total is the largest thing on
/// the screen, the split is a bar you can read in a second, only genuinely-off rows get
/// called out, and the full FAQ is one tap away instead of in the way.
class HomeScreen extends StatelessWidget {
  final AnswerPack pack;

  const HomeScreen({super.key, required this.pack});

  @override
  Widget build(BuildContext context) {
    final v = pack.view;

    if (v.error != null) {
      return Nothing('Numbers ka layout nahi ban paya:\n${v.error}',
          icon: Icons.error_outline);
    }
    if (pack.isEmpty && v.isEmpty) {
      return const Nothing(
        'Is bundle mein koi data nahi hai.\n\n'
        'Ya to answer_pack.py kabhi chala hi nahi, ya bundle khaali bheja gaya. '
        'Uski jagah koi number banaya nahi ja raha.',
        icon: Icons.hourglass_empty,
      );
    }

    return ListView(
      padding: screenPadding,
      children: [
        _Hero(hero: v.hero, splits: v.splits),
        if (v.attention.isNotEmpty) ...[
          const SectionLabel('Dhyan dene layak'),
          Panel(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            child: Column(
              children: [
                for (var i = 0; i < v.attention.length; i++) ...[
                  if (i > 0) const Divider(height: 1),
                  _AttentionRow(item: v.attention[i]),
                ],
              ],
            ),
          ),
        ],
        if (v.tiles.isNotEmpty) ...[
          const SectionLabel('Numbers'),
          _TileGrid(tiles: v.tiles),
        ],
        const SizedBox(height: 20),
        _AnswersLink(pack: pack),
      ],
    );
  }
}

/// The total, and what it is made of. One number big, one bar, three rows.
class _Hero extends StatelessWidget {
  final HeroStat hero;
  final List<Sleeve> splits;

  const _Hero({required this.hero, required this.splits});

  @override
  Widget build(BuildContext context) {
    return Panel(
      padding: const EdgeInsets.fromLTRB(18, 18, 18, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(hero.caption.isEmpty ? 'Total paisa' : hero.caption,
                    style: const TextStyle(
                        fontSize: 13,
                        color: Tone.muted,
                        fontWeight: FontWeight.w600)),
              ),
              Age(status: hero.status, age: hero.age),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            hero.hasValue ? hero.value : 'pata nahi',
            style: Theme.of(context).textTheme.displaySmall,
          ),
          if (splits.isNotEmpty) ...[
            const SizedBox(height: 18),
            _SplitBar(splits: splits),
            const SizedBox(height: 14),
            for (final s in splits) _SplitRow(split: s),
          ],
          // A FLOOR total is not the same claim as a total. Saying which one this is
          // matters more than the digits (Rule #30).
          if (hero.isFloor && hero.floorNote.isNotEmpty)
            Note(hero.floorNote, icon: Icons.trending_up, colour: Trust.stale),
        ],
      ),
    );
  }
}

/// One stacked bar. The widths are `bar` fractions computed in Python — this widget does
/// not divide anything.
class _SplitBar extends StatelessWidget {
  final List<Sleeve> splits;

  const _SplitBar({required this.splits});

  static const _shades = [
    Color(0xFF0F766E),
    Color(0xFF5EAAA3),
    Color(0xFFBFDBD7),
  ];

  @override
  Widget build(BuildContext context) {
    final segments = <Widget>[];
    for (var i = 0; i < splits.length; i++) {
      final flex = (splits[i].bar * 1000).round();
      if (flex <= 0) continue;
      segments.add(Expanded(
        flex: flex,
        child: Container(color: _shades[i % _shades.length]),
      ));
    }
    if (segments.isEmpty) return const SizedBox.shrink();
    return ClipRRect(
      borderRadius: BorderRadius.circular(5),
      child: SizedBox(height: 10, child: Row(children: segments)),
    );
  }
}

class _SplitRow extends StatelessWidget {
  final Sleeve split;

  const _SplitRow({required this.split});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(split.label,
                    style: const TextStyle(fontSize: 14, color: Tone.body)),
              ),
              Text(split.value,
                  style: const TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      color: Tone.strong,
                      fontFeatures: [FontFeature.tabularFigures()])),
              const SizedBox(width: 12),
              SizedBox(
                width: 36,
                child: Text(split.pct,
                    textAlign: TextAlign.right,
                    style: const TextStyle(fontSize: 13, color: Tone.muted)),
              ),
            ],
          ),
          if (split.note.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(split.note,
                  style: const TextStyle(fontSize: 11, color: Trust.stale)),
            ),
        ],
      ),
    );
  }
}

class _AttentionRow extends StatelessWidget {
  final AttentionItem item;

  const _AttentionRow({required this.item});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 5),
            child: Container(
              width: 7,
              height: 7,
              decoration: BoxDecoration(
                color: Trust.forStatus(item.status),
                shape: BoxShape.circle,
              ),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(item.title,
                    style: const TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        color: Tone.strong)),
                if (item.detail.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Text(item.detail,
                        style: const TextStyle(
                            fontSize: 12.5, color: Tone.body, height: 1.35)),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _TileGrid extends StatelessWidget {
  final List<Tile> tiles;

  const _TileGrid({required this.tiles});

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, c) {
      const gap = 12.0;
      final w = (c.maxWidth - gap) / 2;
      return Wrap(
        spacing: gap,
        runSpacing: gap,
        children: [
          for (final t in tiles) SizedBox(width: w, child: _TileCard(tile: t)),
        ],
      );
    });
  }
}

class _TileCard extends StatelessWidget {
  final Tile tile;

  const _TileCard({required this.tile});

  @override
  Widget build(BuildContext context) {
    return Panel(
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(tile.label,
              style: const TextStyle(
                  fontSize: 12, color: Tone.muted, fontWeight: FontWeight.w600)),
          const SizedBox(height: 6),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.baseline,
              textBaseline: TextBaseline.alphabetic,
              children: [
                Text(tile.value,
                    style: const TextStyle(
                        fontSize: 22,
                        fontWeight: FontWeight.w700,
                        color: Tone.strong,
                        fontFeatures: [FontFeature.tabularFigures()])),
                if (tile.unit.isNotEmpty) ...[
                  const SizedBox(width: 3),
                  Text(tile.unit,
                      style: const TextStyle(fontSize: 12, color: Tone.muted)),
                ],
              ],
            ),
          ),
          if (tile.sub.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(tile.sub,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 11, color: Tone.muted)),
            ),
          const SizedBox(height: 8),
          Age(status: tile.status, age: tile.age),
        ],
      ),
    );
  }
}

/// The old front page, demoted to where it belongs: available, not in the way.
class _AnswersLink extends StatelessWidget {
  final AnswerPack pack;

  const _AnswersLink({required this.pack});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: () => Navigator.of(context).push(
          MaterialPageRoute(builder: (_) => AnswersScreen(pack: pack)),
        ),
        child: Panel(
          child: Row(
            children: [
              const Icon(Icons.list_alt_outlined, size: 20, color: Tone.muted),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Saare ${pack.answers.length} jawab',
                        style: const TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.w600,
                            color: Tone.strong)),
                    const Text('Poora detail + har number kahan se aaya',
                        style: TextStyle(fontSize: 12, color: Tone.muted)),
                  ],
                ),
              ),
              const Icon(Icons.chevron_right, color: Tone.muted),
            ],
          ),
        ),
      ),
    );
  }
}
