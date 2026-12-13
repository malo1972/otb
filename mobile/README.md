# Opening Tree Builder for Android

The Android app of Opening Tree Builder (OTB), written in Flutter. The board
is Lichess' [chessground](https://pub.dev/packages/chessground); the book
logic is the desktop app's `core/otb_core.py`, run in Python via
[Chaquopy](https://chaquo.com/chaquopy/); the engine is Stockfish, built into
the app with Lichess' [multistockfish](https://pub.dev/packages/multistockfish).

## Layout

- `lib/` – the Flutter app (Dart): `home_page.dart` is the one screen
- `android/app/src/main/python/otb_bridge.py` – the calls the app makes into
  `core/otb_core.py` (Dart → MethodChannel → Kotlin → Python, JSON answers)
- `android/app/src/main/kotlin/…/MainActivity.kt` – starts Python, passes the calls on
- `store/` – Google Play listing: texts, icon, feature graphic

## Building

Needs Flutter, the Android SDK, a JDK (e.g. Android Studio's) and Python 3.12
(Chaquopy builds with it).

```
flutter build apk --release        # test install on a phone
flutter build appbundle --release  # upload to Google Play
```

Release builds are signed with the upload key from
`~/.otb-signing/key.properties` (kept outside the repository); without it they
use the debug key. `OTB_DEBUG_SIGNING=1` forces the debug key, to update a
test install that was signed with it.

Debug builds compile Stockfish without optimisation, so it is very slow there:
use release builds to try the engine.

## Licence

GPL-3.0-or-later, like the desktop app; see `../LICENSE.txt`.
