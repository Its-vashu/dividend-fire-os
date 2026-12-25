import 'package:flutter/material.dart';

import '../data/edit_queue_store.dart';
import '../models/edit_queue.dart';
import '../theme/app_theme.dart';
import 'ui.dart';

/// Renders the pending edit queue on the Holdings screen, and nothing else — it never
/// reads or touches the bundled totals above it. A pending "add" for 50 more shares of
/// SYMBOL must NOT change the net worth or holding count shown in the header panel;
/// that panel is straight from the laptop's own engines and this queue has not been
/// applied there yet. If you are tempted to fold these in "just for a nicer preview
/// total", don't — that is exactly the second-source-of-truth this feature exists to
/// avoid (Rule #66/#67).
class EditQueuePanel extends StatelessWidget {
  final EditQueue queue;
  final EditQueueStore store;
  final VoidCallback onChanged;

  const EditQueuePanel({
    super.key,
    required this.queue,
    required this.store,
    required this.onChanged,
  });

  Future<void> _remove(String localId) async {
    await store.remove(localId);
    onChanged();
  }

  Future<void> _clearAfterConfirm(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Queue saaf karo?'),
        content: const Text(
          'Sirf tab karo jab laptop pe mobile/tool/apply_edit_queue.py already chala '
          'diya ho aur wo successful hua ho. Is se pehle saaf karne se wo requests '
          'kho jaayengi.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Haan, saaf karo')),
        ],
      ),
    );
    if (ok == true) {
      await store.clear();
      onChanged();
    }
  }

  Future<void> _showExport(BuildContext context) async {
    final path = await store.filePath();
    if (!context.mounted) return;
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => Padding(
        padding: EdgeInsets.fromLTRB(
            16, 16, 16, 16 + MediaQuery.of(ctx).viewInsets.bottom),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Laptop pe le jaao',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: Tone.strong)),
            const SizedBox(height: 12),
            const Text('1. Phone is file mein queue rakhta hai:',
                style: TextStyle(fontSize: 12.5, color: Tone.body)),
            const SizedBox(height: 4),
            SelectableText(path,
                style: const TextStyle(fontSize: 12, fontFamily: 'monospace', color: Tone.strong)),
            const SizedBox(height: 14),
            const Text('2. Laptop pe (repo root se), phone WiFi ADB se connected hote hue:',
                style: TextStyle(fontSize: 12.5, color: Tone.body)),
            const SizedBox(height: 4),
            SelectableText('adb exec-out cat "$path" > queue_export.json',
                style: const TextStyle(fontSize: 12, fontFamily: 'monospace', color: Tone.strong)),
            const SizedBox(height: 14),
            const Text('3. Phir apply karo:',
                style: TextStyle(fontSize: 12.5, color: Tone.body)),
            const SizedBox(height: 4),
            const SelectableText(
                'python mobile/tool/apply_edit_queue.py queue_export.json',
                style: TextStyle(fontSize: 12, fontFamily: 'monospace', color: Tone.strong)),
            const SizedBox(height: 14),
            const Text(
              'Apply hone ke baad hi "Laptop pe apply ho gaya" button dabana — phone ko '
              'khud pata nahi chalta ki laptop pe kya hua.',
              style: TextStyle(fontSize: 11.5, color: Tone.muted, height: 1.4),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (queue.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionLabel('Pending edits · ${queue.entries.length}'),
        Panel(
          padding: const EdgeInsets.symmetric(horizontal: 14),
          child: Column(
            children: [
              const Padding(
                padding: EdgeInsets.only(top: 10, bottom: 4),
                child: Text(
                  'Abhi laptop pe apply NAHI hua — upar wale numbers isse change nahi '
                  'hue hain.',
                  style: TextStyle(fontSize: 11.5, color: Trust.stale, fontWeight: FontWeight.w600),
                ),
              ),
              for (var i = 0; i < queue.entries.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                _EntryRow(entry: queue.entries[i], onRemove: () => _remove(queue.entries[i].localId)),
              ],
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.only(top: 10),
          child: Row(
            children: [
              Expanded(
                child: OutlinedButton(
                  onPressed: () => _showExport(context),
                  child: const Text('Export karo'),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: OutlinedButton(
                  onPressed: () => _clearAfterConfirm(context),
                  child: const Text('Apply ho gaya'),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _EntryRow extends StatelessWidget {
  final EditEntry entry;
  final VoidCallback onRemove;

  const _EntryRow({required this.entry, required this.onRemove});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(entry.summary,
                    style: const TextStyle(
                        fontSize: 13.5, fontWeight: FontWeight.w700, color: Tone.strong)),
                const SizedBox(height: 2),
                Text(entry.reason, style: const TextStyle(fontSize: 12, color: Tone.body)),
              ],
            ),
          ),
          IconButton(
            icon: const Icon(Icons.close, size: 18, color: Tone.muted),
            onPressed: onRemove,
            tooltip: 'Queue se hatao',
          ),
        ],
      ),
    );
  }
}
