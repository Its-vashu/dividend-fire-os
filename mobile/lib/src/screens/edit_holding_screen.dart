import 'package:flutter/material.dart';

import '../data/edit_queue_store.dart';
import '../models/edit_queue.dart';
import '../theme/app_theme.dart';
import '../widgets/ui.dart';

/// Queue an add / correction / removal request. This screen never touches
/// holdings.json — it only ever writes to the on-device queue file; the laptop-side
/// applier (`mobile/tool/apply_edit_queue.py`) is the one place that can change the real
/// data (Rule #66/#67).
class EditHoldingScreen extends StatefulWidget {
  final EditQueueStore store;
  final String? initialSymbol;

  const EditHoldingScreen({super.key, required this.store, this.initialSymbol});

  @override
  State<EditHoldingScreen> createState() => _EditHoldingScreenState();
}

class _EditHoldingScreenState extends State<EditHoldingScreen> {
  EditOp _op = EditOp.add;
  late final _symbol = TextEditingController(text: widget.initialSymbol ?? '');
  final _broker = TextEditingController();
  final _qty = TextEditingController();
  final _buyAvg = TextEditingController();
  final _buyDate = TextEditingController();
  final _reason = TextEditingController();
  String? _error;
  bool _saving = false;

  bool get _needsAmounts => _op != EditOp.delete;

  Future<void> _submit() async {
    setState(() => _error = null);
    EditEntry entry;
    try {
      entry = EditEntry.build(
        op: _op,
        symbol: _symbol.text,
        broker: _broker.text,
        qtyText: _needsAmounts ? _qty.text : null,
        buyAvgText: _needsAmounts ? _buyAvg.text : null,
        buyDate: _needsAmounts ? _buyDate.text : null,
        reason: _reason.text,
      );
    } on EditEntryError catch (e) {
      setState(() => _error = e.message);
      return;
    }
    setState(() => _saving = true);
    await widget.store.add(entry);
    if (mounted) Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Holding queue karo')),
      body: ListView(
        padding: screenPadding,
        children: [
          const Note(
            'Yahan se holdings.json seedha nahi badalta. Ye request ek queue file mein '
            'jaati hai; laptop pe ek Python script use isse padh kar, check kar ke, '
            'holdings.json mein apply karti hai. Tab tak "abhi laptop pe apply nahi hua" '
            'dikhega.',
            icon: Icons.info_outline,
          ),
          const SectionLabel('Kya karna hai'),
          Panel(
            child: SegmentedButton<EditOp>(
              segments: const [
                ButtonSegment(value: EditOp.add, label: Text('Naya')),
                ButtonSegment(value: EditOp.update, label: Text('Sahi karo')),
                ButtonSegment(value: EditOp.delete, label: Text('Hatao')),
              ],
              selected: {_op},
              onSelectionChanged: (s) => setState(() => _op = s.first),
            ),
          ),
          const SectionLabel('Symbol'),
          Panel(
            child: TextField(
              controller: _symbol,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(
                hintText: 'e.g. RECLTD',
                border: InputBorder.none,
              ),
            ),
          ),
          if (_op != EditOp.add)
            const Note(
              'Broker sirf tab likho jab ek hi symbol ke DO alag lots hain aur specify '
              'karna hai kaunsa — warna khaali chhodo.',
            ),
          const SectionLabel('Broker (optional)'),
          Panel(
            child: TextField(
              controller: _broker,
              decoration: const InputDecoration(
                hintText: 'e.g. Paytm, Groww — khaali bhi chal jaayega',
                border: InputBorder.none,
              ),
            ),
          ),
          if (_needsAmounts) ...[
            const SectionLabel('Qty aur buy price'),
            Panel(
              child: Column(
                children: [
                  TextField(
                    controller: _qty,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Qty (shares)',
                      border: InputBorder.none,
                    ),
                  ),
                  const Divider(height: 1),
                  TextField(
                    controller: _buyAvg,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(
                      labelText: 'Buy avg (Rs, per share)',
                      border: InputBorder.none,
                    ),
                  ),
                  const Divider(height: 1),
                  TextField(
                    controller: _buyDate,
                    decoration: const InputDecoration(
                      labelText: 'Buy date (YYYY-MM-DD) — optional',
                      border: InputBorder.none,
                    ),
                  ),
                ],
              ),
            ),
          ],
          const SectionLabel('Reason'),
          Panel(
            child: TextField(
              controller: _reason,
              maxLines: 2,
              decoration: const InputDecoration(
                hintText: 'e.g. Groww pe naya buy kiya, galat qty daali thi...',
                border: InputBorder.none,
              ),
            ),
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(_error!, style: const TextStyle(color: Trust.stale, fontSize: 13)),
            ),
          const SizedBox(height: 20),
          FilledButton(
            onPressed: _saving ? null : _submit,
            child: Text(_saving ? 'Queue ho raha hai...' : 'Queue mein daalo'),
          ),
        ],
      ),
    );
  }

  @override
  void dispose() {
    _symbol.dispose();
    _broker.dispose();
    _qty.dispose();
    _buyAvg.dispose();
    _buyDate.dispose();
    _reason.dispose();
    super.dispose();
  }
}
