// Copyright (C) 2026 [www.gambitgear.ch]
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with this program. If not, see <https://www.gnu.org/licenses/>.

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'diagnostics.dart';
import 'home_page.dart';
import 'settings.dart';

/// Gambit Gear's accent colour: logo, name and menus on gambitgear.ch.
const lime = Color(0xFFD1FE17);

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // errors into the log; a report is offered after a crash
  await Diagnostics.init();
  // the screen stays upright when the phone is turned (also set in the manifest)
  await SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);
  // edge to edge, as Android 15 and later require: the status and navigation
  // bars stay visible and see-through, the black background runs behind
  // them, and the SafeArea of each screen keeps the content clear of them.
  // With three-button navigation Android puts a translucent backing behind
  // the buttons (contrast enforced).
  await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  SystemChrome.setSystemUIOverlayStyle(
    const SystemUiOverlayStyle(
      statusBarColor: Color(0x00000000),
      statusBarIconBrightness: Brightness.light,
      systemNavigationBarColor: Color(0x00000000),
      systemNavigationBarIconBrightness: Brightness.light,
      systemNavigationBarContrastEnforced: true,
    ),
  );
  final settings = await Settings.load();
  runApp(OtbApp(settings: settings));
}

class OtbApp extends StatelessWidget {
  const OtbApp({super.key, required this.settings});

  final Settings settings;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Opening Tree Builder',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        // highlights in Gambit Gear lime (gambitgear.ch: --color-accent #d1fe17),
        // with black text on it
        colorScheme: ColorScheme.fromSeed(
          seedColor: lime,
          brightness: Brightness.dark,
        ).copyWith(primary: lime, onPrimary: const Color(0xFF000000), surface: const Color(0xFF000000)),
        // always black, whether the phone is in dark or light mode
        scaffoldBackgroundColor: const Color(0xFF000000),
      ),
      themeMode: ThemeMode.dark,
      // the phone's font size setting is followed up to 130 %: the rows
      // around the board have fixed heights, and the type is large already
      builder: (context, child) => MediaQuery.withClampedTextScaling(maxScaleFactor: 1.3, child: child!),
      home: HomePage(settings: settings),
    );
  }
}
