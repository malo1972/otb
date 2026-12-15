// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The one screen of the app: notation line, board (full width, the Lichess
// board from chessground), book-move strip, and two rows of buttons below.

import 'dart:async';
import 'dart:convert';
import 'dart:io' as io;

import 'package:chessground/chessground.dart';
import 'package:dartchess/dartchess.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show listEquals;
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import 'about.dart';
import 'arrows.dart';
import 'book_strip.dart';
import 'core_bridge.dart';
import 'engine.dart';
import 'glow.dart';
import 'notation_line.dart';
import 'settings.dart';

/// Arrows as on lichess.org: green for the book move in the strip's window
/// (drawn on top), pale blue for the engine's best move.
const _bookArrow = lichessGreen;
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

/// The buttons' touch areas: anthracite, a little lighter when enabled.
const _buttonColor = Color(0xFF2B2B2B);
const _buttonColorDisabled = Color(0xFF181818);

/// The mode in the status line, in the colour of its board, a little
/// lighter so it reads on black: blue-grey (view), red (build), green (train).
const _viewTextColor = Color(0xFF8DA7B1);
const _buildTextColor = Color(0xFFE06060);
const _trainTextColor = Color(0xFF8CC060);

/// Train mode: a right move gets a green check mark, a wrong one a red cross.
const _rightColor = Color(0xFF5CC05C);
const _wrongColor = Color(0xFFE05555);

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

class _HomePageState extends State<HomePage> {
  Settings get settings => widget.settings;

  // The current line: moves as given by the board or the book (castling as
  // the king's own move, e1g1), with the position before each one.
  final List<NormalMove> _line = [];
  final List<String> _sans = [];
  final List<Position> _positions = [Chess.initial];
  int _ply = 0; // moves shown on the board

  List<BookMove> _bookMoves = [];
  // plies of the line after which the position is reached by several move
  // orders of the book
  Set<int> _transpositionPlies = {};
  int _selected = 0; // book move in the strip's window
  int _bookRequest = 0; // answers to older requests are dropped

  BookSide? _activeBook; // whose book is open
  bool _opening = false;
  Side _orientation = Side.white;

  Timer? _autoplay;

  Engine? _engine;
  bool _engineOn = false;
  NormalMove? _engineMove; // best move so far for the position shown
  String? _evaluation; // "+0.35", White's point of view

  // View mode: explore the book, nothing is saved. Build mode (red board):
  // every move played is saved to the book at once, and book moves can be
  // edited (long press) and PGN files imported. Train mode (green board):
  // the book moves are hidden, the user plays them from memory.
  _Mode _mode = _Mode.view;
  bool get _buildMode => _mode == _Mode.build;
  bool get _trainMode => _mode == _Mode.train;

  /// The transposition area below the board, while it is open.
  ({List<MoveOrder> orders, bool truncated})? _transpositions;
  final _transpositionScroll = ScrollController();

  late final ChessboardController _board = ChessboardController(game: _game());

  late final AppLifecycleListener _lifecycle;

  @override
  void initState() {
    super.initState();
    // the screen is saved whenever the app leaves the screen (Back, Home,
    // another app), and comes back as it was at the next start
    _lifecycle = AppLifecycleListener(onHide: _saveSession);
    final side = settings.activeBook;
    if (side != null && _hasBook(side)) _activate(side).then((_) => _restoreSession(side));
  }

  void _saveSession() {
    final side = _activeBook;
    if (side == null) return;
    settings.session = jsonEncode({
      'book': side.name,
      'line': [for (final m in _line) m.uci],
      'ply': _ply,
      'mode': _mode.name,
      'orientation': _orientation.name,
    });
  }

  /// The line, move, mode and board orientation the app was left with, if
  /// that was in the book of [side].
  void _restoreSession(BookSide side) {
    final json = settings.session;
    if (json == null || !mounted || _activeBook != side) return;
    try {
      final s = jsonDecode(json) as Map<String, dynamic>;
      if (s['book'] != side.name) return;
      final moves = [for (final uci in (s['line'] as List).cast<String>()) NormalMove.fromUci(uci)];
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
    _lifecycle.dispose();
    _autoplay?.cancel();
    _engine?.dispose();
    _transpositionScroll.dispose();
    _board.dispose();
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
    _board.updatePosition(_game());
    _loadBookMoves();
    if (_engineOn && _autoplay == null) _analyse(); // no engine while replaying
  }

  // --- engine ----------------------------------------------------------

  /// Engine on: Stockfish thinks about each position shown for 4 seconds
  /// and its best move is drawn as a blue arrow. Off: no arrow.
  void _toggleEngine() {
    setState(() {
      _engineOn = !_engineOn;
      _engineMove = null;
      _evaluation = null;
    });
    if (_engineOn) {
      _analyse();
    } else {
      _engine?.stop();
    }
  }

  Future<void> _analyse() async {
    setState(() {
      _engineMove = null;
      _evaluation = null;
    });
    _engine ??= Engine((move, evaluation) {
      if (!mounted || !_engineOn) return;
      setState(() {
        _engineMove = move;
        _evaluation = evaluation ?? _evaluation;
      });
    });
    try {
      await _engine!.analyse(_line.sublist(0, _ply));
    } catch (error) {
      setState(() => _engineOn = false);
      _message('Could not start the engine: $error');
    }
  }

  /// Plays a move from the current position. If it is the next move of the
  /// line, the rest of the line is kept; otherwise the line continues with it.
  /// Build mode: the move is added to the book (or its weight raised by one),
  /// also when it is a book move or the line's next move, as on the desktop.
  void _play(NormalMove move) {
    if (_trainMode) {
      _trainMove(move);
      return;
    }
    final pos = _position;
    final normalized = pos.normalizeMove(move);
    if (!pos.isLegal(normalized)) return;
    if (_buildMode && _activeBook != null) {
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
    final request = ++_bookRequest;
    final line = _line.sublist(0, _ply);
    final moves = _activeBook == null ? <BookMove>[] : await CoreBridge.bookMoves(line);
    final transpositions = _activeBook == null ? <int>{} : await CoreBridge.transpositionPlies(List.of(_line));
    if (request != _bookRequest || !mounted) return;
    setState(() {
      _bookMoves = moves;
      _selected = 0;
      _transpositionPlies = transpositions;
    });
  }

  // --- autoplay --------------------------------------------------------

  /// Replays the whole current line from the starting position to its end,
  /// without arrows; the engine waits until the replay ends.
  void _playLine() {
    if (_line.isEmpty) return;
    _engine?.stop();
    _autoplay = Timer.periodic(settings.autoplaySpeed.autoplay, (timer) {
      if (_ply >= _line.length) {
        _stopAutoplay();
      } else {
        _goTo(_ply + 1);
      }
    });
    _goTo(0);
  }

  /// When a touch last stopped autoplay: that touch must not start it again
  /// if it lands on the play button.
  DateTime? _touchStoppedAutoplay;

  /// The play button: plays the current line, or stops playing it.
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

  /// Lets the user pick the White or the Black book. A file marked as a book
  /// of the other side is refused; otherwise it is stored and opened.
  Future<void> _importBook(BookSide side) async {
    final files = await FilePicker.pickFiles(dialogTitle: 'Import ${side.marker} Book');
    if (files.isEmpty) return;
    final file = files.first;
    // The app keeps its own copy: Android hands out picked files only for a while.
    final folder = io.Directory('${(await getApplicationDocumentsDirectory()).path}/books');
    await folder.create(recursive: true);
    final picked = io.File('${folder.path}/picked.bin');
    await picked.writeAsBytes(await file.readAsBytes(), flush: true);
    final String? color;
    try {
      color = await CoreBridge.bookColor(picked.path);
    } catch (error) {
      await picked.delete();
      _message('Could not read ${file.name}: $error');
      return;
    }
    if (color == side.other.marker) {
      await picked.delete();
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          icon: const Icon(Icons.warning_amber),
          title: Text('Not a ${side.marker} book'),
          content: Text('${file.name} is marked as a $color book. Please choose a ${side.marker} book.'),
          actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('OK'))],
        ),
      );
      return;
    }
    final path = '${folder.path}/${side.name}.bin';
    await picked.rename(path);
    settings.setBook(side, path, file.name);
    await _activate(side);
  }

  /// Opens the stored book of [side]: the board turns to that side and goes
  /// back to the starting position.
  Future<void> _activate(BookSide side) async {
    _stopAutoplay();
    setState(() => _opening = true);
    try {
      await CoreBridge.openBook(settings.bookPath(side)!);
      if (!mounted) return;
      settings.activeBook = side;
      setState(() {
        _transpositions = null;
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

  /// Share / Export Book: sending it to an app, or saving it as a file.
  Future<void> _exportBook() async {
    final side = _activeBook;
    if (side == null) return;
    final choice = await showModalBottomSheet<String>(
      context: context,
      builder: (sheet) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              title: Text(_exportName(side), style: const TextStyle(fontWeight: FontWeight.bold)),
              subtitle: Text('${side.marker} book, with all changes made in build mode'),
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
    );
    if (choice == 'share') await _shareBook();
    if (choice == 'save') await _saveBook();
  }

  /// New Book: an empty White or Black book, as on the desktop. It takes the
  /// place of that side's book in the app, opens at the starting position
  /// and switches to build mode, as an empty book is there to be built.
  Future<void> _newBook() async {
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
          'the mastery of every move goes back to 0.\n\nAre you sure?',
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
      _loadBookMoves(); // the bars under the book moves
      _message('Training progress reset');
    } catch (error) {
      _message('Could not reset the training progress: $error');
    }
  }

  /// Share: Android's share menu (WhatsApp, email, Drive, Quick Share ...).
  /// The app's own copy of the book is sent, with every build-mode change.
  Future<void> _shareBook() async {
    final side = _activeBook;
    if (side == null) return;
    try {
      final name = _exportName(side);
      await SharePlus.instance.share(
        ShareParams(
          files: [XFile(settings.bookPath(side)!, mimeType: 'application/octet-stream')],
          fileNameOverrides: [name],
          subject: name,
        ),
      );
    } catch (error) {
      _message('Could not share the book: $error');
    }
  }

  /// Save to: Android's save dialog (Downloads, Drive, SD card ...).
  Future<void> _saveBook() async {
    final side = _activeBook;
    if (side == null) return;
    try {
      final bytes = await io.File(settings.bookPath(side)!).readAsBytes();
      final saved = await FilePicker.saveFile(dialogTitle: 'Save Book', fileName: _exportName(side), bytes: bytes);
      if (saved != null) _message('Book saved');
    } catch (error) {
      _message('Could not save the book: $error');
    }
  }

  // --- modes -----------------------------------------------------------

  void _setMode(_Mode mode) {
    if (mode == _mode) return;
    final wasTraining = _trainMode;
    setState(() => _mode = mode);
    if (mode == _Mode.train) {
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

  _Feedback? _feedback;
  int _feedbackCount = 0; // a newer feedback is not cleared by an older one's timer
  // the user's last move on the board: a green tick (right) or a red cross
  // (wrong) in the upper right corner of its target square
  ({Square square, bool right})? _mark;
  int _markCount = 0; // a newer mark is not cleared by an older one's timer
  bool _hint = false; // arrows for the user's book moves
  int _trainRun = 0; // steps of an older run (mode left, book switched) are dropped

  /// The user plays the side of the open book, the app the other side.
  Side get _userSide => _activeBook == BookSide.black ? Side.black : Side.white;

  /// Starts training in the position on the board; the core starts a
  /// session there. The moves after it stay in the line (hidden in the
  /// notation line), so the move buttons can still go forward to them.
  Future<void> _startTraining() async {
    final run = ++_trainRun;
    _stopAutoplay();
    if (_engineOn) _toggleEngine(); // no engine while training
    setState(() {
      _transpositions = null;
      _trainStart = _ply;
      _yourTurn = false;
      _hintMoves = [];
      _feedback = null;
      _mark = null;
      _hint = false;
    });
    _board.updatePosition(_game());
    await CoreBridge.trainStart(_line.sublist(0, _ply), _activeBook!.marker);
    if (run == _trainRun && mounted) _trainStep(run);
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
      _lineComplete(run);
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
    if (run != _trainRun || !mounted) return;
    _append(opponent);
    _trainStep(run);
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

  /// No more book moves: "Line complete", then a new line from the start
  /// of the training. Without any book move there, it says so and waits.
  Future<void> _lineComplete(int run) async {
    if (_ply == _trainStart) {
      _showFeedback(_Feedback.noMoves, null);
      return;
    }
    await _showFeedback(_Feedback.complete, const Duration(milliseconds: 1600));
    if (run != _trainRun || !mounted) return;
    await CoreBridge.trainRestart();
    if (run != _trainRun || !mounted) return;
    setState(() => _cutLine(_trainStart));
    _goTo(_trainStart);
    _trainStep(run);
  }

  /// A move of the user in train mode, checked by the core: right (it is
  /// played, then the other side answers) or wrong (the piece goes back).
  Future<void> _trainMove(NormalMove move) async {
    final pos = _position;
    final run = _trainRun;
    if (!_yourTurn || _checking || !pos.isLegal(pos.normalizeMove(move))) {
      _board.updatePosition(_game()); // not the user's turn: the piece goes back
      return;
    }
    _checking = true;
    final right = await CoreBridge.trainAnswer(move).whenComplete(() => _checking = false);
    if (run != _trainRun || !mounted) return;
    if (!right) {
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
      final count = _showMark(move.to, right: false);
      await Future<void>.delayed(const Duration(milliseconds: 600));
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
    });
    _append(move);
    final count = _showMark(move.to, right: true);
    await Future<void>.delayed(const Duration(milliseconds: 800));
    if (run != _trainRun || !mounted) return;
    if (count == _markCount) setState(() => _mark = null);
    _trainStep(run);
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

  /// Below the board in train mode: whose turn it is, or the feedback.
  Widget _trainPanel(double height, double fontSize) {
    final dim = Theme.of(context).hintColor;
    final (IconData? icon, Color color, String text) = switch (_feedback) {
      _Feedback.complete => (Icons.check_circle, _rightColor, 'Line complete'),
      _Feedback.noMoves => (null, dim, 'No book moves from here'),
      null => (null, dim, _yourTurn ? 'Your move' : ''),
    };
    return SizedBox(
      height: height,
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          if (icon != null) Icon(icon, color: color, size: height * 0.7),
          if (icon != null && text.isNotEmpty) const SizedBox(width: 12),
          if (text.isNotEmpty)
            Text(
              text,
              style: TextStyle(fontSize: fontSize * 0.8, color: color, fontWeight: FontWeight.bold),
            ),
        ],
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
      setState(() => _transpositions = (orders: orders, truncated: truncated));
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
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  void _flip() => setState(() => _orientation = _orientation.opposite);

  /// The book a tap on "Switch to ..." opens: the other side's, once both
  /// books are selected; null before that.
  BookSide? get _switchTarget {
    final active = _activeBook;
    return active != null && _hasBook(active.other) ? active.other : null;
  }

  /// Import White Book, Import Black Book.
  void _openBookMenu() {
    showDialog<void>(
      context: context,
      builder: (dialog) => SimpleDialog(
        title: const Text('Import Book'),
        children: [
          for (final side in BookSide.values)
            ListTile(
              leading: _sideDisc(side),
              title: Text('Import ${side.marker} Book'),
              subtitle: Text(settings.bookName(side) ?? 'Not imported yet'),
              trailing: side == _activeBook ? const Icon(Icons.check) : null,
              onTap: () {
                Navigator.pop(dialog);
                _importBook(side);
              },
            ),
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
  /// Top level: mode, switching books, replay, import, Books, Settings, About.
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
          _MenuPage.mode => _modeItems(),
        },
      ),
    );
  }

  List<Widget> _mainItems() {
    // "Switch to ..." is enabled only once both books are selected
    final target = _switchTarget;
    final switchSide = target ?? (_activeBook ?? BookSide.white).other;
    return [
      ListTile(
        leading: Icon(_mode.icon, color: _mode.color),
        title: const Text('Mode'),
        subtitle: Text(_activeBook == null ? 'Import or create a book first' : '${_mode.label}: ${_mode.description}'),
        trailing: const Icon(Icons.chevron_right),
        enabled: _activeBook != null,
        onTap: () => setState(() => _menuPage = _MenuPage.mode),
      ),
      ListTile(
        leading: const Icon(Icons.swap_horiz),
        title: Text('Switch to ${switchSide.marker}'),
        subtitle: Text(target != null ? settings.bookName(target)! : 'Import a White and a Black book first'),
        enabled: target != null,
        onTap: () {
          _closeMenu();
          _activate(target!);
        },
      ),
      ListTile(
        leading: const Icon(Icons.file_upload_outlined),
        title: const Text('Import PGN'),
        subtitle: Text(_buildMode ? 'Adds the games of a PGN file to the book' : 'In build mode'),
        enabled: _buildMode && _activeBook != null,
        onTap: () {
          _closeMenu();
          _importPgn();
        },
      ),
      ListTile(
        leading: const Icon(Icons.menu_book_outlined),
        title: const Text('Books'),
        subtitle: const Text('Import, new, share / export'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => setState(() => _menuPage = _MenuPage.books),
      ),
      ListTile(
        leading: const Icon(Icons.settings_outlined),
        title: const Text('Settings'),
        subtitle: const Text('Coordinates, speeds, book move arrow'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => setState(() => _menuPage = _MenuPage.settings),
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

  /// The header of a menu sub-page: back to the top level.
  List<Widget> _subPageHeader(String title) => [
    ListTile(
      leading: const Icon(Icons.arrow_back),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
      onTap: () => setState(() => _menuPage = _MenuPage.main),
    ),
    const Divider(height: 1),
  ];

  List<Widget> _modeItems() => [
    ..._subPageHeader('Mode'),
    for (final mode in _Mode.values)
      ListTile(
        leading: Icon(mode == _mode ? Icons.radio_button_checked : Icons.radio_button_unchecked),
        title: Text(
          mode.label,
          style: TextStyle(color: mode.color, fontWeight: FontWeight.bold),
        ),
        subtitle: Text(mode.description),
        trailing: Icon(mode.icon, color: mode.color),
        onTap: () {
          _closeMenu();
          _setMode(mode);
        },
      ),
  ];

  List<Widget> _bookItems() => [
    ..._subPageHeader('Books'),
    ListTile(
      leading: const Icon(Icons.folder_open),
      title: const Text('Import Book'),
      subtitle: Text(
        _activeBook == null ? 'No book yet' : '${_activeBook!.marker}: ${settings.bookName(_activeBook!)}',
      ),
      onTap: () {
        _closeMenu();
        _openBookMenu();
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
      onChanged: (v) => setState(() => settings.bookArrow = v),
    ),
  ];

  // --- layout ----------------------------------------------------------

  Widget _boardWithCoordinates(double width) {
    final coords = settings.coordinates;
    final boardSettings = ChessboardSettings(
      colorScheme: switch (_mode) {
        _Mode.view => ChessboardColorScheme.blue,
        _Mode.build => _buildColorScheme,
        _Mode.train => _trainColorScheme,
      },
      enableCoordinates: coords == Coordinates.inside,
      animationDuration: settings.animationSpeed.animation,
      enablePremoves: false,
    );
    final selected = _selected < _bookMoves.length && !_trainMode && settings.bookArrow
        ? _bookMoves[_selected].move
        : null;
    final engine = _engineOn ? _engineMove : null;
    // the wide blue engine arrow below, the thin green book arrow on top: when
    // both are the same move, the green line runs along the blue arrow
    final arrows = [
      if (engine != null) BoardArrow(style: _engineArrow, move: engine),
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
        child: Container(
          width: badge,
          height: badge,
          decoration: BoxDecoration(shape: BoxShape.circle, color: mark.right ? _rightColor : _wrongColor),
          child: Icon(
            mark.right ? Icons.check : Icons.close,
            size: badge * 0.7,
            color: const Color(0xFFFFFFFF),
            semanticLabel: mark.right ? 'Right' : 'Wrong',
          ),
        ),
      ),
    );
  }

  /// A book's file name for the status line: without ".bin", at most 8
  /// characters, longer names cut with "…".
  static String _shortBookName(String name) {
    if (name.toLowerCase().endsWith('.bin')) name = name.substring(0, name.length - 4);
    final chars = name.characters;
    return chars.length > 8 ? '${chars.take(8)}…' : name;
  }

  /// The top line, a status line of tappable fields: the mode, its symbol
  /// and name (View blue-grey, Build red, Train green; opens the mode
  /// choice), Stockfish's evaluation (engine on; switches it off), and the
  /// open book on the right (book symbol, short file name, a white or black
  /// dot for its side; switches to the other side's book). The space between does nothing.
  Widget _topLine(double height) {
    final evaluation = _engineOn && _autoplay == null ? _evaluation : null;
    final size = height * 0.33;
    final book = _activeBook;
    final target = _switchTarget;
    // a field: rounded, a faint background, as high as the line allows
    Widget field({required Widget child, required VoidCallback onTap, required String tooltip, Color? tint}) => Tooltip(
      message: tooltip,
      child: SizedBox(
        height: height - 8, // the line's height less its padding: 52 / 48 dp, a big target
        child: Material(
          color: (tint ?? Colors.white).withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(8),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: size * 0.7),
              child: Center(widthFactor: 1, child: child),
            ),
          ),
        ),
      ),
    );
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
      child: Row(
        children: [
          if (book != null)
            field(
              tooltip: 'Change Mode',
              tint: _mode.color,
              onTap: () => setState(() {
                _menuOpen = true;
                _menuPage = _MenuPage.mode;
              }),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(_mode.icon, size: size * 1.25, color: _mode.color),
                  SizedBox(width: size * 0.4),
                  Text(
                    _mode.label,
                    style: TextStyle(fontSize: size, fontWeight: FontWeight.bold, color: _mode.color),
                  ),
                ],
              ),
            ),
          if (evaluation != null) ...[
            const SizedBox(width: 8),
            field(
              tooltip: 'Engine off',
              onTap: _toggleEngine,
              child: Text(
                evaluation,
                style: TextStyle(
                  fontSize: size,
                  fontWeight: FontWeight.bold,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
          ],
          // the rest of the line; the book on its right, the space before it does nothing
          Expanded(
            child: Align(
              alignment: Alignment.centerRight,
              child: book == null
                  ? null
                  : field(
                      tooltip: target != null ? 'Switch to ${target.marker}' : 'Import a White and a Black book first',
                      onTap: () =>
                          target != null ? _activate(target) : _message('Import a White and a Black book first'),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.menu_book, size: size * 1.2, color: const Color(0x99FFFFFF)),
                          SizedBox(width: size * 0.4),
                          Flexible(
                            child: Text(
                              _shortBookName(settings.bookName(book) ?? book.marker),
                              style: TextStyle(fontSize: size, color: const Color(0xCCFFFFFF)),
                              overflow: TextOverflow.ellipsis,
                              maxLines: 1,
                            ),
                          ),
                          SizedBox(width: size * 0.5),
                          _SideDot(side: book, size: size * 0.9),
                        ],
                      ),
                    ),
            ),
          ),
        ],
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
      canPop: !_menuOpen && _transpositions == null,
      onPopInvokedWithResult: (didPop, _) {
        if (didPop) return;
        if (_menuOpen && _menuPage != _MenuPage.main) {
          setState(() => _menuPage = _MenuPage.main);
        } else if (_menuOpen) {
          _closeMenu();
        } else {
          _closeTranspositions();
        }
      },
      child: Scaffold(
        body: SafeArea(
          child: Listener(
            // any touch stops autoplay
            onPointerDown: (_) {
              if (_autoplay != null) {
                _stopAutoplay();
                _touchStoppedAutoplay = DateTime.now();
              }
            },
            child: LayoutBuilder(builder: (context, constraints) => _adaptive(constraints)),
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

  /// On tablets and opened foldables the app keeps a phone's width, centred.
  static const _maxContentWidth = 480.0;

  /// The sizes of the screen in use, chosen by [_adaptive].
  _Layout _layout = _Layout.normal;

  /// The screen, fitted to the room there is. The board always takes the
  /// full width: the rows around it get smaller first (compact), then the
  /// top row of buttons goes (its functions stay at hand through the mark
  /// in the notation line and the long press). If even that doesn't fit
  /// (e.g. split screen), the whole screen scrolls.
  Widget _adaptive(BoxConstraints constraints) {
    final width = constraints.maxWidth.clamp(0.0, _maxContentWidth);
    final board = width;
    final layout = _Layout.all.firstWhere(
      (l) => l.fixedHeight + board <= constraints.maxHeight,
      orElse: () => _Layout.all.last,
    );
    _layout = layout;
    final tooLow = layout.fixedHeight + board > constraints.maxHeight;
    final content = Center(
      child: SizedBox(
        width: width,
        height: tooLow ? layout.fixedHeight + board : null,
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
                        // train mode: a tapped move is where the training starts anew
                        onTap: (ply) => _trainMode ? _trainFrom(ply) : _goTo(ply),
                        // the position on the board is a transposition: tapping the mark
                        // after the current move lists every move order to it
                        transpositionPlies: _autoplay == null && !_trainMode ? _transpositionPlies : const {},
                        onTranspositions: _showTranspositionsAt,
                      ),
                      KeyedSubtree(key: _boardKey, child: _boardWithCoordinates(board)),
                      // the transposition area starts right below the board
                      SizedBox(height: _transpositions == null ? layout.gap : 0),
                      if (_transpositions != null)
                        Expanded(child: _transpositionPanel())
                      else if (_opening)
                        SizedBox(
                          height: layout.strip,
                          child: const Center(child: CircularProgressIndicator()),
                        )
                      else if (_activeBook == null)
                        SizedBox(
                          height: layout.strip,
                          child: Center(
                            child: TextButton.icon(
                              onPressed: _openBookMenu,
                              icon: const Icon(Icons.folder_open),
                              label: const Text('Import a book'),
                            ),
                          ),
                        )
                      else if (_trainMode)
                        _trainPanel(layout.strip, layout.stripFont)
                      else
                        BookStrip(
                          height: layout.strip,
                          fontSize: layout.stripFont,
                          key: ValueKey(
                            Object.hashAll([_ply, ..._line.take(_ply).map((m) => m.uci), _bookMoves.length]),
                          ),
                          moves: _bookMoves,
                          onSelected: (i) => setState(() => _selected = i),
                          onPlay: (m) => _play(m.move),
                          onLongPress: _moveMenu,
                          // the user's turn: how well they know each move
                          showMastery: _position.turn == _userSide,
                        ),
                      if (_transpositions == null) const Spacer(),
                    ],
                  ),
                  if (_menuOpen) Positioned.fill(child: _menuPanel()),
                ],
              ),
            ),
            // the transposition area covers the buttons too
            if (_transpositions == null) _buttons(),
          ],
        ),
      ),
    );
    return tooLow ? SingleChildScrollView(child: content) : content;
  }

  /// Three rows of big buttons in a grid of four, menu, back and forward
  /// nearest the thumb:
  ///   -  -  edit weight  delete     (in build mode; transpositions: the mark in the notation line)
  ///   |<  flip  engine  >|
  ///   menu  play  <  >
  /// Each button shows its touch area as an anthracite rounded field.
  Widget _buttons() {
    // train mode: the engine stays off, the move buttons start training anew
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
    final selected = _selected < _bookMoves.length && _autoplay == null ? _bookMoves[_selected] : null;
    // every button but the menu button closes an open menu first
    final layout = _layout;
    Widget button(Widget icon, String tooltip, VoidCallback? onPressed, {Color? color, bool keepsMenu = false}) =>
        Expanded(
          child: Padding(
            padding: const EdgeInsets.all(4),
            child: SizedBox(
              height: layout.button - 8,
              child: IconButton(
                iconSize: layout.icon,
                tooltip: tooltip,
                icon: icon,
                color: color,
                style: IconButton.styleFrom(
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
    // an empty place in the grid
    final gap = Expanded(child: SizedBox(height: layout.button));
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 4),
      child: Column(
        children: [
          if (layout.topRow)
            Row(
              children: [
                gap,
                gap,
                if (_buildMode) ...[
                  button(const Icon(Icons.edit), 'Edit Weight', selected == null ? null : () => _editWeight(selected)),
                  button(
                    const Icon(Icons.delete_outline),
                    'Delete',
                    selected == null ? null : () => _deleteMove(selected),
                  ),
                ] else ...[
                  gap,
                  gap,
                ],
              ],
            ),
          Row(
            children: [
              button(const Icon(Icons.first_page), 'Start', atStart ? null : () => go(0)),
              button(const Icon(Icons.swap_vert), 'Flip Board', _flip),
              button(
                Glow(on: _engineOn, child: const ImageIcon(AssetImage('assets/engine.png'))),
                _engineOn ? 'Engine off' : 'Engine on',
                train ? null : _toggleEngine,
                color: _engineOn ? lime : null,
              ),
              button(const Icon(Icons.last_page), 'End', atEnd ? null : () => go(_line.length)),
            ],
          ),
          Row(
            children: [
              button(
                Glow(on: _menuOpen, child: const Icon(Icons.menu)),
                _menuOpen ? 'Close Menu' : 'Menu',
                _toggleMenu,
                color: _menuOpen ? lime : null,
                keepsMenu: true,
              ),
              if (train)
                // the hint: arrows for the user's book moves
                button(
                  Glow(on: _hint, child: const Icon(Icons.question_mark)),
                  _hint ? 'Hide Hint' : 'Hint',
                  _yourTurn ? _toggleHint : null,
                  color: _hint ? lime : null,
                )
              else
                button(
                  Icon(_autoplay != null ? Icons.stop : Icons.play_arrow),
                  _autoplay != null ? 'Stop' : 'Play Current Line',
                  _line.isEmpty ? null : _togglePlayLine,
                ),
              button(const Icon(Icons.chevron_left), 'Back', atStart ? null : () => go(back())),
              button(const Icon(Icons.chevron_right), 'Forward', atEnd ? null : () => go(forward())),
            ],
          ),
        ],
      ),
    );
  }
}

/// The pages of the menu panel.
enum _MenuPage { main, books, settings, mode }

/// The three modes, each with its board colour (see the colour schemes).
enum _Mode {
  view('View', 'Explore the book, moves are not saved', Icons.visibility_outlined, _viewTextColor),
  build('Build', 'Every move you play is saved to the book', Icons.construction, _buildTextColor),
  train('Train', 'Play your book moves from memory', Icons.fitness_center, _trainTextColor);

  const _Mode(this.label, this.description, this.icon, this.color);
  final String label;
  final String description;
  final IconData icon;
  final Color color;
}

/// What train mode shows below the board for a moment.
enum _Feedback { complete, noMoves }

/// The sizes of the rows around the board, from roomy to tight. The board
/// is always as wide as the screen; on short screens the rows give way.
class _Layout {
  const _Layout({
    required this.status,
    required this.notation,
    required this.notationFont,
    required this.gap,
    required this.strip,
    required this.stripFont,
    required this.button,
    required this.icon,
    required this.topRow,
  });

  final double status; // status line
  final double notation; // notation line above the board
  final double notationFont;
  final double gap; // between the board and the book strip
  final double strip; // book strip
  final double stripFont;
  final double button; // a row of buttons, with its margins
  final double icon;
  final bool topRow; // the row with Edit Weight / Delete

  double get fixedHeight =>
      status + notation + gap + strip + (topRow ? 3 : 2) * button + 8; // 8: the button block's padding

  /// Most phones, e.g. 20:9 ones with normal display size.
  static const normal = _Layout(
    status: 60,
    notation: 80,
    notationFont: 28,
    gap: 16,
    strip: 72,
    stripFont: 28,
    button: 64,
    icon: 34,
    topRow: true,
  );

  /// Shorter screens: slimmer rows, smaller type.
  static const compact = _Layout(
    status: 56,
    notation: 56,
    notationFont: 22,
    gap: 6,
    strip: 56,
    stripFont: 22,
    button: 54,
    icon: 28,
    topRow: true,
  );

  /// Short screens (16:9 phones, large display size): also without the top
  /// row of buttons.
  static const tight = _Layout(
    status: 56,
    notation: 56,
    notationFont: 22,
    gap: 6,
    strip: 56,
    stripFont: 22,
    button: 54,
    icon: 28,
    topRow: false,
  );

  static const all = [normal, compact, tight];
}

/// The side of a book as a filled circle: white or black, with a grey rim
/// so that the black one shows on the black background.
class _SideDot extends StatelessWidget {
  const _SideDot({required this.side, required this.size});

  final BookSide side;
  final double size;

  @override
  Widget build(BuildContext context) => Semantics(
    label: '${side.marker} book',
    child: Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: side == BookSide.white ? const Color(0xFFFFFFFF) : const Color(0xFF000000),
        border: Border.all(color: const Color(0xFF9E9E9E), width: 1.5),
      ),
    ),
  );
}
