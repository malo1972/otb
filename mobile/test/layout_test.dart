// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// The main screen on 15 screen shapes, with normal and with large system text:
// nothing is cut off, overlaps or has to scroll. Draws every screen as a
// picture into build/layouts/ (all.png: all of them side by side).
//
//   flutter test test/layout_test.dart
//
// The book logic is Python on the phone (CoreBridge); here a stand-in answers.

import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:chessground/chessground.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:otb/book_strip.dart';
import 'package:otb/main.dart';
import 'package:otb/notation_line.dart';
import 'package:otb/settings.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A screen in dp with its system bars: status bar [top], and [bottom] the
/// navigation bar, 48 with three buttons, 24 with gestures.
class Screen {
  const Screen(this.name, this.width, this.height, this.top, this.bottom, {this.fullWidth = true});

  final String name;
  final double width;
  final double height;
  final double top;
  final double bottom;

  /// The board is as wide as the screen.
  final bool fullWidth;
}

const screens = [
  Screen('22x9 flip phone', 360, 880, 32, 24),
  Screen('21x9 phone', 384, 896, 32, 24),
  Screen('20x9 phone', 412, 915, 36, 24),
  Screen('19.5x9 phone', 393, 852, 40, 24),
  Screen('19x9 phone, 3 buttons', 360, 760, 28, 48),
  Screen('18.5x9 phone, 3 buttons', 360, 740, 24, 48),
  Screen('18x9 phone, 3 buttons', 360, 720, 24, 48),
  Screen('17x9 phone, 3 buttons', 360, 680, 24, 48),
  Screen('16x9 phone, 3 buttons', 360, 640, 24, 48),
  Screen('5x3 phone, 3 buttons', 384, 640, 24, 48, fullWidth: false),
  Screen('16x10 tablet', 800, 1280, 24, 24),
  Screen('4x3 tablet', 768, 1024, 24, 24, fullWidth: false),
  Screen('5x4 foldable, open', 673, 841, 32, 24, fullWidth: false),
  Screen('1x1 split screen', 412, 430, 0, 24, fullWidth: false),
  Screen('10x16 tablet on its side', 1280, 800, 24, 24, fullWidth: false),
];

const buttons = ['Engine on', 'Remove Star', 'Start', 'End', 'Menu', 'Back', 'Forward'];
const note =
    'Main plan: Bd3, c3 and Bf4, then the e-file.\n'
    'Black attacks with the minority: b5-b4.\n'
    'Watch out for Qb6.\n'
    'Never take on b2 too early.\n'
    'The last line of the note.';

String noteText = note;
List<int> missing = []; // plies not in the book; then there are no book moves
final calls = <String>[];
String notesWritten = '';

Object? answer(MethodCall call) => switch (call.method) {
  'open_book' => {'color': 'White', 'entries': 120},
  'note' => {'text': noteText},
  'set_note' => () {
    notesWritten = (call.arguments as List)[1] as String;
    return null;
  }(),
  'opening' => {'eco': 'B13', 'name': 'Caro-Kann Defense: Exchange Variation, Rubinstein Variation'},
  'missing_moves' => {'plies': missing, 'new': missing},
  'save_line' => () {
    final added = missing.length;
    missing = [];
    return {'added': added};
  }(),
  'undo_save_line' => () {
    missing = [5, 6];
    return {'undone': true};
  }(),
  'book_moves' when missing.isNotEmpty => [],
  'book_moves' => [
    {'uci': 'f1d3', 'san': 'Bd3', 'weight': 12, 'star': true, 'starred': true},
    {'uci': 'c2c4', 'san': 'c4', 'weight': 5},
    {'uci': 'g1f3', 'san': 'Nf3', 'weight': 2},
  ],
  'star_state' => {'book': true, 'own': true, 'line': false},
  'transposition_plies' => {
    'plies': [4],
  },
  'train_start' => {'stars': true, 'trained': 3, 'lines': 17},
  'train_next' => {'opponent': null},
  'sync_check' => {'unsynced': [], 'send': [], 'due': [], 'waiting': []},
  _ => null,
};

final _picture = GlobalKey();

Future<void> show(WidgetTester tester, Screen screen, {double text = 1, String mode = 'view'}) async {
  const ratio = 2.0;
  tester.view
    ..devicePixelRatio = ratio
    ..physicalSize = Size(screen.width, screen.height) * ratio
    ..padding = FakeViewPadding(top: screen.top * ratio, bottom: screen.bottom * ratio)
    ..viewPadding = FakeViewPadding(top: screen.top * ratio, bottom: screen.bottom * ratio);
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);

  final book = File('${Directory.systemTemp.createTempSync('otb').path}/white.bin')..writeAsBytesSync([0]);
  addTearDown(() => book.parent.deleteSync(recursive: true));
  SharedPreferences.setMockInitialValues({
    'white_book_path': book.path,
    'white_book_name': 'Caro-Kann.bin',
    'active_book': 'white',
    'note_tip_shown': true,
    'empty_slot_used': true,
    'session': jsonEncode({
      'book': 'white',
      'line': ['e2e4', 'c7c6', 'd2d4', 'd7d5', 'e4d5', 'c6d5'],
      'ply': 6,
      'orientation': 'white',
      'mode': mode,
    }),
  });
  await tester.runAsync(() async {
    final settings = await Settings.load();
    await tester.pumpWidget(
      RepaintBoundary(
        key: _picture,
        child: OtbApp(settings: settings),
      ),
    );
    // the book is opened, the board's pictures are read
    for (var i = 0; i < 6; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 20));
      await tester.pump(const Duration(milliseconds: 100));
    }
  });
  // the page's timers end with it
  addTearDown(() => tester.pumpWidget(const SizedBox()));
}

Rect rect(WidgetTester tester, Finder finder) => tester.getRect(finder);

/// The whole main screen is there, from top to bottom, and nothing overlaps.
void check(WidgetTester tester, Screen screen, {bool train = false}) {
  expect(tester.takeException(), isNull); // e.g. a row that is too narrow or too low
  final safe = Rect.fromLTRB(0, screen.top, screen.width, screen.height - screen.bottom);
  void inside(Rect inner, Rect outer, String what) => expect(
    inner.left >= outer.left - 0.01 &&
        inner.top >= outer.top - 0.01 &&
        inner.right <= outer.right + 0.01 &&
        inner.bottom <= outer.bottom + 0.01,
    isTrue,
    reason: '$what $inner is not inside $outer',
  );

  final mode = rect(tester, find.byTooltip('Change Mode'));
  final notation = rect(tester, find.byType(NotationLine));
  final board = rect(tester, find.byType(Chessboard));
  final opening = rect(tester, find.textContaining('Caro-Kann Defense', findRichText: true));
  inside(mode, safe, 'the top line');
  expect(mode.bottom, lessThanOrEqualTo(notation.top));
  expect(notation.bottom, lessThanOrEqualTo(board.top + 0.01));
  inside(board, safe, 'the board');
  expect(board.width, board.height);
  if (screen.fullWidth) expect(board.width, screen.width);
  expect(opening.top, greaterThanOrEqualTo(board.bottom));

  // the text in the rows is as high as they are, at most
  for (final text in find.descendant(of: find.byType(NotationLine), matching: find.byType(Text)).evaluate()) {
    final box = text.renderObject! as RenderBox;
    expect(box.size.height, lessThanOrEqualTo(notation.height), reason: 'notation');
  }
  var below = opening.top + 15;
  if (!train) {
    final strip = rect(tester, find.byType(BookStrip));
    inside(strip, safe, 'the book moves');
    expect(strip.top, greaterThanOrEqualTo(below));
    final move = rect(tester, find.descendant(of: find.byType(BookStrip), matching: find.text('Bd3')).first);
    inside(move, strip, 'the book move');
    below = strip.bottom;
  }

  final fields = [
    for (final name in [...buttons, train ? 'Hint' : 'Play Current Line']) rect(tester, find.byTooltip(name)),
  ];
  for (final (i, field) in fields.indexed) {
    inside(field, safe, 'button $i');
    expect(field.top, greaterThanOrEqualTo(below));
    expect(field.height, greaterThanOrEqualTo(48));
    expect(field.width, greaterThanOrEqualTo(40));
    for (final other in fields.skip(i + 1)) {
      expect(field.overlaps(other), isFalse);
    }
  }
}

Future<ui.Image> picture(WidgetTester tester) async => (await tester.runAsync(
  () => (_picture.currentContext!.findRenderObject()! as RenderRepaintBoundary).toImage(pixelRatio: 2),
))!;

final _folder = Directory('build/layouts');

Future<void> save(WidgetTester tester, ui.Image image, String name) => tester.runAsync(() async {
  final data = await image.toByteData(format: ui.ImageByteFormat.png);
  File('${_folder.path}/$name.png').writeAsBytesSync(data!.buffer.asUint8List());
});

/// The screen with its system bars in grey.
ui.Image framed(ui.Image image, Screen screen) {
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder)..drawImage(image, Offset.zero, Paint());
  final bars = Paint()..color = const Color(0xFF555555);
  canvas
    ..drawRect(Rect.fromLTWH(0, 0, screen.width * 2, screen.top * 2), bars)
    ..drawRect(Rect.fromLTWH(0, (screen.height - screen.bottom) * 2, screen.width * 2, screen.bottom * 2), bars);
  return recorder.endRecording().toImageSync(image.width, image.height);
}

/// All screens in one picture, each in the same height with its name.
ui.Image sheet(List<(String, ui.Image)> images) {
  const height = 760.0, gap = 24.0, title = 34.0, columns = 5;
  double width(ui.Image i) => i.width * math.min(height / i.height, 560 / i.width);
  final rows = [for (var i = 0; i < images.length; i += columns) images.skip(i).take(columns).toList()];
  final total = rows.map((r) => r.fold(gap, (sum, i) => sum + math.max(width(i.$2), 300) + gap)).reduce(math.max);
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder)..drawColor(const Color(0xFFDDDDDD), BlendMode.src);
  var y = gap;
  for (final row in rows) {
    var x = gap;
    for (final (name, image) in row) {
      final w = width(image);
      TextPainter(
          text: TextSpan(
            text: name,
            style: const TextStyle(fontFamily: 'Roboto', fontSize: 20, color: Color(0xFF000000)),
          ),
          textDirection: TextDirection.ltr,
        )
        ..layout()
        ..paint(canvas, Offset(x, y));
      canvas.drawImageRect(
        image,
        Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble()),
        Rect.fromLTWH(x, y + title, w, w * image.height / image.width),
        Paint()..filterQuality = FilterQuality.medium,
      );
      x += math.max(w, 300) + gap;
    }
    y += height + title + gap;
  }
  return recorder.endRecording().toImageSync(total.ceil(), y.ceil());
}

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    if (_folder.existsSync()) _folder.deleteSync(recursive: true);
    _folder.createSync(recursive: true);
    // the phone's type and symbols: without them a test draws boxes
    final fonts = '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts';
    Future<ByteData> read(String name) async => ByteData.sublistView(File('$fonts/$name').readAsBytesSync());
    await (FontLoader('Roboto')
          ..addFont(read('Roboto-Regular.ttf'))
          ..addFont(read('Roboto-Medium.ttf'))
          ..addFont(read('Roboto-Bold.ttf')))
        .load();
    await (FontLoader('MaterialIcons')..addFont(read('MaterialIcons-Regular.otf'))).load();
  });

  setUp(() {
    noteText = note;
    notesWritten = '';
    missing = [];
    calls.clear();
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(const MethodChannel('otb/core'), (call) async {
      calls.add('${call.method} ${call.arguments}');
      return jsonEncode(answer(call));
    });
    for (final name in ['otb/ui', 'otb/diag', 'otb/google']) {
      messenger.setMockMethodCallHandler(MethodChannel(name), (_) async => null);
    }
  });

  for (final (text, suffix) in [(1.0, ''), (1.3, ', large text')]) {
    final done = <(String, ui.Image)>[];
    for (final screen in screens) {
      testWidgets('${screen.name}$suffix', (tester) async {
        await show(tester, screen, text: text);
        final image = framed(await picture(tester), screen); // also of a screen that fails
        done.add((screen.name, image));
        await save(tester, image, '${screen.name}$suffix'.replaceAll(RegExp('[ ,]+'), '_'));
        check(tester, screen);
      });
      testWidgets('${screen.name}$suffix, training', (tester) async {
        await show(tester, screen, text: text, mode: 'train');
        check(tester, screen, train: true);
      });
    }
    testWidgets('all pictures$suffix', (tester) async {
      expect(done, hasLength(screens.length));
      await save(tester, sheet(done), text == 1 ? 'all' : 'all_large_text');
    });
  }

  group('beyond the book', () {
    final button = find.text('Save line (2 new moves)');
    const saved = '2 moves saved to Caro-Kann';
    const question = 'Save 2 new moves to book.\n\nAre you sure?';

    for (final screen in screens) {
      testWidgets('${screen.name}: the button fits, Undo is above the buttons', (tester) async {
        missing = [5, 6];
        await show(tester, screen, text: 1.3);
        expect(tester.takeException(), isNull);
        final menu = rect(tester, find.byTooltip('Menu'));
        final place = rect(tester, button);
        expect(place.left, greaterThanOrEqualTo(0));
        expect(place.right, lessThanOrEqualTo(screen.width));
        expect(place.bottom, lessThanOrEqualTo(rect(tester, find.byTooltip('Engine on')).top));
        final name = screen.name.replaceAll(RegExp('[ ,]+'), '_');
        await save(tester, framed(await picture(tester), screen), 'save_$name');
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(find.text(question), findsOneWidget);
        expect(tester.takeException(), isNull);
        await save(tester, framed(await picture(tester), screen), 'save_ask_$name');
        await tester.tap(find.text('Yes'));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.byType(BookStrip), findsOneWidget);
        expect(rect(tester, find.text(saved)).bottom, lessThanOrEqualTo(menu.top));
        await save(tester, framed(await picture(tester), screen), 'saved_$name');
        await tester.tap(find.byTooltip('Engine on').hitTestable()); // not covered
        await tester.pump();
      });
    }

    final phone = screens[2];

    testWidgets('moves that are not in the book are red-orange', (tester) async {
      missing = [5, 6];
      await show(tester, phone);
      Color? color(String san) => tester
          .widget<Text>(find.descendant(of: find.byType(NotationLine), matching: find.text(san)).last)
          .style
          ?.color;
      expect(color('exd5'), newMoveColor);
      expect(color('cxd5'), newMoveColor); // the current move, too
      expect(color('d4'), isNot(newMoveColor));
    });

    testWidgets('the message goes away by itself', (tester) async {
      missing = [5, 6];
      await show(tester, phone);
      await tester.tap(button);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Yes'));
      await tester.pumpAndSettle();
      expect(calls, contains('save_line [e2e4 c7c6 d2d4 d7d5 e4d5 c6d5]'));
      expect(find.text(saved), findsOneWidget);
      await tester.pump(const Duration(seconds: 9));
      await tester.pumpAndSettle();
      expect(find.text(saved), findsNothing);
      expect(calls.where((c) => c.startsWith('undo')), isEmpty);
    });

    testWidgets('Undo brings the button back', (tester) async {
      missing = [5, 6];
      await show(tester, phone);
      await tester.tap(button);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Yes'));
      await tester.pumpAndSettle();
      expect(button, findsNothing);
      await tester.tap(find.text('Undo'));
      await tester.pumpAndSettle();
      expect(button, findsOneWidget);
      expect(find.text(saved), findsNothing);
    });

    testWidgets('a long press on a move saves up to it', (tester) async {
      missing = [5, 6];
      await show(tester, phone);
      final move = find.descendant(of: find.byType(NotationLine), matching: find.text('exd5')).last;
      await tester.longPress(move);
      await tester.pumpAndSettle();
      expect(find.text('Save 1 new move to book.\n\nAre you sure?'), findsOneWidget);
      await tester.tap(find.text('Yes'));
      await tester.pumpAndSettle();
      expect(calls, contains('save_line [e2e4 c7c6 d2d4 d7d5 e4d5]'));
    });

    testWidgets('No saves nothing', (tester) async {
      missing = [5, 6];
      await show(tester, phone);
      await tester.tap(button);
      await tester.pumpAndSettle();
      await tester.tap(find.text('No'));
      await tester.pumpAndSettle();
      expect(button, findsOneWidget);
      expect(calls.where((c) => c.startsWith('save_line')), isEmpty);
    });

    testWidgets('nothing to save: a long press says so, no button', (tester) async {
      await show(tester, phone);
      expect(find.textContaining('Save line'), findsNothing);
      await tester.longPress(find.descendant(of: find.byType(NotationLine), matching: find.text('exd5')).last);
      await tester.pumpAndSettle();
      expect(find.text('Every move up to here is in the book'), findsOneWidget);
      expect(find.byType(AlertDialog), findsNothing);
    });

    testWidgets('training offers nothing to save', (tester) async {
      missing = [5, 6];
      await show(tester, phone, mode: 'train');
      expect(find.textContaining('Save line'), findsNothing);
      await tester.longPress(find.descendant(of: find.byType(NotationLine), matching: find.text('exd5')).last);
      await tester.pump(const Duration(seconds: 1));
      expect(find.byType(AlertDialog), findsNothing);
    });
  });

  group('one-line note box', () {
    final short = screens.firstWhere((s) => s.name.startsWith('16x9'));
    final mark = find.byIcon(Icons.sticky_note_2_outlined);

    testWidgets('a tap opens it to read, another one writes', (tester) async {
      await show(tester, short);
      expect(mark, findsOneWidget);
      await tester.tap(find.textContaining('Caro-Kann Defense', findRichText: true));
      await tester.pumpAndSettle();
      expect(find.byTooltip('Menu'), findsNothing);
      expect(tester.testTextInput.isVisible, isFalse);
      await save(tester, framed(await picture(tester), short), 'note_open');
      // all of it can be read: it scrolls to its last line
      await tester.drag(find.byType(EditableText), const Offset(0, -300));
      await tester.pumpAndSettle();
      expect(tester.getRect(find.byType(EditableText)).bottom, lessThanOrEqualTo(short.height - short.bottom));
      expect(tester.testTextInput.isVisible, isFalse);

      await tester.tap(find.byType(EditableText));
      await tester.pump();
      expect(tester.testTextInput.isVisible, isTrue);
      // the keyboard comes: the line written in stays in view
      tester.view.viewInsets = const FakeViewPadding(bottom: 270 * 2);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.enterText(find.byType(EditableText), 'New note');
      await tester.pumpAndSettle();
      await save(tester, framed(await picture(tester), short), 'note_writing');
      expect(tester.getRect(find.byType(EditableText)).top, lessThan(short.height - 270));
      await tester.pump(const Duration(seconds: 1));
      expect(notesWritten, 'New note');

      // the keyboard goes: everything is back
      tester.view.viewInsets = FakeViewPadding.zero;
      await tester.pumpAndSettle();
      check(tester, short);
      expect(mark, findsOneWidget);
    });

    testWidgets('its button and Back close it', (tester) async {
      await show(tester, short);
      for (final close in [() => tester.tap(find.byTooltip('Close')), () => tester.binding.handlePopRoute()]) {
        await tester.tap(find.textContaining('Caro-Kann Defense', findRichText: true));
        await tester.pumpAndSettle();
        expect(find.byTooltip('Menu'), findsNothing);
        await close();
        await tester.pumpAndSettle();
        check(tester, short);
      }
    });

    testWidgets('without a note: no mark, a tap writes', (tester) async {
      noteText = '';
      await show(tester, short);
      expect(mark, findsNothing);
      await tester.tap(find.textContaining('Caro-Kann Defense', findRichText: true));
      await tester.pumpAndSettle();
      expect(tester.testTextInput.isVisible, isTrue);
    });
  });
}
