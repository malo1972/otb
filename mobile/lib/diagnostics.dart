// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The error log: what the user did, what the app did and every error, in a
// file in the app's own storage, so that a problem can be reconstructed. It
// goes into a problem report (report.dart), which only the user sends; at the
// next start after a crash (Android's own record of why the app ended, Android
// 11 and later) or an error, the app offers one. No notes and no Google
// sign-in data are written to the log.

import 'dart:convert';
import 'dart:io' as io;

import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:logging/logging.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class Diagnostics {
  static const channel = MethodChannel('otb/diag');
  static const _maxLog = 1024 * 1024; // then the log starts anew, the old one kept as otb.log.1
  static const _pendingKey = 'diag_pending';
  static const _exitSeenKey = 'diag_exit_seen';
  static const _booksKey = 'report_books';

  static io.File? _log;
  static int _logSize = 0;
  static SharedPreferences? _prefs;
  static String version = '?';

  /// What the app is showing now, in one line: added to every error.
  static String Function()? status;

  /// Opens the log and catches every error the app does not handle itself.
  /// Call once, before the app starts.
  static Future<void> init() async {
    try {
      _prefs = await SharedPreferences.getInstance();
      final info = await PackageInfo.fromPlatform();
      version = '${info.version}+${info.buildNumber}';
      final dir = await getApplicationSupportDirectory();
      final file = io.File('${dir.path}/otb.log');
      _logSize = file.existsSync() ? file.lengthSync() : 0;
      _log = file;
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
    // where the screen is touched (the keyboard is not part of the app)
    GestureBinding.instance.pointerRouter.addGlobalRoute((event) {
      final at = '${event.position.dx.round()},${event.position.dy.round()}';
      if (event is PointerDownEvent) log('Touch $at');
      if (event is PointerUpEvent) log('Touch ends $at');
    });
    log('---------- Start, OTB $version');
    await _readExitReasons();
  }

  /// Writes a line to the log (with the time).
  static void log(String text) {
    final file = _log;
    if (file == null) return;
    try {
      if (_logSize > _maxLog) {
        if (file.existsSync()) file.renameSync('${file.path}.1');
        _logSize = 0;
      }
      final line = '${DateTime.now().toIso8601String()}  ${redact(text)}\n';
      // not forced to the disk: it survives a crash of the app all the same
      file.writeAsStringSync(line, mode: io.FileMode.append);
      _logSize += line.length;
    } catch (_) {
      // a full disk must not end the app
    }
  }

  /// The whole log, the older part first.
  static String readLog() {
    final log = _log;
    if (log == null) return '(no log)';
    return [
      for (final file in [io.File('${log.path}.1'), log])
        if (file.existsSync()) utf8.decode(file.readAsBytesSync(), allowMalformed: true),
    ].join();
  }

  /// Takes out Google's tokens, wherever they may have got into a text.
  static String redact(String text) {
    final token = _prefs?.getString('google_refresh_token') ?? '';
    if (token.isNotEmpty) text = text.replaceAll(token, '(token)');
    return text.replaceAll(_tokens, '(token)');
  }

  static final _tokens = RegExp(r'ya29\.[\w.-]+|\b1//[\w-]{20,}|GOCSPX-[\w-]+|Bearer [\w.-]+');

  /// The stored settings that may go into a report (settings.dart); of any
  /// other, such as the Google sign-in, only the name.
  static const _public = {
    'active_book',
    'animation_speed',
    'autoplay_speed',
    'black_book_name',
    'black_book_path',
    'book_arrow',
    'coordinates',
    'empty_slot_used',
    'engine_lines',
    'engine_seconds',
    'google_play',
    'note_tip_shown',
    'session',
    'white_book_name',
    'white_book_path',
    _pendingKey,
    _exitSeenKey,
    _booksKey,
  };

  static Map<String, Object?> settings() => {
    for (final key in (_prefs?.getKeys().toList() ?? <String>[])..sort())
      key: _public.contains(key) ? _prefs!.get(key) : '(set, not in the report)',
  };

  /// Writes an error to the log; [prompt]: offer a report at the next start.
  static void record(String what, Object error, StackTrace? stack, {bool prompt = true}) {
    String now;
    try {
      now = status?.call() ?? 'not known yet';
    } catch (error) {
      now = 'unknown ($error)';
    }
    log('$what: $error\nState: $now${stack == null ? '' : '\n$stack'}');
    if (prompt) _prefs?.setBool(_pendingKey, true);
  }

  /// Whether a crash or an error happened since the last report (or the
  /// last "Not now").
  static bool get reportPending => _prefs?.getBool(_pendingKey) ?? false;

  static void dismissReport() => _prefs?.setBool(_pendingKey, false);

  /// Whether the user's reports include the books and notes.
  static bool get includeBooks => _prefs?.getBool(_booksKey) ?? false;
  static set includeBooks(bool v) => _prefs?.setBool(_booksKey, v);

  /// Android's record of how the app ended before (crash, native crash,
  /// app not responding), the ones not seen yet: into the log, and a
  /// report is offered.
  static Future<void> _readExitReasons() async {
    try {
      final seen = _prefs?.getInt(_exitSeenKey) ?? 0;
      final json = await channel.invokeMethod<String>('exitReasons', seen);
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
}
