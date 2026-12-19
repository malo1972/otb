// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt

import 'package:material_ui/material_ui.dart';

/// Material Symbols' "exercise" dumbbell (Apache License 2.0), the symbol
/// Lichess shows for Practice; OTB's Train mode. Flutter's icon font lacks
/// it, so it is drawn from its outline in a 24 x 24 box (the same path as
/// the desktop app's).
final Path exerciseSymbol = _parse(
  'M20.65,9.38 L19.25,7.97 L20.00,7.20 L16.80,4.00 L16.02,4.75 L14.60,3.33 L15.35,2.55 C15.73,2.17 16.21,1.98 16.77,1.99 C17.34,2.00 17.82,2.19 18.20,2.58 L21.43,5.80 C21.81,6.18 22.00,6.65 22.00,7.21 C22.00,7.77 21.81,8.24 21.43,8.62 L20.65,9.38 L20.65,9.38 M8.65,21.40 C8.27,21.78 7.80,21.98 7.24,21.98 C6.68,21.98 6.21,21.78 5.83,21.40 L2.60,18.18 C2.22,17.79 2.02,17.32 2.02,16.76 C2.02,16.20 2.22,15.73 2.60,15.35 L3.35,14.60 L4.78,16.02 L4.00,16.77 L7.22,20.00 L7.97,19.23 L9.40,20.65 L8.65,21.40 L8.65,21.40 M18.57,13.00 L20.00,11.57 L12.43,4.00 L11.00,5.42 L18.57,13.00 L18.57,13.00 M11.57,20.00 L13.00,18.55 L5.45,11.00 L4.00,12.43 L11.57,20.00 L11.57,20.00 M11.43,14.15 L14.18,11.43 L12.57,9.82 L9.85,12.57 L11.43,14.15 L11.43,14.15 M13.00,21.40 C12.62,21.78 12.14,21.98 11.57,21.98 C11.01,21.98 10.53,21.78 10.15,21.40 L2.60,13.85 C2.22,13.47 2.02,12.99 2.02,12.43 C2.02,11.86 2.22,11.38 2.60,11.00 L4.03,9.57 C4.41,9.19 4.88,9.00 5.44,9.00 C6.00,9.00 6.47,9.19 6.85,9.57 L8.43,11.15 L11.18,8.40 L9.60,6.85 C9.22,6.47 9.03,5.99 9.03,5.42 C9.03,4.86 9.22,4.38 9.60,4.00 L11.03,2.58 C11.41,2.19 11.88,2.00 12.44,2.00 C13.00,2.00 13.47,2.19 13.85,2.58 L21.43,10.15 C21.81,10.53 22.00,11.00 22.00,11.56 C22.00,12.12 21.81,12.59 21.43,12.97 L20.00,14.40 C19.62,14.78 19.14,14.97 18.57,14.97 C18.01,14.97 17.53,14.78 17.15,14.40 L15.60,12.82 L12.85,15.57 L14.43,17.15 C14.81,17.53 15.00,18.00 15.00,18.56 C15.00,19.12 14.81,19.59 14.43,19.98 L13.00,21.40 L13.00,21.40',
);

/// A path of M, L and C commands with absolute coordinates.
Path _parse(String d) {
  final path = Path();
  for (final match in RegExp(r'([MLC])([^MLC]*)').allMatches(d)) {
    final v = match.group(2)!.trim().split(RegExp(r'[ ,]+')).map(double.parse).toList();
    switch (match.group(1)) {
      case 'M':
        path.moveTo(v[0], v[1]);
      case 'L':
        path.lineTo(v[0], v[1]);
      default:
        path.cubicTo(v[0], v[1], v[2], v[3], v[4], v[5]);
    }
  }
  return path;
}

/// A symbol drawn from a path in a 24 x 24 box, sized and coloured like an
/// [Icon] (the surrounding [IconTheme] unless given).
class PathIcon extends StatelessWidget {
  const PathIcon(this.path, {super.key, this.size, this.color});

  final Path path;
  final double? size;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final theme = IconTheme.of(context);
    final side = size ?? theme.size ?? 24;
    return SizedBox.square(
      dimension: side,
      child: CustomPaint(painter: _PathPainter(path, color ?? theme.color ?? const Color(0xFFFFFFFF))),
    );
  }
}

class _PathPainter extends CustomPainter {
  _PathPainter(this.path, this.color);

  final Path path;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 24, size.height / 24);
    canvas.drawPath(
      path,
      Paint()
        ..color = color
        ..isAntiAlias = true,
    );
  }

  @override
  bool shouldRepaint(_PathPainter old) => old.path != path || old.color != color;
}
