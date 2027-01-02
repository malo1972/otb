# CLAUDE.md – Opening Tree Builder (OTB)

Desktop app to build and save a chess opening repertoire offline.
Python app (PyQt6 + python-chess), licence GPL-3.0-or-later.
Repo: https://github.com/malo1972/otb · project page: https://gambitgear.ch/projects/opening-tree-builder.html

## Structure
- `otb.py` – the desktop app: everything with Qt (board, lists, dialogs,
  menus, settings, engine thread)
- `otb_diagnostics.py` – the desktop's log, crash files and problem report
  (Help > Report a Problem; Qt-free, its docstring lists what is in the zip
  file and what each operating system adds); dialogs in `otb.py`; ship it
  next to `otb.py` (snap; PyInstaller finds it). Tests: `tests/test_report.py`
- `otb_update.py` – Help > Check for Update (Qt-free; the docstring says what
  it does on Windows, in the snap and from source); ship it next to `otb.py`.
  Tests: `tests/test_update.py`
- `core/otb_core.py` – the book logic without any user interface (Polyglot file
  format, class `Book`: moves per position, transpositions, build mode,
  deleting, PGN import, search) and training (`TrainingSession`; its rounds
  are described in the docstring and pinned down by `tests/test_rounds.py`). Depends only on python-chess, so other front
  ends (e.g. an Android app) can share it. Keep Qt out of it.
- `core/otb_sync.py` – Sync Books: three-way merge of book and notes against
  the last synced copy, stored in the user's Google Drive (hidden
  appDataFolder, scope drive.appdata, Drive v3 REST with stdlib urllib).
  Used by the desktop and, through the bridge, by Android. Qt-free like
  the core; ship it wherever `otb_core.py` goes (snap, Windows build).
  Sign-in: desktop via the browser and a loopback port (`browser_sign_in`,
  OAuth client "desktop"); Android via Google Play Services
  (`MainActivity`, channel "otb/google", OAuth "Android" clients matched by
  package name + signing key SHA-1), without Play Services via the
  device-code flow (client "device", type "TVs and Limited Input devices",
  not created yet); the client IDs are in `CLIENTS`.
  The client secrets are never committed: `google_secrets.json` in the root
  (ignored by Git), for the Windows build the GitHub repository secret
  `GOOGLE_DESKTOP_SECRET`; without them only the sign-in fails.
  The merge rules are described in the module docstring and in the README's
  Sync Books paragraph, and pinned down by `tests/test_sync.py`
  (`MergeTest`, `DeletedLineTest`, …). When a merge rule changes, update
  all three.
  `AutoSync` decides for both apps when to sync by itself; such a sync runs
  while the user works (`FILE_LOCK` in the core, `_write_local`), pinned down
  by `tests/test_auto_sync.py`.
- `data/openings.tsv` – opening names (ECO, name, position) from Lichess'
  chess-openings (CC0), read by `OpeningNames` in the core; the Android
  build packs it next to the Python bridge (Chaquopy source dir)
- `mobile/` – the Android app (Flutter); uses `core/otb_core.py` through
  Chaquopy. Build and signing notes in `mobile/README.md`, Play Store
  listing in `mobile/store/`
  Problem reports: `mobile/lib/report.dart` lists what is in the zip file,
  `diagnostics.dart` writes the log. Fetch the last five from a connected
  phone: `adb pull /sdcard/Android/data/ch.gambitgear.otb/files/reports`
  Screen sizes: `_Layout` in `mobile/lib/home_page.dart`, pinned down by
  `mobile/test/layout_test.dart` (15 screen shapes; run it after every layout
  change: `flutter test` in `mobile/`, pictures in `mobile/build/layouts/`)
- `fastlane/metadata/android/` – F-Droid store texts (en-US, de-DE), icon,
  screenshots; add `changelogs/<versionCode>.txt` for each Android release
- `tests/` – unittest suite; run with
  `uv run python -m unittest discover -s tests -t .`. The book tests run
  twice: directly against `Book` and through MainWindow (`tests/adapters.py`).
  Run them after every change to the book logic.
- `pyproject.toml`, `uv.lock` – dependencies; run from source with `uv run otb.py`
- `packaging/otb.iss` – Inno Setup script for the Windows installer `OTB-Setup.exe`
  (name has no version on purpose: the website links to
  `releases/latest/download/OTB-Setup.exe`)
- `README.md` – user manual; Mac/Linux install via `uv`
- `TODO.md` – open tasks

## Linux package: Snap
Recipe `snap/snapcraft.yaml` (snap name `opening-tree-builder`, base core24),
store metadata from `packaging/linux/` (AppStream metainfo, desktop file,
icons). Build, local test and store upload: `packaging/snap-release.sh`
(run by the user in a normal terminal; snapcraft can't run inside VS Code).
OTB always uses Stockfish (no engine selection); it is built from
source into each package. Flatpak/Flathub is postponed: Flathub forbids
AI-generated manifests and AI-made submission PRs – don't prepare Flathub
submissions. See `TODO.md`.

## Working rules
- Commit only when asked; commit messages in English (as in the existing history).
- Keep the installer file name stable (`OTB-Setup.exe`) across releases.
