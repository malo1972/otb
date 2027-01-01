// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The book moves of the current position as a strip below the board,
// swiped sideways. The move in the window in the middle is the selected one
// (its arrow is drawn on the board); tapping any move plays it, a long press
// (build mode) opens its menu: edit weight, delete. When it is the user's
// turn, a thin bar under each move shows its mastery (train mode).
//
// As in the notation line above the board, the window stands still in the
// middle and is only as wide as the move in it. Between two moves is the width
// of a capital letter, and as much between the window and the moves next to it:
// the window pushes them aside by its own margin. When the finger is lifted,
// the strip never rests between two moves: a move whose first letter has
// reached the window slides all the way in.
//
// In front of the first move is one empty slot: the moves can be slid one
// step to the right, then the window is empty and the board shows no book
// arrow.

import 'package:material_ui/material_ui.dart';

import 'core_bridge.dart';

/// Normal size (the layout makes the strip smaller on short screens):
/// type as in the notation line above the board.
const stripFontSize = 28.0;
const stripHeight = 72.0;

/// Room between a move and the window's sides.
const _frameMargin = 8.0;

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
    this.emptySlot = false,
    this.onPeek,
  });

  /// Most weighted first; the first one starts in the window.
  final List<BookMove> moves;

  /// The move that came into the window; null: the empty slot.
  final void Function(int? index) onSelected;
  final void Function(BookMove move) onPlay;
  final void Function(BookMove move)? onLongPress;
  final double height;
  final double fontSize;

  /// The moves are the user's: a bar under each shows how well they know it.
  final bool showMastery;

  /// Whether there is an empty slot in front of the first move.
  final bool emptySlot;

  /// If given: once shown, the strip moves a little towards the empty slot and
  /// back, to show that it can be slid there, and calls this.
  final VoidCallback? onPeek;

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

  static const _empty = -1; // the empty slot, as a move's index

  final _emptyKey = GlobalKey();
  int _current = 0; // the move in the window, or _empty
  Rect? _window; // its text's box in the row, widened by the frame margin

  final _fingers = <int>{}; // the pointers that are on the strip
  bool _peeking = false;
  int _direction = 0; // of the last slide: 1 to later moves, -1 to earlier ones
  double _turn = 0; // the furthest offset reached in that direction
  double _gap = 0; // the width of a capital letter: the room between two moves
  final _shifts = ValueNotifier<List<double>>(const []); // see _place; the empty slot is the first

  @override
  void initState() {
    super.initState();
    _afterLayout(center: true);
    if (widget.onPeek != null && widget.emptySlot) _peek();
  }

  @override
  void didUpdateWidget(BookStrip old) {
    super.didUpdateWidget(old);
    // new moves (e.g. after a weight was changed): back to the first, as the
    // board's arrow is; other rebuilds (engine updates) must not disturb a swipe
    // (the empty slot coming or going moves them all)
    final changed = !identical(old.moves, widget.moves) || old.emptySlot != widget.emptySlot;
    if (changed || _current >= widget.moves.length) _current = 0;
    _afterLayout(center: changed);
  }

  @override
  void dispose() {
    _scroll.dispose();
    _shifts.dispose();
    super.dispose();
  }

  /// The box of move [i]'s text in the row, widened by the frame margin
  /// (without its shift, see [_place]).
  Rect? _rectOf(int i) {
    if (i >= _moveKeys.length) return null;
    final slot = (i == _empty ? _emptyKey : _moveKeys[i]).currentContext?.findRenderObject() as RenderBox?;
    final row = _rowKey.currentContext?.findRenderObject() as RenderBox?;
    if (slot == null || row == null || !slot.hasSize) return null;
    final box = slot.localToGlobal(Offset.zero, ancestor: row) & slot.size;
    return Rect.fromCenter(center: box.center, width: box.width - _gap + 2 * _frameMargin, height: widget.frameHeight);
  }

  /// How far the window pushes move [i] aside: not at all in the middle, by the
  /// frame margin from the place next to it on.
  double _shiftOf(int i) {
    final rect = _rectOf(i);
    if (rect == null || !_scroll.hasClients) return 0;
    final away = rect.center.dx - _scroll.offset;
    final inner = i + (away > 0 ? -1 : 1);
    final neighbour = inner < (widget.emptySlot ? _empty : 0) || inner >= widget.moves.length ? null : _rectOf(inner);
    if (neighbour == null) return 0;
    return _frameMargin * (away / (rect.center.dx - neighbour.center.dx).abs()).clamp(-1.0, 1.0);
  }

  void _place() => _shifts.value = [for (var i = _empty; i < widget.moves.length; i++) _shiftOf(i)];

  Widget _shifted(int i, Widget child) => ValueListenableBuilder(
    valueListenable: _shifts,
    builder: (context, shifts, child) =>
        Transform.translate(offset: Offset(i + 1 < shifts.length ? shifts[i + 1] : 0, 0), child: child),
    child: child,
  );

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
      if (center && _scroll.hasClients) {
        _direction = 0;
        _turn = _scroll.offset;
      }
      _place();
    });
  }

  /// Slides a little to the right, short of the middle between the slots; the
  /// end of the slide puts the move back into the window (see _onScroll).
  Future<void> _peek() async {
    await Future<void>.delayed(const Duration(milliseconds: 900));
    if (!mounted || !_scroll.hasClients || _current != 0 || _scroll.position.isScrollingNotifier.value) return;
    final empty = _rectOf(_empty);
    final first = _rectOf(0);
    if (empty == null || first == null) return;
    final target = first.center.dx - (first.center.dx - empty.center.dx) * 0.45;
    widget.onPeek?.call();
    _peeking = true;
    await _scroll.animateTo(target, duration: const Duration(milliseconds: 350), curve: Curves.easeInOut);
    _peeking = false;
  }

  void _slideTo(int i) {
    final rect = _rectOf(i);
    if (rect == null) return;
    _scroll.animateTo(rect.center.dx, duration: _settle, curve: Curves.easeOut);
  }

  /// Where a flick that would run out at [end] goes on to: past the first move
  /// it always reaches the empty slot; null: it ends by itself.
  double? _flickTarget(double end) {
    if (!widget.emptySlot) return null;
    final empty = _rectOf(_empty);
    final first = _rectOf(0);
    if (empty == null || first == null) return null;
    return end > empty.center.dx && end < first.center.dx ? empty.center.dx : null;
  }

  /// The move nearest to the middle of the strip. The row is padded by half
  /// the strip on both sides, so the middle is at the scroll offset.
  int _nearest() {
    var best = _current;
    var bestDistance = double.infinity;
    for (var i = widget.emptySlot ? _empty : 0; i < widget.moves.length; i++) {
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
      _trackDirection();
      _place();
      final nearest = _nearest();
      if (nearest != _current) {
        setState(() => _current = nearest);
        widget.onSelected(nearest == _empty ? null : nearest);
        _afterLayout();
      }
    } else if (notification is ScrollEndNotification) {
      _settleSoon(peek: _peeking);
    }
    return false;
  }

  /// A finger trembles when it is lifted: only a clear move back counts as a
  /// change of direction.
  void _trackDirection() {
    const tremble = 4.0;
    final offset = _scroll.offset;
    final ahead = (offset - _turn) * _direction;
    if (_direction == 0 || ahead < -tremble) {
      if (offset != _turn) _direction = offset > _turn ? 1 : -1;
      _turn = offset;
    } else if (ahead > 0) {
      _turn = offset;
    }
  }

  /// The move to put into the window when the strip is let go: the one that
  /// is sliding in, as soon as its text reaches the window, or else the
  /// nearest one.
  int _landing() {
    final next = _current + _direction;
    final window = _rectOf(_current);
    if (_direction == 0 || next < (widget.emptySlot ? _empty : 0) || next >= widget.moves.length) return _current;
    final rect = _rectOf(next);
    if (window == null || rect == null) return _current;
    final text = rect.deflate(_frameMargin).shift(Offset(_shiftOf(next), 0));
    final half = window.width / 2;
    final entered = _direction > 0 ? text.left < _scroll.offset + half : text.right > _scroll.offset - half;
    return entered ? next : _current;
  }

  /// Once the strip stands still and no finger is on it: puts a move exactly
  /// into the window. After a [peek] that is the move that was there.
  void _settleSoon({bool peek = false}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients || _fingers.isNotEmpty) return;
      final position = _scroll.position;
      if (position.isScrollingNotifier.value) return; // its end comes here again
      final current = _rectOf(_current);
      if (current == null || (current.center.dx - position.pixels).abs() <= 0.5) return;
      _slideTo(peek ? _current : _landing());
    });
    // a strip let go at rest draws nothing new: without this, the callback
    // would wait for the next change on the screen
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  void _fingerUp(PointerEvent event) {
    _fingers.remove(event.pointer);
    _settleSoon();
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
    final letter = TextPainter(
      text: TextSpan(
        text: 'B',
        style: DefaultTextStyle.of(context).style.merge(TextStyle(fontSize: widget.fontSize)),
      ),
      textDirection: TextDirection.ltr,
      textScaler: MediaQuery.textScalerOf(context),
    )..layout();
    _gap = letter.width;
    letter.dispose();
    final slotPadding = EdgeInsets.symmetric(horizontal: _gap / 2);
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
              painter:
                  window != null && _current >= 0 && _current < widget.moves.length && widget.moves[_current].starred
                  ? _FrameGlow(lime)
                  : null,
              size: Size(window?.width ?? 0, widget.frameHeight),
            ),
          ),
          LayoutBuilder(
            builder: (context, constraints) => NotificationListener<ScrollNotification>(
              onNotification: _onScroll,
              child: Listener(
                onPointerDown: (event) => _fingers.add(event.pointer),
                onPointerUp: _fingerUp,
                onPointerCancel: _fingerUp,
                child: SingleChildScrollView(
                  controller: _scroll,
                  physics: _StripPhysics(_flickTarget),
                  scrollDirection: Axis.horizontal,
                  // half the strip on both sides: the first and the last move
                  // can come into the window
                  padding: EdgeInsets.symmetric(horizontal: constraints.maxWidth / 2),
                  child: Center(
                    child: Row(
                      key: _rowKey,
                      children: [
                        if (widget.emptySlot)
                          GestureDetector(
                            key: _emptyKey,
                            behavior: HitTestBehavior.opaque,
                            onTap: () => _slideTo(_empty),
                            child: Padding(
                              padding: slotPadding,
                              child: _EmptySlot(fontSize: widget.fontSize, height: widget.height),
                            ),
                          ),
                        for (var i = 0; i < widget.moves.length; i++)
                          SizedBox(
                            key: _moveKeys[i],
                            height: widget.height,
                            child: _shifted(
                              i,
                              GestureDetector(
                                behavior: HitTestBehavior.opaque,
                                onTap: () => widget.onPlay(widget.moves[i]),
                                onLongPress: widget.onLongPress == null
                                    ? null
                                    : () => widget.onLongPress!(widget.moves[i]),
                                child: Padding(
                                  padding: slotPadding,
                                  child: Center(
                                    child: _MoveText(
                                      move: widget.moves[i],
                                      fontSize: widget.fontSize,
                                      // only the move in the window is lime and bold
                                      current: i == _current,
                                      showMastery: widget.showMastery,
                                    ),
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

/// Lets a flick towards the empty slot arrive there instead of falling back to
/// the first move.
class _StripPhysics extends ClampingScrollPhysics {
  const _StripPhysics(this.target, {super.parent});

  final double? Function(double end) target;

  static const _minFlick = 50.0; // logical pixels per second

  @override
  _StripPhysics applyTo(ScrollPhysics? ancestor) => _StripPhysics(target, parent: buildParent(ancestor));

  @override
  Simulation? createBallisticSimulation(ScrollMetrics position, double velocity) {
    final simulation = super.createBallisticSimulation(position, velocity);
    if (simulation == null || velocity > -_minFlick) return simulation;
    final to = target(simulation.x(double.infinity));
    if (to == null) return simulation;
    return ScrollSpringSimulation(spring, position.pixels, to, velocity, tolerance: toleranceFor(position));
  }
}

/// The empty slot: nothing to see, as wide as a short move.
class _EmptySlot extends StatelessWidget {
  const _EmptySlot({required this.fontSize, required this.height});

  final double fontSize;
  final double height;

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    label: 'Hide the book move arrow',
    child: SizedBox(width: MediaQuery.textScalerOf(context).scale(fontSize) * 1.3, height: height),
  );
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
  const _MoveText({required this.move, required this.current, required this.fontSize, required this.showMastery});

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
