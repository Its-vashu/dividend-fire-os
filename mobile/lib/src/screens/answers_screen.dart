import 'package:flutter/material.dart';
import '../models/answer_pack.dart';
import '../theme/app_theme.dart';
import '../widgets/answer_card.dart';
import '../widgets/ui.dart';

/// SAARE JAWAB — the full pre-rendered FAQ, reached from Home.
///
/// This used to BE the home screen, which is why v1 read like a debug log. The content
/// was never the problem: twelve genuinely useful answers, each with its provenance.
/// It just is not what you want to see when you open the app to check your money.
class AnswersScreen extends StatelessWidget {
  final AnswerPack pack;

  const AnswersScreen({super.key, required this.pack});

  @override
  Widget build(BuildContext context) {
    final stale = pack.answers.where((a) => a.isStale).length;

    return Scaffold(
      appBar: AppBar(title: const Text('Saare jawab')),
      body: pack.isEmpty
          ? const Nothing(
              'Is bundle mein koi jawab nahi hai.\n\n'
              'Uski jagah koi number banaya nahi ja raha.',
              icon: Icons.hourglass_empty,
            )
          : ListView(
              padding: screenPadding,
              children: [
                Padding(
                  padding: const EdgeInsets.only(bottom: 14),
                  child: Text(
                    stale == 0
                        ? '${pack.answers.length} jawab, sab fresh.'
                        : '${pack.answers.length} jawab — $stale purane hain '
                            '(number sahi hai, bas naya nahi).',
                    style: const TextStyle(fontSize: 13, color: Tone.muted),
                  ),
                ),
                for (final a in pack.answers) AnswerCard(answer: a),
                if (pack.packFreshness.generated != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 16),
                    child: Text(
                      'Bundle bana: ${pack.packFreshness.generated}',
                      style: const TextStyle(fontSize: 11, color: Tone.muted),
                    ),
                  ),
              ],
            ),
    );
  }
}
