import 'package:flutter/material.dart';
import 'data/pack_loader.dart';
import 'models/answer_pack.dart';
import 'screens/about_screen.dart';
import 'screens/dividend_calendar_screen.dart';
import 'screens/health_screen.dart';
import 'screens/holdings_screen.dart';
import 'screens/home_screen.dart';

/// Loads the bundle ONCE and shares it across all five tabs — a screen never re-reads
/// the asset itself. On failure, the WHOLE shell shows one honest error (no tabs pretend
/// to work while there's nothing behind them); on success, the five screens below are
/// pure renderers of the SAME loaded [AnswerPack].
class AppShell extends StatefulWidget {
  final StringLoader? loadString; // test seam only — production omits this

  const AppShell({super.key, this.loadString});

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  late final Future<PackLoadResult> _future;

  @override
  void initState() {
    super.initState();
    _future = PackLoader.load(loadString: widget.loadString);
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<PackLoadResult>(
      future: _future,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) {
          return const Scaffold(body: Center(child: CircularProgressIndicator()));
        }
        final result = snap.data!;
        if (!result.ok) {
          return Scaffold(
            appBar: AppBar(title: const Text('Wealth OS')),
            body: Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.cloud_off, size: 40),
                    const SizedBox(height: 12),
                    Text(result.error ?? 'Bundle load nahi ho saka.',
                        textAlign: TextAlign.center),
                  ],
                ),
              ),
            ),
          );
        }
        return _Tabs(pack: result.pack!);
      },
    );
  }
}

class _Tabs extends StatefulWidget {
  final AnswerPack pack;

  const _Tabs({required this.pack});

  @override
  State<_Tabs> createState() => _TabsState();
}

class _TabsState extends State<_Tabs> {
  int _index = 0;

  @override
  Widget build(BuildContext context) {
    final pack = widget.pack;
    final screens = <Widget>[
      HomeScreen(pack: pack),
      HoldingsScreen(pack: pack),
      DividendCalendarScreen(pack: pack),
      HealthScreen(pack: pack),
      AboutScreen(pack: pack),
    ];
    // Just the tab name; repeating the app name wastes the widest line.
    const titles = ['Paisa', 'Holdings', 'Dividend', 'Health', 'About'];
    return Scaffold(
      appBar: AppBar(title: Text(titles[_index])),
      body: IndexedStack(index: _index, children: screens),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.account_balance_wallet_outlined), label: 'Paisa'),
          NavigationDestination(icon: Icon(Icons.list_alt_outlined), label: 'Holdings'),
          NavigationDestination(icon: Icon(Icons.calendar_month_outlined), label: 'Dividend'),
          NavigationDestination(icon: Icon(Icons.favorite_outline), label: 'Health'),
          NavigationDestination(icon: Icon(Icons.info_outline), label: 'About'),
        ],
      ),
    );
  }
}
