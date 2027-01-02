// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// Talks to the shared book logic (core/otb_core.py), which runs in Python
// via Chaquopy: Dart -> MethodChannel -> Kotlin (MainActivity) ->
// otb_bridge.py. Every call answers with JSON.

import 'dart:convert';

import 'package:dartchess/dartchess.dart';
import 'package:flutter/services.dart';

import 'diagnostics.dart';

class BookInfo {
  const BookInfo({required this.color, required this.entries, this.notesProblem});

  /// "White", "Black", "Both" or null (book without a color marker)
  final String? color;
  final int entries;

  /// Why the notes file next to the book is not used (another book's notes,
  /// damaged), or null.
  final String? notesProblem;
}

/// A picked file: a Polyglot book, or an .otb package (book with notes).
class PickedBook {
  const PickedBook({required this.package, required this.color, this.name, this.notes = 0});

  final bool package;
  final String? color;
  final String? name; // a package: the book's file name
  final int notes; // a package: how many notes it holds
}

class BookMove {
  const BookMove({
    required this.move,
    required this.san,
    required this.weight,
    this.star = false,
    this.starred = false,
  });

  /// Castling as the king's own move (e1g1), as the board draws arrows.
  final NormalMove move;
  final String san;
  final int weight;

  /// Starred, or on a star line already.
  final bool star;

  /// The move itself is starred (the strip's window glows on it).
  final bool starred;
}

/// The star of the move that led to the position: [book] it is a book
/// move, [own] it is starred, [line] an earlier move is.
class StarState {
  const StarState({this.book = false, this.own = false, this.line = false});

  final bool book;
  final bool own;
  final bool line;

  static StarState fromJson(dynamic json) => StarState(
    book: json['book'] as bool? ?? false,
    own: json['own'] as bool? ?? false,
    line: json['line'] as bool? ?? false,
  );
}

/// One move order to a position: the moves from the starting position.
class MoveOrder {
  const MoveOrder({required this.moves, required this.sans});

  final List<NormalMove> moves;
  final List<String> sans;
}

/// A started Google sign-in: enter [userCode] at [verificationUrl];
/// [error] when it could not be started.
class SignInCode {
  const SignInCode({
    required this.error,
    required this.deviceCode,
    required this.userCode,
    required this.verificationUrl,
    required this.interval,
    required this.expiresIn,
  });

  final String? error;
  final String deviceCode;
  final String userCode;
  final String verificationUrl;
  final int interval;
  final int expiresIn;
}

/// The answer of a book's sync: [status] "ok" (text: what happened),
/// "decide" (text: why the user has to choose), "signed_out" or "error".
class SyncAnswer {
  const SyncAnswer({
    required this.status,
    required this.text,
    this.canMerge = false,
    this.empty = false,
    this.deletes = 0,
  });

  final String status;
  final String text;
  final bool canMerge;

  /// "decide": the device's book has no moves, the one on Drive has.
  final bool empty;

  /// "decide": the sync would delete this many moves on Drive; the answers
  /// are then "keep" and "delete".
  final int deletes;
}

/// A book on Google Drive. [side]: "White", "Black" or null (either).
class DriveBook {
  const DriveBook({required this.name, required this.side, required this.moves, required this.modified});

  final String name;
  final String? side;
  final int moves;
  final DateTime? modified;
}

/// Google's sign-in through Play Services (MainActivity, "otb/google"):
/// the sheet asks once; afterwards access tokens come without asking.
class GoogleAuth {
  static const _channel = MethodChannel('otb/google');

  /// Play Services are there (not on devices without Google, e.g. many
  /// F-Droid users): else the code sign-in.
  static Future<bool> available() async {
    try {
      return await _channel.invokeMethod<bool>('available') ?? false;
    } on Object {
      return false;
    }
  }

  /// An access token for OTB's Drive folder; null when the user cancelled.
  /// Not [interactive]: throws instead of showing Google's sheet.
  static Future<String?> authorize({bool interactive = true}) =>
      _channel.invokeMethod<String>('authorize', interactive);

  /// Forgets a token that Google no longer takes.
  static Future<void> clearToken(String token) => _channel.invokeMethod('clearToken', token);
}

class CoreBridge {
  static const _channel = MethodChannel('otb/core');

  /// Calls whose arguments or answers hold notes or the Google sign-in: only
  /// their names go into the log.
  static const _private = {
    'note',
    'set_note',
    'sign_in_start',
    'sign_in_poll',
    'sign_out',
    'sync_book',
    'drive_books',
    'open_drive_book',
    'pgn_players',
    'import_pgn',
  };

  /// The calls the core has not answered yet, for a problem report.
  static final Map<int, String> waiting = {};
  static int _calls = 0;
  static String _lastSyncCheck = '';

  static String _short(String text) => text.length > 400 ? '${text.substring(0, 400)}…' : text;

  /// What the core has open now, for a problem report.
  static Future<dynamic> debugState() => _call('debug_state', []);

  /// Calls the core; the call goes into the log, an error too (with Python's
  /// traceback) and on to the caller, who shows it.
  static Future<String?> _invoke(String method, [List<Object>? args]) async {
    final call = ++_calls;
    final private = _private.contains(method);
    final text = private ? method : '$method(${_short((args ?? const []).join(', '))})';
    final watch = Stopwatch()..start();
    waiting[call] = '$text, since ${DateTime.now().toIso8601String()}';
    try {
      final answer = await _channel.invokeMethod<String>(method, args);
      final result = private ? '${answer?.length ?? 0} characters' : _short(answer ?? 'null');
      // asked every two seconds: only what is new
      if (method != 'debug_state' && (method != 'sync_check' || result != _lastSyncCheck)) {
        Diagnostics.log('Core #$call $text, ${watch.elapsedMilliseconds} ms: $result');
      }
      if (method == 'sync_check') _lastSyncCheck = result;
      return answer;
    } on PlatformException catch (error) {
      Diagnostics.log('Core error in $method: ${error.message}\n${error.details ?? ''}');
      rethrow;
    } finally {
      waiting.remove(call);
    }
  }

  static Future<BookInfo> openBook(String path) async {
    final json = jsonDecode(await _invoke('open_book', [path]) ?? '{}');
    return BookInfo(
      color: json['color'] as String?,
      entries: json['entries'] as int? ?? 0,
      notesProblem: json['notes_problem'] as String?,
    );
  }

  /// What a picked file is, without replacing the open book.
  static Future<PickedBook> inspectBook(String path) async {
    final json = await _call('inspect_book', [path]);
    return PickedBook(
      package: json['package'] as bool,
      color: json['color'] as String?,
      name: json['name'] as String?,
      notes: json['notes'] as int? ?? 0,
    );
  }

  /// Starts Google's device sign-in: the code to enter at the address.
  static Future<SignInCode> signInStart() async {
    final json = await _call('sign_in_start', []);
    return SignInCode(
      error: json['error'] as String?,
      deviceCode: json['device_code'] as String? ?? '',
      userCode: json['user_code'] as String? ?? '',
      verificationUrl: json['verification_url'] as String? ?? 'https://www.google.com/device',
      interval: json['interval'] as int? ?? 5,
      expiresIn: json['expires_in'] as int? ?? 1800,
    );
  }

  /// The refresh token once the user allowed access, null while waiting;
  /// throws the reason as a String when refused or expired.
  static Future<String?> signInPoll(String deviceCode) async {
    final json = await _call('sign_in_poll', [deviceCode]);
    if (json['error'] != null) throw json['error'] as String;
    return json['token'] as String?;
  }

  /// Withdraws OTB's access to the Google Drive.
  static Future<void> signOut(String token) => _call('sign_out', [token]);

  /// Syncs the book file at [path] with [name] on Google Drive
  /// (otb_sync.sync_book); [decision] answers an earlier "decide".
  /// [kind]: "access" (a token from [GoogleAuth]) or "device" (from the
  /// code sign-in).
  static Future<SyncAnswer> syncBook(
    String token,
    String kind,
    String stateDir,
    String path,
    String name, [
    String decision = '',
  ]) async {
    final json = await _call('sync_book', [token, kind, stateDir, path, name, decision]);
    return SyncAnswer(
      status: json['status'] as String,
      text: json['text'] as String? ?? json['reason'] as String? ?? '',
      canMerge: json['can_merge'] as bool? ?? false,
      empty: json['empty'] as bool? ?? false,
      deletes: json['deletes'] as int? ?? 0,
    );
  }

  /// Which of the book files at [paths] changed since their last sync
  /// (unsynced), which of them can be sent without asking the user (send),
  /// and which it is time to sync now (due).
  static Future<({List<String> unsynced, List<String> send, List<String> due, List<String> waiting})> syncCheck(
    List<String> paths,
  ) async {
    final json = await _call('sync_check', [jsonEncode(paths)]);
    List<String> list(String key) => (json[key] as List).cast<String>();
    return (unsynced: list('unsynced'), send: list('send'), due: list('due'), waiting: list('waiting'));
  }

  /// A sync could not even start: [syncCheck] waits a minute.
  static Future<void> syncFailed() => _call('sync_failed', []);

  /// Takes what a sync in the background brought into the open book;
  /// whether there was anything.
  static Future<bool> refreshBook() async => (await _call('refresh_book', []))['changed'] as bool;

  /// The books on Google Drive, the last changed first; null with an answer
  /// that tells the problem. [token], [kind]: as for [syncBook].
  static Future<(List<DriveBook>?, SyncAnswer)> driveBooks(String token, String kind) async {
    final json = await _call('drive_books', [token, kind]);
    final answer = SyncAnswer(status: json['status'] as String, text: json['text'] as String? ?? '');
    if (answer.status != 'ok') return (null, answer);
    return (
      [
        for (final book in (json['books'] as List).cast<Map<String, dynamic>>())
          DriveBook(
            name: book['name'] as String,
            side: book['side'] as String?,
            moves: book['moves'] as int,
            modified: DateTime.tryParse(book['modified'] as String)?.toLocal(),
          ),
      ],
      answer,
    );
  }

  /// Copies a book on Google Drive with its notes to [path]; status
  /// "occupied": another book is there (call again with [replace]).
  static Future<SyncAnswer> openDriveBook(
    String token,
    String kind,
    String stateDir,
    String path,
    String name, {
    bool replace = false,
  }) async {
    final json = await _call('open_drive_book', [token, kind, stateDir, path, name, replace]);
    return SyncAnswer(status: json['status'] as String, text: json['text'] as String? ?? '');
  }

  /// Makes a picked file the book at [path]; a package brings its notes.
  static Future<void> installBook(String picked, String path) => _call('install_book', [picked, path]);

  /// Whether replacing the book at [path] would lose something: changed since
  /// it was last opened from a file, exported, shared or synced.
  static Future<bool> isUnsaved(String path) async => (await _call('is_unsaved', [path]))['unsaved'] as bool;

  /// The book at [path] was exported or shared, with or without its notes.
  static Future<void> markSaved(String path, bool withNotes) => _call('mark_saved', [path, withNotes]);

  /// Writes the open book with its notes as one .otb file.
  static Future<void> exportPackage(String path) => _call('export_package', [path]);

  /// The note on the position after [line], or "".
  static Future<String> note(List<NormalMove> line) async => (await _call('note', [_uci(line)]))['text'] as String;

  /// Writes the note on the position after [line]; "" removes it.
  static Future<void> setNote(List<NormalMove> line, String text) => _call('set_note', [_uci(line), text]);

  /// Book moves of the position after [line], most weighted first.
  static Future<List<BookMove>> bookMoves(List<NormalMove> line) async {
    final uci = line.map((m) => m.uci).join(' ');
    final json = jsonDecode(await _invoke('book_moves', [uci]) ?? '[]') as List;
    return [
      for (final m in json)
        BookMove(
          move: NormalMove.fromUci(m['uci'] as String),
          san: m['san'] as String,
          weight: m['weight'] as int,
          star: m['star'] as bool? ?? false,
          starred: m['starred'] as bool? ?? false,
        ),
    ];
  }

  // --- train mode: the rules are in otb_core.TrainingSession ----------

  /// Erases all training progress of the open book (every mastery to 0);
  /// the number of moves that had any.
  static Future<int> resetMastery() async {
    final json = jsonDecode(await _invoke('reset_mastery') ?? '{}');
    return json['moves'] as int? ?? 0;
  }

  /// Starts training in the position after [line]; the user plays
  /// [userColor] ("White" or "Black").
  /// [starOnly]: Stars mode. stars: the book has star lines.
  static Future<({bool stars, TrainRound round})> trainStart(
    List<NormalMove> line,
    String userColor, {
    bool starOnly = false,
  }) async {
    final json = jsonDecode(
      await _invoke('train_start', [line.map((m) => m.uci).join(' '), userColor, starOnly]) ?? '{}',
    );
    return (stars: json['stars'] == true, round: TrainRound.fromJson(json));
  }

  /// The star of the last move of [line].
  static Future<StarState> starState(List<NormalMove> line) async =>
      StarState.fromJson(await _call('star_state', [line.map((m) => m.uci).join(' ')]));

  /// Stars the last move of [line] or takes its star away.
  static Future<StarState> toggleStar(List<NormalMove> line) async =>
      StarState.fromJson(await _call('toggle_star', [line.map((m) => m.uci).join(' ')]));

  /// The next step of the line: the other side's move (already played in
  /// the session), the user's turn, or the end of the line.
  static Future<TrainStep> trainNext() async {
    final json = jsonDecode(await _invoke('train_next') ?? '{}');
    if (json['complete'] == true) {
      return TrainStep.complete(
        round: TrainRound.fromJson(json),
        clean: json['clean'] == true,
        joined: json['joined'] == true,
      );
    }
    final opponent = json['opponent'] as String?;
    return opponent != null ? TrainStep.opponent(NormalMove.fromUci(opponent)) : const TrainStep.user();
  }

  /// The user's move: right (a book move) or wrong; star: the first right
  /// move onto a star line of the training line; other: right, but all lines
  /// after it are trained, the user's other book move is asked.
  static Future<({bool right, bool star, bool other})> trainAnswer(NormalMove move) async {
    final json = jsonDecode(await _invoke('train_answer', [move.uci]) ?? '{}');
    return (right: json['right'] == true, star: json['star'] == true, other: json['other'] == true);
  }

  /// The user's book moves for the hint (costs mastery once per move).
  static Future<List<NormalMove>> trainHint() async {
    final json = jsonDecode(await _invoke('train_hint') ?? '{}');
    return [for (final m in json['moves'] as List? ?? []) NormalMove.fromUci(m as String)];
  }

  /// Back to where the training started, for the next line.
  static Future<TrainRound> trainRestart() async =>
      TrainRound.fromJson(jsonDecode(await _invoke('train_restart') ?? '{}'));

  /// All lines are trained: the same lines again.
  static Future<TrainRound> trainNewRound() async =>
      TrainRound.fromJson(jsonDecode(await _invoke('train_new_round') ?? '{}'));

  /// The opening [line] is in, the most specific name along it: (ECO code,
  /// name), or null before the first named position.
  static Future<(String, String)?> opening(List<NormalMove> line) async {
    final found = await _call('opening', [_uci(line)]);
    return found == null ? null : (found['eco'] as String, found['name'] as String);
  }

  // --- build mode: every change is written to the book file at once ------

  static String _uci(List<NormalMove> line) => line.map((m) => m.uci).join(' ');

  static Future<dynamic> _call(String method, List<Object> args) async =>
      jsonDecode(await _invoke(method, args) ?? 'null');

  /// Adds [move] after [line] to the book, or raises its weight by one.
  static Future<void> addMove(List<NormalMove> line, NormalMove move) => _call('add_move', [_uci(line), move.uci]);

  /// The plies of [line] whose move is not in the book; fresh: without those
  /// that came before in the line already (a repeated position).
  static Future<({Set<int> plies, Set<int> fresh})> missingMoves(List<NormalMove> line) async {
    final json = await _call('missing_moves', [_uci(line)]);
    Set<int> plies(String name) => {for (final p in json[name] as List? ?? []) p as int};
    return (plies: plies('plies'), fresh: plies('new'));
  }

  /// Adds the moves of [line] that are not in the book; returns how many.
  static Future<int> saveLine(List<NormalMove> line) async => (await _call('save_line', [_uci(line)]))['added'] as int;

  /// Takes the moves of the last [saveLine] out again; false if the book
  /// changed since.
  static Future<bool> undoSaveLine() async => (await _call('undo_save_line', []))['undone'] == true;

  static Future<void> setWeight(List<NormalMove> line, NormalMove move, int weight) =>
      _call('set_weight', [_uci(line), move.uci, '$weight']);

  /// How many following moves would be deleted with [move].
  static Future<int> deleteCount(List<NormalMove> line, NormalMove move) async =>
      (await _call('delete_count', [_uci(line), move.uci]))['following'] as int;

  /// Deletes [move] and every move that can no longer be reached.
  static Future<void> deleteMove(List<NormalMove> line, NormalMove move) =>
      _call('delete_move', [_uci(line), move.uci]);

  /// The players of a PGN file with their number of games, most games first.
  static Future<List<(String, int)>> pgnPlayers(String path) async => [
    for (final p in await _call('pgn_players', [path]) as List) (p['name'] as String, p['games'] as int),
  ];

  /// Imports a PGN file into the open book: every game, or only those in
  /// which one of [players] had [color] ("White", "Black" or "Both").
  /// Returns (games imported, games in the file, moves added or updated).
  static Future<(int, int, int)> importPgn(String path, List<String> players, String color) async {
    final r = await _call('import_pgn', [path, jsonEncode(players), color]);
    return (r['imported'] as int, r['games'] as int, r['moves'] as int);
  }

  /// Writes an empty book for [color] ("White" or "Black") at [path].
  static Future<void> newBook(String path, String color) => _call('new_book', [path, color]);

  /// Every move order to the position after [line], at most 500; the flag
  /// tells whether there were more.
  static Future<(List<MoveOrder>, bool)> transpositionsTo(List<NormalMove> line) async =>
      _moveOrders(await _call('transpositions_to', [_uci(line)]));

  static (List<MoveOrder>, bool) _moveOrders(dynamic r) => (
    [
      for (final l in r['lines'] as List)
        MoveOrder(
          moves: [for (final u in l['uci'] as List) NormalMove.fromUci(u as String)],
          sans: [for (final san in l['san'] as List) san as String],
        ),
    ],
    r['truncated'] as bool,
  );

  /// The plies of [line] after which the position is reached by more than
  /// one move order of the book (1 = after the first move).
  static Future<Set<int>> transpositionPlies(List<NormalMove> line) async => {
    for (final p in (await _call('transposition_plies', [_uci(line)]))['plies'] as List) p as int,
  };
}

/// The training round: the lines trained of all lines from where the
/// training started.
class TrainRound {
  const TrainRound({this.trained = 0, this.lines = 0, this.done = false});
  TrainRound.fromJson(Map<String, dynamic> json)
    : trained = json['trained'] as int? ?? 0,
      lines = json['lines'] as int? ?? 0,
      done = json['done'] == true;

  final int trained;
  final int lines;
  final bool done;
}

/// A step of a training line (CoreBridge.trainNext).
class TrainStep {
  const TrainStep.complete({required this.round, required this.clean, required this.joined})
    : complete = true,
      opponent = null;
  const TrainStep.user() : complete = false, opponent = null, round = null, clean = true, joined = false;
  const TrainStep.opponent(NormalMove this.opponent) : complete = false, round = null, clean = true, joined = false;

  /// The line is done, or there is none to train (see [round]).
  final bool complete;

  /// At the end: the round with this line, whether it went without a mistake
  /// or a hint, and whether other lines go on from here.
  final TrainRound? round;
  final bool clean;
  final bool joined;

  /// The other side's move; null on the user's turn or at the end.
  final NormalMove? opponent;
}
