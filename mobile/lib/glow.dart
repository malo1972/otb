// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The lime glow of gambitgear.ch (style.css: logo and menu on hover:
// drop-shadow(0 0 4px lime 90%) drop-shadow(0 0 12px lime 60%)), here as a
// soft round light behind the child: a radial gradient in the child's colour,
// fading out a little beyond its edge. No blur filter: blurring the child
// (ImageFilter.blur) is suspected of crashing the graphics driver on some
// phones, a gradient is plain drawing.

import 'package:material_ui/material_ui.dart';

class Glow extends StatelessWidget {
  const Glow({super.key, required this.child, this.on = true, this.color});

  final Widget child;
  final bool on;

  /// The light's colour; the icon colour around it if not given (the lime
  /// of a switched-on button).
  final Color? color;

  /// How far the light reaches beyond the child, in logical pixels.
  static const _reach = 10.0;

  @override
  Widget build(BuildContext context) {
    if (!on) return child;
    final light = color ?? IconTheme.of(context).color ?? Theme.of(context).colorScheme.primary;
    return Stack(
      clipBehavior: Clip.none,
      alignment: Alignment.center,
      children: [
        Positioned(
          left: -_reach,
          top: -_reach,
          right: -_reach,
          bottom: -_reach,
          child: IgnorePointer(
            child: DecoratedBox(
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: RadialGradient(
                  colors: [light.withValues(alpha: 0.55), light.withValues(alpha: 0.25), light.withValues(alpha: 0)],
                  stops: const [0.0, 0.55, 1.0],
                ),
              ),
            ),
          ),
        ),
        child,
      ],
    );
  }
}
