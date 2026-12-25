import 'package:flutter/material.dart';
import '../models/answer_pack.dart';
import '../theme/app_theme.dart';
import '../widgets/answer_card.dart';
import '../widgets/ui.dart';

/// ABOUT — what this app is, what it refuses to do, and every file it reads.
///
/// "Is the system making money?" (edge_truth) lives here rather than on a numbers screen:
/// it is a question about the SYSTEM, not about the portfolio. The file list lives here
/// too — that provenance belongs on the honesty page, not stapled to every card on Home,
/// which is what made v1 read like a build log.
class AboutScreen extends StatelessWidget {
  final AnswerPack pack;

  const AboutScreen({super.key, required this.pack});

  @override
  Widget build(BuildContext context) {
    final edgeTruth = pack.byId('edge_truth');

    return ListView(
      padding: screenPadding,
      children: [
        Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Wealth OS',
                  style: Theme.of(context).textTheme.titleLarge?.copyWith(fontSize: 22)),
              const SizedBox(height: 10),
              const Text(
                'Ye app kuch ginta nahi. Har number laptop pe ban kar, is build ke andar '
                'bundle hokar aaya hai — phone sirf dikhata hai.',
                style: TextStyle(fontSize: 13.5, color: Tone.body, height: 1.5),
              ),
              const SizedBox(height: 14),
              const _Rule(
                icon: Icons.wifi_off,
                text: 'Internet nahi lagta. Data phone se kahin nahi jaata.',
              ),
              const _Rule(
                icon: Icons.block,
                text: 'Ye kabhi khud kuch nahi kharidta ya bechta. Faisla tumhara.',
              ),
              const _Rule(
                icon: Icons.visibility_outlined,
                text: 'Number purana ho to purana likha hota hai — chhupaya nahi jaata.',
              ),
              const _Rule(
                icon: Icons.help_outline,
                text: 'Pata nahi ho to "pata nahi" likha hota hai, zero nahi.',
              ),
            ],
          ),
        ),
        if (edgeTruth != null) ...[
          const SectionLabel('System paisa bana raha hai?'),
          AnswerCard(answer: edgeTruth),
        ],
        if (pack.packFreshness.generated != null) ...[
          const SectionLabel('Ye bundle'),
          Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Bana: ${pack.packFreshness.generated}',
                    style: const TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: Tone.strong)),
                if (pack.packFreshness.note != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(pack.packFreshness.note!,
                        style: const TextStyle(
                            fontSize: 12, color: Tone.muted, height: 1.45)),
                  ),
              ],
            ),
          ),
        ],
        if (pack.sourceFiles.isNotEmpty) ...[
          SectionLabel('Padhi gayi files · ${pack.sourceFiles.length}'),
          Panel(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
            child: Column(
              children: [
                for (final e in pack.sourceFiles.entries)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 7),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        SizedBox(
                          width: 112,
                          child: Text(e.key,
                              style: const TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                  color: Tone.body)),
                        ),
                        Expanded(
                          child: Text(e.value,
                              style: const TextStyle(
                                  fontSize: 11, color: Tone.muted, height: 1.35)),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        ],
        if (pack.note != null)
          Padding(
            padding: const EdgeInsets.only(top: 18),
            child: Text(pack.note!,
                style: const TextStyle(
                    fontSize: 11, color: Tone.muted, height: 1.45)),
          ),
      ],
    );
  }
}

class _Rule extends StatelessWidget {
  final IconData icon;
  final String text;

  const _Rule({required this.icon, required this.text});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 16, color: Tone.muted),
            const SizedBox(width: 10),
            Expanded(
              child: Text(text,
                  style: const TextStyle(
                      fontSize: 13, color: Tone.body, height: 1.4)),
            ),
          ],
        ),
      );
}
