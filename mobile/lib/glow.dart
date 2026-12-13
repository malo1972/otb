// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The lime glow of gambitgear.ch (style.css: logo and menu on hover):
// drop-shadow(0 0 4px lime 90%) drop-shadow(0 0 12px lime 60%), here as two
// blurred copies of the (lime) child behind it. A CSS blur radius is about
// twice the Gaussian sigma.

import 'dart:ui' show ImageFilter;

import 'package:material_ui/material_ui.dart';

class Glow extends StatelessWidget {
  const Glow({super.key, required this.child, this.on = true});

  final Widget child;
  final bool on;

  @override
  Widget build(BuildContext context) {
    if (!on) return child;
    Widget blurred(double sigma, double opacity) => ImageFiltered(
      imageFilter: ImageFilter.blur(sigmaX: sigma, sigmaY: sigma, tileMode: TileMode.decal),
      child: Opacity(opacity: opacity, child: child),
    );
    return Stack(alignment: Alignment.center, children: [blurred(6, 0.6), blurred(2, 0.9), child]);
  }
}
