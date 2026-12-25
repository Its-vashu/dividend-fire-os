import 'package:flutter/material.dart';
import '../models/answer_pack.dart';
import '../theme/app_theme.dart';
import 'ui.dart';

/// One answer, expandable.
///
/// v1 rendered every answer at full height with its source-file chips always visible, so
/// a screen of twelve answers was a wall of `outputs/reports/*.json` — developer detail
/// where a reader wanted a number. Collapsed it is now question + one-line answer; the
/// detail bullets and the exact file+field each number came from are one tap away.
///
/// Provenance is never REMOVED, only folded: "which file said this" is the whole reason
/// this app can be trusted (Rules #29/#67).
class AnswerCard extends StatefulWidget {
  final Answer answer;

  const AnswerCard({super.key, required this.answer});

  @override
  State<AnswerCard> createState() => _AnswerCardState();
}

class _AnswerCardState extends State<AnswerCard> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    final a = widget.answer;
    final age = _ageLabel(a.freshness.ageDays);

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: () => setState(() => _open = !_open),
          child: Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Text(
                        a.questionHi,
                        style: const TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.w700,
                            color: Tone.strong),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Icon(_open ? Icons.expand_less : Icons.expand_more,
                        size: 20, color: Tone.muted),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  a.short,
                  style: const TextStyle(fontSize: 14, color: Tone.body, height: 1.4),
                ),
                const SizedBox(height: 10),
                Age(status: a.status, age: age),
                if (_open) ...[
                  if (a.detail.isNotEmpty) ...[
                    const SizedBox(height: 14),
                    for (final d in a.detail)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Padding(
                              padding: EdgeInsets.only(top: 6, right: 8),
                              child: SizedBox(
                                width: 4,
                                height: 4,
                                child: DecoratedBox(
                                  decoration: BoxDecoration(
                                      color: Tone.muted, shape: BoxShape.circle),
                                ),
                              ),
                            ),
                            Expanded(
                              child: Text(d,
                                  style: const TextStyle(
                                      fontSize: 13, color: Tone.body, height: 1.4)),
                            ),
                          ],
                        ),
                      ),
                  ],
                  const SizedBox(height: 12),
                  const Divider(height: 1),
                  const SizedBox(height: 10),
                  const Text('KAHAN SE',
                      style: TextStyle(
                          fontSize: 10,
                          letterSpacing: 0.8,
                          fontWeight: FontWeight.w700,
                          color: Tone.muted)),
                  const SizedBox(height: 6),
                  for (final s in a.sources)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 3),
                      child: Text(s.display,
                          style: const TextStyle(
                              fontSize: 11, color: Tone.muted, height: 1.4)),
                    ),
                  if (a.freshness.asOf != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text('as_of ${a.freshness.asOf}',
                          style: const TextStyle(fontSize: 11, color: Tone.muted)),
                    ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Mirrors `_age_label` in engines/advisor/pack_view.py. The pack's own `view` block
/// carries this string already for everything on the dashboards; the flat answers list
/// predates it, so the FAQ derives the same words from `age_days` here. Word choice only
/// — never a money value.
String _ageLabel(int? days) {
  if (days == null) return '';
  if (days <= 0) return 'aaj';
  if (days == 1) return 'kal';
  return '$days din purana';
}
