"""Help > Check for Update: the newest version and, on Windows, its installer.

Qt-free; the questions and the progress window are in otb.py. Nothing here
runs by itself: OTB looks only when the user asks.

Where the newest version comes from, and what installing it means:
- Windows installer: the latest GitHub release. Its OTB-Setup.exe is
  downloaded, compared with the SHA-256 GitHub states for it, and started
  once OTB has closed (run_installer); it then starts the new OTB.
- Snap: the Snap Store's stable channel, as the snap is released later than
  the GitHub release. A snap may not update itself: OTB opens the software
  store on its page.
- From source (Mac, Linux): the latest GitHub release; OTB opens its page.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass

REPO_URL = "https://github.com/malo1972/otb"
GITHUB_LATEST = "https://api.github.com/repos/malo1972/otb/releases/latest"
INSTALLER = "OTB-Setup.exe"
SNAP_NAME = "opening-tree-builder"
SNAP_LATEST = f"https://api.snapcraft.io/v2/snaps/info/{SNAP_NAME}?fields=version"
SNAP_PAGE = f"snap://{SNAP_NAME}"
TIMEOUT_S = 15
CHUNK = 256 * 1024


class UpdateError(Exception):
    """Could not look or download; the text is for the user."""


class Cancelled(Exception):
    """The user cancelled the download."""


@dataclass
class Release:
    version: str
    page: str
    installer: str = ""  # Windows: where OTB-Setup.exe is; "" if the release has none that can be checked
    sha256: str = ""


def _numbers(version: str) -> tuple[int, ...]:
    """1.10 is newer than 1.9, and 1.8.0 is 1.8."""
    if not re.fullmatch(r"\d+(\.\d+)*", version):
        raise UpdateError(f"The newest version has an unexpected number: {version!r}")
    numbers = [int(part) for part in version.split(".")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def is_newer(version: str, current: str) -> bool:
    return _numbers(version) > _numbers(current)


def _open(url: str, headers: dict | None = None):
    request = urllib.request.Request(url, headers={"User-Agent": "OTB", **(headers or {})})
    return urllib.request.urlopen(request, timeout=TIMEOUT_S)


def _read_json(url: str, server: str, headers: dict | None = None) -> dict:
    try:
        with _open(url, headers) as response:
            value = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise UpdateError(f"{server} gave no answer (error {error.code}). Please try again later.") from None
    except OSError:  # no network, no such host, timeout
        raise UpdateError(f"{server} can't be reached. Are you online?") from None
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise UpdateError(f"{server} gave an answer OTB doesn't understand.")
    return value


def latest_release() -> Release:
    """The latest release on GitHub (no drafts, no pre-releases)."""
    found = _read_json(GITHUB_LATEST, "GitHub")
    version = str(found.get("tag_name", "")).removeprefix("v")
    release = Release(version, f"{REPO_URL}/releases/latest")
    for asset in found.get("assets") or []:
        url, digest = str(asset.get("browser_download_url")), str(asset.get("digest"))
        if asset.get("name") == INSTALLER and url.startswith(f"{REPO_URL}/releases/download/") \
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            release.installer, release.sha256 = url, digest.removeprefix("sha256:")
    return release


def latest_snap() -> Release:
    """What the Snap Store offers in latest/stable."""
    found = _read_json(SNAP_LATEST, "The Snap Store", {"Snap-Device-Series": "16"})
    for entry in found.get("channel-map") or []:
        channel = entry.get("channel") or {}
        if channel.get("track") == "latest" and channel.get("risk") == "stable":
            return Release(str(entry.get("version", "")), SNAP_PAGE)
    raise UpdateError("The Snap Store has no stable version of OTB at the moment.")


def _folder() -> str:
    return os.path.join(tempfile.gettempdir(), "OTB-update")


def clean_up() -> None:
    """Removes the installer of an earlier update (100 MB)."""
    shutil.rmtree(_folder(), ignore_errors=True)


def download_installer(release: Release, progress=lambda percent: None, cancelled=lambda: False) -> str:
    """Path of the downloaded installer, which is exactly GitHub's file."""
    clean_up()
    path = os.path.join(_folder(), INSTALLER)
    digest = hashlib.sha256()
    try:
        os.makedirs(_folder(), exist_ok=True)
        with _open(release.installer) as response, open(path, "wb") as f:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while chunk := response.read(CHUNK):
                if cancelled():
                    raise Cancelled
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if total:
                    progress(min(100, done * 100 // total))
        if digest.hexdigest() != release.sha256:
            raise UpdateError("The download is incomplete or damaged. Please try again.")
    except (UpdateError, Cancelled):
        clean_up()
        raise
    except Exception as error:  # noqa: BLE001 -- network or disk, in many forms
        clean_up()
        raise UpdateError(f"The download failed: {error}") from None
    return path


def run_installer(path: str) -> None:
    """Starts the installer, which needs OTB closed: call it last. /SILENT: a
    progress window but no questions; folder and icons stay as they were. It
    starts OTB afterwards (packaging/otb.iss, skipifnotsilent)."""
    # PyInstaller's own variables are not for the OTB started by the installer
    env = {key: value for key, value in os.environ.items() if not key.startswith("_PYI")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([path, "/SILENT", "/NORESTART"], env=env, close_fds=True, creationflags=flags)


def has_installer() -> bool:
    """This OTB was installed with OTB-Setup.exe."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))
