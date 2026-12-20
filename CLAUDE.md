# CLAUDE.md – Opening Tree Builder (OTB)

Desktop app to build and save a chess opening repertoire offline.
Python app (PyQt6 + python-chess), licence GPL-3.0-or-later.
Repo: https://github.com/malo1972/otb · project page: https://gambitgear.ch/projects/opening-tree-builder.html

## Structure
- `otb.py` – the desktop app: everything with Qt (board, lists, dialogs,
  menus, settings, engine thread)
- `core/otb_core.py` – the book logic without any user interface (Polyglot file
  format, class `Book`: moves per position, transpositions, build mode,
  deleting, PGN import, search). Depends only on python-chess, so other front
  ends (e.g. an Android app) can share it. Keep Qt out of it.
- `data/openings.tsv` – opening names (ECO, name, position) from Lichess'
  chess-openings (CC0), read by `OpeningNames` in the core; the Android
  build packs it next to the Python bridge (Chaquopy source dir)
- `mobile/` – the Android app (Flutter); uses `core/otb_core.py` through
  Chaquopy. Build and signing notes in `mobile/README.md`, Play Store
  listing in `mobile/store/`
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
