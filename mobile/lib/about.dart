// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// About: the same content as the desktop app's (otb.py: _show_about).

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
  await showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('Opening Tree Builder'),
      content: SingleChildScrollView(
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
                  const TextSpan(text: '.\nYou may use, share and modify it free of charge.\n\n'),
                  const TextSpan(text: 'Engine evaluation by '),
                  link('Stockfish', 'https://stockfishchess.org'),
                  const TextSpan(text: ', also licensed under the GNU GPL v3.'),
                ],
              ),
            ),
            const Divider(height: 32),
            const Text('For open-source chess broadcasting hard- and software, tournaments and more visit:'),
            const SizedBox(height: 12),
            Text.rich(link('www.gambitgear.ch', 'https://www.gambitgear.ch', style: linkStyle.copyWith(fontSize: 22))),
          ],
        ),
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('OK'))],
    ),
  );
}
