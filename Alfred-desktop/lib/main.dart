import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:local_notifier/local_notifier.dart';
import 'package:window_manager/window_manager.dart';

import 'core/settings.dart';
import 'state/alfred_state.dart';
import 'ui/shell.dart';
import 'ui/theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await windowManager.ensureInitialized();
  await localNotifier.setup(
    appName: 'Alfred',
    shortcutPolicy: ShortcutPolicy.requireCreate,
  );

  final settings = await Settings.load();
  final st = AlfredState(settings)..start();

  const options = WindowOptions(
    size: Size(1320, 860),
    minimumSize: Size(1000, 640),
    center: true,
    title: 'Alfred',
  );
  windowManager.waitUntilReadyToShow(options, () async {
    await windowManager.show();
    await windowManager.focus();
  });

  runApp(AlfredApp(st: st));
}

class AlfredApp extends StatelessWidget {
  const AlfredApp({super.key, required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Alfred',
      debugShowCheckedModeBanner: false,
      theme: alfredTheme(Brightness.light),
      darkTheme: alfredTheme(Brightness.dark),
      themeMode: ThemeMode.system,
      locale: const Locale('it'),
      supportedLocales: const [Locale('it'), Locale('en')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: Shell(st: st),
    );
  }
}
