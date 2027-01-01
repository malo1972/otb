// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// Settings from the menu, kept between app starts. Same choices and speeds
// as the desktop app (otb.py: PLAY_SPEEDS_MS, ANIMATION_SPEEDS_MS).

import 'package:shared_preferences/shared_preferences.dart';

enum Coordinates {
  inside('Inside the Board'),
  outside('Outside the Board'),
  none('None');

  const Coordinates(this.label);
  final String label;
}

enum Speed {
  slow('Slow'),
  medium('Medium'),
  fast('Fast');

  const Speed(this.label);
  final String label;

  Duration get autoplay => Duration(milliseconds: const {Speed.slow: 2000, Speed.medium: 1000, Speed.fast: 500}[this]!);
  Duration get animation => Duration(milliseconds: const {Speed.slow: 500, Speed.medium: 250, Speed.fast: 120}[this]!);
}

/// Which of the two stored books: the White or the Black repertoire.
/// [marker] is the book's color marker in the file (otb_core.BOOK_COLORS).
enum BookSide {
  white('White'),
  black('Black');

  const BookSide(this.marker);
  final String marker;

  BookSide get other => this == white ? black : white;
}

class Settings {
  Settings._(this._prefs);

  final SharedPreferences _prefs;

  static Future<Settings> load() async {
    final prefs = await SharedPreferences.getInstance();
    // left by test versions that synced with a server of the user's own
    for (final key in const ['sync_url', 'sync_user', 'sync_password']) {
      if (prefs.containsKey(key)) await prefs.remove(key);
    }
    return Settings._(prefs);
  }

  T _enum<T extends Enum>(List<T> values, String key, T fallback) =>
      values.firstWhere((v) => v.name == _prefs.getString(key), orElse: () => fallback);

  Coordinates get coordinates => _enum(Coordinates.values, 'coordinates', Coordinates.none);
  set coordinates(Coordinates v) => _prefs.setString('coordinates', v.name);

  Speed get autoplaySpeed => _enum(Speed.values, 'autoplay_speed', Speed.medium);
  set autoplaySpeed(Speed v) => _prefs.setString('autoplay_speed', v.name);

  Speed get animationSpeed => _enum(Speed.values, 'animation_speed', Speed.medium);
  set animationSpeed(Speed v) => _prefs.setString('animation_speed', v.name);

  /// The lime arrow on the board for the book move in the strip's window.
  bool get bookArrow => _prefs.getBool('book_arrow') ?? true;
  set bookArrow(bool v) => _prefs.setBool('book_arrow', v);

  /// The book strip's empty slot was used once: no more hints at it.
  bool get emptySlotUsed => _prefs.getBool('empty_slot_used') ?? false;
  set emptySlotUsed(bool v) => _prefs.setBool('empty_slot_used', v);

  /// Settings > Engine: how many of the engine's moves get an arrow (0: only
  /// the evaluation is shown), and its
  /// seconds of thinking per position (otb.py: ENGINE_LINES, ENGINE_SECONDS).
  static const engineLinesChoices = [0, 1, 2, 3];
  static const engineSecondsChoices = [2, 4, 6, 8, 10, 12];

  int _choice(String key, List<int> values, int fallback) {
    final value = _prefs.getInt(key);
    return values.contains(value) ? value! : fallback;
  }

  int get engineLines => _choice('engine_lines', engineLinesChoices, 1);
  set engineLines(int v) => _prefs.setInt('engine_lines', v);

  int get engineSeconds => _choice('engine_seconds', engineSecondsChoices, 4);
  set engineSeconds(int v) => _prefs.setInt('engine_seconds', v);

  /// The two books, one per side: the app's own copy of each file and its
  /// original name. [activeBook] is the side whose book is open.
  String? bookPath(BookSide side) => _prefs.getString('${side.name}_book_path');
  String? bookName(BookSide side) => _prefs.getString('${side.name}_book_name');
  void setBook(BookSide side, String path, String name) {
    _prefs.setString('${side.name}_book_path', path);
    _prefs.setString('${side.name}_book_name', name);
  }

  BookSide? get activeBook => BookSide.values.where((v) => v.name == _prefs.getString('active_book')).firstOrNull;
  set activeBook(BookSide? v) => v == null ? _prefs.remove('active_book') : _prefs.setString('active_book', v.name);

  /// The screen as it was when the app was left (JSON: book side, line,
  /// move shown, mode, board orientation), restored at the next start.
  /// The speech bubble pointing at the note box was closed with "Got it".
  bool get noteTipShown => _prefs.getBool('note_tip_shown') ?? false;
  set noteTipShown(bool v) => _prefs.setBool('note_tip_shown', v);

  /// Sync Books: the Google sign-in (a refresh token for OTB's hidden
  /// folder in the user's Drive); empty when not signed in.
  String get googleToken => _prefs.getString('google_refresh_token') ?? '';
  set googleToken(String v) => _prefs.setString('google_refresh_token', v);

  /// Signed in through Google Play Services (the tokens stay with them).
  bool get googlePlay => _prefs.getBool('google_play') ?? false;
  set googlePlay(bool v) => _prefs.setBool('google_play', v);

  bool get googleSignedIn => googlePlay || googleToken.isNotEmpty;

  String? get session => _prefs.getString('session');
  set session(String? v) => v == null ? _prefs.remove('session') : _prefs.setString('session', v);
}
