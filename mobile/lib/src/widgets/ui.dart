import 'package:flutter/material.dart';
import '../theme/app_theme.dart';

/// Shared building blocks. Deliberately small and boring: each one places pre-formatted
/// strings and nothing else. No widget in this file formats a number, does arithmetic,
/// or decides what a value MEANS — that all happened in Python (Rules #23/#30/#67).

/// Freshness, said ONCE. v1 shouted it three times per card (an orange badge, a "STALE:"
/// prefix inside the sentence, and a footer line), so every row looked equally alarming
/// and the badge stopped carrying information. One quiet dot + one age string.
class Age extends StatelessWidget {
  final String status; // OK | STALE | GAP | BLOCKED | FLAG
  final String age; // 'aaj' | '6 din purana' | ''

  const Age({super.key, required this.status, required this.age});

  @override
  Widget build(BuildContext context) {
    if (age.isEmpty) return const SizedBox.shrink();
    final stale = status == 'STALE' || status == 'FLAG';
    final colour = stale ? Trust.stale : Tone.muted;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 6,
          height: 6,
          decoration: BoxDecoration(
            color: stale ? Trust.stale : Trust.ok,
            shape: BoxShape.circle,
          ),
        ),
        const SizedBox(width: 6),
        Flexible(
          child: Text(
            age,
            style: TextStyle(
              fontSize: 12,
              color: colour,
              fontWeight: stale ? FontWeight.w600 : FontWeight.w400,
            ),
          ),
        ),
      ],
    );
  }
}

/// A plain white panel. One radius, one border, no shadows — depth was pure noise on a
/// screen that is 90% numbers.
class Panel extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;

  const Panel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
  });

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: padding,
        decoration: BoxDecoration(
          color: Tone.card,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: Tone.line),
        ),
        child: child,
      );
}

/// Small uppercase section label — the only "chrome" the screens get.
class SectionLabel extends StatelessWidget {
  final String text;
  final Widget? trailing;

  const SectionLabel(this.text, {super.key, this.trailing});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 22, 4, 10),
        child: Row(
          children: [
            Expanded(
              child: Text(
                text.toUpperCase(),
                style: const TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0.8,
                  color: Tone.muted,
                ),
              ),
            ),
            ?trailing,
          ],
        ),
      );
}

/// A muted note — caveats, gaps, "value not known" lines. Always readable, never loud.
class Note extends StatelessWidget {
  final String text;
  final IconData icon;
  final Color? colour;

  const Note(this.text, {super.key, this.icon = Icons.info_outline, this.colour});

  @override
  Widget build(BuildContext context) {
    if (text.isEmpty) return const SizedBox.shrink();
    final c = colour ?? Tone.muted;
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 14, color: c),
          const SizedBox(width: 8),
          Expanded(
            child: Text(text, style: TextStyle(fontSize: 12, color: c, height: 1.35)),
          ),
        ],
      ),
    );
  }
}

/// Chip with the rule-check result of a holding, in the words the pack sends.
///
/// Every result has the SAME neutral slate style. A red chip would read as "sell this",
/// and the app gives no such advice.
class VerdictChip extends StatelessWidget {
  final String verdict;

  const VerdictChip(this.verdict, {super.key});

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(
          color: const Color(0xFFF1F3F5),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: Tone.line),
        ),
        child: Text(
          verdict,
          style: const TextStyle(
            fontSize: 10,
            fontWeight: FontWeight.w700,
            letterSpacing: 0.5,
            color: Tone.body,
          ),
        ),
      );
}

/// Full-width message for "there is genuinely nothing here" — never a blank screen, so
/// the reader can tell a missing bundle from an empty portfolio.
class Nothing extends StatelessWidget {
  final String message;
  final IconData icon;

  const Nothing(this.message, {super.key, this.icon = Icons.inbox_outlined});

  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(28, 56, 28, 28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 36, color: Tone.muted),
              const SizedBox(height: 14),
              Text(
                message,
                textAlign: TextAlign.center,
                style: const TextStyle(color: Tone.muted, height: 1.45),
              ),
            ],
          ),
        ),
      );
}

/// Standard screen padding — one gutter everywhere so tabs do not visibly jump.
const screenPadding = EdgeInsets.fromLTRB(16, 8, 16, 32);
