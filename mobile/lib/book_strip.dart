// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The book moves of the current position as a strip below the board,
// swiped sideways. The move in the window in the middle is the selected one
// (its arrow is drawn on the board); tapping any move plays it, a long press
// (build mode) opens its menu: edit weight, delete. When it is the user's
// turn, a thin bar under each move shows its mastery (train mode).
//
// As in the notation line above the board, the window stands still in the
// middle and is only as wide as the move in it; the moves sit close
// together, so as many as possible are in view. After a swipe the strip
// settles with the nearest move in the window.

import 'package:material_ui/material_ui.dart';

import 'core_bridge.dart';

/// Normal size (the layout makes the strip smaller on short screens):
/// type as in the notation line above the board.
const stripFontSize = 28.0;
const stripHeight = 72.0;

/// Room between a move and the window's sides.
const _frameMargin = 8.0;

/// Space on each side of a move: just enough for the window's frame, so
/// the moves sit close together.
const _movePadding = _frameMargin + 1;

const _settle = Duration(milliseconds: 150);

/// Gold, as the desktop's star (the big star of train mode).
const starColor = Color(0xFFFFC31F);

class BookStrip extends StatefulWidget {
  const BookStrip({
    super.key,
    required this.moves,
    required this.onSelected,
    required this.onPlay,
    this.onLongPress,
    this.height = stripHeight,
    this.fontSize = stripFontSize,
    this.showMastery = false,
  });

  /// Most weighted first; the first one starts in the window.
  final List<BookMove> moves;
  final void Function(int index) onSelected;
  final void Function(BookMove move) onPlay;
  final void Function(BookMove move)? onLongPress;
  final double height;
  final double fontSize;

  /// The moves are the user's: a bar under each shows how well they know it.
  final bool showMastery;

  /// The window's frame: the strip's height less a [margin] above and below.
  double get frameHeight => height - 2 * margin;
  static const margin = 8.0;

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
    return Rect.fromCenter(center: box.center, width: box.width + 2 * _frameMargin, height: widget.frameHeight);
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
        height: widget.height,
        child: Center(
          child: Text(
            'No book moves',
            style: TextStyle(fontSize: widget.fontSize, color: theme.hintColor),
          ),
        ),
      );
    }
    while (_moveKeys.length < widget.moves.length) {
      _moveKeys.add(GlobalKey());
    }
    final window = _window;
    return SizedBox(
      height: widget.height,
      child: Stack(
        alignment: Alignment.center,
        clipBehavior: Clip.none, // the glow of a starred move's frame reaches past the strip
        children: [
          // a starred move in the window: light around the frame, none inside
          // it, and behind the moves next to it, so all stay easy to read
          // (always in the list: the strip after it must keep its place, or
          // it would lose its scroll position)
          IgnorePointer(
            child: CustomPaint(
              painter: window != null && _current < widget.moves.length && widget.moves[_current].starred
                  ? _FrameGlow(lime)
                  : null,
              size: Size(window?.width ?? 0, widget.frameHeight),
            ),
          ),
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
                            height: widget.height,
                            child: Stack(
                              children: [
                                Padding(
                                  padding: const EdgeInsets.symmetric(horizontal: _movePadding),
                                  child: Center(
                                    child: _MoveText(
                                      key: _moveKeys[i],
                                      move: widget.moves[i],
                                      fontSize: widget.fontSize,
                                      // only the move in the window is lime and bold
                                      current: i == _current,
                                      showMastery: widget.showMastery,
                                    ),
                                  ),
                                ),
                              ],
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
                height: widget.frameHeight,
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

/// Marks a move that leads to a transposition: two arrows merging into one,
/// pointing on to the right; red, as the desktop marks these moves.
const transpositionColor = Color(0xFFE05555);

/// The mark next to a move: about two letters wide, easy to tap.
const transpositionMarkSize = 34.0;

Widget transpositionIcon(double size) => RotatedBox(
  quarterTurns: 1,
  child: Icon(Icons.merge, size: size, color: transpositionColor),
);

/// The move as in the notation line: bold and lime in the window, plain
/// outside it (its weight is not shown; long press to edit it). The
/// mastery bar sits in the room below the letters, so the move stays in the
/// middle of the frame and on one line with the others, bar or not.
class _MoveText extends StatelessWidget {
  const _MoveText({
    super.key,
    required this.move,
    required this.current,
    required this.fontSize,
    required this.showMastery,
  });

  final BookMove move;
  final bool current;
  final double fontSize;
  final bool showMastery;

  @override
  Widget build(BuildContext context) => Stack(
    alignment: Alignment.center,
    children: [
      // invisible bold copy: the move is always as wide as when in the window
      Opacity(
        opacity: 0,
        child: Text(
          move.san,
          style: TextStyle(fontSize: fontSize, fontWeight: FontWeight.bold),
        ),
      ),
      Text(
        move.san,
        style: TextStyle(
          fontSize: fontSize,
          fontWeight: current ? FontWeight.bold : FontWeight.normal,
          color: current ? Theme.of(context).colorScheme.primary : null,
        ),
      ),
      if (showMastery) Positioned(left: 0, right: 0, bottom: 0, child: _MasteryBar(mastery: move.mastery)),
    ],
  );
}

/// Mastery 0-10 as a thin bar as wide as the move: green for what is known,
/// grey for the rest; all grey for a move never trained.
class _MasteryBar extends StatelessWidget {
  const _MasteryBar({required this.mastery});

  final int mastery;

  static const _known = Color(0xFF5CC05C);
  static const _unknown = Color(0x33FFFFFF);

  @override
  Widget build(BuildContext context) => Container(
    height: 4,
    clipBehavior: Clip.antiAlias,
    decoration: BoxDecoration(color: _unknown, borderRadius: BorderRadius.circular(2)),
    alignment: Alignment.centerLeft,
    // no green part at 0: a width factor of 0 would make the move's measured
    // width infinite (FractionallySizedBox divides by it)
    child: mastery <= 0
        ? null
        : FractionallySizedBox(
            widthFactor: mastery.clamp(1, 10) / 10,
            heightFactor: 1,
            child: const ColoredBox(color: _known),
          ),
  );
}

/// A glow around the window's rounded frame, on its outside only.
class _FrameGlow extends CustomPainter {
  const _FrameGlow(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final frame = RRect.fromRectAndRadius(Offset.zero & size, const Radius.circular(10));
    // the inside is cut out (up to the middle of the 2 px frame drawn on top)
    canvas.save();
    canvas.clipPath(
      Path()
        ..fillType = PathFillType.evenOdd
        ..addRect((Offset.zero & size).inflate(80))
        ..addRRect(frame.deflate(1)),
    );
    // a wide halo, a bright glow along the frame, the frame itself brighter
    for (final (width, blur, alpha) in const [(20.0, 13.0, 1.0), (11.0, 6.0, 1.0), (5.0, 2.0, 1.0)]) {
      canvas.drawRRect(
        frame,
        Paint()
          ..color = color.withValues(alpha: alpha)
          ..style = PaintingStyle.stroke
          ..strokeWidth = width
          ..maskFilter = MaskFilter.blur(BlurStyle.normal, blur),
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_FrameGlow old) => old.color != color;
}
