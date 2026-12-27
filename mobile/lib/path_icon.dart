// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt

import 'package:material_ui/material_ui.dart';

/// Material Symbols' "exercise" dumbbell (Apache License 2.0), the symbol
/// Lichess shows for Practice; OTB's Train mode. Flutter's icon font lacks
/// it, so it is drawn from its outline in a 24 x 24 box (the same path as
/// the desktop app's).
final Path exerciseSymbol = _parse(
  'M20.65,9.38 L19.25,7.97 L20.00,7.20 L16.80,4.00 L16.02,4.75 L14.60,3.33 L15.35,2.55 C15.73,2.17 16.21,1.98 16.77,1.99 C17.34,2.00 17.82,2.19 18.20,2.58 L21.43,5.80 C21.81,6.18 22.00,6.65 22.00,7.21 C22.00,7.77 21.81,8.24 21.43,8.62 L20.65,9.38 L20.65,9.38 M8.65,21.40 C8.27,21.78 7.80,21.98 7.24,21.98 C6.68,21.98 6.21,21.78 5.83,21.40 L2.60,18.18 C2.22,17.79 2.02,17.32 2.02,16.76 C2.02,16.20 2.22,15.73 2.60,15.35 L3.35,14.60 L4.78,16.02 L4.00,16.77 L7.22,20.00 L7.97,19.23 L9.40,20.65 L8.65,21.40 L8.65,21.40 M18.57,13.00 L20.00,11.57 L12.43,4.00 L11.00,5.42 L18.57,13.00 L18.57,13.00 M11.57,20.00 L13.00,18.55 L5.45,11.00 L4.00,12.43 L11.57,20.00 L11.57,20.00 M11.43,14.15 L14.18,11.43 L12.57,9.82 L9.85,12.57 L11.43,14.15 L11.43,14.15 M13.00,21.40 C12.62,21.78 12.14,21.98 11.57,21.98 C11.01,21.98 10.53,21.78 10.15,21.40 L2.60,13.85 C2.22,13.47 2.02,12.99 2.02,12.43 C2.02,11.86 2.22,11.38 2.60,11.00 L4.03,9.57 C4.41,9.19 4.88,9.00 5.44,9.00 C6.00,9.00 6.47,9.19 6.85,9.57 L8.43,11.15 L11.18,8.40 L9.60,6.85 C9.22,6.47 9.03,5.99 9.03,5.42 C9.03,4.86 9.22,4.38 9.60,4.00 L11.03,2.58 C11.41,2.19 11.88,2.00 12.44,2.00 C13.00,2.00 13.47,2.19 13.85,2.58 L21.43,10.15 C21.81,10.53 22.00,11.00 22.00,11.56 C22.00,12.12 21.81,12.59 21.43,12.97 L20.00,14.40 C19.62,14.78 19.14,14.97 18.57,14.97 C18.01,14.97 17.53,14.78 17.15,14.40 L15.60,12.82 L12.85,15.57 L14.43,17.15 C14.81,17.53 15.00,18.00 15.00,18.56 C15.00,19.12 14.81,19.59 14.43,19.98 L13.00,21.40 L13.00,21.40',
);

/// The open book with plain pages (the same outline as the desktop app's).
final Path bookSymbol = _parse(
  'M12.60,6.20 C15.00,4.40 19.00,4.20 22.50,5.00 L22.50,18.60 C19.00,17.80 15.00,18.00 12.60,19.80 L12.60,6.20 M11.40,6.20 C9.00,4.40 5.00,4.20 1.50,5.00 L1.50,18.60 C5.00,17.80 9.00,18.00 11.40,19.80 L11.40,6.20',
);

/// A cloud with an exclamation mark, to go with Material's cloud icons.
final Path cloudProblemSymbol = _parse(
  'M19.36,10.03 C18.66,6.61 15.66,3.98 12.00,3.98 C9.09,3.98 6.61,5.62 5.34,8.06 C2.34,8.34 0.00,10.92 0.00,14.02 C0.00,17.30 2.67,20.02 6.00,20.02 L18.98,20.02 C21.75,20.02 24.00,17.77 24.00,15.00 C24.00,12.38 21.94,10.22 19.36,10.03 M11.05,9.30 C11.05,8.80 11.45,8.40 11.95,8.40 L12.05,8.40 C12.55,8.40 12.95,8.80 12.95,9.30 L12.95,12.90 C12.95,13.40 12.55,13.80 12.05,13.80 L11.95,13.80 C11.45,13.80 11.05,13.40 11.05,12.90 L11.05,9.30 M13.15,16.10 C13.15,16.74 12.64,17.25 12.00,17.25 C11.36,17.25 10.85,16.74 10.85,16.10 C10.85,15.46 11.36,14.95 12.00,14.95 C12.64,14.95 13.15,15.46 13.15,16.10',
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
  const PathIcon(this.path, {super.key, this.size, this.color, this.outline});

  final Path path;
  final double? size;
  final Color? color;

  /// A line around the symbol.
  final Color? outline;

  @override
  Widget build(BuildContext context) {
    final theme = IconTheme.of(context);
    final side = size ?? theme.size ?? 24;
    return SizedBox.square(
      dimension: side,
      child: CustomPaint(painter: _PathPainter(path, color ?? theme.color ?? const Color(0xFFFFFFFF), outline)),
    );
  }
}

class _PathPainter extends CustomPainter {
  _PathPainter(this.path, this.color, this.outline);

  final Path path;
  final Color color;
  final Color? outline;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 24, size.height / 24);
    if (outline != null) {
      canvas.drawPath(
        path,
        Paint()
          ..color = outline!
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.6
          ..isAntiAlias = true,
      );
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = color
        ..isAntiAlias = true,
    );
  }

  @override
  bool shouldRepaint(_PathPainter old) => old.path != path || old.color != color || old.outline != outline;
}
