// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The book moves' strip: wherever the finger is lifted, a move ends up exactly
// in the window, and a move whose first letter has reached it slides in.

import 'package:dartchess/dartchess.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:otb/book_strip.dart';
import 'package:otb/core_bridge.dart';

const _sans = ['e4', 'Nf3', 'd4', 'O-O', 'c4'];
const _screen = 400.0;

void main() {
  late List<int?> selected;

  Future<void> show(WidgetTester tester, {bool emptySlot = true, VoidCallback? onPeek}) async {
    tester.view.physicalSize = const Size(_screen, 200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    selected = [];
    final moves = [
      for (final san in _sans)
        BookMove(
          move: const NormalMove(from: Square.e2, to: Square.e4),
          san: san,
          weight: 1,
        ),
    ];
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: BookStrip(
            moves: moves,
            emptySlot: emptySlot,
            onPeek: onPeek,
            onSelected: selected.add,
            onPlay: (_) => fail('a slide must not play a move'),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  Rect box(WidgetTester tester, int i) => tester.getRect(find.text(_sans[i]).first);
  void inWindow(WidgetTester tester, int i) =>
      expect(box(tester, i).center.dx, moreOrLessEquals(_screen / 2, epsilon: 1));

  /// Slides by [dx] with the finger at rest before it is lifted; the strip's
  /// real way is measured, as the first bit only starts the slide.
  Future<TestGesture> slide(WidgetTester tester, double dx) async {
    final start = box(tester, 0).left;
    final finger = await tester.startGesture(const Offset(_screen / 2, 36));
    final step = dx.sign;
    for (var i = 0; i < 400 && (box(tester, 0).left - start).abs() < dx.abs() - 0.5; i++) {
      await finger.moveBy(Offset(step, 0), timeStamp: Duration(milliseconds: 16 * i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    expect(box(tester, 0).left - start, moreOrLessEquals(dx, epsilon: 1));
    await finger.moveBy(Offset.zero, timeStamp: const Duration(seconds: 9));
    await tester.pump(const Duration(milliseconds: 500));
    return finger;
  }

  Future<void> lift(WidgetTester tester, TestGesture finger) async {
    await finger.up(timeStamp: const Duration(seconds: 10));
    // on a phone nothing else would draw the next picture
    expect(tester.binding.hasScheduledFrame, isTrue, reason: 'the strip stays where it was let go');
    await tester.pumpAndSettle();
  }

  testWidgets('a capital letter between two moves, and between the window and the next', (tester) async {
    await show(tester);
    const letter = stripFontSize; // every letter of the test font is a square
    Rect window() => tester.getRect(
      find.byWidgetPredicate((w) => w is Container && (w.decoration as BoxDecoration?)?.border != null),
    );
    Matcher isLetter() => moreOrLessEquals(letter, epsilon: 0.5);
    expect(box(tester, 1).left - window().right, isLetter());
    expect(box(tester, 2).left - box(tester, 1).right, isLetter());
    expect(box(tester, 3).left - box(tester, 2).right, isLetter());

    await lift(tester, await slide(tester, -31)); // the second move: one on each side
    expect(window().left - box(tester, 0).right, isLetter());
    expect(box(tester, 2).left - window().right, isLetter());

    await lift(tester, await slide(tester, 31));
    await lift(tester, await slide(tester, 33)); // the empty window
    expect(selected.last, isNull);
    expect(box(tester, 0).left - window().right, isLetter());
  });

  // the letter between the window and the next move: 28 in the test font
  testWidgets('the next move slides in once its first letter is in the window', (tester) async {
    await show(tester);
    await lift(tester, await slide(tester, -31));
    inWindow(tester, 1);
    expect(selected, [1]);
  });

  testWidgets('with no letter in the window the move slides back', (tester) async {
    await show(tester);
    await lift(tester, await slide(tester, -24));
    inWindow(tester, 0);
    expect(selected, isEmpty);
  });

  testWidgets('the move before slides in the same way', (tester) async {
    await show(tester);
    await lift(tester, await slide(tester, -31));
    await lift(tester, await slide(tester, 31));
    inWindow(tester, 0);
    expect(selected, [1, 0]);
  });

  testWidgets('a pull back keeps the move', (tester) async {
    await show(tester);
    final finger = await slide(tester, -36);
    for (var i = 0; i < 10; i++) {
      await finger.moveBy(const Offset(1, 0), timeStamp: Duration(seconds: 9, milliseconds: 16 * i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    await finger.moveBy(Offset.zero, timeStamp: const Duration(milliseconds: 9900));
    await lift(tester, finger);
    inWindow(tester, 0);
  });

  testWidgets('wherever it is let go, a move is in the window', (tester) async {
    for (var way = 3.0; way < 330; way += 9) {
      await tester.pumpWidget(const SizedBox());
      await show(tester);
      await lift(tester, await slide(tester, -way));
      final off = [for (var i = 0; i < _sans.length; i++) (box(tester, i).center.dx - _screen / 2).abs()];
      expect(off.reduce((a, b) => a < b ? a : b), lessThan(1), reason: 'let go after $way');
    }
  });

  testWidgets('a touch while the move slides in does not stop it half way', (tester) async {
    await show(tester);
    final finger = await slide(tester, -31);
    await finger.up(timeStamp: const Duration(seconds: 10));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 40));
    final touch = await tester.startGesture(const Offset(5, 36)); // beside the moves
    await tester.pump(const Duration(milliseconds: 300));
    await touch.up();
    await tester.pumpAndSettle();
    inWindow(tester, 1);
  });

  testWidgets('past the first move the empty slot slides in', (tester) async {
    await show(tester);
    await lift(tester, await slide(tester, 33));
    expect(selected, [null]);
  });

  testWidgets('the hint at the empty slot goes back to the first move', (tester) async {
    var peeks = 0;
    await show(tester, onPeek: () => peeks++);
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(peeks, 1);
    inWindow(tester, 0);
    expect(selected, isEmpty);
  });
}
