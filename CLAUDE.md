# CLAUDE.md – Opening Tree Builder (OTB)

Desktop app to build and save a chess opening repertoire offline.
Single-file Python app `otb.py` (PyQt6 + python-chess), licence GPL-3.0-or-later.
Repo: https://github.com/malo1972/otb · project page: https://gambitgear.ch/projects/opening-tree-builder.html

## Structure
- `otb.py` – the whole application
- `pyproject.toml`, `uv.lock` – dependencies; run from source with `uv run otb.py`
- `packaging/otb.iss` – Inno Setup script for the Windows installer `OTB-Setup.exe`
  (name has no version on purpose: the website links to
  `releases/latest/download/OTB-Setup.exe`)
- `README.md` – user manual; Mac/Linux install via `uv`
- `TODO.md` – open tasks

## Linux package: Snap
Recipe `snap/snapcraft.yaml` (snap name `opening-tree-builder`, base core24),
store metadata from `packaging/linux/` (AppStream metainfo, desktop file,
icons). OTB always uses Stockfish (no engine selection); it is built from
source into each package. Flatpak/Flathub is postponed: Flathub forbids
AI-generated manifests and AI-made submission PRs – don't prepare Flathub
submissions. See `TODO.md`.

## Working rules
- Commit only when asked; commit messages in English (as in the existing history).
- Keep the installer file name stable (`OTB-Setup.exe`) across releases.
