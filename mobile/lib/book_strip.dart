// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The book moves of the current position as a strip below the board,
// swiped sideways. The move in the window in the middle is the selected one
// (its arrow is drawn on the board); tapping any move plays it, a long press
// (build mode) edits it.
//
// As in the notation line above the board, the window stands still in the
// middle and is only as wide as the move in it; the moves sit close
// together, so as many as possible are in view. After a swipe the strip
// settles with the nearest move in the window.

import 'package:material_ui/material_ui.dart';

import 'core_bridge.dart';

/// Same size as the notation line above the board.
const _fontSize = 28.0;
const _weightFontSize = _fontSize * 0.6;
const _height = 72.0;

/// The window's frame: as tall as the current move's frame in the notation line.
const frameHeight = 56.0;

/// Room between a move and the window's sides, as in the notation line.
const _frameMargin = 12.0;

/// Space on each side of a move: just enough for the window's frame.
const _movePadding = _frameMargin + 2;

const _settle = Duration(milliseconds: 150);

class BookStrip extends StatefulWidget {
  const BookStrip({super.key, required this.moves, required this.onSelected, required this.onPlay, this.onLongPress});

  /// Most weighted first; the first one starts in the window.
  final List<BookMove> moves;
  final void Function(int index) onSelected;
  final void Function(BookMove move) onPlay;
  final void Function(BookMove move)? onLongPress;

  @override
  State<BookStrip> createState() => _BookStripState();
}

class _BookStripState extends State<BookStrip> {
  final _scroll = ScrollController();
  final _rowKey = GlobalKey();
  final List<GlobalKey> _moveKeys = [];

  int _current = 0; // the move in the window
  Rect? _window; // its text's box in the row, widened by the frame margin
  bool _settling = false;

  @override
  void initState() {
    super.initState();
    _afterLayout(center: true);
  }

  @override
  void didUpdateWidget(BookStrip old) {
    super.didUpdateWidget(old);
    // new moves (e.g. after a weight was changed): back to the first, as the
    // board's arrow is; other rebuilds (engine updates) must not disturb a swipe
    final changed = !identical(old.moves, widget.moves);
    if (changed || _current >= widget.moves.length) _current = 0;
    _afterLayout(center: changed);
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  /// The box of move [i]'s text in the row, widened by the frame margin.
  Rect? _rectOf(int i) {
    if (i >= _moveKeys.length) return null;
    final text = _moveKeys[i].currentContext?.findRenderObject() as RenderBox?;
    final row = _rowKey.currentContext?.findRenderObject() as RenderBox?;
    if (text == null || row == null || !text.hasSize) return null;
    final box = text.localToGlobal(Offset.zero, ancestor: row) & text.size;
    return Rect.fromCenter(center: box.center, width: box.width + 2 * _frameMargin, height: frameHeight);
  }

  /// Once laid out: fits the window to the current move and, with [center],
  /// brings that move into it.
  void _afterLayout({bool center = false}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final rect = _rectOf(_current);
      if (rect != _window) setState(() => _window = rect);
      if (center && rect != null && _scroll.hasClients && (_scroll.offset - rect.center.dx).abs() > 0.5) {
        _scroll.jumpTo(rect.center.dx.clamp(_scroll.position.minScrollExtent, _scroll.position.maxScrollExtent));
      }
    });
  }

  /// The move nearest to the middle of the strip. The row is padded by half
  /// the strip on both sides, so the middle is at the scroll offset.
  int _nearest() {
    var best = _current;
    var bestDistance = double.infinity;
    for (var i = 0; i < widget.moves.length; i++) {
      final rect = _rectOf(i);
      if (rect == null) continue;
      final distance = (rect.center.dx - _scroll.offset).abs();
      if (distance < bestDistance) {
        best = i;
        bestDistance = distance;
      }
    }
    return best;
  }

  bool _onScroll(ScrollNotification notification) {
    if (notification is ScrollUpdateNotification) {
      final nearest = _nearest();
      if (nearest != _current) {
        setState(() => _current = nearest);
        widget.onSelected(nearest);
        _afterLayout();
      }
    } else if (notification is ScrollEndNotification && !_settling) {
      // the swipe has stopped: put the nearest move exactly into the window
      final rect = _rectOf(_current);
      if (rect != null && (rect.center.dx - _scroll.offset).abs() > 0.5) {
        _settling = true;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted || !_scroll.hasClients) {
            _settling = false;
            return;
          }
          _scroll.animateTo(rect.center.dx, duration: _settle, curve: Curves.easeOut).whenComplete(() {
            _settling = false;
          });
        });
      }
    }
    return false;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final lime = theme.colorScheme.primary;
    if (widget.moves.isEmpty) {
      return SizedBox(
        height: _height,
        child: Center(
          child: Text(
            'No book moves',
            style: TextStyle(fontSize: _fontSize, color: theme.hintColor),
          ),
        ),
      );
    }
    while (_moveKeys.length < widget.moves.length) {
      _moveKeys.add(GlobalKey());
    }
    final window = _window;
    return SizedBox(
      height: _height,
      child: Stack(
        alignment: Alignment.center,
        children: [
          LayoutBuilder(
            builder: (context, constraints) => NotificationListener<ScrollNotification>(
              onNotification: _onScroll,
              child: SingleChildScrollView(
                controller: _scroll,
                scrollDirection: Axis.horizontal,
                // half the strip on both sides: the first and the last move
                // can come into the window
                padding: EdgeInsets.symmetric(horizontal: constraints.maxWidth / 2),
                child: Center(
                  child: Row(
                    key: _rowKey,
                    children: [
                      for (var i = 0; i < widget.moves.length; i++)
                        GestureDetector(
                          behavior: HitTestBehavior.opaque,
                          onTap: () => widget.onPlay(widget.moves[i]),
                          onLongPress: widget.onLongPress == null ? null : () => widget.onLongPress!(widget.moves[i]),
                          child: SizedBox(
                            height: _height,
                            child: Padding(
                              padding: const EdgeInsets.symmetric(horizontal: _movePadding),
                              child: Center(
                                child: _MoveText(
                                  key: _moveKeys[i],
                                  move: widget.moves[i],
                                  // only the move in the window is lime
                                  color: i == _current ? lime : null,
                                  weightColor: i == _current ? lime : theme.hintColor,
                                ),
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          // the window: fixed in the middle, as wide as the move in it
          if (window != null)
            IgnorePointer(
              child: Container(
                width: window.width,
                height: frameHeight,
                decoration: BoxDecoration(
                  border: Border.all(color: lime, width: 2),
                  borderRadius: BorderRadius.circular(10),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// "Nf3 (12)": the move in bold, its weight smaller.
class _MoveText extends StatelessWidget {
  const _MoveText({super.key, required this.move, required this.color, required this.weightColor});

  final BookMove move;
  final Color? color;
  final Color weightColor;

  @override
  Widget build(BuildContext context) => Text.rich(
    TextSpan(
      children: [
        TextSpan(
          text: move.san,
          style: TextStyle(fontSize: _fontSize, fontWeight: FontWeight.bold, color: color),
        ),
        TextSpan(
          text: ' (${move.weight})',
          style: TextStyle(fontSize: _weightFontSize, color: weightColor),
        ),
      ],
    ),
  );
}
