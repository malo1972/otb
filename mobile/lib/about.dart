// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// About: much as the desktop app's (otb.py: _show_about), and where to get
// the desktop versions and the manual. A small window; its text scrolls.

import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:material_ui/material_ui.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:url_launcher/url_launcher.dart';

Future<void> showAbout(BuildContext context) async {
  final version = (await PackageInfo.fromPlatform()).version;
  if (!context.mounted) return;
  final theme = Theme.of(context);
  // the underline in the text's lime, not the default grey
  final linkStyle = TextStyle(
    color: theme.colorScheme.primary,
    decoration: TextDecoration.underline,
    decorationColor: theme.colorScheme.primary,
  );
  TextSpan link(String text, String url, {TextStyle? style}) => TextSpan(
    text: text,
    style: style ?? linkStyle,
    recognizer: TapGestureRecognizer()..onTap = () => launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication),
  );
  final scroll = ScrollController();
  await showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('Opening Tree Builder', style: TextStyle(fontSize: 20)),
      insetPadding: const EdgeInsets.symmetric(horizontal: 48, vertical: 24),
      titlePadding: const EdgeInsets.fromLTRB(20, 18, 20, 10),
      contentPadding: const EdgeInsets.fromLTRB(20, 0, 8, 0),
      actionsPadding: const EdgeInsets.fromLTRB(8, 4, 8, 8),
      content: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: math.min(260, MediaQuery.sizeOf(context).height * 0.4)),
        // the bar always shows that there is more to read
        child: Scrollbar(
          controller: scroll,
          thumbVisibility: true,
          child: SingleChildScrollView(
            controller: scroll,
            padding: const EdgeInsets.only(right: 12),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(text: 'Version $version\n\n'),
                      const TextSpan(text: 'Free and open-source software, licensed under the '),
                      link('GNU GPL v3', 'https://www.gnu.org/licenses/gpl-3.0.html'),
                      const TextSpan(text: '.\nYou may use, share and modify it free of charge.'),
                    ],
                  ),
                ),
                const Divider(height: 28),
                Text.rich(
                  TextSpan(
                    children: [
                      const TextSpan(text: 'Engine evaluation by '),
                      link('Stockfish', 'https://stockfishchess.org'),
                      const TextSpan(text: '.'),
                    ],
                  ),
                ),
                const Divider(height: 28),
                Text.rich(
                  TextSpan(
                    children: [
                      const TextSpan(text: 'For the desktop versions (Win, Linux, Mac) and user manual, see the '),
                      link('project page', 'https://gambitgear.ch/projects/opening-tree-builder.html'),
                      const TextSpan(text: '.'),
                    ],
                  ),
                ),
                const Divider(height: 28),
                const Text('For open-source chess broadcasting hard- and software, tournaments and more visit:'),
                const SizedBox(height: 12),
                Text.rich(
                  link('www.gambitgear.ch', 'https://www.gambitgear.ch', style: linkStyle.copyWith(fontSize: 20)),
                ),
              ],
            ),
          ),
        ),
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('OK'))],
    ),
  );
  // after the closing animation, which still shows the text
  Future<void>.delayed(const Duration(seconds: 1), scroll.dispose);
}
