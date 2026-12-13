"""Tests for OTB's book logic. Run from the repo root:

    uv run python -m unittest discover -s tests -t .

Qt runs without a window and with settings in a temporary folder, so the
tests never touch the user's own OTB settings or books."""
import os
import sys
import tempfile

# the shared book logic (core/otb_core.py), as otb.py finds it
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))

_SANDBOX = tempfile.mkdtemp(prefix="otb-tests-")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_CONFIG_HOME"] = os.path.join(_SANDBOX, "config")  # QSettings
os.environ["XDG_DATA_HOME"] = os.path.join(_SANDBOX, "data")      # default book folder
