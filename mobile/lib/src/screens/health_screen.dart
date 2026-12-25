import 'package:flutter/material.dart';
import '../models/answer_pack.dart';
import '../models/pack_view.dart';
import '../theme/app_theme.dart';
import '../widgets/ui.dart';

/// HEALTH — is the data behind every other screen actually current?
///
/// The one number worth trusting in this app is "how much of this is fresh". Each failing
/// check NAMES what is wrong, because "3 stale" is not something you can act on and
/// "Nifty valuation context" is.
class HealthScreen extends StatelessWidget {
  final AnswerPack pack;

  const HealthScreen({super.key, required this.pack});

  @override
  Widget build(BuildContext context) {
    final h = pack.view.health;

    if (h.checks.isEmpty) {
      return const Nothing(
        'System health is bundle mein nahi hai.\n\n'
        'Ye outputs/reports/system_health.json se banti hai.',
        icon: Icons.favorite_outline,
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
                        const Text('System health',
                            style: TextStyle(
                                fontSize: 13,
                                color: Tone.muted,
                                fontWeight: FontWeight.w600)),
                        const SizedBox(height: 4),
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.baseline,
                          textBaseline: TextBaseline.alphabetic,
                          children: [
                            Text(h.score,
                                style: Theme.of(context)
                                    .textTheme
                                    .titleLarge
                                    ?.copyWith(fontSize: 28)),
                            const SizedBox(width: 8),
                            Text(h.verdict,
                                style: const TextStyle(
                                    fontSize: 13,
                                    fontWeight: FontWeight.w600,
                                    color: Tone.muted)),
                          ],
                        ),
                      ],
                    ),
                  ),
                  Age(status: 'OK', age: h.age),
                ],
              ),
            ],
          ),
        ),
        const SectionLabel('Checks'),
        Panel(
          padding: const EdgeInsets.symmetric(horizontal: 14),
          child: Column(
            children: [
              for (var i = 0; i < h.checks.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                _CheckRow(check: h.checks[i]),
              ],
            ],
          ),
        ),
        if (h.statement.isNotEmpty) ...[
          const SectionLabel('Seedhi baat'),
          Panel(
            child: Text(h.statement,
                style: const TextStyle(
                    fontSize: 13, color: Tone.body, height: 1.45)),
          ),
        ],
      ],
    );
  }
}

class _CheckRow extends StatelessWidget {
  final Check check;

  const _CheckRow({required this.check});

  @override
  Widget build(BuildContext context) {
    final stale = check.status == 'STALE';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 3),
            child: Icon(
              stale ? Icons.error_outline : Icons.check_circle_outline,
              size: 17,
              color: stale ? Trust.stale : Trust.ok,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(check.label,
                    style: const TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        color: Tone.strong)),
                if (check.why.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Text(check.why,
                        style: const TextStyle(
                            fontSize: 12, color: Tone.muted, height: 1.35)),
                  ),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Text(check.value,
              style: const TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                  color: Tone.body,
                  fontFeatures: [FontFeature.tabularFigures()])),
        ],
      ),
    );
  }
}
