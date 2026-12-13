// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The one screen of the app: notation line, board (full width, the Lichess
// board from chessground), book-move strip, and two rows of buttons below.

import 'dart:async';
import 'dart:io' as io;

import 'package:chessground/chessground.dart';
import 'package:dartchess/dartchess.dart';
import 'package:file_picker/file_picker.dart';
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

/// Arrow for the book move in the strip's window: Gambit Gear lime, like
/// the other highlights; a thin line, drawn on top of the engine's arrow.
const _bookArrowColor = Color(0xCCD1FE17);
const _bookArrowWidth = 0.1; // of a square

/// The engine's arrow is wider than chessground's (0.25 of a square).
const _engineArrowWidth = 0.34;

/// The engine's arrow reaches past the target square's centre (same head
/// shape as chessground's), so a book arrow for the same move ends inside it.
const _engineOvershoot = 0.22; // of a square

/// Build mode: the board turns red, as on the desktop (otb.py: BOARD_COLORS).
const _buildLight = Color(0xFFF2A4A4);
const _buildDark = Color(0xFFA04040);
final _buildColorScheme = ChessboardColorScheme(
  lightSquare: _buildLight,
  darkSquare: _buildDark,
  background: const SolidColorChessboardBackground(lightSquare: _buildLight, darkSquare: _buildDark),
  whiteCoordBackground: const SolidColorChessboardBackground(
    lightSquare: _buildLight,
    darkSquare: _buildDark,
    coordinates: true,
  ),
  blackCoordBackground: const SolidColorChessboardBackground(
    lightSquare: _buildLight,
    darkSquare: _buildDark,
    coordinates: true,
    orientation: Side.black,
  ),
  lastMove: ChessboardColorScheme.blue.lastMove,
  selected: ChessboardColorScheme.blue.selected,
  validMoves: ChessboardColorScheme.blue.validMoves,
  validPremoves: ChessboardColorScheme.blue.validPremoves,
);

/// "BUILD MODE" above the notation: a lighter red that reads on black.
const _buildTextColor = Color(0xFFE06060);

/// Arrow for the engine's best move: a light, see-through blue, so the thin
/// lime book arrow on top of it stays clear.
const _engineArrowColor = Color(0x664A90E2);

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
  // edited (long press) and PGN files imported.
  bool _buildMode = false;

  late final ChessboardController _board = ChessboardController(game: _game());

  @override
  void initState() {
    super.initState();
    final side = settings.activeBook;
    if (side != null && _hasBook(side)) _activate(side);
  }

  @override
  void dispose() {
    _autoplay?.cancel();
    _engine?.dispose();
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
    final moves = _activeBook == null ? <BookMove>[] : await CoreBridge.bookMoves(_line.sublist(0, _ply));
    if (request != _bookRequest || !mounted) return;
    setState(() {
      _bookMoves = moves;
      _selected = 0;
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
        _activeBook = side;
        _orientation = side == BookSide.white ? Side.white : Side.black;
        _line.clear();
        _sans.clear();
        _positions.removeRange(1, _positions.length);
      });
      _goTo(0);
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
      if (mounted && _activeBook == side) _setBuildMode(true);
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

  // --- build mode ------------------------------------------------------

  void _setBuildMode(bool on) {
    setState(() => _buildMode = on);
    _loadBookMoves();
  }

  /// Long press on a book move (build mode): edit its weight or delete it,
  /// as the desktop's right-click menu.
  Future<void> _editMove(BookMove move) async {
    final action = await showModalBottomSheet<String>(
      context: context,
      builder: (sheet) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              title: Text('${move.san} (${move.weight})', style: const TextStyle(fontWeight: FontWeight.bold)),
            ),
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
        ),
      ),
    );
    if (!mounted) return;
    final line = _line.sublist(0, _ply);
    try {
      if (action == 'weight') {
        final weight = await _askWeight(move);
        if (weight == null || weight == move.weight) return;
        await CoreBridge.setWeight(line, move.move, weight);
      } else if (action == 'delete') {
        final following = await CoreBridge.deleteCount(line, move.move);
        if (!mounted || !await _confirmDelete(move, following)) return;
        await CoreBridge.deleteMove(line, move.move);
      } else {
        return;
      }
    } catch (error) {
      _message('Could not change the book: $error');
    }
    _loadBookMoves();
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
        leading: Icon(
          _buildMode ? Icons.visibility_outlined : Icons.construction,
          color: _buildMode ? null : _buildTextColor,
        ),
        title: Text(_buildMode ? 'Go to View Mode' : 'Go to Build Mode'),
        subtitle: Text(
          _activeBook == null
              ? 'Import or create a book first'
              : _buildMode
              ? 'Explore the book, moves are not saved'
              : 'Every move you play is saved to the book',
        ),
        enabled: _activeBook != null,
        onTap: () {
          _closeMenu();
          _setBuildMode(!_buildMode);
        },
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
        leading: const Icon(Icons.play_arrow),
        title: const Text('Play Current Line'),
        subtitle: const Text('Replays the line from the start to the end'),
        enabled: _line.isNotEmpty,
        onTap: () {
          _closeMenu();
          _playLine();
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
        subtitle: const Text('Coordinates, speeds'),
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
  ];

  // --- layout ----------------------------------------------------------

  Widget _boardWithCoordinates(double width) {
    final coords = settings.coordinates;
    final boardSettings = ChessboardSettings(
      colorScheme: _buildMode ? _buildColorScheme : ChessboardColorScheme.blue,
      enableCoordinates: coords == Coordinates.inside,
      animationDuration: settings.animationSpeed.animation,
      enablePremoves: false,
    );
    final selected = _selected < _bookMoves.length ? _bookMoves[_selected].move : null;
    final engine = _engineOn ? _engineMove : null;
    // the wide blue engine arrow below, the thin lime book arrow on top: when
    // both are the same move, the lime line runs along the blue arrow
    final arrows = [
      if (engine != null)
        BoardArrow(color: _engineArrowColor, move: engine, width: _engineArrowWidth, overshoot: _engineOvershoot),
      if (selected != null) BoardArrow(color: _bookArrowColor, move: selected, width: _bookArrowWidth),
    ];
    Widget board(double size) => Stack(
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

  /// The top line, a status line: Stockfish's evaluation on the left
  /// (engine on), the open book on the right ("W_e4.bin (White)"), both in
  /// the same small type, the book dimmer.
  Widget _topLine() {
    final evaluation = _engineOn && _autoplay == null ? _evaluation : null;
    const size = 15.0;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12),
      child: Row(
        children: [
          if (evaluation != null)
            Padding(
              padding: const EdgeInsets.only(right: 16),
              child: Text(
                evaluation,
                style: const TextStyle(
                  fontSize: size,
                  fontWeight: FontWeight.bold,
                  fontFeatures: [FontFeature.tabularFigures()],
                ),
              ),
            ),
          Expanded(
            child: Text(
              _activeBook == null ? '' : '${settings.bookName(_activeBook!)} (${_activeBook!.marker})',
              textAlign: TextAlign.right,
              style: const TextStyle(fontSize: size, color: Color(0x66FFFFFF)),
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      // Android's back gesture closes the menu first
      canPop: !_menuOpen,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _closeMenu();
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
            child: Column(
              children: [
                Expanded(
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      Column(
                        children: [
                          // top line: evaluation (engine on) | open book, small
                          SizedBox(height: 28, child: _topLine()),
                          // "BUILD MODE" in its own line between the book name and the
                          // moves; the line is kept in view mode too, so the board
                          // stays where it is
                          SizedBox(
                            height: 40,
                            child: Center(
                              child: _buildMode
                                  ? const Text(
                                      'BUILD MODE',
                                      style: TextStyle(
                                        fontSize: 30,
                                        fontWeight: FontWeight.bold,
                                        color: _buildTextColor,
                                        letterSpacing: 2,
                                      ),
                                    )
                                  : null,
                            ),
                          ),
                          // with the lines above, about 2 cm more room above the board;
                          // gives way on small screens
                          const Flexible(child: SizedBox(height: 7)),
                          NotationLine(sans: _sans, ply: _ply, onTap: _goTo),
                          LayoutBuilder(builder: (context, constraints) => _boardWithCoordinates(constraints.maxWidth)),
                          const SizedBox(height: 16),
                          if (_opening)
                            const SizedBox(height: 72, child: Center(child: CircularProgressIndicator()))
                          else if (_activeBook == null)
                            SizedBox(
                              height: 72,
                              child: Center(
                                child: TextButton.icon(
                                  onPressed: _openBookMenu,
                                  icon: const Icon(Icons.folder_open),
                                  label: const Text('Import a book'),
                                ),
                              ),
                            )
                          else
                            BookStrip(
                              key: ValueKey(
                                Object.hashAll([_ply, ..._line.take(_ply).map((m) => m.uci), _bookMoves.length]),
                              ),
                              moves: _bookMoves,
                              onSelected: (i) => setState(() => _selected = i),
                              onPlay: (m) => _play(m.move),
                              onLongPress: _buildMode ? _editMove : null,
                            ),
                          const Spacer(),
                        ],
                      ),
                      if (_menuOpen) Positioned.fill(child: _menuPanel()),
                    ],
                  ),
                ),
                _buttons(),
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// Two rows of big buttons; menu, back and forward nearest the thumb.
  ///   |<  flip  engine  >|
  ///   menu  play  <  >
  Widget _buttons() {
    final atStart = _ply == 0;
    final atEnd = _ply >= _line.length;
    // every button but the menu button closes an open menu first
    Widget button(Widget icon, String tooltip, VoidCallback? onPressed, {Color? color, bool keepsMenu = false}) =>
        Expanded(
          child: SizedBox(
            height: 64,
            child: IconButton(
              iconSize: 36,
              tooltip: tooltip,
              icon: icon,
              color: color,
              onPressed: onPressed == null
                  ? null
                  : () {
                      if (_menuOpen && !keepsMenu) _closeMenu();
                      onPressed();
                    },
            ),
          ),
        );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Column(
        children: [
          Row(
            children: [
              button(const Icon(Icons.first_page), 'Start', atStart ? null : () => _goTo(0)),
              button(const Icon(Icons.swap_vert), 'Flip Board', _flip),
              button(
                Glow(on: _engineOn, child: const ImageIcon(AssetImage('assets/engine.png'))),
                _engineOn ? 'Engine off' : 'Engine on',
                _toggleEngine,
                color: _engineOn ? Theme.of(context).colorScheme.primary : null,
              ),
              button(const Icon(Icons.last_page), 'End', atEnd ? null : () => _goTo(_line.length)),
            ],
          ),
          Row(
            children: [
              button(
                Glow(on: _menuOpen, child: const Icon(Icons.menu)),
                _menuOpen ? 'Close Menu' : 'Menu',
                _toggleMenu,
                color: _menuOpen ? Theme.of(context).colorScheme.primary : null,
                keepsMenu: true,
              ),
              button(
                Icon(_autoplay != null ? Icons.stop : Icons.play_arrow),
                _autoplay != null ? 'Stop' : 'Play Current Line',
                _line.isEmpty ? null : _togglePlayLine,
              ),
              button(const Icon(Icons.chevron_left), 'Back', atStart ? null : () => _goTo(_ply - 1)),
              button(const Icon(Icons.chevron_right), 'Forward', atEnd ? null : () => _goTo(_ply + 1)),
            ],
          ),
        ],
      ),
    );
  }
}

/// The pages of the menu panel.
enum _MenuPage { main, books, settings }
