import 'package:flutter/material.dart';
import '../models/answer_pack.dart';
import '../models/pack_view.dart';
import '../theme/app_theme.dart';
import '../widgets/ui.dart';

/// DIVIDEND — the twelve months, as an actual calendar.
///
/// v1 said a real 12-month grid "is future work once the pack carries the full month
/// list". It already did: dividend_salary_calendar.json has all twelve months with their
/// contributing symbols. Only the bundle was not passing them through.
///
/// The bars are `bar` fractions from Python — this screen divides nothing.
class DividendCalendarScreen extends StatelessWidget {
  final AnswerPack pack;

  const DividendCalendarScreen({super.key, required this.pack});

  @override
  Widget build(BuildContext context) {
    final d = pack.view.dividend;

    if (d.months.isEmpty) {
      return const Nothing(
        'Dividend calendar is bundle mein nahi hai.\n\n'
        'Ye dividend_salary_calendar.json se banta hai — wo padha nahi gaya.',
        icon: Icons.calendar_month_outlined,
      );
    }

    return ListView(
      padding: screenPadding,
      children: [
        Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('Saal bhar mein',
                            style: TextStyle(
                                fontSize: 13,
                                color: Tone.muted,
                                fontWeight: FontWeight.w600)),
                        const SizedBox(height: 4),
                        Text(d.annual,
                            style: Theme.of(context).textTheme.titleLarge?.copyWith(
                                fontSize: 28)),
                      ],
                    ),
                  ),
                  Age(status: d.status, age: d.age),
                ],
              ),
              const SizedBox(height: 8),
              Text('Average ${d.avg}/mahina — lekin har mahina barabar nahi aata.',
                  style: const TextStyle(fontSize: 12.5, color: Tone.body)),
            ],
          ),
        ),
        const SectionLabel('Mahine ke hisaab se'),
        Panel(
          padding: const EdgeInsets.fromLTRB(14, 6, 14, 10),
          child: Column(
            children: [for (final m in d.months) _MonthRowTile(row: m)],
          ),
        ),
        // Where the calendar itself knows it is incomplete, say so here rather than
        // letting a short bar read as "that month pays little" (Rule #30).
        for (final g in d.gaps) Note(g, icon: Icons.help_outline),
      ],
    );
  }
}

class _MonthRowTile extends StatelessWidget {
  final MonthRow row;

  const _MonthRowTile({required this.row});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 7),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              SizedBox(
                width: 34,
                child: Text(row.month,
                    style: TextStyle(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                        color: row.isZero ? Tone.muted : Tone.body)),
              ),
              Expanded(
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(4),
                  child: SizedBox(
                    height: 8,
                    child: Row(
                      children: [
                        Expanded(
                          flex: (row.bar * 1000).round().clamp(0, 1000),
                          child: Container(
                            color: row.isLight
                                ? const Color(0xFFBFDBD7)
                                : const Color(0xFF0F766E),
                          ),
                        ),
                        Expanded(
                          flex: (1000 - (row.bar * 1000).round()).clamp(0, 1000),
                          child: Container(color: const Color(0xFFEFF1F0)),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 12),
              SizedBox(
                width: 62,
                child: Text(row.value,
                    textAlign: TextAlign.right,
                    style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: row.isZero ? Tone.muted : Tone.strong,
                        fontFeatures: const [FontFeature.tabularFigures()])),
              ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.only(left: 34, top: 3),
            child: Text(row.who,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 11, color: Tone.muted)),
          ),
        ],
      ),
    );
  }
}
