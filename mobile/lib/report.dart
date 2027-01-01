// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// Report a Problem: everything needed to find out later what went wrong, in
// one zip file:
//   report.txt    what the user wrote, what doesn't fit together (see
//                 _HomePageState._inconsistencies), the app and the phone
//   state.json    all of the app's state at the tap on Report a Problem
//   screen.png    the screen at that moment
//   log.txt       what the user and the app did before (diagnostics.dart)
//   logcat.txt, exits.json, threads.txt    Android's view of the app
//   books/        the books, notes and sync states, if the user agrees
// The mail app opens with it, addressed to Gambit Gear: nothing is sent by the
// app itself. The last reports also stay on the phone, for a computer
// connected for debugging (Android/data/ch.gambitgear.otb/files/reports).

import 'dart:async';
import 'dart:convert';
import 'dart:io' as io;
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import 'core_bridge.dart';
import 'diagnostics.dart';

const reportAddress = 'info@gambitgear.ch';

/// What was on the screen at the tap on Report a Problem.
typedef ReportState = ({Map<String, Object?> state, List<String> problems, Uint8List? screen});

/// Shows what the report holds and asks for a description, then opens the mail
/// app with it. [afterCrash]: offered by the app at the start after a problem.
/// Returns whether there was anywhere to send it; also true when cancelled.
Future<bool> reportProblem(BuildContext context, ReportState now, {bool afterCrash = false}) async {
  final text = await showDialog<String>(
    context: context,
    builder: (_) => _ReportDialog(afterCrash: afterCrash),
  );
  Diagnostics.dismissReport();
  return text == null || await _send(now, text, Diagnostics.includeBooks);
}

class _ReportDialog extends StatefulWidget {
  const _ReportDialog({required this.afterCrash});

  final bool afterCrash;

  @override
  State<_ReportDialog> createState() => _ReportDialogState();
}

class _ReportDialogState extends State<_ReportDialog> {
  final _text = TextEditingController();
  bool _books = Diagnostics.includeBooks;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.afterCrash ? 'OTB had a problem' : 'Report a Problem'),
    scrollable: true,
    content: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (widget.afterCrash)
          const Padding(
            padding: EdgeInsets.only(bottom: 12),
            child: Text(
              'OTB closed unexpectedly or ran into an error last time. Would you send a report to help fix it?',
            ),
          ),
        TextField(
          controller: _text,
          minLines: 2,
          maxLines: 5,
          textCapitalization: TextCapitalization.sentences,
          decoration: const InputDecoration(
            border: OutlineInputBorder(),
            hintText: 'What happened, and what did you expect?',
          ),
        ),
        const SizedBox(height: 12),
        const Text(
          'The report holds a picture of the screen, the line on the board, your settings and book names, '
          'your last steps in the app, error messages and details of the phone. '
          'Your mail app opens with it: nothing is sent before you send the mail.',
          style: TextStyle(fontSize: 14),
        ),
        CheckboxListTile(
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          value: _books,
          onChanged: (v) => setState(() => _books = v ?? false),
          title: const Text('Include my books and notes'),
          subtitle: const Text('Helps most to find the problem'),
        ),
      ],
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: Text(widget.afterCrash ? 'Not now' : 'Cancel')),
      FilledButton(
        onPressed: () {
          Diagnostics.includeBooks = _books;
          Navigator.pop(context, _text.text.trim());
        },
        child: const Text('Create Report'),
      ),
    ],
  );
}

Future<bool> _send(ReportState now, String text, bool withBooks) async {
  try {
    Diagnostics.log('Report a problem: $text');
    final time = DateTime.now();
    final base = io.Directory('${(await getTemporaryDirectory()).path}/reports');
    if (base.existsSync()) base.deleteSync(recursive: true); // the last report
    final folder = io.Directory('${base.path}/content')..createSync(recursive: true);
    void write(String name, String content) =>
        io.File('${folder.path}/$name').writeAsStringSync(Diagnostics.redact(content));
    const pretty = JsonEncoder.withIndent('  ', _asText);

    // each part on its own: what can't be read must not stop the others
    Object? core;
    try {
      core = await CoreBridge.debugState().timeout(const Duration(seconds: 5));
    } catch (error) {
      core = 'no answer: $error'; // it hangs, or has an error itself
    }
    Map<String, dynamic> details;
    try {
      details = jsonDecode(
        await Diagnostics.channel.invokeMethod<String>('details').timeout(const Duration(seconds: 15)) ?? '{}',
      );
    } catch (error) {
      details = {'device': 'not available: $error'};
    }
    final files = await _listFiles();
    final report = StringBuffer()
      ..writeln('OTB ${Diagnostics.version}, problem report of ${time.toIso8601String()}')
      ..writeln('\nWhat the user wrote:\n${text.isEmpty ? '(nothing)' : text}')
      ..writeln('\nWhat does not fit together:\n${now.problems.isEmpty ? '(nothing found)' : now.problems.join('\n')}')
      ..writeln('\nPhone:\n${pretty.convert(details['device'])}')
      ..writeln('\nSettings:\n${pretty.convert(Diagnostics.settings())}')
      ..writeln('\nFiles:\n${files.map((f) => f.line).join('\n')}');
    write('report.txt', report.toString());
    write('state.json', pretty.convert({'app': now.state, 'core': core}));
    write('log.txt', Diagnostics.readLog());
    write('logcat.txt', '${details['logcat']}');
    write('threads.txt', '${details['threads']}');
    write('exits.json', '${details['exits']}');
    final screen = now.screen;
    if (screen != null) io.File('${folder.path}/screen.png').writeAsBytesSync(screen);
    if (withBooks) {
      for (final file in files.where((f) => f.book)) {
        final copy = io.File('${folder.path}/books/${file.name}')..parent.createSync(recursive: true);
        try {
          io.File(file.path).copySync(copy.path);
        } catch (error) {
          write('books-problem.txt', '${file.path}: $error');
        }
      }
    }
    final zip = '${base.path}/otb-report.zip';
    final stamp = time.toIso8601String().split('.').first.replaceAll(':', '-');
    final kept = await Diagnostics.channel.invokeMethod<String>('zip', [folder.path, zip, 'otb-report-$stamp.zip']);
    Diagnostics.log('Report written, ${io.File(zip).lengthSync()} bytes, kept as $kept');

    final subject = 'OTB problem report ${Diagnostics.version}';
    final body = '${text.isEmpty ? 'What happened, and what did you expect?\n\n' : text}\n\n(The report is attached.)';
    final mailed =
        await Diagnostics.channel.invokeMethod<bool>('sendReport', [zip, reportAddress, subject, body]) ?? false;
    if (!mailed) {
      await SharePlus.instance.share(
        ShareParams(
          files: [XFile(zip, mimeType: 'application/zip')],
          subject: subject,
          text: 'To: $reportAddress\n\n$body',
        ),
      );
    }
    return true;
  } catch (error, stack) {
    Diagnostics.record('Could not send the report', error, stack, prompt: false);
    return false;
  }
}

Object? _asText(Object? value) => value.toString();

typedef _File = ({String path, String name, String line, bool book});

/// The app's own files: books with all that belongs to them, and sync states.
Future<List<_File>> _listFiles() async {
  final files = <_File>[];
  for (final (folder, name) in [
    ('${(await getApplicationDocumentsDirectory()).path}/books', 'books'),
    ('${(await getApplicationSupportDirectory()).path}/sync', 'sync'),
  ]) {
    try {
      final dir = io.Directory(folder);
      if (!dir.existsSync()) continue;
      for (final file in dir.listSync(recursive: true).whereType<io.File>()) {
        final stat = file.statSync();
        final relative = '$name${file.path.substring(folder.length)}';
        files.add((
          path: file.path,
          name: relative,
          line: '$relative  ${stat.size} bytes  ${stat.modified.toIso8601String()}',
          book: true,
        ));
      }
    } catch (error) {
      files.add((path: folder, name: name, line: '$name: $error', book: false));
    }
  }
  return files;
}
