// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The arrows on the board, drawn over chessground's board instead of as its
// shapes: chessground caps an arrow's width at its default, and the engine's
// arrow is wider than that. The arrows are painted in list order, so a thin
// book arrow can lie on top of the engine's arrow. Geometry as chessground's
// own arrows (chessground: widgets/shape.dart).

import 'dart:math' as math;

import 'package:dartchess/dartchess.dart';
import 'package:flutter/widgets.dart';

class BoardArrow {
  const BoardArrow({
    required this.color,
    required this.move,
    required this.width,
    this.headLength = 1.0,
    this.overshoot = 0.0,
  });

  final Color color;
  final NormalMove move;

  /// Line width as a fraction of a square; chessground's arrows are 0.25.
  final double width;

  /// Length of the head compared with chessground's (1.0); its width stays,
  /// so a longer head is also more pointed.
  final double headLength;

  /// How far the tip reaches past the target square's centre, as a fraction
  /// of a square.
  final double overshoot;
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
      final lineWidth = arrow.width * square;
      final paint = Paint()
        ..color = arrow.color
        ..strokeWidth = lineWidth
        ..style = PaintingStyle.stroke;
      final start = center(arrow.move.from);
      final target = center(arrow.move.to);
      final angle = math.atan2(target.dy - start.dy, target.dx - start.dx);
      final direction = Offset(math.cos(angle), math.sin(angle));
      final to = target + direction * (arrow.overshoot * square);
      final from = start + Offset(math.cos(angle), math.sin(angle)) * (square / 3);
      // the head grows with the line, as in chessground (side 0.48 for a
      // 0.25 line, at 36 degrees); headLength stretches it along the arrow
      const baseAngle = math.pi / 5;
      final baseSide = lineWidth * 1.92;
      final halfWidth = baseSide * math.sin(baseAngle);
      final headHeight = baseSide * math.cos(baseAngle) * arrow.headLength;
      final headAngle = math.atan2(halfWidth, headHeight);
      final head = math.sqrt(halfWidth * halfWidth + headHeight * headHeight);
      canvas.drawLine(from, to - Offset(math.cos(angle), math.sin(angle)) * headHeight, paint);
      final path = Path()
        ..moveTo(to.dx - head * math.cos(angle - headAngle), to.dy - head * math.sin(angle - headAngle))
        ..lineTo(to.dx, to.dy)
        ..lineTo(to.dx - head * math.cos(angle + headAngle), to.dy - head * math.sin(angle + headAngle))
        ..close();
      canvas.drawPath(
        path,
        paint
          ..strokeWidth = 0
          ..style = PaintingStyle.fill,
      );
    }
  }

  @override
  bool shouldRepaint(_ArrowsPainter old) => old.orientation != orientation || !_same(old.arrows, arrows);

  static bool _same(List<BoardArrow> a, List<BoardArrow> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i].color != b[i].color ||
          a[i].move != b[i].move ||
          a[i].width != b[i].width ||
          a[i].headLength != b[i].headLength ||
          a[i].overshoot != b[i].overshoot) {
        return false;
      }
    }
    return true;
  }
}
