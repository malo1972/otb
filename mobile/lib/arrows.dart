// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The arrows on the board, drawn over chessground's board instead of as its
// shapes, in the look of the arrows on lichess.org (chessground, the
// TypeScript one: draw.ts / svg.ts): a line with a round start, a head four
// line widths wide, see-through as a whole. The arrows are painted in list
// order, so the book's lime arrow can lie on top of the engine's blue one.

import 'dart:math' as math;

import 'package:dartchess/dartchess.dart';
import 'package:flutter/widgets.dart';

import 'main.dart' show lime;

/// The book moves: the app's lime, not see-through, so it is the same lime as
/// everywhere else; thinner than Lichess's arrows (10/64).
const bookArrowStyle = BoardArrowStyle(color: lime, opacity: 1, width: 7 / 64);

/// Lichess's pale blue brush (#003088, 0.4) at the shape opacity (0.6).
const lichessPaleBlue = BoardArrowStyle(color: Color(0xFF003088), opacity: 0.24, width: 15 / 64);

class BoardArrowStyle {
  const BoardArrowStyle({required this.color, required this.opacity, required this.width});

  /// Opaque; [opacity] applies to the whole arrow, so the line under the
  /// head does not show through.
  final Color color;
  final double opacity;

  /// Line width as a fraction of a square.
  final double width;
}

class BoardArrow {
  const BoardArrow({required this.style, required this.move, this.scale = 1});

  final BoardArrowStyle style;
  final NormalMove move;
  final double scale; // of the style's width
}

/// Paints [arrows] over a board of [size] seen from [orientation]; touches
/// pass through to the board below.
class BoardArrows extends StatelessWidget {
  const BoardArrows({super.key, required this.arrows, required this.size, required this.orientation});

  final List<BoardArrow> arrows;
  final double size;
  final Side orientation;

  @override
  Widget build(BuildContext context) => IgnorePointer(
    child: CustomPaint(size: Size.square(size), painter: _ArrowsPainter(arrows, orientation)),
  );
}

/// The line ends this far (in squares) before the target square's centre;
/// the head reaches on from there (chessground: arrowMargin).
const _margin = 10 / 64;

class _ArrowsPainter extends CustomPainter {
  _ArrowsPainter(this.arrows, this.orientation);

  final List<BoardArrow> arrows;
  final Side orientation;

  @override
  void paint(Canvas canvas, Size size) {
    final square = size.width / 8;
    Offset center(Square s) {
      final file = s.value & 7;
      final rank = s.value >> 3;
      final x = orientation == Side.white ? file : 7 - file;
      final y = orientation == Side.white ? 7 - rank : rank;
      return Offset((x + 0.5) * square, (y + 0.5) * square);
    }

    for (final arrow in arrows) {
      if (arrow.move.from == arrow.move.to) continue;
      final style = arrow.style;
      final lineWidth = style.width * arrow.scale * square;
      final from = center(arrow.move.from);
      final target = center(arrow.move.to);
      final angle = math.atan2(target.dy - from.dy, target.dx - from.dx);
      final along = Offset(math.cos(angle), math.sin(angle));
      final across = Offset(-along.dy, along.dx);
      final end = target - along * (_margin * square);

      // the head as chessground's marker "M0,0 V4 L3,2 Z" in line widths,
      // anchored at (2.05, 2.01) on the line's end
      final base = end - along * (2.05 * lineWidth);
      final tip = end + along * (0.95 * lineWidth);
      final head = Path()
        ..moveTo((base + across * (2 * lineWidth)).dx, (base + across * (2 * lineWidth)).dy)
        ..lineTo(tip.dx, tip.dy)
        ..lineTo((base - across * (2 * lineWidth)).dx, (base - across * (2 * lineWidth)).dy)
        ..close();

      // one layer per arrow: line and head see-through together
      canvas.saveLayer(Offset.zero & size, Paint()..color = Color.fromRGBO(0, 0, 0, style.opacity));
      final paint = Paint()..color = style.color;
      canvas.drawLine(
        from,
        end,
        Paint()
          ..color = style.color
          ..strokeWidth = lineWidth
          ..strokeCap = StrokeCap.round,
      );
      canvas.drawPath(head, paint);
      canvas.restore();
    }
  }

  @override
  bool shouldRepaint(_ArrowsPainter old) => old.orientation != orientation || !_same(old.arrows, arrows);

  static bool _same(List<BoardArrow> a, List<BoardArrow> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i].style != b[i].style || a[i].move != b[i].move || a[i].scale != b[i].scale) return false;
    }
    return true;
  }
}
