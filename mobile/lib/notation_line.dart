// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The current line as one row of notation ("1.e4 c5 2.Nf3 ..."), as dense
// as possible, written from the left. Once the line reaches the right edge,
// the row moves to the left so the current move stays in view at the right
// edge (and at the left edge when stepping back past it); it jumps, it
// doesn't slide. The current move is lime and bold. Swiping sideways shows
// the rest; tapping a move shows its position.
//
// Every move keeps the width of its bold form, so highlighting one doesn't
// push its neighbours aside.
//
// A move after which the position is reached by several move orders of the
// book (a transposition) is followed by the transposition mark; tapping it
// goes there and lists the move orders. A move that is not in the book is
// red-orange; a long press on a move saves the line up to it.

import 'package:material_ui/material_ui.dart';

import 'book_strip.dart' show transpositionIcon, transpositionMarkSize;

/// Normal size; the layout makes the line smaller on short screens.
const notationFontSize = 28.0;
const notationHeight = 80.0;

/// Space on each side of a move: as dense as possible, still easy to tap.
const _movePadding = 3.0;

/// A move that is not in the book, as on the desktop.
const newMoveColor = Color(0xFFFF7A3D);

/// Room at both ends of the row.
const _edge = 8.0;

class NotationLine extends StatefulWidget {
  const NotationLine({
    super.key,
    required this.sans,
    required this.ply,
    required this.onTap,
    this.onLongPress,
    this.newPlies = const {},
    this.transpositionPlies = const {},
    this.onTranspositions,
    this.startPly,
    this.height = notationHeight,
    this.fontSize = notationFontSize,
  });

  final List<String> sans;

  /// Number of moves played on the board (0 = starting position).
  final int ply;
  final void Function(int ply) onTap;
  final void Function(int ply)? onLongPress;

  /// The moves that are not in the book: red-orange.
  final Set<int> newPlies;

  /// The plies after which the position is a transposition: their moves
  /// get the mark.
  final Set<int> transpositionPlies;

  /// Tapping the mark after the move that leads to [ply].
  final void Function(int ply)? onTranspositions;

  /// Train mode: the training starts after this move, which gets a flag.
  final int? startPly;
  final double height;
  final double fontSize;

  @override
  State<NotationLine> createState() => _NotationLineState();
}

class _NotationLineState extends State<NotationLine> {
  final _scroll = ScrollController();
  final _rowKey = GlobalKey();
  final List<GlobalKey> _moveKeys = [];

  @override
  void initState() {
    super.initState();
    _afterLayout();
  }

  @override
  void didUpdateWidget(NotationLine old) {
    super.didUpdateWidget(old);
    _afterLayout();
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  /// Once the row is laid out: brings the current move into view with as
  /// little movement as possible; the starting position shows the start.
  void _afterLayout() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      final position = _scroll.position;
      final rect = _currentRect();
      var target = position.pixels;
      if (rect == null) {
        target = 0;
      } else {
        // the row starts after the scroll view's padding
        final left = rect.left + _edge;
        final right = rect.right + _edge;
        if (right > position.pixels + position.viewportDimension - _edge) {
          target = right - position.viewportDimension + _edge;
        } else if (left < position.pixels + _edge) {
          target = left - _edge;
        }
      }
      target = target.clamp(position.minScrollExtent, position.maxScrollExtent);
      if ((target - position.pixels).abs() > 0.5) _scroll.jumpTo(target);
    });
  }

  Rect? _currentRect() {
    final index = widget.ply - 1;
    if (index < 0 || index >= _moveKeys.length) return null;
    final move = _moveKeys[index].currentContext?.findRenderObject() as RenderBox?;
    final row = _rowKey.currentContext?.findRenderObject() as RenderBox?;
    if (move == null || row == null || !move.hasSize) return null;
    return move.localToGlobal(Offset.zero, ancestor: row) & move.size;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final lime = theme.colorScheme.primary;
    while (_moveKeys.length < widget.sans.length) {
      _moveKeys.add(GlobalKey());
    }
    final items = <Widget>[];
    for (var i = 0; i < widget.sans.length; i++) {
      if (i.isEven) {
        items.add(
          Padding(
            padding: EdgeInsets.only(left: i == 0 ? 0 : _movePadding),
            child: Text(
              '${i ~/ 2 + 1}.',
              style: TextStyle(fontSize: widget.fontSize, color: theme.hintColor),
            ),
          ),
        );
      }
      final current = i + 1 == widget.ply;
      final isNew = widget.newPlies.contains(i + 1);
      final onLongPress = widget.onLongPress;
      final move = GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () => widget.onTap(i + 1),
        onLongPress: onLongPress == null ? null : () => onLongPress(i + 1),
        child: Padding(
          // a move number sits right before its move
          padding: EdgeInsets.only(left: i.isEven ? 0 : _movePadding, right: _movePadding),
          child: SizedBox(
            height: widget.height.clamp(0, 56), // a taller target for the finger
            child: Stack(
              alignment: Alignment.center,
              children: [
                // invisible bold copy: the move is always as wide as when highlighted
                Opacity(
                  opacity: 0,
                  child: Text(
                    widget.sans[i],
                    style: TextStyle(fontSize: widget.fontSize, fontWeight: FontWeight.bold),
                  ),
                ),
                Text(
                  widget.sans[i],
                  style: TextStyle(
                    fontSize: widget.fontSize,
                    fontWeight: current ? FontWeight.bold : FontWeight.normal,
                    color: isNew
                        ? newMoveColor
                        : current
                        ? lime
                        : null,
                  ),
                ),
              ],
            ),
          ),
        ),
      );
      final onMark = widget.onTranspositions;
      final mark = onMark != null && widget.transpositionPlies.contains(i + 1) ? () => onMark(i + 1) : null;
      items.add(
        // keyed together with the mark, so scrolling keeps both in view
        Row(
          key: _moveKeys[i],
          mainAxisSize: MainAxisSize.min,
          children: [
            move,
            if (i + 1 == widget.startPly)
              Padding(
                padding: const EdgeInsets.only(right: _movePadding),
                child: Icon(
                  Icons.flag,
                  size: widget.fontSize * 0.8,
                  color: const Color(0xFF22AD38),
                  semanticLabel: 'The training starts here',
                ),
              ),
            if (mark != null)
              GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: mark,
                child: Padding(
                  padding: const EdgeInsets.only(right: _movePadding),
                  child: SizedBox(
                    width: 48,
                    height: 56,
                    child: Center(child: transpositionIcon(transpositionMarkSize)),
                  ),
                ),
              ),
          ],
        ),
      );
    }
    return SizedBox(
      height: widget.height,
      child: widget.sans.isEmpty
          ? null // starting position: nothing to show
          : SingleChildScrollView(
              controller: _scroll,
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: _edge),
              child: Center(
                child: Row(key: _rowKey, children: items),
              ),
            ),
    );
  }
}
