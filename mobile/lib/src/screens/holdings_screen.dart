import 'package:flutter/material.dart';
import '../data/edit_queue_store.dart';
import '../models/answer_pack.dart';
import '../models/edit_queue.dart';
import '../models/pack_view.dart';
import '../theme/app_theme.dart';
import '../widgets/edit_queue_panel.dart';
import '../widgets/ui.dart';
import 'edit_holding_screen.dart';

/// HOLDINGS — every share you own, grouped by what the hygiene rules flagged, plus any
/// EDITS QUEUED FOR THE LAPTOP.
///
/// Quantity is the broker's (Rule #66). The result comes from fixed rules, never an order —
/// said once at the top rather than on every row (Rule #57).
///
/// The header Panel below (n holdings, disclaimer, freshness) reads ONLY from `pack.view`
/// — the laptop's own already-computed snapshot. [EditQueuePanel] is rendered separately
/// underneath and never feeds back into it: a pending "add" changes nothing up there
/// until `mobile/tool/apply_edit_queue.py` actually runs on the laptop and a fresh bundle
/// is synced (Rule #66/#67 — holdings.json stays the one source of truth).
class HoldingsScreen extends StatefulWidget {
  final AnswerPack pack;
  final EditQueueStore store;

  HoldingsScreen({super.key, required this.pack, EditQueueStore? store})
      : store = store ?? EditQueueStore();

  @override
  State<HoldingsScreen> createState() => _HoldingsScreenState();
}

class _HoldingsScreenState extends State<HoldingsScreen> {
  EditQueue _queue = EditQueue.empty;

  @override
  void initState() {
    super.initState();
    _reload();
  }

  Future<void> _reload() async {
    final q = await widget.store.load();
    if (mounted) setState(() => _queue = q);
  }

  Future<void> _openEditor([String? symbol]) async {
    final changed = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => EditHoldingScreen(store: widget.store, initialSymbol: symbol),
      ),
    );
    if (changed == true) _reload();
  }

  @override
  Widget build(BuildContext context) {
    final h = widget.pack.view.holdings;

    if (h.groups.isEmpty) {
      return Stack(
        children: [
          const Nothing(
            'Holdings list is bundle mein nahi hai.\n\n'
            'Ye holdings.json + position_engine.json se banti hai — in mein se koi '
            'padha nahi gaya. Khali list dikhane se behtar hai ye batana.',
          ),
          _addButton(context),
        ],
      );
    }

    return Stack(
      children: [
        ListView(
          padding: screenPadding,
          children: [
            Panel(
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('${h.n} holdings',
                            style: const TextStyle(
                                fontSize: 18,
                                fontWeight: FontWeight.w700,
                                color: Tone.strong)),
                        const SizedBox(height: 4),
                        Text(h.disclaimer,
                            style: const TextStyle(
                                fontSize: 12, color: Tone.muted, height: 1.35)),
                      ],
                    ),
                  ),
                  const SizedBox(width: 10),
                  Age(status: h.status, age: h.age),
                ],
              ),
            ),
            EditQueuePanel(queue: _queue, store: widget.store, onChanged: _reload),
            for (final g in h.groups) ...[
              SectionLabel(
                '${g.verdict} · ${g.n}',
                trailing: Text(g.note,
                    style: const TextStyle(fontSize: 11, color: Tone.muted)),
              ),
              Panel(
                padding: const EdgeInsets.symmetric(horizontal: 14),
                child: Column(
                  children: [
                    for (var i = 0; i < g.items.length; i++) ...[
                      if (i > 0) const Divider(height: 1),
                      _Row(row: g.items[i], onEdit: () => _openEditor(g.items[i].symbol)),
                    ],
                  ],
                ),
              ),
            ],
            const SizedBox(height: 64), // room for the FAB
          ],
        ),
        _addButton(context),
      ],
    );
  }

  Widget _addButton(BuildContext context) => Positioned(
        right: 16,
        bottom: 16,
        child: FloatingActionButton(
          onPressed: () => _openEditor(),
          tooltip: 'Add / sahi karo / hatao',
          child: const Icon(Icons.edit_outlined),
        ),
      );
}

class _Row extends StatelessWidget {
  final HoldingRow row;
  final VoidCallback onEdit;

  const _Row({required this.row, required this.onEdit});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 11),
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
                    Text(row.symbol,
                        style: const TextStyle(
                            fontSize: 14.5,
                            fontWeight: FontWeight.w700,
                            color: Tone.strong)),
                    const SizedBox(height: 2),
                    Text('${row.qty} × ${row.cmp}',
                        style: const TextStyle(fontSize: 12, color: Tone.muted)),
                  ],
                ),
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(row.value,
                      style: const TextStyle(
                          fontSize: 14.5,
                          fontWeight: FontWeight.w600,
                          color: Tone.strong,
                          fontFeatures: [FontFeature.tabularFigures()])),
                  const SizedBox(height: 2),
                  Text(row.weight,
                      style: const TextStyle(fontSize: 12, color: Tone.muted)),
                ],
              ),
              IconButton(
                icon: const Icon(Icons.edit_outlined, size: 17, color: Tone.muted),
                tooltip: 'Isi symbol se edit queue karo',
                onPressed: onEdit,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
              ),
            ],
          ),
          if (row.why.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 7),
              child: Text(row.why,
                  style: const TextStyle(
                      fontSize: 12, color: Tone.body, height: 1.35)),
            ),
        ],
      ),
    );
  }
}
