import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'screens/kitchen_screen.dart';
import 'screens/pin_screen.dart';
import 'screens/pos_screen.dart';
import 'screens/setup_screen.dart';
import 'state.dart';
import 'theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final state = AppState()..load();
  runApp(KashoApp(state: state));
}

class KashoApp extends StatelessWidget {
  const KashoApp({super.key, required this.state});
  final AppState state;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'كاشو',
      debugShowCheckedModeBanner: false,
      theme: kashoTheme(),
      locale: const Locale('ar'),
      supportedLocales: const [Locale('ar')],
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: ListenableBuilder(
        listenable: state,
        builder: (context, _) => switch (state.stage) {
          Stage.loading => const Scaffold(backgroundColor: K.ink),
          Stage.setup => SetupScreen(state: state),
          Stage.pin => PinScreen(state: state),
          Stage.pos => PosScreen(state: state),
          Stage.kitchen => KitchenScreen(state: state),
        },
      ),
    );
  }
}

void toast(BuildContext context, Object message) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text('$message', style: const TextStyle(fontFamily: 'Cairo'))));
}
