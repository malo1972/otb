// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// Crash reports by email, sent only by the user. Errors are written to a
// small log file in the app's own storage; at the next start after a crash
// (Android's own record of why the app ended, Android 11 and later) or an
// error, the app offers to send a report. The report opens in the mail app,
// addressed to Gambit Gear, so the user sees it before sending. Nothing is
// sent by the app itself, and the report holds no books or notes.

import 'dart:convert';
import 'dart:io' as io;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:logging/logging.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

class Diagnostics {
  static const reportAddress = 'info@gambitgear.ch';

  static const _channel = MethodChannel('otb/diag');
  static const _maxLog = 200 * 1024; // then the log starts anew, the old one kept as otb.log.1
  static const _pendingKey = 'diag_pending';
  static const _exitSeenKey = 'diag_exit_seen';

  static io.File? _log;
  static SharedPreferences? _prefs;
  static String _version = '?';

  /// What the app is showing now (mode, book, line, engine), for the report.
  static String Function()? status;

  /// Opens the log and catches every error the app does not handle itself.
  /// Call once, before the app starts.
  static Future<void> init() async {
    try {
      _prefs = await SharedPreferences.getInstance();
      final info = await PackageInfo.fromPlatform();
      _version = '${info.version}+${info.buildNumber}';
      final dir = await getApplicationSupportDirectory();
      _log = io.File('${dir.path}/otb.log');
    } catch (_) {
      // without a log the app still runs
    }
    final previous = FlutterError.onError;
    FlutterError.onError = (details) {
      previous?.call(details);
      record('Flutter error', details.exception, details.stack);
    };
    PlatformDispatcher.instance.onError = (error, stack) {
      record('Unhandled error', error, stack);
      return true;
    };
    // the engine package's own warnings (failed commands, with its state)
    Logger.root.level = Level.WARNING;
    Logger.root.onRecord.listen(
      (r) => log('${r.loggerName} ${r.level.name}: ${r.message}${r.error == null ? '' : ' ${r.error}'}'),
    );
    log('Start, OTB $_version');
    await _readExitReasons();
  }

  /// Writes a line to the log (with the time).
  static void log(String text) {
    final file = _log;
    if (file == null) return;
    try {
      if (file.existsSync() && file.lengthSync() > _maxLog) file.renameSync('${file.path}.1');
      file.writeAsStringSync('${DateTime.now().toIso8601String()}  $text\n', mode: io.FileMode.append, flush: true);
    } catch (_) {
      // a full disk must not end the app
    }
  }

  /// Writes an error to the log; [prompt]: offer a report at the next start.
  static void record(String what, Object error, StackTrace? stack, {bool prompt = true}) {
    log('$what: $error${stack == null ? '' : '\n$stack'}');
    if (prompt) _prefs?.setBool(_pendingKey, true);
  }

  /// Whether a crash or an error happened since the last report (or the
  /// last "Not now").
  static bool get reportPending => _prefs?.getBool(_pendingKey) ?? false;

  static void dismissReport() => _prefs?.setBool(_pendingKey, false);

  /// Android's record of how the app ended before (crash, native crash,
  /// app not responding), the ones not seen yet: into the log, and a
  /// report is offered.
  static Future<void> _readExitReasons() async {
    try {
      final seen = _prefs?.getInt(_exitSeenKey) ?? 0;
      final json = await _channel.invokeMethod<String>('exitReasons', seen);
      final exits = (jsonDecode(json ?? '[]') as List).cast<Map<String, dynamic>>();
      if (exits.isEmpty) return;
      var latest = seen;
      for (final exit in exits) {
        final time = exit['time'] as int;
        if (time > latest) latest = time;
        final trace = exit['trace'] as String?;
        log(
          'Earlier end of the app (${DateTime.fromMillisecondsSinceEpoch(time).toIso8601String()}): '
          '${exit['reason']}, ${exit['description'] ?? ''}${trace == null ? '' : '\n$trace'}',
        );
      }
      await _prefs?.setInt(_exitSeenKey, latest);
      await _prefs?.setBool(_pendingKey, true);
    } catch (error) {
      log('Could not read how the app ended before: $error');
    }
  }

  /// Opens the mail app with a report to [reportAddress]: device, app
  /// version and the log, as an attached text file. Without a mail app the
  /// share sheet takes it. Returns false if neither could be opened.
  static Future<bool> sendReport() async {
    try {
      final device = await _channel.invokeMethod<String>('device') ?? '?';
      final buffer = StringBuffer()
        ..writeln('OTB $_version')
        ..writeln(device)
        ..writeln('Report written ${DateTime.now().toIso8601String()}');
      try {
        final now = status?.call();
        if (now != null) buffer.writeln('Now: $now');
      } catch (error) {
        buffer.writeln('Now: unknown ($error)');
      }
      buffer.writeln();
      final log = _log;
      if (log != null) {
        final old = io.File('${log.path}.1');
        if (old.existsSync()) buffer.write(old.readAsStringSync());
        if (log.existsSync()) buffer.write(log.readAsStringSync());
      }
      final dir = io.Directory('${(await getTemporaryDirectory()).path}/reports');
      await dir.create(recursive: true);
      final file = io.File('${dir.path}/otb-report.txt');
      await file.writeAsString(buffer.toString(), flush: true);
      final subject = 'OTB problem report $_version';
      const body =
          'What were you doing when the problem happened?\n\n\n'
          '(The attached report holds the app version, the phone model, error messages '
          'and the last steps in the app, no books or notes.)';
      final mailed =
          await _channel.invokeMethod<bool>('sendReport', [file.path, reportAddress, subject, body]) ?? false;
      if (!mailed) {
        await SharePlus.instance.share(
          ShareParams(
            files: [XFile(file.path, mimeType: 'text/plain')],
            subject: subject,
            text: 'To: $reportAddress',
          ),
        );
      }
      dismissReport();
      return true;
    } catch (error) {
      log('Could not send the report: $error');
      return false;
    }
  }
}
