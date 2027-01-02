// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The one screen of the app: notation line, board (full width, the Lichess
// board from chessground), book-move strip, and two rows of buttons below.

import 'dart:async';
import 'dart:convert';
import 'dart:io' as io;
import 'dart:math' as math;
import 'dart:ui' show ImageByteFormat;

import 'package:chessground/chessground.dart';
import 'package:dartchess/dartchess.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show listEquals, mapEquals;
import 'package:flutter/rendering.dart' show RenderRepaintBoundary;
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:url_launcher/url_launcher.dart';

import 'about.dart';
import 'arrows.dart';
import 'book_strip.dart';
import 'core_bridge.dart';
import 'diagnostics.dart';
import 'engine.dart';
import 'glow.dart';
import 'main.dart' show lime;
import 'notation_line.dart';
import 'path_icon.dart';
import 'report.dart';
import 'settings.dart';

/// Arrows shaped as on lichess.org: lime for the book move in the strip's
/// window (drawn on top), pale blue for the engine's moves.
const _bookArrow = bookArrowStyle;
const _engineArrow = lichessPaleBlue;

/// A board in two plain colours, with the blue board's highlights.
ChessboardColorScheme _plainScheme(Color light, Color dark) => ChessboardColorScheme(
  lightSquare: light,
  darkSquare: dark,
  background: SolidColorChessboardBackground(lightSquare: light, darkSquare: dark),
  whiteCoordBackground: SolidColorChessboardBackground(lightSquare: light, darkSquare: dark, coordinates: true),
  blackCoordBackground: SolidColorChessboardBackground(
    lightSquare: light,
    darkSquare: dark,
    coordinates: true,
    orientation: Side.black,
  ),
  lastMove: ChessboardColorScheme.blue.lastMove,
  selected: ChessboardColorScheme.blue.selected,
  validMoves: ChessboardColorScheme.blue.validMoves,
  validPremoves: ChessboardColorScheme.blue.validPremoves,
);

/// Build mode: the board turns red, as on the desktop (otb.py: BOARD_COLORS).
final _buildColorScheme = _plainScheme(const Color(0xFFF6C4C4), const Color(0xFFC86A6A));

/// Train mode: the board turns a soft grey-green.
final _trainColorScheme = _plainScheme(const Color(0xFFDEE4DE), const Color(0xFF8FA48C));

/// The buttons' and the status line's fields: anthracite (it suits a dark
/// and a light surrounding); a disabled button darker.
const _buttonColor = Color(0xFF3A3D42);
const _buttonColorDisabled = Color(0xFF232528);

/// The modes' symbols and names, bright so they stand out on the dark
/// fields: blue (view), red (build), green (train); Stars is lime.
const _viewTextColor = Color(0xFF3DA5FF);
const _buildTextColor = Color(0xFFFF4545);
const _trainTextColor = Color(0xFF2EE65C);

/// Train mode: a right move gets a green check mark, a wrong one a red cross.
const _rightColor = Color(0xFF22AD38);

const _wrongColor = Color(0xFFE05555);

/// The sync mark on the book button's symbol: brighter, as it is small.

/// A plain white or black disc for the White and the Black book, the same
/// in dark and light mode; the grey rim keeps it visible on any background.
Widget _sideDisc(BookSide side) => Container(
  width: 22,
  height: 22,
  decoration: BoxDecoration(
    shape: BoxShape.circle,
    color: side == BookSide.white ? const Color(0xFFFFFFFF) : const Color(0xFF000000),
    border: Border.all(color: const Color(0xFF808080), width: 1.5),
  ),
);

class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.settings});

  final Settings settings;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> with WidgetsBindingObserver {
  Settings get settings => widget.settings;

  // The current line: moves as given by the board or the book (castling as
  // the king's own move, e1g1), with the position before each one.
  final List<NormalMove> _line = [];
  final List<String> _sans = [];
  final List<Position> _positions = [Chess.initial];
  int _ply = 0; // moves shown on the board

  List<BookMove> _bookMoves = [];
  // The text box below the board: the opening's name and, on a new line,
  // the note on the board's position, shown and written in every mode. See
  // _loadNote.
  final _noteController = TextEditingController();
  final _noteFocus = FocusNode();
  Timer? _noteTimer; // writes the text a moment after the last keystroke
  List<NormalMove>? _noteLine; // the position the box's text belongs to
  bool _noteReady = false; // false while the box loads: no typing into the old text
  int _noteRequest = 0; // answers to older requests are dropped
  final _noteScroll = ScrollController(); // more than two lines scroll
  bool _keyboardOpen = false;
  // the opening the line is in (ECO code, name), above the note
  (String, String)? _openingName;
  int _openingRequest = 0;
  final _noteLink = LayerLink(); // the first-time tip points at the note box

  /// The note box's text size, the same in every layout.
  static const _noteFont = 16.0;
  static const _smallestNoteFont = 13.0;
  // plies of the line after which the position is reached by several move
  // orders of the book
  Set<int> _transpositionPlies = {};

  /// The moves of the line that are not in the book, see
  /// [CoreBridge.missingMoves].
  ({Set<int> plies, Set<int> fresh}) _missing = (plies: {}, fresh: {});

  /// How many moves saving the line up to [ply] would add.
  int _newMoves(int ply) => _missing.fresh.where((p) => p <= ply).length;
  int? _selected = 0; // book move in the strip's window; null: the empty slot, no arrow
  bool _peeked = false; // the strip has shown its empty slot since the app started
  int _bookRequest = 0; // answers to older requests are dropped

  BookSide? _activeBook; // whose book is open
  bool _opening = false;
  Side _orientation = Side.white;

  Timer? _autoplay;

  Engine? _engine;
  bool _engineOn = false;
  List<EngineMove> _engineMoves = const []; // best moves so far for the position shown
  String? _evaluation; // "+0.35", White's point of view

  // View mode: explore the book, nothing is saved. Build mode (red board):
  // every move played is saved to the book at once, and book moves can be
  // edited (long press) and PGN files imported. Train mode (green board):
  // the book moves are hidden, the user plays them from memory.
  _Mode _mode = _Mode.view;
  bool get _buildMode => _mode == _Mode.build;
  bool get _trainMode => _mode == _Mode.train || _mode == _Mode.trainStar;

  /// The transposition area below the board, while it is open.
  ({List<MoveOrder> orders, bool truncated})? _transpositions;
  final _transpositionScroll = ScrollController();

  late final ChessboardController _board = ChessboardController(game: _game());

  late final AppLifecycleListener _lifecycle;

  /// Sync Books: a mark on the book button's symbol; null when not signed in.
  _SyncState? _syncState;
  bool _startSync = false; // the sync at startup, until the book is open
  Timer? _syncWatch;
  bool _syncChecking = false;
  Future<void>? _backgroundSync; // the one going on; it doesn't lock the screen
  DateTime _lastFetch = DateTime.now(); // when all books were last synced

  /// Closing the keyboard (Back) ends the writing in the note box.
  @override
  void didChangeMetrics() {
    if (!mounted) return;
    final open = View.of(context).viewInsets.bottom > 0;
    if (_keyboardOpen && !open) _noteFocus.unfocus();
    _keyboardOpen = open;
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    // the screen is saved whenever the app leaves the screen (Back, Home,
    // another app), and comes back as it was at the next start
    _lifecycle = AppLifecycleListener(
      onHide: () {
        Diagnostics.log('App hidden');
        _saveSession();
        // Android may pause the app any moment: the last changes go now
        // (else when the app is back)
        _checkSynced(leaving: true);
      },
      onShow: () {
        Diagnostics.log('App shown');
        // what other devices changed meanwhile
        if (DateTime.now().difference(_lastFetch) > const Duration(seconds: 5)) _syncInBackground(_syncedPaths);
      },
    );
    Diagnostics.status = _diagnosticStatus;
    // in use the note box has a frame, and two lines on short screens too
    _noteFocus.addListener(() {
      if (!mounted) return;
      if (_noteOpen && !_noteFocus.hasFocus) return _closeNote();
      setState(() {});
    });
    // signed in to Google Drive: the books are synced first, then opened
    _syncState = settings.googleSignedIn ? _SyncState.unsynced : null;
    _syncWatch = Timer.periodic(const Duration(seconds: 2), (_) => _checkSynced());
    final side = settings.activeBook;
    Future<void> started = Future.value();
    if (side != null && _hasBook(side)) {
      _startSync = settings.googleSignedIn;
      started = (settings.googleSignedIn ? _syncBooks(quiet: true, reactivate: false) : Future<void>.value())
          .then((_) => _activate(side))
          .whenComplete(() {
            if (mounted) setState(() => _startSync = false);
          })
          .then((_) => _restoreSession(side));
    }
    // after a crash or an error: offer to send a report, once the screen is as
    // it was (or if that takes too long)
    if (Diagnostics.reportPending) {
      started
          .timeout(const Duration(seconds: 10), onTimeout: () {})
          .then((_) => Future<void>.delayed(const Duration(milliseconds: 500)))
          .whenComplete(() {
            if (mounted) _offerReport();
          });
    }
  }

  // --- problem reports -------------------------------------------------

  final _screenKey = GlobalKey(); // for the picture of the screen

  /// After a crash or an error: asks whether to send a report by email.
  Future<void> _offerReport() => _sendReport(afterCrash: true);

  /// Report a Problem: everything about this moment is kept first, then the
  /// user is asked (report.dart).
  Future<void> _sendReport({bool afterCrash = false}) async {
    final state = _stateNow();
    final problems = _inconsistencies();
    Uint8List? screen;
    try {
      await WidgetsBinding.instance.endOfFrame; // the menu is closed
      final boundary = _screenKey.currentContext!.findRenderObject() as RenderRepaintBoundary;
      final image = await boundary.toImage(pixelRatio: 2);
      screen = (await image.toByteData(format: ImageByteFormat.png))?.buffer.asUint8List();
      image.dispose();
    } catch (error) {
      Diagnostics.log('No picture of the screen: $error');
    }
    problems.addAll(await _coreInconsistencies());
    if (!mounted) return;
    if (!await reportProblem(context, (state: state, problems: problems, screen: screen), afterCrash: afterCrash)) {
      _message('Could not create the report. Please write to $reportAddress');
    }
  }

  /// All of the screen's state, for a problem report. Notes: only their length.
  Map<String, Object?> _stateNow() {
    final media = MediaQuery.of(context);
    return {
      'time': DateTime.now().toIso8601String(),
      'mode': _mode.name,
      'book': {
        'open': _activeBook?.marker,
        'opening': _opening,
        for (final side in BookSide.values)
          side.name: {'name': settings.bookName(side), 'path': settings.bookPath(side), 'exists': _hasBook(side)},
      },
      'line': {
        'moves': _line.map((m) => m.uci).join(' '),
        'san': _moveOrderText(_sans),
        'ply': _ply,
        'length': _line.length,
        'fen': _position.fen,
        'opening': '$_openingName',
        'transposition_plies': _transpositionPlies.toList(),
        'not_in_book_plies': _missing.plies.toList(),
      },
      'board': {
        'fen': _board.fen,
        'last_move': _board.lastMove?.uci,
        'interactive': _board.interactive,
        'orientation': _orientation.name,
        'pieces': {for (final MapEntry(:key, :value) in _board.pieces.entries) key.name: value.fenChar},
      },
      'book_moves': {
        'moves': [
          for (final m in _bookMoves) {'uci': m.move.uci, 'san': m.san, 'weight': m.weight, 'starred': m.starred},
        ],
        'selected': _selected,
        'requests': _bookRequest,
      },
      'star': {'book_move': _star.book, 'starred': _star.own, 'on_star_line': _star.line},
      'note': {
        'line': _noteLine?.map((m) => m.uci).join(' '),
        'length': _noteController.text.length,
        'ready': _noteReady,
        'focus': _noteFocus.hasFocus,
        'unsaved': _noteTimer?.isActive ?? false,
      },
      'engine': {
        'on': _engineOn,
        'lines': settings.engineLines,
        'state': _engine?.describe() ?? 'not started',
        'moves': [for (final m in _engineMoves) '${m.move.uci} ${m.chances.toStringAsFixed(3)}'],
        'evaluation': _evaluation,
      },
      'training': {
        'start_ply': _trainStart,
        'your_turn': _yourTurn,
        'checking': _checking,
        'hint': _hint,
        'hint_moves': [for (final m in _hintMoves) m.uci],
        'round': '${_round.trained}/${_round.lines}, done: ${_round.done}',
        'feedback': _feedback?.name,
        'mark': '$_mark',
        'run': _trainRun,
        'has_stars': _hasStars,
        'star_found': _starFound,
      },
      'sync': {
        'state': _syncState?.name,
        'at_start': _startSync,
        'checking': _syncChecking,
        'running': _backgroundSync != null,
        'last_fetch': _lastFetch.toIso8601String(),
      },
      'screen': {
        'autoplay': _autoplay != null,
        'transpositions': _transpositions?.orders.length,
        'keyboard': _keyboardOpen,
        'size': '${media.size.width} x ${media.size.height}',
        'pixel_ratio': media.devicePixelRatio,
        'padding_top_bottom': [media.viewPadding.top, media.viewPadding.bottom],
        'keyboard_height': media.viewInsets.bottom,
        'text_size_16': media.textScaler.scale(16),
      },
      'core_calls_waiting': CoreBridge.waiting.values.toList(),
    };
  }

  /// What does not fit together in the state now, for a problem report.
  List<String> _inconsistencies() {
    final found = <String>[];
    try {
      if (_sans.length != _line.length || _positions.length != _line.length + 1) {
        found.add('Line of ${_line.length} moves, ${_sans.length} names, ${_positions.length} positions');
      }
      if (_ply < 0 || _ply > _line.length) found.add('Ply $_ply of ${_line.length}');
      Position pos = Chess.initial;
      for (var i = 0; i < _line.length; i++) {
        final move = pos.normalizeMove(_line[i]);
        if (!pos.isLegal(move)) {
          found.add('Move ${i + 1} of the line, ${_line[i].uci}, is illegal in ${pos.fen}');
          break;
        }
        final (next, san) = pos.makeSan(move);
        if (i < _sans.length && san != _sans[i]) found.add('Move ${i + 1} is $san, shown as ${_sans[i]}');
        if (i + 1 < _positions.length && next.fen != _positions[i + 1].fen) {
          found.add('Position after move ${i + 1} is ${next.fen}, kept as ${_positions[i + 1].fen}');
        }
        pos = next;
      }
      final shown = _position;
      if (_board.fen != shown.fen) {
        found.add(
          'The board has ${_board.fen}, the line ${shown.fen}'
          '${_checking ? ' (a move in train mode is being checked: may be right)' : ''}',
        );
      }
      if (!mapEquals(_board.pieces, readFen(_board.fen))) found.add('The pieces drawn are not those of the board');
      for (final m in _bookMoves) {
        if (!shown.isLegal(shown.normalizeMove(m.move))) found.add('Book move ${m.move.uci} is illegal here');
      }
      for (final m in _engineMoves) {
        if (!shown.isLegal(shown.normalizeMove(m.move))) found.add('Engine move ${m.move.uci} is illegal here');
      }
      final selected = _selected;
      if (selected != null && selected > 0 && selected >= _bookMoves.length) {
        found.add('Book move $selected selected of ${_bookMoves.length}');
      }
      if (_noteReady && !listEquals(_noteLine, _line.sublist(0, _ply))) {
        found.add('The note shown belongs to another position');
      }
      if (_activeBook != settings.activeBook) {
        found.add('Open book ${_activeBook?.name}, in the settings ${settings.activeBook?.name}');
      }
    } catch (error) {
      found.add('Could not check further: $error');
    }
    return found;
  }

  /// The same between the screen and the core (which may hang).
  Future<List<String>> _coreInconsistencies() async {
    if (_activeBook == null) return [];
    final found = <String>[];
    try {
      final line = _line.sublist(0, _ply);
      final shown = [for (final m in _bookMoves) m.move.uci];
      final training = _trainMode && _yourTurn;
      final moves = await CoreBridge.bookMoves(line).timeout(const Duration(seconds: 3));
      final book = [for (final m in moves) m.move.uci];
      if (!listEquals(shown, book)) found.add('Book moves shown: $shown, in the book: $book');
      final core = await CoreBridge.debugState().timeout(const Duration(seconds: 3));
      final path = core['book']?['path'];
      if (path != settings.bookPath(_activeBook!)) found.add('The core has the book $path open');
      final session = core['training'];
      if (training && session != null && !_samePosition(session['fen'] as String, _positions[line.length].fen)) {
        found.add('The training is at ${session['fen']}, the board at ${_positions[line.length].fen}');
      }
    } catch (error) {
      found.add('The book did not answer: $error');
    }
    return found;
  }

  /// Without the move counters and the en passant square, which the two chess
  /// libraries may write differently.
  static bool _samePosition(String a, String b) => a.split(' ').take(3).join(' ') == b.split(' ').take(3).join(' ');

  void _saveSession() {
    _flushNote(); // the app may be closed from the background
    final side = _activeBook;
    if (side == null) return;
    settings.session = jsonEncode({
      'book': side.name,
      'line': [for (final m in _line) m.uci],
      'ply': _ply,
      if (_trainMode) 'trainStart': _trainStart,
      'mode': _mode.name,
      'orientation': _orientation.name,
    });
  }

  /// The line, move, mode and board orientation the app was left with, if
  /// that was in the book of [side]. A training begins again where it was
  /// started, not at the move it was left at: else only the lines from there
  /// would be trained.
  void _restoreSession(BookSide side) {
    final json = settings.session;
    Diagnostics.log('Back to where the app was left: $json');
    if (json == null || !mounted || _activeBook != side) return;
    try {
      final s = jsonDecode(json) as Map<String, dynamic>;
      if (s['book'] != side.name) return;
      var moves = [for (final uci in (s['line'] as List).cast<String>()) NormalMove.fromUci(uci)];
      final trainStart = s['trainStart'] as int?;
      if (trainStart != null) moves = moves.take(trainStart).toList();
      if (moves.isNotEmpty) {
        _loadLine(moves);
        _goTo((s['ply'] as int).clamp(0, _line.length));
      }
      setState(
        () => _orientation = Side.values.firstWhere((v) => v.name == s['orientation'], orElse: () => _orientation),
      );
      final mode = _Mode.values.firstWhere((v) => v.name == s['mode'], orElse: () => _Mode.view);
      _setMode(mode);
    } catch (_) {
      settings.session = null; // unreadable: start afresh
    }
  }

  @override
  void dispose() {
    _syncWatch?.cancel();
    _lifecycle.dispose();
    _autoplay?.cancel();
    _engine?.dispose();
    _transpositionScroll.dispose();
    _board.dispose();
    _noteTimer?.cancel();
    _noteController.dispose();
    WidgetsBinding.instance.removeObserver(this);
    _noteFocus.dispose();
    _noteScroll.dispose();
    super.dispose();
  }

  Position get _position => _positions[_ply];

  GameData _game() {
    final pos = _positions[_ply];
    return GameData(
      fen: pos.fen,
      lastMove: _ply > 0 ? _line[_ply - 1] : null,
      playerSide: PlayerSide.both,
      sideToMove: pos.turn,
      validMoves: makeLegalMoves(pos),
      kingSquareInCheck: pos.isCheck ? pos.board.kingOf(pos.turn) : null,
    );
  }

  // --- moving through the line -----------------------------------------

  void _goTo(int ply) {
    ply = ply.clamp(0, _line.length);
    setState(() => _ply = ply);
    Diagnostics.log('Position ${_diagnosticStatus()}');
    _board.updatePosition(_game());
    _loadBookMoves();
    _loadStar();
    if (_engineOn && _autoplay == null) _analyse(); // no engine while replaying
  }

  // --- engine ----------------------------------------------------------

  /// Engine on: Stockfish thinks about each position shown for 4 seconds
  /// and its best move is drawn as a blue arrow. Off: no arrow.
  /// What the screen shows, for a problem report and the error log.
  String _diagnosticStatus() =>
      'mode ${_mode.name}, book ${_activeBook?.marker ?? 'none'}, '
      'line "${_line.map((m) => m.uci).join(' ')}" at ply $_ply, '
      'engine ${_engineOn ? 'on' : 'off'} (${_engine?.describe() ?? 'not started'})';

  void _toggleEngine() {
    Diagnostics.log('Engine ${_engineOn ? 'off' : 'on'}: ${_diagnosticStatus()}');
    setState(() {
      _engineOn = !_engineOn;
      _engineMoves = const [];
      _evaluation = null;
    });
    if (_engineOn) {
      _analyse();
    } else {
      _engine?.stop();
    }
  }

  /// The evaluation in the top line: plays the engine's best move (the blue
  /// arrow), as if the user had made it on the board. Nothing yet for the
  /// position shown: does nothing.
  void _playEngineMove() {
    final move = _engineMoves.firstOrNull?.move;
    if (_engineOn && _autoplay == null && move != null) _play(move);
  }

  Future<void> _analyse() async {
    setState(() {
      _engineMoves = const [];
      _evaluation = null;
    });
    _engine ??= Engine((moves, evaluation) {
      if (!mounted || !_engineOn) return;
      setState(() {
        _engineMoves = moves;
        _evaluation = evaluation ?? _evaluation;
      });
    });
    try {
      await _engine!.analyse(
        _line.sublist(0, _ply),
        lines: math.max(1, settings.engineLines),
        seconds: settings.engineSeconds,
      );
    } catch (error, stack) {
      Diagnostics.record('Engine error', error, stack, prompt: false);
      setState(() => _engineOn = false);
      _message('Could not start the engine: $error');
    }
  }

  /// Plays a move from the current position. If it is the next move of the
  /// line, the rest of the line is kept; otherwise the line continues with it.
  /// Build mode: the move is added to the book (or its weight raised by one),
  /// also when it is a book move or the line's next move, as on the desktop.
  void _play(NormalMove move) {
    Diagnostics.log('Move ${move.uci} at ply $_ply (${_mode.name}, book ${_activeBook?.marker ?? 'none'})');
    if (_trainMode) {
      _trainMove(move);
      return;
    }
    final pos = _position;
    final normalized = pos.normalizeMove(move);
    if (!pos.isLegal(normalized)) return;
    if (_buildMode && _activeBook != null) {
      _closeUndo(); // the move could follow the saved line
      // Python works through the calls in order, so the book moves loaded
      // below already see this change
      CoreBridge.addMove(_line.sublist(0, _ply), move).catchError((Object error) {
        _message('Could not save the move: $error');
      });
    }
    _append(move);
  }

  /// Makes a legal move from the current position the next move of the line:
  /// if it already is, the rest of the line is kept, otherwise the line
  /// continues with it.
  void _append(NormalMove move) {
    final pos = _position;
    final normalized = pos.normalizeMove(move);
    if (_ply < _line.length && pos.normalizeMove(_line[_ply]) == normalized) {
      _goTo(_ply + 1);
      return;
    }
    final (next, san) = pos.makeSan(normalized);
    _line
      ..removeRange(_ply, _line.length)
      ..add(move);
    _sans
      ..removeRange(_ply, _sans.length)
      ..add(san);
    _positions
      ..removeRange(_ply + 1, _positions.length)
      ..add(next);
    _goTo(_ply + 1);
  }

  Future<void> _loadBookMoves() async {
    _loadNote();
    _loadOpening();
    final request = ++_bookRequest;
    final line = _line.sublist(0, _ply);
    final moves = _activeBook == null ? <BookMove>[] : await CoreBridge.bookMoves(line);
    final transpositions = _activeBook == null ? <int>{} : await CoreBridge.transpositionPlies(List.of(_line));
    final missing = _activeBook == null
        ? (plies: <int>{}, fresh: <int>{})
        : await CoreBridge.missingMoves(List.of(_line));
    if (request != _bookRequest || !mounted) return;
    setState(() {
      _bookMoves = moves;
      _selected = 0;
      _transpositionPlies = transpositions;
      _missing = missing;
    });
  }

  // --- saving a line ---------------------------------------------------

  ScaffoldFeatureController<SnackBar, SnackBarClosedReason>? _undo; // the message with Undo, while it is shown
  double _buttonsHeight = 0;

  void _closeUndo() => _undo?.close();

  /// Saves the moves of [line] that are not in the book yet, in view mode
  /// too; those in it stay as they are. A message offers to undo it.
  Future<void> _saveLine(List<NormalMove> line) async {
    final side = _activeBook;
    if (side == null) return;
    _closeUndo();
    try {
      final added = await CoreBridge.saveLine(line);
      Diagnostics.log('Line saved up to ply ${line.length}: $added new moves');
      if (!mounted) return;
      if (added > 0) _offerUndo(added, side);
    } catch (error) {
      _message('Could not save the line: $error');
    }
    _loadBookMoves();
    _loadStar();
  }

  void _offerUndo(int added, BookSide side) {
    final book = (settings.bookName(side) ?? 'the book').replaceFirst(RegExp(r'\.bin$'), '');
    final undo = _undo = ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('${_moves(added)} saved to $book'),
        // right above the buttons, which stay free
        behavior: SnackBarBehavior.floating,
        margin: EdgeInsets.fromLTRB(8, 0, 8, _buttonsHeight),
        duration: const Duration(seconds: 8),
        persist: false, // with an action it would stay until tapped
        showCloseIcon: true,
        action: SnackBarAction(label: 'Undo', onPressed: _undoSaveLine),
      ),
    );
    undo.closed.then((_) {
      if (identical(_undo, undo)) _undo = null;
    });
  }

  Future<void> _undoSaveLine() async {
    try {
      final undone = await CoreBridge.undoSaveLine();
      Diagnostics.log('Line taken out again: $undone');
      if (!undone) _message('The book has changed since: nothing undone');
    } catch (error) {
      _message('Could not change the book: $error');
    }
    if (!mounted) return;
    _loadBookMoves();
    _loadStar();
  }

  static String _moves(int count) => count == 1 ? '1 move' : '$count moves';
  static String _newMovesText(int count) => count == 1 ? '1 new move' : '$count new moves';

  /// The button in the book strip and a long press on a move in the notation
  /// line: asks, then saves the line up to [ply].
  Future<void> _askSaveLine(int ply) async {
    final count = _newMoves(ply);
    if (count == 0) {
      _message('Every move up to here is in the book');
      return;
    }
    final line = _line.sublist(0, ply);
    final sure = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Saving Line'),
        content: Text('Save ${_newMovesText(count)} to book.\n\nAre you sure?'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('No')),
          TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Yes')),
        ],
      ),
    );
    if (sure == true && mounted) await _saveLine(line);
  }

  /// Beyond the book there are no book moves: in their place the button that
  /// saves the line up to the position on the board.
  Widget _saveLineButton(_Layout layout) => SizedBox(
    height: layout.strip,
    child: Center(
      child: FittedBox(
        fit: BoxFit.scaleDown,
        child: TextButton.icon(
          onPressed: () => _askSaveLine(_ply),
          icon: Icon(Icons.playlist_add, size: layout.stripFont * 1.2),
          label: Text(
            'Save line (${_newMovesText(_newMoves(_ply))})',
            style: TextStyle(fontSize: layout.stripFont * 0.8),
          ),
        ),
      ),
    ),
  );

  // --- stars -----------------------------------------------------------

  /// The star of the move that led to the position on the board.
  StarState _star = const StarState();
  int _starRequest = 0;

  Future<void> _loadStar() async {
    final request = ++_starRequest;
    final star = _activeBook == null || _ply == 0
        ? const StarState()
        : await CoreBridge.starState(_line.sublist(0, _ply));
    if (request == _starRequest && mounted) setState(() => _star = star);
  }

  /// The star button: stars the move that led to the position, or takes
  /// its star away (any mode).
  Future<void> _toggleStar() async {
    if (_activeBook == null || _ply == 0) return; // the button is off then
    if (!_star.book) {
      _message('Not a book move: only book moves get a star');
      return;
    }
    final star = await CoreBridge.toggleStar(_line.sublist(0, _ply));
    if (!mounted) return;
    ++_starRequest;
    setState(() => _star = star);
    Diagnostics.log('Star ${star.own ? 'set' : 'removed'} at ply $_ply');
    if (!_trainMode) _loadBookMoves(); // the golden frames
  }

  // --- autoplay --------------------------------------------------------

  /// Plays the current line from the position on the board to its end; at
  /// the end already: all of it, from the starting position. Without arrows;
  /// the engine waits until the replay stops.
  void _playLine() {
    if (_line.isEmpty) return;
    _engine?.stop();
    _autoplay = Timer.periodic(settings.autoplaySpeed.autoplay, (_) => _autoplayStep());
    if (_ply >= _line.length) {
      _goTo(0);
    } else {
      _autoplayStep();
    }
  }

  void _autoplayStep() {
    if (_ply < _line.length) _goTo(_ply + 1);
    if (_ply >= _line.length) _stopAutoplay();
  }

  /// When the last touch stopped autoplay (else null): it must not start it again
  /// if it lands on the play button.
  DateTime? _touchStoppedAutoplay;

  /// The play button: plays the current line, or pauses it.
  void _togglePlayLine() {
    final stopped = _touchStoppedAutoplay;
    if (stopped != null && DateTime.now().difference(stopped) < const Duration(seconds: 1)) {
      _touchStoppedAutoplay = null;
      return; // this tap already stopped the replay
    }
    if (_autoplay != null) {
      _stopAutoplay();
    } else {
      _playLine();
    }
  }

  void _stopAutoplay() {
    if (_autoplay == null) return;
    _autoplay!.cancel();
    _autoplay = null;
    if (!mounted) return;
    setState(() {});
    if (_engineOn) _analyse();
  }

  // --- books -----------------------------------------------------------

  bool _hasBook(BookSide side) {
    final path = settings.bookPath(side);
    return path != null && io.File(path).existsSync();
  }

  /// Lets the user pick the White or the Black book: a Polyglot book, or an
  /// .otb file (book with notes). A file marked as a book of the other side
  /// is refused; otherwise it is stored and opened.
  Future<void> _openBookFile(BookSide side) async {
    _flushNote(); // into the open book, before another may replace its file
    final files = await FilePicker.pickFiles(dialogTitle: 'Open ${side.marker} Book');
    if (files.isEmpty) return;
    final file = files.first;
    // The app keeps its own copy: Android hands out picked files only for a while.
    final folder = io.Directory('${(await getApplicationDocumentsDirectory()).path}/books');
    await folder.create(recursive: true);
    final picked = io.File('${folder.path}/picked.tmp');
    await picked.writeAsBytes(await file.readAsBytes(), flush: true);
    final PickedBook info;
    try {
      info = await CoreBridge.inspectBook(picked.path);
    } catch (error) {
      await picked.delete();
      _message('Could not read ${file.name}: $error');
      return;
    }
    if (info.color == side.other.marker) {
      await picked.delete();
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          icon: const Icon(Icons.warning_amber),
          title: Text('Not a ${side.marker} book'),
          content: Text('${file.name} is marked as a ${info.color} book. Please choose a ${side.marker} book.'),
          actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('OK'))],
        ),
      );
      return;
    }
    final path = '${folder.path}/${side.name}.bin';
    try {
      await _backgroundSync; // not while it works on the file
      if (await CoreBridge.isUnsaved(path) && !await _confirmLoss(side, file.name)) {
        await picked.delete();
        return;
      }
      await _backgroundSync; // one may have started while the question was open
      await CoreBridge.installBook(picked.path, path);
    } catch (error) {
      if (await picked.exists()) await picked.delete();
      _message('Could not open ${file.name}: $error');
      return;
    }
    final name = info.package && (info.name?.isNotEmpty ?? false) ? info.name! : file.name;
    settings.setBook(side, path, name);
    await _activate(side);
    if (info.package && info.notes > 0) _message('${info.notes} notes came with the book');
  }

  /// Open Book: the book it replaces has changes that are only in the app.
  Future<bool> _confirmLoss(BookSide side, String fileName) async {
    if (!mounted) return false;
    final replace = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        icon: const Icon(Icons.warning_amber),
        title: Text('Replace ${side.marker} book?'),
        content: Text(
          '$fileName replaces your ${side.marker} book ${_shownBookName(side)} in the app. '
          'That book has changes that are neither synced nor exported. They will be lost.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Replace')),
        ],
      ),
    );
    return replace ?? false;
  }

  /// Opens the stored book of [side]: the board turns to that side and goes
  /// back to the starting position.
  Future<void> _activate(BookSide side) async {
    Diagnostics.log('Open the ${side.marker} book');
    _stopAutoplay();
    _flushNote(); // into the book it was written in
    _noteLine = null; // the next book: load its text afresh
    setState(() => _opening = true);
    try {
      final info = await CoreBridge.openBook(settings.bookPath(side)!);
      Diagnostics.log('Book opened: ${info.entries} entries, color ${info.color}');
      if (!mounted) return;
      final problem = info.notesProblem;
      if (problem != null) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted) return;
          showDialog<void>(
            context: context,
            builder: (dialog) => AlertDialog(
              icon: const Icon(Icons.warning_amber),
              title: const Text('Notes not shown'),
              content: Text(problem),
              actions: [TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('OK'))],
            ),
          );
        });
      }
      settings.activeBook = side;
      setState(() {
        _transpositions = null;
        _closeUndo(); // it belongs to the other book
        _activeBook = side;
        _orientation = side == BookSide.white ? Side.white : Side.black;
        _line.clear();
        _sans.clear();
        _positions.removeRange(1, _positions.length);
      });
      _goTo(0);
      if (_trainMode) _startTraining();
    } catch (error) {
      _message('Could not open ${settings.bookName(side)}: $error');
    } finally {
      if (mounted) setState(() => _opening = false);
    }
  }

  // --- export ----------------------------------------------------------

  /// The name the open book is exported under: the name of the file it was
  /// selected from (e.g. W_e4.bin), so it looks as on the desktop.
  String _exportName(BookSide side) {
    var name = settings.bookName(side) ?? '${side.marker}.bin';
    name = name.replaceAll(RegExp(r'[/\\:*?"<>|]'), '_');
    return name.toLowerCase().endsWith('.bin') ? name : '$name.bin';
  }

  /// The name of the export with notes: Najdorf.bin -> Najdorf.otb.
  String _packageName(BookSide side) =>
      '${_exportName(side).replaceAll(RegExp(r'\.bin$', caseSensitive: false), '')}.otb';

  /// Share / Export Book: sending it to an app, or saving it as a file;
  /// with its notes as one .otb file (the default), or the book alone as a
  /// plain Polyglot file for other chess programs.
  Future<void> _exportBook() async {
    final side = _activeBook;
    if (side == null) return;
    var withNotes = true;
    final choice = await showModalBottomSheet<String>(
      context: context,
      builder: (sheet) => StatefulBuilder(
        builder: (sheet, setSheetState) => SafeArea(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              ListTile(
                title: Text(
                  withNotes ? _packageName(side) : _exportName(side),
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
                subtitle: Text(
                  withNotes
                      ? '${side.marker} book with its notes, for OTB on another phone or computer'
                      : '${side.marker} book without notes, for other chess programs',
                ),
              ),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                child: SegmentedButton<bool>(
                  segments: const [
                    ButtonSegment(value: true, label: Text('With notes (.otb)')),
                    ButtonSegment(value: false, label: Text('Book only (.bin)')),
                  ],
                  selected: {withNotes},
                  showSelectedIcon: false,
                  onSelectionChanged: (value) => setSheetState(() => withNotes = value.first),
                ),
              ),
              ListTile(
                leading: const Icon(Icons.share_outlined),
                title: const Text('Share'),
                subtitle: const Text('WhatsApp, e-mail, Signal, Quick Share …'),
                onTap: () => Navigator.pop(sheet, 'share'),
              ),
              ListTile(
                leading: const Icon(Icons.save_alt),
                title: const Text('Save to …'),
                subtitle: const Text('Downloads, Google Drive, SD card …'),
                onTap: () => Navigator.pop(sheet, 'save'),
              ),
            ],
          ),
        ),
      ),
    );
    if (choice == 'share') await _shareBook(withNotes);
    if (choice == 'save') await _saveBook(withNotes);
  }

  /// New Book: an empty White or Black book, as on the desktop. It takes the
  /// place of that side's book in the app, opens at the starting position
  /// and switches to build mode, as an empty book is there to be built.
  Future<void> _newBook() async {
    _flushNote(); // into the open book, before a new one may replace its file
    final result = await _askNewBook();
    if (result == null || !mounted) return;
    final (side, name) = result;
    final old = settings.bookName(side);
    if (_hasBook(side) && old != null) {
      final replace = await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: const Text('New Book'),
          content: Text(
            'The new book replaces your ${side.marker} book $old in the app. '
            'Changes made to it in build mode are lost unless you have shared or exported it.',
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
            TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Replace')),
          ],
        ),
      );
      if (replace != true) return;
    }
    try {
      final folder = io.Directory('${(await getApplicationDocumentsDirectory()).path}/books');
      await folder.create(recursive: true);
      final path = '${folder.path}/${side.name}.bin';
      await _backgroundSync; // not while it works on the file
      await CoreBridge.newBook(path, side.marker);
      settings.setBook(side, path, name);
      await _activate(side);
      if (mounted && _activeBook == side) _setMode(_Mode.build);
    } catch (error) {
      _message('Could not create the book: $error');
    }
  }

  /// Asks for the side and the file name of a new book; null: cancelled.
  Future<(BookSide, String)?> _askNewBook() {
    var side = _activeBook ?? BookSide.white;
    final controller = TextEditingController();
    String? fileName() {
      var name = controller.text.trim().replaceAll(RegExp(r'[/\\:*?"<>|]'), '_');
      if (name.isEmpty) return null;
      if (!name.toLowerCase().endsWith('.bin')) name = '$name.bin';
      return name;
    }

    return showDialog<(BookSide, String)>(
      context: context,
      builder: (dialog) => StatefulBuilder(
        builder: (dialog, setDialogState) => AlertDialog(
          // a tall keyboard may leave too little room: scroll, don't spill
          scrollable: true,
          title: const Text('New Book'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (final s in BookSide.values)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(s == side ? Icons.radio_button_checked : Icons.radio_button_unchecked),
                  title: Text('${s.marker} book'),
                  trailing: _sideDisc(s),
                  onTap: () => setDialogState(() => side = s),
                ),
              TextField(
                controller: controller,
                autofocus: true,
                decoration: const InputDecoration(
                  labelText: 'Name',
                  hintText: 'e.g. My repertoire',
                  suffixText: '.bin',
                ),
                onChanged: (_) => setDialogState(() {}),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('Cancel')),
            TextButton(
              onPressed: fileName() == null ? null : () => Navigator.pop(dialog, (side, fileName()!)),
              child: const Text('Create'),
            ),
          ],
        ),
      ),
    );
  }

  // --- sync --------------------------------------------------------------

  /// Sync Books' Google Drive: signs in or out. True when signed in
  /// afterwards. With Google Play Services, Google's sheet asks once
  /// (one tap); without them (devices without Google), the code sign-in:
  /// the code is copied, google.com/device opened, the dialog waits.
  Future<bool> _googleDrive() async {
    if (settings.googleSignedIn) {
      final out = await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          icon: const Icon(Icons.cloud_done_outlined),
          title: const Text('Google Drive'),
          content: const Text(
            'Signed in: your books are synced with your Google Drive. '
            'OTB uses only a hidden folder of its own there.',
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Sign Out')),
            TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Close')),
          ],
        ),
      );
      if (out == true) {
        await _signOut();
        if (mounted) setState(() => _syncState = null);
      }
      return settings.googleSignedIn;
    }
    if (await GoogleAuth.available()) {
      if (!mounted) return false;
      // what OTB may see, before Google's sheet asks for access
      final go = await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          icon: const Icon(Icons.cloud_outlined),
          title: const Text('Sync with Google Drive'),
          content: const SingleChildScrollView(child: _DrivePrivacy()),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
            TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Continue')),
          ],
        ),
      );
      if (go != true) return false;
      try {
        final token = await GoogleAuth.authorize();
        if (token == null) return false; // cancelled
        settings.googlePlay = true;
        if (mounted) setState(() => _syncState ??= _SyncState.unsynced);
        return true;
      } on PlatformException catch (error) {
        Diagnostics.log('Google sign-in: ${error.code} ${error.message}');
        _message("Google sign-in didn't work: ${error.message}");
        return false;
      }
    }
    if (!mounted) return false;
    final token = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (dialog) => const _GoogleSignInDialog(),
    );
    if (token == null || token.isEmpty) return false;
    settings.googleToken = token;
    if (mounted) setState(() => _syncState ??= _SyncState.unsynced);
    return true;
  }

  /// Withdraws OTB's access at Google and forgets the sign-in here
  /// (offline: forgotten here anyway).
  Future<void> _signOut() async {
    final refresh = settings.googleToken;
    final play = settings.googlePlay;
    settings.googleToken = '';
    settings.googlePlay = false;
    if (mounted) setState(() {});
    try {
      if (refresh.isNotEmpty) await CoreBridge.signOut(refresh);
      if (play) {
        final token = await GoogleAuth.authorize(interactive: false);
        if (token != null) {
          await CoreBridge.signOut(token);
          await GoogleAuth.clearToken(token);
        }
      }
    } catch (_) {}
  }

  /// The device's book and the one on Google Drive are not known to be the
  /// same book: the user chooses "merge", "mine" or "theirs"; null skips it.
  Future<String?> _askSyncDecision(String name, SyncAnswer answer) async {
    final choice = await _chooseSyncDecision(name, answer);
    if (choice != 'mine' || !answer.empty || !mounted) return choice;
    final sure = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        icon: const Icon(Icons.warning_amber),
        title: const Text('Replace with an empty book?'),
        content: Text(
          'The $name on this device is empty. It would replace the book on Google Drive, and all moves and '
          'notes there would be lost.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Replace')),
        ],
      ),
    );
    return sure == true ? choice : null;
  }

  Future<String?> _chooseSyncDecision(String name, SyncAnswer answer) => showDialog<String>(
    context: context,
    builder: (dialog) => answer.deletes > 0
        ? _deletesDialog(dialog, name, answer)
        : AlertDialog(
            title: Text('Sync $name'),
            content: Text(
              '${answer.text}\n\n'
              '${answer.canMerge ? 'Merge both: all moves and notes of both copies in one book.\n' : ''}'
              "Keep mine: this device's book replaces the one on Google Drive.\n"
              "Take Drive's: the book on Google Drive replaces this device's.",
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('Skip')),
              if (answer.canMerge)
                TextButton(onPressed: () => Navigator.pop(dialog, 'merge'), child: const Text('Merge')),
              TextButton(onPressed: () => Navigator.pop(dialog, 'mine'), child: const Text('Keep Mine')),
              TextButton(onPressed: () => Navigator.pop(dialog, 'theirs'), child: const Text("Take Drive's")),
            ],
          ),
  );

  /// The sync would delete unusually many moves on Drive.
  Widget _deletesDialog(BuildContext dialog, String name, SyncAnswer answer) => AlertDialog(
    icon: const Icon(Icons.warning_amber),
    title: Text('Sync $name'),
    content: Text(
      '${answer.text}\n\n'
      'Keep them: the moves come back into the book here.\n'
      'Delete everywhere: they are deleted on Google Drive and on all your devices.',
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('Skip')),
      TextButton(onPressed: () => Navigator.pop(dialog, 'delete'), child: const Text('Delete Everywhere')),
      TextButton(onPressed: () => Navigator.pop(dialog, 'keep'), child: const Text('Keep Them')),
    ],
  );

  /// The token for the bridge's calls and its kind ("access" from Play
  /// Services, "device" from the code sign-in); null if there is none now.
  Future<(String, String)?> _driveAccess({bool quiet = false}) async {
    if (!settings.googlePlay) return (settings.googleToken, 'device');
    try {
      final token = await GoogleAuth.authorize(interactive: !quiet) ?? ''; // no sheet once allowed
      return token.isEmpty ? null : (token, 'access');
    } on PlatformException catch (error) {
      Diagnostics.log('Google sign-in: ${error.code} ${error.message}');
      if (mounted) setState(() => _syncState = _SyncState.unsynced);
      if (!quiet) _message("Google sign-in didn't work: ${error.message}");
      return null;
    }
  }

  /// Google no longer takes the token: sign in again next time.
  Future<void> _accessWithdrawn(String token, String kind) async {
    if (kind == 'access') {
      settings.googlePlay = false;
      await GoogleAuth.clearToken(token);
    } else {
      settings.googleToken = '';
    }
  }

  /// Books > Google Drive: signs in or out; just signed in on a device
  /// without books: offers those on Drive.
  Future<void> _googleDriveSettings() async {
    final before = settings.googleSignedIn;
    if (await _googleDrive() && !before && !BookSide.values.any(_hasBook)) await _openFromDrive(offered: true);
  }

  /// Open from Google Drive: a book there, chosen from a list, becomes the
  /// book of its side, with its notes. [offered]: not asked for, so nothing
  /// is said if there are no books on Drive.
  Future<void> _openFromDrive({bool offered = false}) async {
    await _backgroundSync;
    if (!mounted || _syncState == _SyncState.syncing) return;
    if (!settings.googleSignedIn && !await _googleDrive()) return;
    if (!mounted) return;
    final access = await _driveAccess();
    if (access == null || !mounted) return;
    final (token, kind) = access;
    _flushNote(); // into the open book, before its file may be replaced
    Diagnostics.log('Open from Google Drive');

    // runs a call with the spinner; null (after telling why) if it failed
    Future<T?> onDrive<T>(Future<(T?, SyncAnswer)> Function() call) async {
      setState(() => _opening = true);
      try {
        final (result, answer) = await call();
        if (result != null) return result;
        if (answer.status == 'signed_out') await _accessWithdrawn(token, kind);
        _message(answer.text);
      } catch (error) {
        _message('$error');
      } finally {
        if (mounted) setState(() => _opening = false);
      }
      return null;
    }

    BookSide? opened;
    final books = await onDrive(() => CoreBridge.driveBooks(token, kind));
    if (!mounted) return;
    if (books != null && books.isEmpty && !offered) {
      _message('No books on your Google Drive yet. Sync them on the device that has them first.');
    }
    while (books != null && books.isNotEmpty) {
      final book = await _chooseDriveBook(books);
      if (book == null || !mounted) break;
      final side =
          BookSide.values.where((s) => s.marker == book.side).firstOrNull ?? _activeBook ?? opened ?? BookSide.white;
      final folder = io.Directory('${(await getApplicationDocumentsDirectory()).path}/books');
      await folder.create(recursive: true);
      final path = '${folder.path}/${side.name}.bin';
      final stateDir = '${(await getApplicationSupportDirectory()).path}/sync';
      Future<SyncAnswer?> open({bool replace = false}) => onDrive(() async {
        final answer = await CoreBridge.openDriveBook(token, kind, stateDir, path, book.name, replace: replace);
        return (answer.status == 'ok' || answer.status == 'occupied' ? answer : null, answer);
      });
      var answer = await open();
      if (!mounted) return;
      if (answer?.status == 'occupied') {
        if (!await _confirmReplace(side, book.name)) continue; // back to the list
        answer = await open(replace: true);
      }
      if (answer == null || !mounted) break;
      settings.setBook(side, path, book.name);
      opened = side;
      // a new device usually needs the other side's book as well
      if (_hasBook(side.other) || !books.any((b) => b.side == side.other.marker)) break;
    }
    if (!mounted) return;
    if (opened != null) await _activate(opened);
    if (settings.googleSignedIn && _activeBook != null) await _syncBooks(quiet: true); // and the state of both books
  }

  Future<bool> _confirmReplace(BookSide side, String name) async =>
      await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: const Text('Open from Google Drive'),
          content: Text(
            '$name replaces your ${side.marker} book ${settings.bookName(side) ?? ''} in the app, with its notes. '
            'Changes made to that book are lost unless you have synced, shared or exported it.',
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
            TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Replace')),
          ],
        ),
      ) ??
      false;

  /// The books on Google Drive to choose from; null: cancelled.
  Future<DriveBook?> _chooseDriveBook(List<DriveBook> books) => showDialog<DriveBook>(
    context: context,
    builder: (dialog) => SimpleDialog(
      title: const Text('Open from Google Drive'),
      children: [
        for (final book in books)
          ListTile(
            leading: switch (book.side) {
              'White' => _sideDisc(BookSide.white),
              'Black' => _sideDisc(BookSide.black),
              _ => const Icon(Icons.menu_book),
            },
            title: Text(book.name.replaceFirst(RegExp(r'\.bin$', caseSensitive: false), '')),
            subtitle: Text(
              [
                '${book.moves} move${book.moves == 1 ? '' : 's'}',
                if (book.modified != null) _day(book.modified!),
              ].join(' · '),
            ),
            trailing: BookSide.values.any((s) => _hasBook(s) && settings.bookName(s) == book.name)
                ? const Icon(Icons.check) // in the app already
                : null,
            onTap: () => Navigator.pop(dialog, book),
          ),
        Align(
          alignment: Alignment.centerRight,
          child: Padding(
            padding: const EdgeInsets.only(right: 16),
            child: TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('Cancel')),
          ),
        ),
      ],
    ),
  );

  static String _day(DateTime t) {
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return '${t.day} ${months[t.month - 1]} ${t.year}';
  }

  /// Syncs the White and the Black book with Google Drive, then reopens
  /// the open book as merged ([reactivate]). Not signed in yet: signs in
  /// first. [quiet] (at startup): only when signed in, no sheets, dialogs
  /// or messages -- the book button tells the outcome, and a question
  /// about a book waits for a sync by hand.
  Future<void> _syncBooks({bool quiet = false, bool reactivate = true}) async {
    await _backgroundSync;
    if (!mounted || _syncState == _SyncState.syncing) return;
    if (!settings.googleSignedIn && (quiet || !await _googleDrive())) return;
    if (!settings.googleSignedIn || !mounted) return;
    final access = await _driveAccess(quiet: quiet);
    if (access == null || !mounted) return;
    final (token, kind) = access;
    _flushNote(); // the note being written goes along
    Diagnostics.log('Sync books${quiet ? ' (startup)' : ''}');
    setState(() {
      _syncState = _SyncState.syncing;
      _opening = true;
    });
    final stateDir = '${(await getApplicationSupportDirectory()).path}/sync';
    final lines = <String>[];
    var failed = false;
    var offline = false;
    var skipped = false;
    try {
      for (final side in BookSide.values) {
        if (!_hasBook(side)) continue;
        final name = settings.bookName(side) ?? '${side.name}.bin';
        var decision = '';
        while (true) {
          final answer = await CoreBridge.syncBook(token, kind, stateDir, settings.bookPath(side)!, name, decision);
          if (answer.status == 'decide' && mounted) {
            if (quiet) {
              skipped = true;
              break;
            }
            setState(() => _opening = false);
            final choice = await _askSyncDecision(name, answer);
            if (choice == null) {
              lines.add('$name: skipped');
              skipped = true;
              break;
            }
            decision = choice;
            setState(() => _opening = true);
            continue;
          }
          lines.add(answer.text);
          failed |= answer.status != 'ok';
          offline |= answer.status == 'offline';
          if (answer.status == 'signed_out') {
            await _accessWithdrawn(token, kind);
          }
          break;
        }
        if (offline || !settings.googleSignedIn) break;
      }
    } catch (error) {
      lines.add('$error');
      failed = true;
    }
    if (!mounted) return;
    setState(() {
      _opening = false;
      _syncState = !settings.googleSignedIn
          ? null
          : offline
          ? _SyncState.offline
          : failed || skipped
          ? _SyncState.problem
          : _SyncState.synced;
    });
    _lastFetch = DateTime.now();
    final active = _activeBook;
    if (reactivate && active != null) await _activate(active); // the book as merged
    if (!mounted || quiet) return;
    if (failed) {
      await showDialog<void>(
        context: context,
        builder: (dialog) => AlertDialog(
          icon: const Icon(Icons.sync_problem),
          title: const Text('Sync Books'),
          content: Text(lines.join('\n')),
          actions: [TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('OK'))],
        ),
      );
    } else if (lines.isEmpty && !skipped) {
      _message('No books to sync');
    }
  }

  /// The files of the books that are synced.
  List<String> get _syncedPaths => [
    for (final side in BookSide.values)
      if (_hasBook(side)) settings.bookPath(side)!,
  ];

  /// Every few seconds: tells whether the books are synced, and syncs what
  /// changed when it is time (otb_sync.AutoSync), or at once ([leaving]).
  Future<void> _checkSynced({bool leaving = false}) async {
    if (!settings.googleSignedIn || _syncState == null || _syncState == _SyncState.syncing) return;
    if (_opening || (_syncChecking && !leaving)) return;
    _syncChecking = true;
    try {
      // Python works through the calls in order: a note just saved is in the file by now
      final (:unsynced, :send, :due, waiting: _) = await CoreBridge.syncCheck(_syncedPaths);
      if (!mounted || _syncState == _SyncState.syncing) return;
      if (_syncState == _SyncState.synced && unsynced.isNotEmpty) setState(() => _syncState = _SyncState.unsynced);
      final now = leaving ? send : due;
      if (now.isNotEmpty) await _syncInBackground(now);
    } catch (error) {
      Diagnostics.log('Sync check: $error');
    } finally {
      _syncChecking = false;
    }
  }

  /// Syncs the books at [paths] while the user goes on: nothing is locked,
  /// a training goes on, and changes made meanwhile are kept (see
  /// otb_sync). A question about a book waits for a sync by hand.
  Future<void> _syncInBackground(List<String> paths) {
    if (!settings.googleSignedIn || paths.isEmpty || _opening || _syncState == _SyncState.syncing) {
      return Future.value();
    }
    setState(() => _syncState = _SyncState.syncing);
    return _backgroundSync = _runBackgroundSync(paths).whenComplete(() => _backgroundSync = null);
  }

  Future<void> _runBackgroundSync(List<String> paths) async {
    var offline = false;
    var failed = false;
    var edited = false;
    try {
      final access = await _driveAccess(quiet: true);
      if (access == null) {
        failed = offline = true; // Google can't be asked now: tried again later
        await CoreBridge.syncFailed();
      } else {
        final (token, kind) = access;
        final stateDir = '${(await getApplicationSupportDirectory()).path}/sync';
        for (final side in BookSide.values) {
          final path = settings.bookPath(side);
          if (path == null || !paths.contains(path)) continue;
          final name = settings.bookName(side) ?? '${side.name}.bin';
          final answer = await CoreBridge.syncBook(token, kind, stateDir, path, name);
          Diagnostics.log('Synced by itself: ${answer.status}');
          failed |= answer.status != 'ok';
          offline |= answer.status == 'offline';
          if (answer.status == 'signed_out') await _accessWithdrawn(token, kind);
          if (offline || !settings.googleSignedIn) break;
        }
      }
      if (!failed && paths.length == _syncedPaths.length) _lastFetch = DateTime.now();
      final check = await CoreBridge.syncCheck(_syncedPaths);
      edited = check.unsynced.isNotEmpty; // meanwhile
      failed |= check.waiting.isNotEmpty; // a question still open, also about the other book
      if (await CoreBridge.refreshBook() && mounted) _showRefreshedBook();
    } catch (error) {
      Diagnostics.log('Sync: $error');
      failed = true;
    }
    if (!mounted) return;
    setState(
      () => _syncState = !settings.googleSignedIn
          ? null
          : offline
          ? _SyncState.offline
          : failed
          ? _SyncState.problem
          : edited
          ? _SyncState.unsynced
          : _SyncState.synced,
    );
  }

  /// The open book was changed by a sync: its moves, star and note in the
  /// position on the board are shown anew; the line and a training stay.
  void _showRefreshedBook() {
    if (!_noteFocus.hasFocus) {
      _flushNote();
      _noteLine = null; // load its text afresh
    }
    _loadBookMoves();
    _loadStar();
  }

  /// Reset Training Progress: after asking, every move's mastery in the open
  /// book goes back to 0.
  Future<void> _resetMastery() async {
    final side = _activeBook;
    if (side == null) return;
    final sure = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        icon: const Icon(Icons.warning_amber),
        title: const Text('Reset Training Progress'),
        content: Text(
          'This erases all training progress of ${settings.bookName(side)}: '
          'the mastery of every move goes back to 0, and the training round starts anew.\n\nAre you sure?',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('No')),
          TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Yes')),
        ],
      ),
    );
    if (sure != true) return;
    try {
      await CoreBridge.resetMastery();
      if (_trainMode) _trainFrom(_trainStart);
      _loadBookMoves();
      _message('Training progress reset');
    } catch (error) {
      _message('Could not reset the training progress: $error');
    }
  }

  /// Share: Android's share menu (WhatsApp, email, Drive, Quick Share ...).
  /// The app's own copy of the book is sent, with every build-mode change.
  Future<void> _shareBook(bool withNotes) async {
    final side = _activeBook;
    if (side == null) return;
    try {
      final (path, name) = await _exportFile(side, withNotes);
      final result = await SharePlus.instance.share(
        ShareParams(
          files: [XFile(path, mimeType: 'application/octet-stream')],
          fileNameOverrides: [name],
          subject: name,
        ),
      );
      if (result.status == ShareResultStatus.success) await CoreBridge.markSaved(settings.bookPath(side)!, withNotes);
    } catch (error) {
      _message('Could not share the book: $error');
    }
  }

  /// Save to: Android's save dialog (Downloads, Drive, SD card ...).
  Future<void> _saveBook(bool withNotes) async {
    final side = _activeBook;
    if (side == null) return;
    try {
      final (path, name) = await _exportFile(side, withNotes);
      final bytes = await io.File(path).readAsBytes();
      final saved = await FilePicker.saveFile(dialogTitle: 'Save Book', fileName: name, bytes: bytes);
      if (saved == null) return;
      await CoreBridge.markSaved(settings.bookPath(side)!, withNotes);
      _message('Book saved');
    } catch (error) {
      _message('Could not save the book: $error');
    }
  }

  /// The file to hand out and its name: the book file itself, or an .otb
  /// package of book and notes written to the cache for the purpose.
  Future<(String, String)> _exportFile(BookSide side, bool withNotes) async {
    if (!withNotes) return (settings.bookPath(side)!, _exportName(side));
    final folder = io.Directory('${(await getTemporaryDirectory()).path}/export');
    await folder.create(recursive: true);
    final path = '${folder.path}/book.otb';
    await CoreBridge.exportPackage(path);
    return (path, _packageName(side));
  }

  // --- notes ---------------------------------------------------------

  /// Fills the note box for the board's position, after writing an edit
  /// still waiting for its timer to the position it was made in.
  Future<void> _loadNote() async {
    _flushNote();
    final request = ++_noteRequest;
    final line = _line.sublist(0, _ply);
    if (_noteLine != null && listEquals(_noteLine, line) && _noteReady) return;
    setState(() {
      _noteReady = false;
      _noteOpen = false;
    });
    String text;
    try {
      text = _activeBook == null ? '' : await CoreBridge.note(line);
    } catch (error) {
      text = '';
    }
    if (request != _noteRequest || !mounted) return;
    setState(() {
      _noteController.text = text;
      _noteLine = line;
      _noteReady = true;
    });
    if (_noteScroll.hasClients) _noteScroll.jumpTo(0);
  }

  /// The opening of the board's line, for the note box; with [next]:
  /// of the line that book move leads to (the move slid into the strip's
  /// window, as hovering a book move on the desktop).
  Future<void> _loadOpening({NormalMove? next}) async {
    final request = ++_openingRequest;
    (String, String)? found;
    try {
      found = await CoreBridge.opening([..._line.sublist(0, _ply), ?next]);
    } catch (error) {
      found = null;
    }
    if (request != _openingRequest || !mounted) return;
    setState(() => _openingName = found);
  }

  void _noteEdited(String _) {
    _noteTimer?.cancel();
    _noteTimer = Timer(const Duration(milliseconds: 600), _saveNote);
  }

  /// The X on the note box: empties it, saved at once; the keyboard stays.
  void _clearNote() {
    _noteController.clear();
    _noteTimer?.cancel();
    _saveNote();
  }

  /// Writes an edit still waiting for its timer.
  void _flushNote() {
    if (_noteTimer?.isActive ?? false) {
      _noteTimer!.cancel();
      _saveNote();
    }
  }

  void _saveNote() {
    final line = _noteLine;
    if (line == null || !_noteReady || _activeBook == null) return;
    // Python works through the calls in order: a later read sees this
    CoreBridge.setNote(line, _noteController.text).catchError((Object error) {
      _message('Could not save the note: $error');
    });
  }

  /// In the note box's place while the books are synced before they open
  /// (at startup, or by hand); the circle turns below it.
  Widget _syncBox(_NoteSize size) => Container(
    height: size.room,
    alignment: Alignment.topLeft, // and as wide as the screen
    padding: EdgeInsets.fromLTRB(_noteLeft, size.above, _noteRight, size.below),
    color: _mode.color.withValues(alpha: 0.10),
    child: Text('Syncing books…', maxLines: 1, style: _noteStyle(size.font)),
  );

  /// The note box is as wide as the board; its text starts one pixel from the
  /// board's left edge and leaves room for the scroll bar on the right.
  double get _noteLeft => 1 / MediaQuery.devicePixelRatioOf(context);
  static const _noteRight = 8.0;

  TextStyle _noteStyle(double font) =>
      Theme.of(context).textTheme.bodyLarge!.merge(TextStyle(fontSize: font, height: 1.3));

  /// The size of the note box, given the [room] between the board and the
  /// book strip: three lines, in a smaller type if they don't fit otherwise.
  /// Where even that is too high (very large system text, short screens), as
  /// many lines of the normal type as there is room for, at least one.
  /// [open]: all the lines that fit (see [_noteOpen]).
  _NoteSize _noteSize(double room, {bool open = false}) {
    final scaler = MediaQuery.textScalerOf(context);
    // as drawn, with the system's text size: a line's height and its baseline
    (double, double) line(double font) {
      final painter = TextPainter(
        text: TextSpan(text: 'x', style: _noteStyle(font)),
        textDirection: TextDirection.ltr,
        textScaler: scaler,
      )..layout();
      final result = (painter.height, painter.computeDistanceToActualBaseline(TextBaseline.alphabetic));
      painter.dispose();
      return result;
    }

    _NoteSize size(double font, int lines, (double, double) line) {
      final (height, baseline) = line;
      final overCapitals = baseline - scaler.scale(font) * 0.711; // Roboto's capitals
      return _NoteSize(
        font: font,
        lines: lines,
        text: lines * height,
        room: room,
        // the book strip's margin above its window counts as room below the text
        lower: (BookStrip.margin + height - baseline - overCapitals) / 2,
      );
    }

    if (open) {
      final one = line(_noteFont);
      return size(_noteFont, math.max((room - 8) ~/ one.$1, 1), one);
    }
    for (var font = _noteFont; font >= _smallestNoteFont; font--) {
      final one = line(font);
      if (3 * one.$1 + 3 <= room) return size(font, 3, one);
    }
    final one = line(_noteFont);
    return size(_noteFont, (room / one.$1).floor().clamp(1, 2), one);
  }

  /// The box below the board, three lines high if there is room for them
  /// (see [_noteSize]): the opening (name, ECO code in brackets) and
  /// below it, on a new line, the position's note. More text scrolls, with a
  /// bar at the side. A tap anywhere in it writes the note, in every mode.
  /// [single]: on short screens there is one line; a mark at its right tells
  /// that the position has a note, and a tap opens the box ([open]), where
  /// another one writes.
  Widget _noteBox(_NoteSize size, {required bool single, required bool open}) {
    final closed = single && !open;
    final marked = closed && _noteController.text.trim().isNotEmpty;
    final theme = Theme.of(context);
    final style = _noteStyle(size.font);
    final opening = _openingName;
    // an empty note takes no line, or a long opening alone would scroll
    final noNote = opening != null && _noteController.text.isEmpty && !_noteFocus.hasFocus;
    return CompositedTransformTarget(
      link: _noteLink,
      // the whole box counts as the text field: scrolling it or a tap on
      // the opening doesn't close the keyboard
      child: TextFieldTapRegion(
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: closed ? _openNote : _writeNote,
          child: Container(
            height: size.room,
            width: double.infinity,
            decoration: BoxDecoration(color: _mode.color.withValues(alpha: 0.10)),
            // no lines at the sides: the text starts right there
            foregroundDecoration: _noteFocus.hasFocus
                ? BoxDecoration(
                    border: Border.symmetric(horizontal: BorderSide(color: _mode.color.withValues(alpha: 0.6))),
                  )
                : null,
            child: Padding(
              padding: EdgeInsets.only(top: size.above, bottom: size.below),
              child: _noteSides(
                closed: closed,
                marked: marked,
                open: open,
                child: SingleChildScrollView(
                  controller: _noteScroll,
                  physics: closed ? const NeverScrollableScrollPhysics() : null,
                  padding: EdgeInsets.only(left: _noteLeft, right: _noteRight),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (opening != null)
                        Text.rich(
                          TextSpan(
                            text: opening.$2,
                            children: [
                              TextSpan(
                                text: '  (${opening.$1})',
                                style: TextStyle(color: theme.hintColor),
                              ),
                            ],
                          ),
                          key: _openingKey,
                          style: style,
                          maxLines: closed ? 1 : null,
                          overflow: closed ? TextOverflow.ellipsis : null,
                        ),
                      SizedBox(
                        key: _noteFieldKey, // the same field with and without an opening above it
                        height: noNote ? 0 : null,
                        child: IgnorePointer(
                          ignoring: closed, // the tap opens the box
                          child: TextField(
                            controller: _noteController,
                            focusNode: _noteFocus,
                            readOnly: !_noteReady,
                            maxLines: null, // as many as it needs: the box scrolls
                            scrollPhysics: const NeverScrollableScrollPhysics(),
                            scrollPadding: EdgeInsets.zero, // the line with the cursor, no more: the box is low
                            keyboardType: TextInputType.multiline,
                            textCapitalization: TextCapitalization.sentences,
                            onChanged: _noteEdited,
                            onTapOutside: (_) => _noteFocus.unfocus(),
                            style: style,
                            // no hint text: an empty note stays empty
                            decoration: const InputDecoration.collapsed(hintText: null),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  final _noteFieldKey = GlobalKey();
  final _openingKey = GlobalKey();

  /// Right of the note box's text: the scroll bar; on short screens the mark
  /// of a note, or in the opened box the button that closes it.
  Widget _noteSides({required bool closed, required bool marked, required bool open, required Widget child}) => Row(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Expanded(
        child: Scrollbar(
          controller: _noteScroll,
          thumbVisibility: !closed, // shows that there is more to read
          child: child,
        ),
      ),
      if (marked)
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 8),
          child: Icon(
            Icons.sticky_note_2_outlined,
            size: 20,
            color: _mode.color,
            semanticLabel: 'This position has a note',
          ),
        ),
      if (open)
        Align(
          alignment: Alignment.bottomRight,
          child: IconButton(tooltip: 'Close', icon: const Icon(Icons.expand_less), onPressed: _closeNote),
        ),
    ],
  );

  /// Short screens, where the note box has one line: it is open over the book
  /// strip and the buttons, until it is closed (its button, Back), writing in
  /// it ends or another position is shown.
  bool _noteOpen = false;

  /// The note box is on the screen.
  bool get _noteShown => _activeBook != null && !_opening && !_startSync && _transpositions == null;

  /// Opens the one-line note box. With a note it is there to read, without one
  /// it is written at once.
  void _openNote() {
    Diagnostics.log('Open the note box');
    setState(() => _noteOpen = true);
    if (_noteController.text.isEmpty) _writeNote();
  }

  void _closeNote() {
    _noteFocus.unfocus();
    setState(() => _noteOpen = false);
    if (_noteScroll.hasClients) _noteScroll.jumpTo(0);
  }

  /// A tap in the box beside the note's text: writes on at its end.
  void _writeNote() {
    if (!_noteReady) return;
    if (!_noteFocus.hasFocus) {
      _noteController.selection = TextSelection.collapsed(offset: _noteController.text.length);
    }
    _noteFocus.requestFocus();
  }

  /// The first time the note box can be written in: a speech bubble above
  /// it, until "Got it".
  bool get _showNoteTip =>
      !settings.noteTipShown && _activeBook != null && !_opening && _transpositions == null && !_menuOpen;

  /// While writing in the note box (and there is text): a small X on its
  /// upper right corner, mostly above it, that empties the box. Placed on
  /// the screen's stack (linked to the box), so all of it takes taps.
  Widget _noteClear() => Positioned(
    left: 0,
    top: 0,
    child: CompositedTransformFollower(
      link: _noteLink,
      showWhenUnlinked: false,
      targetAnchor: Alignment.topRight,
      followerAnchor: Alignment.bottomRight,
      offset: const Offset(0, 16), // the circle's lower part over the box
      child: ListenableBuilder(
        listenable: Listenable.merge([_noteFocus, _noteController]),
        builder: (context, _) {
          if (!_noteFocus.hasFocus || _noteController.text.isEmpty) return const SizedBox.shrink();
          // a tap on it counts as a tap in the box: the keyboard stays
          return TextFieldTapRegion(
            child: Semantics(
              button: true,
              label: 'Delete all text',
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: _clearNote,
                child: Padding(
                  padding: const EdgeInsets.all(8), // the target: 56 dp, over whatever is beside it
                  child: Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: _buttonColor,
                      border: Border.all(color: _mode.color.withValues(alpha: 0.8), width: 2),
                    ),
                    child: const Icon(Icons.close, size: 24, color: Color(0xFFFFFFFF)),
                  ),
                ),
              ),
            ),
          );
        },
      ),
    ),
  );

  Widget _noteTip() => Positioned(
    left: 0,
    top: 0,
    child: CompositedTransformFollower(
      link: _noteLink,
      showWhenUnlinked: false,
      targetAnchor: Alignment.topCenter,
      followerAnchor: Alignment.bottomCenter,
      child: _SpeechBubble(
        text: 'Comment on the current position here',
        button: 'Got it',
        onDone: () => setState(() => settings.noteTipShown = true),
      ),
    ),
  );

  // --- modes -----------------------------------------------------------

  void _setMode(_Mode mode) {
    if (mode == _mode) return;
    Diagnostics.log('Mode ${mode.name}');
    final wasTraining = _trainMode;
    setState(() => _mode = mode);
    if (mode == _Mode.train || mode == _Mode.trainStar) {
      _closeUndo();
      _startTraining();
      return;
    }
    if (wasTraining) _stopTraining();
    _loadBookMoves();
  }

  // --- train mode ------------------------------------------------------
  //
  // The rules (whose turn, right or wrong, mastery, end of a line) are in the
  // core, otb_core.TrainingSession; here they are shown and timed.

  /// Training starts where the board is when train mode is chosen, or at the
  /// move tapped in the notation line; after a complete line it starts
  /// again from there.
  int _trainStart = 0;

  bool _yourTurn = false; // waiting for the user's move
  bool _checking = false; // the user's move is being checked by the core
  List<NormalMove> _hintMoves = []; // the user's book moves, once the hint was asked

  TrainRound _round = const TrainRound(); // lines trained / all lines from the start
  _Feedback? _feedback;
  int _feedbackCount = 0; // a newer feedback is not cleared by an older one's timer
  // the user's last move on the board: a green tick (right) or a red cross
  // (wrong) in the upper right corner of its target square
  ({Square square, bool right})? _mark;
  int _markCount = 0; // a newer mark is not cleared by an older one's timer
  bool _hint = false; // arrows for the user's book moves
  int _trainRun = 0; // steps of an older run (mode left, book switched) are dropped
  bool _hasStars = true; // the book has star lines (Stars mode)
  bool _starFound = false; // this training line found its star move: the star button is lime
  bool _starFlash = false; // the big star on the board
  int _starFlashCount = 0; // a newer flash is not ended by an older one's timer

  /// The user plays the side of the open book, the app the other side.
  Side get _userSide => _activeBook == BookSide.black ? Side.black : Side.white;

  /// Starts training in the position on the board; the core starts a
  /// session there. The moves after it stay in the line (hidden in the
  /// notation line), so the move buttons can still go forward to them.
  Future<void> _startTraining() async {
    final run = ++_trainRun;
    _stopAutoplay();
    setState(() {
      _transpositions = null;
      _trainStart = _ply;
      _yourTurn = false;
      _hintMoves = [];
      _feedback = null;
      _mark = null;
      _hint = false;
      _starFound = false;
    });
    _board.updatePosition(_game());
    final started = await CoreBridge.trainStart(
      _line.sublist(0, _ply),
      _activeBook!.marker,
      starOnly: _mode == _Mode.trainStar,
    );
    if (run != _trainRun || !mounted) return;
    setState(() {
      _hasStars = started.stars;
      _round = started.round;
    });
    _trainStep(run);
  }

  /// Train mode: tapping a move in the notation line, or a move button
  /// (|< < > >|), starts training from that position.
  void _trainFrom(int ply) {
    _goTo(ply);
    _startTraining();
  }

  void _stopTraining() {
    _trainRun++;
    _checking = false;
    setState(() {
      _mark = null;
      _yourTurn = false;
      _hintMoves = [];
      _feedback = null;
      _hint = false;
      _starFound = false;
      _starFlash = false;
    });
  }

  /// Drops the moves of the line after [ply].
  void _cutLine(int ply) {
    _line.removeRange(ply, _line.length);
    _sans.removeRange(ply, _sans.length);
    _positions.removeRange(ply + 1, _positions.length);
  }

  /// The next step of a training line, as the core decides: the user's
  /// turn (wait for their move), the other side's move, or the end.
  Future<void> _trainStep(int run) async {
    final step = await CoreBridge.trainNext();
    if (run != _trainRun || !mounted) return;
    if (step.complete) {
      _lineComplete(run, step);
      return;
    }
    final opponent = step.opponent;
    if (opponent == null) {
      setState(() {
        _yourTurn = true;
        _hintMoves = [];
      });
      return;
    }
    await Future<void>.delayed(const Duration(milliseconds: 400));
    await _whileWriting(run);
    if (run != _trainRun || !mounted) return;
    _append(opponent);
    _trainStep(run);
  }

  /// Training goes on to another position only when the user is not writing a
  /// note on this one.
  Future<void> _whileWriting(int run) async {
    while (mounted && run == _trainRun && _noteFocus.hasFocus) {
      await Future<void>.delayed(const Duration(milliseconds: 300));
    }
  }

  /// The hint: arrows for the user's book moves; the core counts it once.
  Future<void> _toggleHint() async {
    if (_hint) {
      setState(() => _hint = false);
      return;
    }
    final run = _trainRun;
    final moves = await CoreBridge.trainHint();
    if (run != _trainRun || !mounted || !_yourTurn) return;
    setState(() {
      _hintMoves = moves;
      _hint = true;
    });
  }

  /// The end of the line: "Line complete", then a new line from the start
  /// of the training. With all lines trained, or without any book move
  /// there, it says so and waits.
  Future<void> _lineComplete(int run, TrainStep step) async {
    setState(() => _round = step.round ?? _round);
    if (_ply == _trainStart) {
      _showFeedback(_round.done ? _Feedback.roundDone : _Feedback.noMoves, null);
      return;
    }
    await _showFeedback(
      !step.clean
          ? _Feedback.again
          : step.joined
          ? _Feedback.joined
          : _Feedback.complete,
      const Duration(milliseconds: 1600),
    );
    await _whileWriting(run);
    if (run != _trainRun || !mounted) return;
    final round = await CoreBridge.trainRestart();
    if (run != _trainRun || !mounted) return;
    setState(() {
      _round = round;
      _cutLine(_trainStart);
      _starFound = false;
    });
    _goTo(_trainStart);
    _trainStep(run);
  }

  /// All lines are trained: the same lines again.
  Future<void> _newRound() async {
    final run = ++_trainRun;
    final round = await CoreBridge.trainNewRound();
    if (run != _trainRun || !mounted) return;
    setState(() {
      _round = round;
      _feedback = null;
    });
    _trainStep(run);
  }

  /// A move of the user in train mode, checked by the core: right (it is
  /// played, then the other side answers) or wrong (the piece goes back). It
  /// also goes back after a right move whose lines are all trained: the other
  /// book move is asked.
  Future<void> _trainMove(NormalMove move) async {
    final pos = _position;
    final run = _trainRun;
    if (!_yourTurn || _checking || !pos.isLegal(pos.normalizeMove(move))) {
      _board.updatePosition(_game()); // not the user's turn: the piece goes back
      return;
    }
    _checking = true;
    final (:right, :star, :other) = await CoreBridge.trainAnswer(move).whenComplete(() => _checking = false);
    if (run != _trainRun || !mounted) return;
    if (!right || other) {
      // the wrong move stays on the board for a moment, with a red cross;
      // then the piece goes back (the board takes no moves meanwhile)
      final wrong = pos.play(pos.normalizeMove(move));
      _checking = true;
      _board.updatePosition(
        GameData(
          fen: wrong.fen,
          lastMove: move,
          playerSide: PlayerSide.none,
          sideToMove: wrong.turn,
          validMoves: makeLegalMoves(wrong),
        ),
      );
      final count = _showMark(move.to, right: other);
      if (other) {
        setState(() {
          _hintMoves = [];
          _hint = false;
        });
        _showFeedback(_Feedback.otherMove, const Duration(milliseconds: 2500));
      }
      await Future<void>.delayed(Duration(milliseconds: other ? 1000 : 600));
      _checking = false;
      if (run != _trainRun || !mounted) return;
      if (count == _markCount) setState(() => _mark = null);
      _board.updatePosition(_game());
      return;
    }
    setState(() {
      _yourTurn = false;
      _hintMoves = [];
      _hint = false;
      _feedback = null;
    });
    _append(move);
    if (star) _foundStar();
    final count = _showMark(move.to, right: true);
    await Future<void>.delayed(const Duration(milliseconds: 800));
    if (run != _trainRun || !mounted) return;
    if (count == _markCount) setState(() => _mark = null);
    _trainStep(run);
  }

  /// The user found the first move of a star line: a big star in the
  /// middle of the board for a second, and the star button lime and
  /// glowing for the rest of the training line.
  void _foundStar() {
    final count = ++_starFlashCount;
    setState(() {
      _starFlash = true;
      _starFound = true;
    });
    Future<void>.delayed(const Duration(milliseconds: 1000), () {
      if (mounted && count == _starFlashCount) setState(() => _starFlash = false);
    });
  }

  int _showMark(Square square, {required bool right}) {
    setState(() => _mark = (square: square, right: right));
    return ++_markCount;
  }

  /// Shows [feedback] below the board, for [duration] (null: until the next).
  Future<void> _showFeedback(_Feedback feedback, Duration? duration) async {
    final count = ++_feedbackCount;
    setState(() => _feedback = feedback);
    if (duration == null) return;
    await Future<void>.delayed(duration);
    if (mounted && count == _feedbackCount) setState(() => _feedback = null);
  }

  /// Below the board in train mode: whose turn it is, or the feedback; at
  /// the right the round (3/17), and a thin bar with it below.
  Widget _trainPanel(double height, double fontSize) {
    final dim = Theme.of(context).hintColor;
    final (IconData? icon, Color color, String text) = switch (_feedback) {
      _Feedback.complete => (Icons.check_circle, _rightColor, 'Line complete'),
      _Feedback.joined => (Icons.check_circle, _rightColor, 'Complete: other lines go on here'),
      _Feedback.again => (Icons.replay, dim, 'This line comes again'),
      _Feedback.otherMove => (Icons.check_circle, _rightColor, 'Now your other move'),
      _Feedback.roundDone => (Icons.check_circle, _rightColor, 'All lines trained'),
      _Feedback.noMoves => (
        null,
        dim,
        _mode != _Mode.trainStar
            ? 'No book moves from here'
            : _hasStars
            ? 'No star lines from here'
            : 'No star lines yet: tap the star on a move',
      ),
      null => (null, dim, _yourTurn ? 'Your move' : ''),
    };
    final counted = _round.lines > 0;
    final size = fontSize * 0.8;
    final message = Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (icon != null) Icon(icon, color: color, size: height * 0.5),
        if (icon != null) const SizedBox(width: 8),
        Text(
          text,
          style: TextStyle(fontSize: size, color: color, fontWeight: FontWeight.bold),
        ),
      ],
    );
    return SizedBox(
      height: height,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        child: Column(
          children: [
            Expanded(
              child: Row(
                children: [
                  Expanded(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      alignment: counted ? Alignment.centerLeft : Alignment.center,
                      child: message,
                    ),
                  ),
                  if (_feedback == _Feedback.roundDone)
                    TextButton(
                      onPressed: _newRound,
                      style: TextButton.styleFrom(
                        padding: const EdgeInsets.symmetric(horizontal: 12),
                        minimumSize: Size(48, height - 6),
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      child: Text('New Round', style: TextStyle(fontSize: size * 0.9)),
                    ),
                  if (counted)
                    Padding(
                      padding: const EdgeInsets.only(left: 12),
                      child: Text(
                        '${_round.trained}/${_round.lines}',
                        semanticsLabel: '${_round.trained} of ${_round.lines} lines trained',
                        style: TextStyle(fontSize: size, fontWeight: FontWeight.bold),
                      ),
                    ),
                ],
              ),
            ),
            if (counted)
              ClipRRect(
                borderRadius: BorderRadius.circular(2),
                child: LinearProgressIndicator(
                  value: _round.trained / _round.lines,
                  minHeight: 4,
                  color: _rightColor,
                  backgroundColor: dim.withValues(alpha: 0.3),
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// Long press on a book move (build mode), as the desktop's right-click
  /// menu: Edit Weight, Delete.
  Future<void> _moveMenu(BookMove move) async {
    if (!_buildMode) return; // view mode: nothing to edit
    final action = await showModalBottomSheet<String>(
      context: context,
      builder: (sheet) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              title: Text('${move.san} (${move.weight})', style: const TextStyle(fontWeight: FontWeight.bold)),
            ),
            if (_buildMode) ...[
              ListTile(
                leading: const Icon(Icons.edit),
                title: const Text('Edit Weight'),
                onTap: () => Navigator.pop(sheet, 'weight'),
              ),
              ListTile(
                leading: const Icon(Icons.delete_outline),
                title: const Text('Delete'),
                onTap: () => Navigator.pop(sheet, 'delete'),
              ),
            ],
          ],
        ),
      ),
    );
    if (!mounted) return;
    switch (action) {
      case 'weight':
        await _editWeight(move);
      case 'delete':
        await _deleteMove(move);
    }
  }

  /// Build mode: asks for a new weight of the book move [move].
  Future<void> _editWeight(BookMove move) async {
    final line = _line.sublist(0, _ply);
    final weight = await _askWeight(move);
    if (weight == null || weight == move.weight) return;
    try {
      await CoreBridge.setWeight(line, move.move, weight);
    } catch (error) {
      _message('Could not change the book: $error');
    }
    _loadBookMoves();
  }

  /// Build mode: deletes the book move [move] with the moves that follow it,
  /// after asking.
  Future<void> _deleteMove(BookMove move) async {
    final line = _line.sublist(0, _ply);
    try {
      final following = await CoreBridge.deleteCount(line, move.move);
      if (!mounted || !await _confirmDelete(move, following)) return;
      await CoreBridge.deleteMove(line, move.move);
    } catch (error) {
      _message('Could not change the book: $error');
    }
    _loadBookMoves();
  }

  /// The mark after a move in the notation line: goes to the position after
  /// that move and lists every move order to it.
  void _showTranspositionsAt(int ply) {
    // the mark of the open list closes it again
    if (_transpositions != null && ply == _ply) return _closeTranspositions();
    if (ply != _ply) _goTo(ply);
    _showTranspositionsHere();
  }

  /// Opens the transposition area for the position on the board: from the
  /// mark after the current move in the notation line.
  Future<void> _showTranspositionsHere() {
    final line = _line.sublist(0, _ply);
    return _openTranspositions(() => CoreBridge.transpositionsTo(line));
  }

  Future<void> _openTranspositions(Future<(List<MoveOrder>, bool)> Function() find) async {
    try {
      final (orders, truncated) = await find();
      if (!mounted) return;
      setState(() {
        _noteOpen = false;
        _transpositions = (orders: orders, truncated: truncated);
      });
      if (_transpositionScroll.hasClients) _transpositionScroll.jumpTo(0);
    } catch (error) {
      _message('Could not find the transpositions: $error');
    }
  }

  void _closeTranspositions() => setState(() => _transpositions = null);

  /// The transposition area: covers everything below the board, the
  /// buttons too, and stays open while its move orders are tried one by
  /// one. Tapping a move order puts it on the board (step through it with
  /// the notation line above the board); the X closes the area.
  Widget _transpositionPanel() {
    final view = _transpositions!;
    final theme = Theme.of(context);
    return ColoredBox(
      color: theme.colorScheme.surfaceContainer,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            height: 72,
            child: Row(
              children: [
                // a big, clearly visible close button
                Padding(
                  padding: const EdgeInsets.all(8),
                  child: IconButton.filledTonal(
                    icon: const Icon(Icons.close),
                    iconSize: 34,
                    tooltip: 'Close',
                    style: IconButton.styleFrom(minimumSize: const Size(56, 56)),
                    onPressed: _closeTranspositions,
                  ),
                ),
                transpositionIcon(28),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '${view.orders.length}${view.truncated ? '+' : ''} move orders',
                    style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 22),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(width: 12),
              ],
            ),
          ),
          const Divider(height: 1),
          Expanded(
            // the scroll bar stays visible, so a longer list shows there is more
            child: Scrollbar(
              controller: _transpositionScroll,
              thumbVisibility: true,
              thickness: 6,
              radius: const Radius.circular(3),
              child: ListView(
                controller: _transpositionScroll,
                padding: EdgeInsets.zero,
                children: [
                  for (final order in view.orders) ...[
                    InkWell(
                      onTap: () => _loadLine(order.moves),
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(16, 14, 12, 14),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                _moveOrderText(order.sans),
                                style: const TextStyle(fontSize: 22, height: 1.35),
                              ),
                            ),
                            // the move order now on the board
                            SizedBox(
                              width: 32,
                              child: _isOnBoard(order.sans) ? Icon(Icons.check, color: theme.hintColor) : null,
                            ),
                          ],
                        ),
                      ),
                    ),
                    const Divider(height: 1),
                  ],
                  if (view.truncated)
                    Padding(
                      padding: const EdgeInsets.all(16),
                      child: Text(
                        'Showing the first ${view.orders.length} move orders.',
                        style: TextStyle(fontSize: 18, color: theme.hintColor),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// "1.e4 e5 2.Nf3 Bc5"
  static String _moveOrderText(List<String> sans) =>
      [for (var i = 0; i < sans.length; i++) i.isEven ? '${i ~/ 2 + 1}.${sans[i]}' : sans[i]].join(' ');

  bool _isOnBoard(List<String> sans) {
    if (sans.length != _sans.length) return false;
    for (var i = 0; i < sans.length; i++) {
      if (sans[i] != _sans[i]) return false;
    }
    return true;
  }

  /// Puts [moves] on the board as the current line and shows its end.
  void _loadLine(List<NormalMove> moves) {
    final line = <NormalMove>[];
    final sans = <String>[];
    final positions = <Position>[Chess.initial];
    for (final move in moves) {
      final pos = positions.last;
      final normalized = pos.normalizeMove(move);
      if (!pos.isLegal(normalized)) break;
      final (next, san) = pos.makeSan(normalized);
      line.add(move);
      sans.add(san);
      positions.add(next);
    }
    _stopAutoplay();
    setState(() {
      _line
        ..clear()
        ..addAll(line);
      _sans
        ..clear()
        ..addAll(sans);
      _positions
        ..clear()
        ..addAll(positions);
    });
    _goTo(_line.length);
  }

  Future<int?> _askWeight(BookMove move) {
    final controller = TextEditingController(text: '${move.weight}');
    int? parse() {
      final value = int.tryParse(controller.text.trim());
      return value != null && value >= 1 && value <= 65535 ? value : null;
    }

    return showDialog<int>(
      context: context,
      builder: (dialog) => StatefulBuilder(
        builder: (dialog, setDialogState) => AlertDialog(
          // a tall keyboard may leave too little room: scroll, don't spill
          scrollable: true,
          title: Text('Weight of ${move.san}'),
          content: TextField(
            controller: controller,
            autofocus: true,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(helperText: '1 to 65535'),
            onChanged: (_) => setDialogState(() {}),
            onSubmitted: (_) {
              if (parse() != null) Navigator.pop(dialog, parse());
            },
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('Cancel')),
            TextButton(
              onPressed: parse() == null ? null : () => Navigator.pop(dialog, parse()),
              child: const Text('OK'),
            ),
          ],
        ),
      ),
    );
  }

  Future<bool> _confirmDelete(BookMove move, int following) async {
    final answer = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Delete move'),
        content: Text(
          following > 0
              ? 'Delete ${move.san} and $following following move(s) from the book?'
              : 'Delete ${move.san} from the book?',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('No')),
          TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Yes')),
        ],
      ),
    );
    return answer ?? false;
  }

  /// Build mode: adds the games of a PGN file to the open book, every
  /// variation included. As on the desktop, the import can be limited to the
  /// games of chosen players with the open book's color.
  Future<void> _importPgn() async {
    final side = _activeBook;
    if (side == null) return;
    final files = await FilePicker.pickFiles(dialogTitle: 'Import PGN');
    if (files.isEmpty) return;
    final file = files.first;
    final folder = await getTemporaryDirectory();
    final copy = io.File('${folder.path}/import.pgn');
    await copy.writeAsBytes(await file.readAsBytes(), flush: true);
    try {
      final players = await CoreBridge.pgnPlayers(copy.path);
      if (!mounted) return;
      final chosen = await _choosePlayers(file.name, players, side);
      if (chosen == null || !mounted) return;
      // the import may take a while; the dialog keeps the book untouched meanwhile
      showDialog<void>(
        context: context,
        barrierDismissible: false,
        builder: (_) => const PopScope(
          canPop: false,
          child: AlertDialog(
            content: Row(children: [CircularProgressIndicator(), SizedBox(width: 24), Text('Importing PGN…')]),
          ),
        ),
      );
      final (int, int, int) result;
      try {
        result = await CoreBridge.importPgn(copy.path, chosen, side.marker);
      } finally {
        if (mounted) Navigator.pop(context);
      }
      final (imported, games, moves) = result;
      _loadBookMoves();
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: const Text('Import complete'),
          content: Text(
            'Imported $imported of $games game(s) from the PGN file, '
            'adding/updating $moves move(s) in the book.',
          ),
          actions: [TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('OK'))],
        ),
      );
    } catch (error) {
      _message('Import failed: $error');
    } finally {
      if (await copy.exists()) await copy.delete();
    }
  }

  /// The players whose games are imported (with [side]'s pieces); empty
  /// means every game. Null: cancelled.
  Future<List<String>?> _choosePlayers(String fileName, List<(String, int)> players, BookSide side) {
    final checked = <String>{};
    return showDialog<List<String>>(
      context: context,
      builder: (dialog) => StatefulBuilder(
        builder: (dialog, setDialogState) => AlertDialog(
          title: const Text('Import PGN'),
          content: SizedBox(
            width: double.maxFinite,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(fileName, style: const TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                Text(
                  players.length > 1
                      ? 'Only games in which a checked player has ${side.marker}. Nothing checked: all games.'
                      : 'All games of the file are added to the book.',
                ),
                if (players.length > 1)
                  Flexible(
                    child: ListView(
                      shrinkWrap: true,
                      children: [
                        for (final (name, games) in players)
                          CheckboxListTile(
                            dense: true,
                            value: checked.contains(name),
                            title: Text(name),
                            subtitle: Text('$games game(s)'),
                            onChanged: (on) => setDialogState(() => on! ? checked.add(name) : checked.remove(name)),
                          ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('Cancel')),
            TextButton(onPressed: () => Navigator.pop(dialog, checked.toList()), child: const Text('Import')),
          ],
        ),
      ),
    );
  }

  void _message(String text) {
    Diagnostics.log('Message: $text');
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  void _flip() {
    Diagnostics.log('Flip the board');
    setState(() => _orientation = _orientation.opposite);
  }

  /// The book a tap on the top line's book opens: the other side's, once both
  /// books are selected; null before that.
  BookSide? get _switchTarget {
    final active = _activeBook;
    return active != null && _hasBook(active.other) ? active.other : null;
  }

  /// Open Book: which one, White or Black; two touch areas with a line between them.
  void _openBookMenu() {
    showDialog<void>(
      context: context,
      builder: (dialog) => SimpleDialog(
        title: const Text('Open Book'),
        clipBehavior: Clip.antiAlias,
        contentPadding: const EdgeInsets.only(top: 12),
        children: [
          for (final side in BookSide.values) ...[
            const Divider(height: 1),
            ListTile(
              contentPadding: const EdgeInsets.symmetric(horizontal: 24, vertical: 8),
              leading: _sideDisc(side),
              title: Text('Open ${side.marker} Book'),
              onTap: () {
                Navigator.pop(dialog);
                _openBookFile(side);
              },
            ),
          ],
        ],
      ),
    );
  }

  // --- menu ------------------------------------------------------------

  Future<T?> _choose<T extends Enum>(String title, List<T> values, T current, String Function(T) label) {
    return showDialog<T>(
      context: context,
      builder: (context) => SimpleDialog(
        title: Text(title),
        children: [
          for (final v in values)
            ListTile(
              title: Text(label(v)),
              leading: Icon(v == current ? Icons.radio_button_checked : Icons.radio_button_unchecked),
              onTap: () => Navigator.pop(context, v),
            ),
        ],
      ),
    );
  }

  bool _menuOpen = false;
  _MenuPage _menuPage = _MenuPage.main;

  void _toggleMenu() => setState(() {
    _menuOpen = !_menuOpen;
    _menuPage = _MenuPage.main;
  });
  void _closeMenu() => setState(() {
    _menuOpen = false;
    _menuPage = _MenuPage.main;
  });

  /// The menu: a panel over the board and the strip, above the buttons, so
  /// the menu button stays in reach; it opens and closes the panel.
  /// Top level: flip, import, Books, Settings, report, About.
  Widget _menuPanel() {
    final theme = Theme.of(context);
    return Material(
      color: theme.colorScheme.surfaceContainerHigh,
      borderRadius: const BorderRadius.vertical(top: Radius.circular(16)),
      clipBehavior: Clip.antiAlias,
      child: ListView(
        padding: const EdgeInsets.symmetric(vertical: 8),
        children: switch (_menuPage) {
          _MenuPage.main => _mainItems(),
          _MenuPage.books => _bookItems(),
          _MenuPage.settings => _settingsItems(),
          _MenuPage.engine => _engineItems(),
        },
      ),
    );
  }

  /// The top level. The mode and the other side's book are not in it: they
  /// have their buttons in the top line.
  List<Widget> _mainItems() {
    return [
      ListTile(
        leading: const Icon(Icons.swap_vert),
        title: const Text('Flip Board'),
        subtitle: Text('${_orientation == Side.white ? 'White' : 'Black'} at the bottom'),
        onTap: () {
          _closeMenu();
          _flip();
        },
      ),
      ListTile(
        leading: const Icon(Icons.file_upload_outlined),
        title: const Text('Import PGN'),
        subtitle: Text(
          _activeBook == null
              ? 'No book yet'
              : 'Add the games of the PGN file to the current book: ${_shownBookName(_activeBook!)}'
                    '${_buildMode ? '' : '\n(only in build mode)'}',
        ),
        enabled: _buildMode && _activeBook != null,
        onTap: () {
          _closeMenu();
          _importPgn();
        },
      ),
      ListTile(
        leading: const Icon(Icons.menu_book_outlined),
        title: const Text('Books'),
        subtitle: const Text('Open, new, share / export'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => setState(() => _menuPage = _MenuPage.books),
      ),
      ListTile(
        leading: const Icon(Icons.settings_outlined),
        title: const Text('Settings'),
        subtitle: const Text('Coordinates, speeds, arrow, engine'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => setState(() => _menuPage = _MenuPage.settings),
      ),
      ListTile(
        leading: const Icon(Icons.bug_report_outlined),
        title: const Text('Report a Problem'),
        subtitle: const Text('With a picture of the screen and the last steps'),
        onTap: () {
          _closeMenu();
          _sendReport();
        },
      ),
      ListTile(
        leading: const Icon(Icons.info_outline),
        title: const Text('About'),
        onTap: () {
          _closeMenu();
          showAbout(context);
        },
      ),
    ];
  }

  /// One step back in the menu: from a sub-page to the page above, from the top level out.
  void _menuBack() {
    final above = _menuPage.above;
    if (above == null) {
      _closeMenu();
    } else {
      setState(() => _menuPage = above);
    }
  }

  /// The header of a menu sub-page: a step back.
  List<Widget> _subPageHeader(String title) => [
    ListTile(
      leading: const Icon(Icons.arrow_back),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
      onTap: _menuBack,
    ),
    const Divider(height: 1),
  ];

  /// A mode's symbol and name, in the mode button and its window. All modes
  /// take the width of the widest name (an [IndexedStack] is as large as its
  /// largest child), so that what follows is aligned and the button's symbol
  /// keeps its place.
  Widget _modeContent(_Mode mode, double fontSize) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      mode.icon(size: fontSize * 1.4),
      SizedBox(width: fontSize * 0.35),
      Flexible(
        child: IndexedStack(
          index: mode.index,
          children: [
            for (final each in _Mode.values)
              Text(
                each.label,
                maxLines: 1,
                softWrap: false,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: fontSize, fontWeight: FontWeight.bold, color: each.color),
              ),
          ],
        ),
      ),
    ],
  );

  /// The choice of the mode, a window in the middle: four sections with the
  /// mode's symbol, its name and what it does, as in the desktop app's mode
  /// menu; the current one is framed. Choosing one closes the window; a tap
  /// elsewhere (or Back) closes it too, and the mode stays.
  Future<void> _chooseMode(double fontSize) async {
    final chosen = await showDialog<_Mode>(
      context: context,
      builder: (context) => Dialog(
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(8),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            spacing: 8,
            children: [
              for (final mode in _Mode.values)
                Material(
                  color: _buttonColor,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(8),
                    side: mode == _mode ? const BorderSide(color: Color(0xB3FFFFFF)) : BorderSide.none,
                  ),
                  clipBehavior: Clip.antiAlias,
                  child: InkWell(
                    onTap: () => Navigator.pop(context, mode),
                    child: Container(
                      constraints: const BoxConstraints(minHeight: 72),
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                      child: Row(
                        children: [
                          _modeContent(mode, fontSize),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Text(
                              mode.description,
                              style: TextStyle(fontSize: fontSize, fontWeight: FontWeight.normal, color: Colors.white),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
    if (mounted && chosen != null) _setMode(chosen);
  }

  /// On top of the Books page, large: the White and the Black book in the
  /// app, by name; the one on the board has a check mark. A tap closes the
  /// menu and opens that book, if it is not on the board already.
  Widget _loadedBooks() => Padding(
    padding: const EdgeInsets.fromLTRB(12, 12, 12, 4),
    child: Material(
      color: _buttonColor,
      borderRadius: BorderRadius.circular(12),
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          _loadedBook(BookSide.white),
          const Divider(height: 1, color: Color(0xFF6A6E75)),
          _loadedBook(BookSide.black),
        ],
      ),
    ),
  );

  /// The name of [side]'s book without the file ending.
  String _shownBookName(BookSide side) =>
      (settings.bookName(side) ?? side.name).replaceFirst(RegExp(r'\.(bin|zip|otb)$', caseSensitive: false), '');

  Widget _loadedBook(BookSide side) {
    final loaded = _hasBook(side);
    final name = _shownBookName(side);
    return InkWell(
      onTap: !loaded || _opening
          ? null
          : () {
              _closeMenu();
              if (side != _activeBook) _activate(side);
            },
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        child: Row(
          children: [
            _SideBook(side: side, fontSize: 20),
            const SizedBox(width: 12),
            Expanded(
              child: Text.rich(
                TextSpan(
                  text: '${side.marker}: ',
                  children: [
                    TextSpan(
                      text: loaded ? name : 'no book',
                      style: loaded
                          ? const TextStyle(fontWeight: FontWeight.bold)
                          : const TextStyle(color: Color(0xFF9E9E9E)),
                    ),
                  ],
                ),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 20, color: Color(0xFFFFFFFF)),
              ),
            ),
            if (side == _activeBook) const Icon(Icons.check, color: lime, semanticLabel: 'on the board'),
          ],
        ),
      ),
    );
  }

  List<Widget> _bookItems() => [
    ..._subPageHeader('Books'),
    _loadedBooks(),
    ListTile(
      leading: const Icon(Icons.folder_open),
      title: const Text('Open Book'),
      subtitle: const Text('A White or Black book from a file'),
      onTap: () {
        _closeMenu();
        _openBookMenu();
      },
    ),
    ListTile(
      leading: const Icon(Icons.cloud_download_outlined),
      title: const Text('Open from Google Drive'),
      subtitle: const Text('A book synced on another device'),
      onTap: () {
        _closeMenu();
        _openFromDrive();
      },
    ),
    ListTile(
      leading: const Icon(Icons.note_add_outlined),
      title: const Text('New Book'),
      subtitle: const Text('An empty White or Black book'),
      onTap: () {
        _closeMenu();
        _newBook();
      },
    ),
    ListTile(
      leading: const Icon(Icons.restart_alt),
      title: const Text('Reset Training Progress'),
      subtitle: Text(_activeBook == null ? 'No book yet' : 'Every move\'s mastery back to 0'),
      enabled: _activeBook != null,
      onTap: () {
        _closeMenu();
        _resetMastery();
      },
    ),
    ListTile(
      leading: const Icon(Icons.sync),
      title: const Text('Sync Books'),
      subtitle: Text(_syncState?.label ?? 'Sign in with Google first'),
      enabled: _activeBook != null,
      onTap: () {
        _closeMenu();
        _syncBooks();
      },
    ),
    ListTile(
      leading: const Icon(Icons.cloud_outlined),
      title: const Text('Google Drive'),
      subtitle: Text(settings.googleSignedIn ? 'Signed in · sign out' : 'Not signed in'),
      onTap: () {
        _closeMenu();
        _googleDriveSettings();
      },
    ),
    ListTile(
      leading: const Icon(Icons.share_outlined),
      title: const Text('Share / Export Book'),
      subtitle: Text(_activeBook == null ? 'No book yet' : 'WhatsApp, e-mail, Downloads, Drive …'),
      enabled: _activeBook != null,
      onTap: () {
        _closeMenu();
        _exportBook();
      },
    ),
  ];

  List<Widget> _settingsItems() => [
    ..._subPageHeader('Settings'),
    ListTile(
      leading: const Icon(Icons.grid_on),
      title: const Text('Coordinates'),
      subtitle: Text(settings.coordinates.label),
      onTap: () async {
        _closeMenu();
        final v = await _choose('Coordinates', Coordinates.values, settings.coordinates, (c) => c.label);
        if (v != null) setState(() => settings.coordinates = v);
      },
    ),
    ListTile(
      leading: const Icon(Icons.speed),
      title: const Text('Autoplay Speed'),
      subtitle: Text(settings.autoplaySpeed.label),
      onTap: () async {
        _closeMenu();
        final v = await _choose('Autoplay Speed', Speed.values, settings.autoplaySpeed, (s) => s.label);
        if (v != null) setState(() => settings.autoplaySpeed = v);
      },
    ),
    ListTile(
      leading: const Icon(Icons.animation),
      title: const Text('Animation Speed'),
      subtitle: Text(settings.animationSpeed.label),
      onTap: () async {
        _closeMenu();
        final v = await _choose('Animation Speed', Speed.values, settings.animationSpeed, (s) => s.label);
        if (v != null) setState(() => settings.animationSpeed = v);
      },
    ),
    SwitchListTile(
      secondary: const Icon(Icons.north_east),
      title: const Text('Book Move Arrow'),
      subtitle: const Text('Arrow on the board for the selected book move'),
      value: settings.bookArrow,
      onChanged: (v) => setState(() {
        settings.bookArrow = v;
        _selected = 0; // the strip goes back to its first move
      }),
    ),
    ListTile(
      leading: const ImageIcon(AssetImage('assets/engine.png')),
      title: const Text('Engine'),
      subtitle: const Text('Engine lines, search time'),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => setState(() => _menuPage = _MenuPage.engine),
    ),
  ];

  List<Widget> _engineItems() => [
    ..._subPageHeader('Engine'),
    _sliderItem(
      'Multiple Engine Lines',
      'How many of the best moves get an arrow: the better the move, the thicker',
      '',
      Settings.engineLinesChoices,
      settings.engineLines,
      (v) => settings.engineLines = v,
    ),
    const Divider(height: 1),
    _sliderItem(
      'Engine Search Time',
      'How long the engine thinks about a position',
      ' s',
      Settings.engineSecondsChoices,
      settings.engineSeconds,
      (v) => settings.engineSeconds = v,
    ),
  ];

  /// An engine setting: its name and value, a slider that stops at each of
  /// [values], and the values under it. The position on the board is searched
  /// anew once the slider is let go.
  Widget _sliderItem(
    String title,
    String subtitle,
    String unit,
    List<int> values,
    int current,
    void Function(int) onChanged,
  ) {
    final hint = Theme.of(context).hintColor;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(child: Text(title, style: const TextStyle(fontSize: 16))),
              Text(
                '$current$unit',
                style: const TextStyle(fontSize: 16, color: lime, fontWeight: FontWeight.bold),
              ),
            ],
          ),
          Text(subtitle, style: TextStyle(color: hint)),
          // the knob is 12 from the sides at its first and last stop, inside the
          // slider: as its padding, that room would not take touches
          SliderTheme(
            data: SliderTheme.of(context).copyWith(overlayShape: const RoundSliderOverlayShape(overlayRadius: 12)),
            child: SizedBox(
              height: 40,
              child: Slider(
                value: values.indexOf(current).toDouble(),
                max: values.length - 1,
                divisions: values.length - 1,
                semanticFormatterCallback: (i) => '${values[i.round()]}$unit',
                onChanged: (i) => setState(() => onChanged(values[i.round()])),
                onChangeEnd: (_) {
                  if (_engineOn && _autoplay == null) _analyse();
                },
              ),
            ),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              for (final v in values)
                GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  onTap: () {
                    setState(() => onChanged(v));
                    if (_engineOn && _autoplay == null) _analyse();
                  },
                  child: Container(
                    width: 24,
                    padding: const EdgeInsets.symmetric(vertical: 8), // easier to hit
                    child: Text(
                      '$v',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: v == current ? lime : hint),
                    ),
                  ),
                ),
            ],
          ),
        ],
      ),
    );
  }

  // --- layout ----------------------------------------------------------

  Widget _boardWithCoordinates(double width) {
    final coords = settings.coordinates;
    final boardSettings = ChessboardSettings(
      colorScheme: switch (_mode) {
        _Mode.view => ChessboardColorScheme.blue,
        _Mode.build => _buildColorScheme,
        _Mode.train || _Mode.trainStar => _trainColorScheme,
      },
      enableCoordinates: coords == Coordinates.inside,
      animationDuration: settings.animationSpeed.animation,
      enablePremoves: false,
    );
    final index = _selected;
    final selected = index != null && index < _bookMoves.length && !_trainMode && settings.bookArrow
        ? _bookMoves[index].move
        : null;
    final engine = _engineOn && settings.engineLines > 0 ? _engineMoves : const <EngineMove>[];
    final scales = engineArrowScales(engine);
    // the wide blue engine arrows below (the best move's last, on top of the
    // others), the thin lime book arrow on top: when both are the same move,
    // the lime line runs along the blue arrow
    final arrows = [
      for (var i = engine.length - 1; i >= 0; i--)
        BoardArrow(style: _engineArrow, move: engine[i].move, scale: scales[i]),
      if (selected != null) BoardArrow(style: _bookArrow, move: selected),
      // train mode, hint: every book move of the user
      if (_trainMode && _hint)
        for (final m in _hintMoves) BoardArrow(style: _bookArrow, move: m),
    ];
    Widget board(double size) => Stack(
      clipBehavior: Clip.none, // the train mode's mark may stick out past the board
      children: [
        Chessboard(
          size: size,
          controller: _board,
          settings: boardSettings,
          orientation: _orientation,
          onMove: (move, {viaDragAndDrop}) {
            if (move is NormalMove) _play(move);
          },
        ),
        // no arrows while replaying
        if (_autoplay == null) BoardArrows(arrows: arrows, size: size, orientation: _orientation),
        if (_trainMode && _mark != null) _moveMark(_mark!, size),
        // train mode: the first move of a star line found; plain lime, as on the desktop
        Positioned.fill(
          child: IgnorePointer(
            child: AnimatedOpacity(
              opacity: _starFlash ? 1 : 0,
              duration: const Duration(milliseconds: 200),
              child: Center(
                child: Icon(Icons.star, size: size * 0.5, color: lime),
              ),
            ),
          ),
        ),
      ],
    );
    if (coords != Coordinates.outside) return board(width);

    // letters below and numbers left of the board, as on the desktop
    const margin = 16.0;
    final size = width - margin;
    final square = size / 8;
    final style = TextStyle(fontSize: 11, color: Theme.of(context).hintColor);
    final white = _orientation == Side.white;
    final files = white ? 'abcdefgh' : 'hgfedcba';
    final ranks = white ? '87654321' : '12345678';
    return Column(
      children: [
        Row(
          children: [
            SizedBox(
              width: margin,
              child: Column(
                children: [
                  for (final r in ranks.split(''))
                    SizedBox(
                      height: square,
                      child: Center(child: Text(r, style: style)),
                    ),
                ],
              ),
            ),
            board(size),
          ],
        ),
        Row(
          children: [
            const SizedBox(width: margin),
            for (final f in files.split(''))
              SizedBox(
                width: square,
                height: margin,
                child: Center(child: Text(f, style: style)),
              ),
          ],
        ),
      ],
    );
  }

  /// Train mode: a round badge over the upper right corner of the target
  /// square of the user's move (as on lichess.org): green with a white tick,
  /// or red with a white cross. 0.4 of a square across, its centre 0.08 of
  /// a square in from the square's top and right edges, so it sticks out a
  /// little past the corner. On the file at the board's right edge it stays
  /// inside the board: the board is as wide as the screen.
  Widget _moveMark(({Square square, bool right}) mark, double boardSize) {
    final square = boardSize / 8;
    final file = mark.square.value & 7;
    final rank = mark.square.value >> 3;
    final white = _orientation == Side.white;
    final x = (white ? file : 7 - file) * square;
    final y = (white ? 7 - rank : rank) * square;
    final badge = square * 0.4;
    final centre = Offset(x + square - square * 0.08, y + square * 0.08);
    return Positioned(
      left: (centre.dx - badge / 2).clamp(0.0, boardSize - badge),
      top: centre.dy - badge / 2,
      child: IgnorePointer(
        child: Semantics(
          label: mark.right ? 'Right' : 'Wrong',
          child: Container(
            width: badge,
            height: badge,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: mark.right ? _rightColor : _wrongColor,
              boxShadow: [
                BoxShadow(color: const Color(0x73000000), blurRadius: badge * 0.14, offset: Offset(0, badge * 0.07)),
              ],
            ),
            child: CustomPaint(painter: _MarkPainter(right: mark.right)),
          ),
        ),
      ),
    );
  }

  /// The top line, a status line of three tappable fields of the same
  /// width, evenly spread: the mode, its symbol and name (View blue-grey,
  /// Build red, Train green; opens the mode choice), Stockfish's evaluation
  /// (plays its best move; with the engine off its place stays empty), and the open book (a white or a black book
  /// for its side and the sync state; switches to the other side's
  /// book).
  Widget _topLine(double height) {
    // engine on: the field stays, empty, until the first value for a new position
    final evaluation = _engineOn && _autoplay == null && !_position.isGameOver ? _evaluation ?? '' : null;
    final size = height * 0.33;
    final book = _activeBook;
    final target = _switchTarget;
    // a field: rounded, anthracite as the buttons, as high as a button (the
    // line's height less its padding), a third of the line's width
    Widget field({required Widget child, required VoidCallback onTap, required String tooltip}) => Tooltip(
      message: tooltip,
      child: SizedBox(
        height: height - 8, // the line's height less its padding
        child: Material(
          color: _buttonColor,
          borderRadius: BorderRadius.circular(8),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: size * 0.4),
              child: Center(child: child),
            ),
          ),
        ),
      ),
    );
    const gap = SizedBox(width: 8);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
      // without a book only the evaluation (engine on), in the middle
      child: SizedBox(
        height: height - 8,
        child: Row(
          children: [
            Expanded(
              child: book == null
                  ? const SizedBox.shrink()
                  : field(tooltip: 'Change Mode', onTap: () => _chooseMode(size), child: _modeContent(_mode, size)),
            ),
            gap,
            Expanded(
              child: evaluation == null
                  ? const SizedBox.shrink()
                  : field(
                      tooltip: "Play the engine's best move",
                      onTap: _playEngineMove,
                      child: Text(
                        evaluation,
                        maxLines: 1,
                        softWrap: false,
                        style: TextStyle(
                          fontSize: size,
                          fontWeight: FontWeight.bold,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ),
            ),
            gap,
            Expanded(
              child: book == null
                  ? const SizedBox.shrink()
                  : field(
                      tooltip: target != null ? 'Switch to ${target.marker}' : 'Open a White and a Black book first',
                      onTap: () => target != null ? _activate(target) : _message('Open a White and a Black book first'),
                      child: _SideBook(side: book, fontSize: size, sync: _syncState),
                    ),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    WidgetsBinding.instance.addPostFrameCallback((_) => _updateGestureExclusion());
    return PopScope(
      // Android's Back (button or gesture) closes what is open, one step at a
      // time: a menu page goes back to the main menu, then the menu closes,
      // then the transposition area. With nothing open, Back leaves the app
      // (the screen is saved and comes back at the next start). Dialogs and
      // bottom sheets are routes of their own and close with Back anyway.
      canPop: !_menuOpen && _transpositions == null && !_noteOpen,
      onPopInvokedWithResult: (didPop, _) {
        if (didPop) return;
        if (_menuOpen) {
          _menuBack();
        } else if (_noteOpen) {
          _closeNote();
        } else {
          _closeTranspositions();
        }
      },
      child: RepaintBoundary(
        key: _screenKey,
        child: Scaffold(
          body: SafeArea(
            child: Listener(
              // any touch stops autoplay
              onPointerDown: (_) {
                _touchStoppedAutoplay = _autoplay != null ? DateTime.now() : null;
                _stopAutoplay();
              },
              child: LayoutBuilder(builder: (context, constraints) => _adaptive(constraints)),
            ),
          ),
        ),
      ),
    );
  }

  // --- Android's back gesture over the board ------------------------------
  //
  // With gesture navigation a swipe in from the screen's left or right edge
  // means Back. Dragging a piece from the a- or h-file starts there, so the
  // lower part of the board's edges is kept for the board: Android allows
  // at most 200 dp of height per edge. Back still works beside the board
  // and over its upper part. Nothing is kept while the menu is open.

  static const _ui = MethodChannel('otb/ui');
  final _boardKey = GlobalKey();
  List<double> _excluded = const [];

  void _updateGestureExclusion() {
    if (!mounted) return;
    final box = _boardKey.currentContext?.findRenderObject() as RenderBox?;
    var rects = <double>[];
    if (box != null && box.hasSize && !_menuOpen) {
      final r = box.localToGlobal(Offset.zero) & box.size;
      final height = r.height / 2 < 200 ? r.height / 2 : 200.0;
      const width = 48.0; // wider than the back gesture's edge zone
      rects = [
        r.left, r.bottom - height, r.left + width, r.bottom, // left edge
        r.right - width, r.bottom - height, r.right, r.bottom, // right edge
      ];
    }
    if (listEquals(rects, _excluded)) return;
    _excluded = rects;
    _ui.invokeMethod('excludeGestures', rects).catchError((_) => null);
  }

  /// A phone's width: wider screens (tablets, opened foldables) are used only
  /// as far as the roomiest rows still fit around the board; centred.
  static const _phoneWidth = 480.0;

  /// The board is as wide as the screen; only where there is no room for the
  /// lowest rows beside it (split screen) it gets smaller, down to this.
  static const _smallestBoard = 160.0;

  double? _fullHeight; // the screen's height, without the keyboard

  /// The screen, fitted to the room there is (see [_Layout]), so that nothing
  /// is cut off and nothing has to scroll.
  Widget _adaptive(BoxConstraints constraints) {
    // The keyboard of the note box takes room only for a while: the sizes
    // stay, and the screen scrolls the note box into view instead.
    if (_fullHeight == null || View.of(context).viewInsets.bottom == 0) _fullHeight = constraints.maxHeight;
    final full = _fullHeight!;
    final oneLine = _noteSize(0).text + 6;
    final width = math.min(constraints.maxWidth, math.max(_phoneWidth, full - _Layout.roomyHeight));
    final board = math.min(width, math.max(full - _Layout.lowest.rows - oneLine, _smallestBoard));
    final room = full - board;
    final layout = _Layout.fit(room, oneLine);
    _buttonsHeight = layout.buttons;
    var note = _noteSize(math.max(room - layout.rows, oneLine));
    // one line only: a tap opens the box over the book strip and the buttons
    final single = note.lines == 1;
    final noteOpen = single && _noteOpen && _noteShown;
    final height = layout.rows + note.room + board;
    if (noteOpen) note = _noteSize(height - board - layout.status - layout.notation, open: true);
    final tooLow = height > constraints.maxHeight + 0.01;
    final content = Center(
      child: SizedBox(
        width: width,
        height: tooLow ? height : constraints.maxHeight,
        child: Column(
          children: [
            Expanded(
              child: Stack(
                fit: StackFit.expand,
                children: [
                  Column(
                    children: [
                      // top line: evaluation (engine on) | open book, small
                      SizedBox(height: layout.status, child: _topLine(layout.status)),
                      NotationLine(
                        height: layout.notation,
                        fontSize: layout.notationFont,
                        // train mode: no moves ahead, they would give the answer away
                        sans: _trainMode ? _sans.sublist(0, _ply) : _sans,
                        ply: _ply,
                        startPly: _trainMode ? _trainStart : null,
                        // train mode: a tapped move is where the training starts anew
                        onTap: (ply) => _trainMode ? _trainFrom(ply) : _goTo(ply),
                        onLongPress: _autoplay == null && !_trainMode && _activeBook != null ? _askSaveLine : null,
                        newPlies: _trainMode ? const {} : _missing.plies,
                        // the position on the board is a transposition: tapping the mark
                        // after the current move lists every move order to it
                        transpositionPlies: _autoplay == null && !_trainMode ? _transpositionPlies : const {},
                        onTranspositions: _showTranspositionsAt,
                      ),
                      KeyedSubtree(key: _boardKey, child: _boardWithCoordinates(board)),
                      // the transposition area starts right below the board; else
                      // right below the board the note box (view mode: the
                      // opening and the note), the book moves right above
                      // the buttons, the room left over between them
                      if (_transpositions == null) ...[
                        if (_startSync || _opening && _syncState == _SyncState.syncing)
                          _syncBox(note)
                        else if (_activeBook != null && !_opening)
                          _noteBox(note, single: single, open: noteOpen),
                        const Spacer(),
                      ],
                      if (noteOpen)
                        const SizedBox.shrink()
                      else if (_transpositions != null)
                        Expanded(child: _transpositionPanel())
                      else if (_opening || _startSync)
                        SizedBox(
                          height: layout.strip,
                          child: const Center(child: CircularProgressIndicator()),
                        )
                      else if (_activeBook == null)
                        SizedBox(
                          height: layout.strip,
                          child: Center(
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                TextButton.icon(
                                  onPressed: _openBookMenu,
                                  icon: const Icon(Icons.folder_open),
                                  label: const Text('Open a book'),
                                ),
                                TextButton.icon(
                                  onPressed: _openFromDrive,
                                  icon: const Icon(Icons.cloud_download_outlined),
                                  label: const Text('Google Drive'),
                                ),
                              ],
                            ),
                          ),
                        )
                      else if (_trainMode)
                        _trainPanel(layout.strip, layout.stripFont)
                      else if (_bookMoves.isEmpty && _autoplay == null && _newMoves(_ply) > 0)
                        _saveLineButton(layout)
                      else
                        BookStrip(
                          height: layout.strip,
                          fontSize: layout.stripFont,
                          key: ValueKey(
                            Object.hashAll([_ply, ..._line.take(_ply).map((m) => m.uci), _bookMoves.length]),
                          ),
                          moves: _bookMoves,
                          onSelected: (i) {
                            Diagnostics.log('Book move in the window: ${i ?? 'none'}');
                            if (i == null) settings.emptySlotUsed = true;
                            setState(() => _selected = i);
                            _loadOpening(next: i == null ? null : _bookMoves[i].move);
                          },
                          onPlay: (m) => _play(m.move),
                          onLongPress: _moveMenu,
                          emptySlot: settings.bookArrow, // without the arrow there is nothing to hide
                          onPeek: _peeked || settings.emptySlotUsed ? null : () => _peeked = true,
                        ),
                    ],
                  ),
                  if (_activeBook != null && !_menuOpen) _noteClear(),
                  if (_showNoteTip) _noteTip(),
                  if (_menuOpen) Positioned.fill(child: _menuPanel()),
                ],
              ),
            ),
            // the transposition area and the opened note box cover the buttons too
            if (_transpositions == null && !noteOpen) _buttons(layout),
          ],
        ),
      ),
    );
    // Always inside the scroll view, scrolling only when too low: the
    // keyboard of the note box makes the screen too low, and a scroll view
    // appearing then would rebuild the note box and close the keyboard. It
    // also scrolls the note box into view above the keyboard.
    return SingleChildScrollView(physics: tooLow ? null : const NeverScrollableScrollPhysics(), child: content);
  }

  /// Two rows of big buttons in a grid of four, menu, back and forward
  /// nearest the thumb:
  ///   engine  star  |<  >|
  ///   menu  play  <  >
  /// On the lowest screens one row:
  ///   menu  play  engine  star  |<  <  >  >|
  /// Each button shows its touch area as an anthracite rounded field.
  Widget _buttons(_Layout layout) {
    final oneRow = layout.buttonRows == 1;
    // train mode: the move buttons start training anew
    final train = _trainMode;
    final atStart = _ply == 0;
    final atEnd = _ply >= _line.length;
    final go = train ? _trainFrom : _goTo;
    // train mode: back and forward go to the user's previous / next turn --
    // a step to the other side's turn would only make it move again at once
    int back() {
      var ply = _ply - 1;
      while (train && ply > 0 && _positions[ply].turn != _userSide) {
        ply--;
      }
      return ply;
    }

    int forward() {
      var ply = _ply + 1;
      while (train && ply < _line.length && _positions[ply].turn != _userSide) {
        ply++;
      }
      return ply;
    }

    final lime = Theme.of(context).colorScheme.primary;
    // the star marks the move that led here: none in the starting position
    final canStar = _activeBook != null && _ply > 0;
    final starLit = canStar && (_starFound || _star.own || _star.line);
    // every button but the menu button closes an open menu first
    Widget button(Widget icon, String tooltip, VoidCallback? onPressed, {Color? color, bool keepsMenu = false}) =>
        Expanded(
          child: Padding(
            padding: EdgeInsets.all(layout.buttonGap),
            child: SizedBox(
              height: _Layout.button,
              child: IconButton(
                iconSize: oneRow ? 26 : 28,
                padding: EdgeInsets.zero,
                tooltip: tooltip,
                icon: icon,
                style: IconButton.styleFrom(
                  // active symbols white (or their own color, e.g. lime when
                  // switched on), passive ones greyed out as by default
                  foregroundColor: color ?? Colors.white,
                  backgroundColor: _buttonColor,
                  disabledBackgroundColor: _buttonColorDisabled,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                ),
                onPressed: onPressed == null
                    ? null
                    : () {
                        if (_menuOpen && !keepsMenu) _closeMenu();
                        onPressed();
                      },
              ),
            ),
          ),
        );
    final engine = button(
      // off an outline, on the same shape filled
      Glow(on: _engineOn, child: ImageIcon(AssetImage(_engineOn ? 'assets/engine_on.png' : 'assets/engine.png'))),
      _engineOn ? 'Engine off' : 'Engine on',
      _toggleEngine,
      color: _engineOn ? lime : null,
    );
    // the star of the move that led here: on a star line lime and glowing, as
    // the buttons that are switched on; solid on the starred move itself
    final star = button(
      Glow(on: starLit, child: Icon(_star.own ? Icons.star : Icons.star_border)),
      _star.own ? 'Remove Star' : 'Star This Move',
      canStar ? _toggleStar : null,
      color: starLit ? lime : null,
    );
    final start = button(const Icon(Icons.first_page), 'Start', atStart ? null : () => go(0));
    final end = button(const Icon(Icons.last_page), 'End', atEnd ? null : () => go(_line.length));
    final menu = button(
      Glow(on: _menuOpen, child: const Icon(Icons.menu)),
      _menuOpen ? 'Close Menu' : 'Menu',
      _toggleMenu,
      color: _menuOpen ? lime : null,
      keepsMenu: true,
    );
    final play = train
        // the hint: arrows for the user's book moves
        ? button(
            Glow(on: _hint, child: const Icon(Icons.question_mark)),
            _hint ? 'Hide Hint' : 'Hint',
            _yourTurn ? _toggleHint : null,
            color: _hint ? lime : null,
          )
        : button(
            Glow(on: _autoplay != null, child: Icon(_autoplay != null ? Icons.pause : Icons.play_arrow)),
            _autoplay != null ? 'Pause' : 'Play Current Line',
            _line.isEmpty ? null : _togglePlayLine,
            color: _autoplay != null ? lime : null,
          );
    final previous = button(const Icon(Icons.chevron_left), 'Back', atStart ? null : () => go(back()));
    final next = button(const Icon(Icons.chevron_right), 'Forward', atEnd ? null : () => go(forward()));
    return Padding(
      padding: EdgeInsets.all(layout.buttonGap),
      child: Column(
        children: [
          if (oneRow)
            Row(children: [menu, play, engine, star, start, previous, next, end])
          else ...[
            Row(children: [engine, star, start, end]),
            Row(children: [menu, play, previous, next]),
          ],
        ],
      ),
    );
  }
}

/// The pages of the menu panel.
enum _MenuPage {
  main(null),
  books(main),
  settings(main),
  engine(settings);

  const _MenuPage(this.above);
  final _MenuPage? above;
}

/// The four modes, each with its board colour (see the colour schemes).
enum _Mode {
  view('View', 'Explore the book, moves are not saved', _viewTextColor),
  build('Build', 'Every move you play is saved to the book', _buildTextColor),
  train('Train', 'Play your book moves from memory', _trainTextColor),
  trainStar('Stars', 'Train only your star lines', lime);

  const _Mode(this.label, this.description, this.color);
  final String label;
  final String description; // as in the desktop app
  final Color color;

  /// The mode's symbol in its color.
  Widget icon({double? size}) => switch (this) {
    view => PathIcon(eyeSymbol, size: size, color: color),
    build => PathIcon(wrenchSymbol, size: size, color: color),
    train => PathIcon(exerciseSymbol, size: size, color: color),
    trainStar => Icon(Icons.star, size: size, color: color),
  };
}

/// Sync Books' state, next to the book in the book button.
enum _SyncState {
  syncing('Syncing…'),
  synced('Synced'),
  unsynced('Not synced yet'), // changed, goes along soon
  offline('Offline'),
  problem('Not synced: needs your attention'); // an error, or a question about a book

  const _SyncState(this.label);
  final String label;
}

/// What train mode shows below the board for a moment.
enum _Feedback { complete, joined, again, otherMove, roundDone, noMoves }

/// The sizes of the rows around the board, from tall to short screens. The
/// roomiest that fits is used, and what is left over goes to the note box
/// below the board ([_NoteSize]). Room is given up in this order: large rows,
/// the note box down to one line, the gaps between the buttons, and last the
/// second row of buttons. The buttons always stay 48 dp high.
/// Pinned down by test/layout_test.dart, which also draws each screen.
class _Layout {
  const _Layout({
    required this.status,
    required this.notation,
    required this.notationFont,
    required this.strip,
    required this.stripFont,
    this.buttonRows = 2,
    this.buttonGap = 4,
  });

  final double status; // status line
  final double notation; // notation line above the board
  final double notationFont;
  final double strip; // book strip
  final double stripFont;
  final int buttonRows; // two rows of four, or one of eight
  final double buttonGap; // around each button, and around them all

  /// A button's height: Android's least size for a finger.
  static const button = 48.0;

  double get buttons => buttonRows * (button + 2 * buttonGap) + 2 * buttonGap;

  /// The height of everything but the board and the note box.
  double get rows => status + notation + buttons + strip;

  /// Tall phones (e.g. 20:9 ones with gesture navigation): only with room for
  /// three lines in the note box.
  static const roomy = _Layout(status: 56, notation: 72, notationFont: 28, strip: 72, stripFont: 28);
  static const roomyHeight = 398.0;

  /// Most phones, with two or three lines.
  static const regular = _Layout(status: 56, notation: 56, notationFont: 22, strip: 56, stripFont: 22);
  static const regularHeight = 358.0;

  /// The note box may have one line only.
  static const lower = [
    // lower screens: slim rows
    _Layout(status: 48, notation: 44, notationFont: 20, strip: 48, stripFont: 20),
    // slimmer, and the buttons close together
    _Layout(status: 40, notation: 36, notationFont: 18, strip: 44, stripFont: 18, buttonGap: 1),
    lowest,
  ];

  /// E.g. 16:9 phones with three-button navigation: all buttons in one row.
  static const lowest = _Layout(
    status: 40,
    notation: 36,
    notationFont: 18,
    strip: 44,
    stripFont: 18,
    buttonRows: 1,
    buttonGap: 1,
  );

  /// The roomiest layout that fits [room], the height beside the board, with
  /// at least [oneLine] for the note box.
  static _Layout fit(double room, double oneLine) {
    if (room >= roomyHeight) return roomy;
    if (room >= regularHeight) return regular;
    return lower.firstWhere((l) => l.rows + oneLine <= room, orElse: () => lowest);
  }
}

/// The note box: it fills the [room] between the board and the book strip,
/// with whole lines of [text] height. Seen from the letters, not the lines,
/// the text is as far from the board as from the window of the book strip:
/// [lower] is how much lower than the middle of the room that is.
class _NoteSize {
  const _NoteSize({
    required this.font,
    required this.lines,
    required this.text,
    required this.room,
    required this.lower,
  });

  final double font;
  final int lines;
  final double text;
  final double room;
  final double lower;

  double get _rest => math.max(room - text - 1, 0); // 1: rounding must not make the text scroll

  double get above => (_rest / 2 + lower).clamp(0, _rest);
  double get below => _rest - above;
}

/// The open book's side: a white or a black book, outlined in grey so the
/// black one shows on the dark status line. Signed in to Google Drive, the
/// [sync] state is next to it: a cloud, or a spinner while syncing.
class _SideBook extends StatelessWidget {
  const _SideBook({required this.side, required this.fontSize, this.sync});

  final BookSide side;
  final double fontSize; // the top line's text: the symbols are as high as its capitals
  final _SyncState? sync;

  @override
  Widget build(BuildContext context) {
    final state = sync;
    final high = MediaQuery.textScalerOf(context).scale(fontSize) * 0.711; // Roboto's capitals
    // in their 24 x 24 boxes a cloud is 16 high; the book counts from the top
    // of the fold (6.2) to the pages' lower outer corners (18.6), the pages'
    // curves reach a bit beyond the text
    final size = high * 24 / 12.4;
    final mark = high * 15.4 / 12.4 * 24 / 16; // as high as the whole book
    return Semantics(
      label: '${side.marker} book${state == null ? '' : ', ${state.label}'}',
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Transform.translate(
            offset: Offset(0, -size * 0.4 / 24), // the middle of 6.2 and 18.6 is not the box's
            child: PathIcon(
              bookSymbol,
              size: size,
              color: side == BookSide.white ? const Color(0xFFFFFFFF) : const Color(0xFF000000),
              outline: const Color(0xFF9E9E9E),
            ),
          ),
          if (state != null) ...[
            SizedBox(width: high * 0.43),
            SizedBox.square(
              dimension: mark,
              child: switch (state) {
                _SyncState.syncing => Padding(
                  padding: EdgeInsets.all(mark * (1 - 16 / 24) / 2),
                  child: const CircularProgressIndicator(
                    strokeWidth: 2,
                    strokeAlign: CircularProgressIndicator.strokeAlignInside,
                    color: Color(0xFFFFFFFF),
                  ),
                ),
                _SyncState.synced => Icon(Icons.cloud_done, size: mark, color: const Color(0xFF2ED649)),
                _SyncState.unsynced => Icon(Icons.cloud_upload, size: mark, color: const Color(0xFFFFB020)),
                _SyncState.offline => Icon(Icons.cloud_off, size: mark, color: const Color(0xFF9E9E9E)),
                _SyncState.problem => PathIcon(cloudProblemSymbol, size: mark, color: const Color(0xFFFF3B30)),
              },
            ),
          ],
        ],
      ),
    );
  }
}

/// A lime speech bubble with a tail pointing down, a text and a button.
class _SpeechBubble extends StatelessWidget {
  const _SpeechBubble({required this.text, required this.button, required this.onDone});

  final String text;
  final String button;
  final VoidCallback onDone;

  static const _tail = 12.0;

  @override
  Widget build(BuildContext context) {
    final lime = Theme.of(context).colorScheme.primary;
    const ink = Color(0xFF1A1A1A);
    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 320),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Material(
            color: lime,
            elevation: 6,
            borderRadius: BorderRadius.circular(14),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 8, 4),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Flexible(
                    child: Text(
                      text,
                      style: const TextStyle(color: ink, fontSize: 16, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: 8),
                  TextButton(
                    onPressed: onDone,
                    style: TextButton.styleFrom(foregroundColor: ink),
                    child: Text(button, style: const TextStyle(fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
            ),
          ),
          CustomPaint(size: const Size(_tail * 2, _tail), painter: _TailPainter(lime)),
        ],
      ),
    );
  }
}

class _TailPainter extends CustomPainter {
  _TailPainter(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final path = Path()
      ..moveTo(0, 0)
      ..lineTo(size.width, 0)
      ..lineTo(size.width / 2, size.height)
      ..close();
    canvas.drawPath(path, Paint()..color = color);
  }

  @override
  bool shouldRepaint(_TailPainter old) => old.color != color;
}

/// The symbol in Train mode's badge: a bold white tick (or cross) with
/// rounded ends; drawn rather than taken from the icon font, whose strokes
/// are too thin at this size.
class _MarkPainter extends CustomPainter {
  const _MarkPainter({required this.right});

  final bool right;

  @override
  void paint(Canvas canvas, Size size) {
    Offset at(double x, double y) => Offset(size.width * x, size.height * y);
    final path = Path();
    for (final line
        in right
            ? [
                [at(0.25, 0.52), at(0.43, 0.70), at(0.76, 0.34)],
              ]
            : [
                [at(0.33, 0.33), at(0.67, 0.67)],
                [at(0.67, 0.33), at(0.33, 0.67)],
              ]) {
      path.addPolygon(line, false);
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = const Color(0xFFFFFFFF)
        ..style = PaintingStyle.stroke
        ..strokeWidth = size.width * 0.17
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round,
    );
  }

  @override
  bool shouldRepaint(_MarkPainter old) => old.right != right;
}

/// What Sync Books does and what OTB can see of the user's Drive (the
/// same text as the desktop's Google Drive dialog).
class _DrivePrivacy extends StatelessWidget {
  const _DrivePrivacy();

  @override
  Widget build(BuildContext context) => const Text.rich(
    TextSpan(
      children: [
        TextSpan(text: 'Sync Books keeps your White and Black books the same on all your devices.\n\n'),
        TextSpan(
          text: 'Your Drive stays private. ',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        TextSpan(
          text:
              "OTB can't see your files, photos or emails. Google gives it one hidden folder, just for your "
              'chess books. You can sign out at any time, and your books stay on this device.\n\n'
              "Google will ask you to allow access to OTB's own data: that is this folder.",
        ),
      ],
    ),
  );
}

/// Google's device sign-in: shows the code, copies it and opens
/// google.com/device, then asks Google every few seconds whether the user
/// has allowed access. Pops the refresh token, or null when cancelled.
class _GoogleSignInDialog extends StatefulWidget {
  const _GoogleSignInDialog();

  @override
  State<_GoogleSignInDialog> createState() => _GoogleSignInDialogState();
}

class _GoogleSignInDialogState extends State<_GoogleSignInDialog> {
  SignInCode? _code;
  String? _problem;
  Timer? _timer;
  bool _polling = false;

  @override
  void initState() {
    super.initState();
    _start();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _start() async {
    setState(() {
      _code = null;
      _problem = null;
    });
    try {
      final code = await CoreBridge.signInStart();
      if (!mounted) return;
      if (code.error != null) {
        setState(() => _problem = code.error);
        return;
      }
      setState(() => _code = code);
      final deadline = DateTime.now().add(Duration(seconds: code.expiresIn));
      _timer = Timer.periodic(Duration(seconds: code.interval), (_) => _poll(code, deadline));
      _openPage();
    } catch (error) {
      if (mounted) setState(() => _problem = '$error');
    }
  }

  Future<void> _poll(SignInCode code, DateTime deadline) async {
    if (_polling) return;
    _polling = true;
    try {
      if (DateTime.now().isAfter(deadline)) throw 'The code has expired. Please sign in again.';
      final token = await CoreBridge.signInPoll(code.deviceCode);
      if (token != null && mounted) {
        _timer?.cancel();
        Navigator.pop(context, token);
      }
    } catch (error) {
      _timer?.cancel();
      if (mounted) setState(() => _problem = error is PlatformException ? '${error.message}' : '$error');
    } finally {
      _polling = false;
    }
  }

  void _openPage() {
    final code = _code;
    if (code == null) return;
    Clipboard.setData(ClipboardData(text: code.userCode));
    launchUrl(Uri.parse(code.verificationUrl), mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final code = _code;
    final theme = Theme.of(context);
    return AlertDialog(
      icon: const Icon(Icons.cloud_outlined),
      title: const Text('Sign In with Google'),
      scrollable: true,
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _DrivePrivacy(),
          const SizedBox(height: 16),
          if (_problem != null)
            Text(_problem!, style: TextStyle(color: theme.colorScheme.error))
          else if (code == null)
            const Center(child: CircularProgressIndicator())
          else ...[
            Text('Enter this code at ${code.verificationUrl.replaceFirst('https://', '')} and allow OTB access:'),
            const SizedBox(height: 12),
            Center(
              child: SelectableText(
                code.userCode,
                style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.bold, letterSpacing: 3),
              ),
            ),
            const SizedBox(height: 8),
            Text(
              'The code is copied: paste it on the page. This dialog closes by itself when you are done.',
              style: TextStyle(color: theme.hintColor),
            ),
          ],
        ],
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        if (_problem != null) TextButton(onPressed: _start, child: const Text('Try Again')),
        if (code != null && _problem == null) TextButton(onPressed: _openPage, child: const Text('Open Page')),
      ],
    );
  }
}
