import 'package:flutter/material.dart';
import 'src/app_shell.dart';
import 'src/theme/app_theme.dart';

void main() {
  runApp(const WealthOsApp());
}

/// Wealth OS — a read-only, bundled-snapshot renderer of engines/advisor/answer_pack.py.
/// No network call anywhere in this app; no credential is ever stored on the phone
/// (Rule #10). See mobile/README.md for the full design contract.
class WealthOsApp extends StatelessWidget {
  const WealthOsApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Wealth OS',
      theme: buildTheme(),
      debugShowCheckedModeBanner: false,
      home: const AppShell(),
    );
  }
}
