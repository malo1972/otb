# Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
"""Syncing books between devices through the user's Google Drive, without
any user interface, so the desktop app and the Android app share it. Needs
only the standard library and otb_core.

Access: OTB's own hidden folder in the user's Drive (scope drive.appdata:
OTB sees nothing else of the Drive, and the files are not listed in Drive's
web view). Sign-in: on the desktop in the browser (browser_sign_in, Google's
answer comes back to a port on this computer); on Android through Google
Play Services (the app hands GoogleDrive a ready access token), or, without
them, with a code entered at google.com/device (start_sign_in,
poll_sign_in).

A book is synced as two files in that folder: the book under its file name
(W_Najdorf.bin) and its notes (W_Najdorf.notes.json). Both copies -- the
device's and Drive's -- may have changed since the last sync; they are
merged move by move against the base, the copy both had after the last sync
(kept on the device, see SyncState). What changed on one side only wins:
added and deleted moves, weights, stars, mastery, notes. Where both changed
the same thing differently: the higher weight, the more recently trained
mastery, a star if either set one, both note texts (only the longer one if it
contains the other). A move deleted on one
side but changed on the other is kept, and so is the line leading to it from
the start (one device deleted the Sicilian, the other trained the Najdorf:
the Najdorf stays with its moves from 1.e4 on, the rest of the Sicilian is
gone; see _reconnect).

A sync runs while the user goes on working: what changes on the device
meanwhile is merged into the result (see _write_local) and goes along the
next time. AutoSync tells the apps when to sync by themselves.

An old copy of a book put in place of the current one looks as if every move
added since had been deleted. So before a sync deletes unusually many moves on
Drive, and with them on every device, the user is asked (see _many): delete
them everywhere, or keep them (then the two copies are put together).

A device without the books gets them with list_books and open_book. An
empty book is not uploaded, so new devices don't fill the list.

Only copies of the same book are merged: same book ID (every synced book
gets one) and same color. Otherwise the caller asks the user (Decision).
Before a file is replaced, its version on Drive is checked again, so two
devices syncing at the same moment do not overwrite each other: the later
one merges again."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import random
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field

import chess
import chess.polyglot

from otb_core import (
    FILE_LOCK,
    NOTE_KINDS,
    START_KEY,
    BookEntry,
    Note,
    _notes_json,
    _write_atomic,
    book_bytes,
    decode_move,
    file_stamps,
    format_book_id,
    is_starred,
    notes_path,
    pack_mastery,
    parse_book,
    parse_notes,
    unpack_mastery,
)

TIMEOUT_S = 20
TRIES = 3  # a request whose connection broke off is sent again this often
MANY_MOVES = 20  # a sync that deletes more moves on Drive than this and
MANY_SHARE = 0.05  # more than this share of the book, or
MANY_ANYWAY = 100  # more than this in a book of any size: asks first

ATTEMPTS = 3  # the copy on Drive changed during the sync: merge again this often


class SyncError(Exception):
    """A sync that could not be done; the message is for the user."""


class Decision(Exception):
    """The device's book and the one on Drive are not copies of the same book
    (or that can't be told): the user decides, then sync_book runs again
    with decision="mine" (the device's book replaces Drive's),
    "theirs" (Drive's replaces the device's) or "merge" (both are put
    together; only offered when can_merge).

    deletes: they are the same book, but the sync would delete that many
    moves on Drive; the decisions are then "delete" (everywhere) or "keep"
    (the moves come back to this device)."""

    def __init__(self, name: str, reason: str, can_merge: bool, empty: bool = False, deletes: int = 0):
        super().__init__(reason)
        self.name = name
        self.reason = reason
        self.can_merge = can_merge
        self.deletes = deletes
        self.empty = empty  # the device's book has no moves, the one on Drive has


class Occupied(Exception):
    """open_book: another book is in the way at the path."""


class _Changed(Exception):
    """The copy on Drive changed between reading and writing it."""


class Offline(SyncError):
    """Google can't be reached (no internet) or the connection broke off."""


class NotSignedIn(SyncError):
    """No Google sign-in yet, or it was withdrawn: sign in (again)."""


# --- HTTP ----------------------------------------------------------------------

def _ssl_context() -> ssl.SSLContext:
    """The system's certificates; certifi's where the system's are not found
    by Python (Android)."""
    try:
        import certifi  # noqa: PLC0415 -- optional, packed with the Android app
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


_CONTEXT: ssl.SSLContext | None = None


def http_request(method: str, url: str, data: bytes | None = None, headers: dict | None = None,
                 what: str = "the request") -> tuple[int, dict, bytes]:
    """(status, headers, body). A connection that breaks off midway (the
    server closes it, a dropped network) is tried again a few times."""
    global _CONTEXT
    if _CONTEXT is None and url.startswith("https:"):
        _CONTEXT = _ssl_context()
    broken: Exception | None = None
    for attempt in range(TRIES):
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("User-Agent", "OTB-Sync")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            context = _CONTEXT if url.startswith("https:") else None
            with urllib.request.urlopen(request, timeout=TIMEOUT_S, context=context) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read() or b""
        except urllib.error.URLError as error:
            if not isinstance(error.reason, (ConnectionError, http.client.HTTPException)):
                raise Offline(f"Google can't be reached: {error.reason}") from None
            broken = error.reason
        except (http.client.HTTPException, ConnectionError, TimeoutError) as error:
            broken = error
        except OSError as error:
            raise Offline(f"Google can't be reached: {error}") from None
        if attempt + 1 < TRIES:
            time.sleep(1 + attempt)
    raise Offline(f"The connection to Google broke off during {what} ({type(broken).__name__}), "
                    f"{TRIES} times. Try again later.")


def _json(body: bytes) -> dict:
    try:
        value = json.loads(body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


# --- Google sign-in -------------------------------------------------------------

# OTB's OAuth clients in the Google Cloud Console, one per way to sign in:
# "desktop" (type Desktop app: the browser opens Google's page, the answer
# comes back to a port on this computer) and "device" (type TVs and Limited
# Input devices: the user enters a code at google.com/device; for builds
# without Google Play Services). A refresh token only works with the client
# that got it.
#
# Google also wants each client's secret. It is not in the source (Google's
# terms): it comes from google_secrets.json, {"desktop": "..."}, in the
# repo's root (ignored by Git) or, in the packages, next to this module.
# Without it OTB runs, but Sync Books can't sign in.
SECRETS_FILE = "google_secrets.json"


def _read_secrets(folders: list[str]) -> dict:
    for folder in folders:
        try:
            with open(os.path.join(folder, SECRETS_FILE), encoding="utf-8") as f:
                value = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    return {}


_HERE = os.path.dirname(os.path.abspath(__file__))
_SECRETS = _read_secrets([_HERE, os.path.dirname(_HERE)])
CLIENTS = {
    "desktop": ("287771410214-psvii7b0815ihkv6icj2u24smu12qt5j.apps.googleusercontent.com",
                _SECRETS.get("desktop", "")),
    "device": ("", _SECRETS.get("device", "")),
}
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.appdata"
_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_DEVICE_URL = "https://oauth2.googleapis.com/device/code"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def _client(kind: str) -> tuple[str, str]:
    client_id, secret = CLIENTS.get(kind, ("", ""))
    if not client_id or not secret:
        raise SyncError("This build of OTB has no Google Drive access set up.")
    return client_id, secret


def _form(url: str, fields: dict, what: str) -> tuple[int, dict]:
    status, _, body = http_request("POST", url, urllib.parse.urlencode(fields).encode(),
                                   {"Content-Type": "application/x-www-form-urlencoded"}, what)
    return status, _json(body)


@dataclass
class DeviceCode:
    """A started sign-in: the user enters user_code at verification_url;
    meanwhile poll_sign_in(device_code) every `interval` seconds."""
    device_code: str
    user_code: str
    verification_url: str
    interval: int
    expires_in: int


def start_sign_in() -> DeviceCode:
    """Google's device sign-in (client "device")."""
    client_id, _ = _client("device")
    status, answer = _form(_DEVICE_URL, {"client_id": client_id, "scope": DRIVE_SCOPE}, "the sign-in")
    if status != 200:
        raise SyncError(f"Google refused the sign-in ({answer.get('error', status)}).")
    return DeviceCode(answer["device_code"], answer["user_code"],
                      answer.get("verification_url") or answer.get("verification_uri", "https://www.google.com/device"),
                      int(answer.get("interval", 5)), int(answer.get("expires_in", 1800)))


def poll_sign_in(device_code: str) -> str | None:
    """The refresh token once the user has allowed access; None while still
    waiting. Raises SyncError when it was refused or has expired."""
    client_id, secret = _client("device")
    status, answer = _form(_TOKEN_URL, {
        "client_id": client_id, "client_secret": secret, "device_code": device_code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}, "the sign-in")
    if status == 200 and answer.get("refresh_token"):
        return answer["refresh_token"]
    error = answer.get("error")
    if error in ("authorization_pending", "slow_down"):
        return None
    if error == "access_denied":
        raise SyncError("The access to Google Drive was not allowed.")
    if error == "expired_token":
        raise SyncError("The code has expired. Please sign in again.")
    raise SyncError(f"Google refused the sign-in ({error or status}).")


_SIGNED_IN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>OTB</title>
<style>body{font-family:sans-serif;text-align:center;margin-top:15vh;color:#333}</style></head>
<body><h1>%s</h1><p>%s</p></body></html>"""


def browser_sign_in(open_page, cancelled=lambda: False, timeout_s: float = 600) -> str:
    """Google's sign-in for desktop apps (client "desktop"): open_page(url)
    shows Google's page in the browser; the user picks the account and
    allows access; Google sends the browser back to a port on this computer,
    where the answer is picked up. Returns the refresh token. cancelled():
    True stops waiting (checked twice a second). Raises SyncError."""
    import http.server  # noqa: PLC0415 -- only the desktop needs it

    client_id, secret = _client("desktop")
    verifier = base64.urlsafe_b64encode(os.urandom(48)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = base64.urlsafe_b64encode(os.urandom(18)).decode().rstrip("=")
    answer: dict = {}

    class Answer(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if query.get("state") != [state]:
                self.send_error(404)
                return
            answer.update({key: values[0] for key, values in query.items()})
            title, text = (("OTB is signed in", "You can close this tab and go back to OTB.")
                           if "code" in answer else
                           ("Not signed in", "OTB did not get access. You can close this tab."))
            page = (_SIGNED_IN_PAGE % (title, text)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

    try:
        server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
    except OSError as error:
        raise SyncError(f"OTB can't receive Google's answer: {error}") from None
    server.timeout = 0.5
    redirect = f"http://127.0.0.1:{server.server_port}"
    try:
        open_page(_AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
            "scope": DRIVE_SCOPE, "code_challenge": challenge, "code_challenge_method": "S256",
            "state": state, "access_type": "offline", "prompt": "consent"}))
        deadline = time.monotonic() + timeout_s
        while not answer:
            if cancelled():
                raise SyncError("Signing in was cancelled.")
            if time.monotonic() > deadline:
                raise SyncError("No answer from Google. Please sign in again.")
            server.handle_request()
    finally:
        server.server_close()
    if "code" not in answer:
        raise SyncError("The access to Google Drive was not allowed.")
    status, tokens = _form(_TOKEN_URL, {
        "client_id": client_id, "client_secret": secret, "code": answer["code"], "code_verifier": verifier,
        "redirect_uri": redirect, "grant_type": "authorization_code"}, "the sign-in")
    if status != 200 or not tokens.get("refresh_token"):
        raise SyncError(f"Google refused the sign-in ({tokens.get('error', status)}).")
    return tokens["refresh_token"]


def sign_out(refresh_token: str) -> None:
    """Withdraws OTB's access (as in the Google account's settings)."""
    try:
        _form(_REVOKE_URL, {"token": refresh_token}, "signing out")
    except SyncError:
        pass  # offline: the token is forgotten on the device anyway


# --- Google Drive: OTB's hidden app folder -----------------------------------------

_FILES_URL = "https://www.googleapis.com/drive/v3/files"
_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"


class GoogleDrive:
    """The files in OTB's app folder of the user's Drive. A file's version
    is Drive's version number, which grows with every change."""

    def __init__(self, refresh_token: str = "", client: str = "desktop", access_token: str = ""):
        """refresh_token: from browser_sign_in (client "desktop") or
        poll_sign_in (client "device"); or access_token: a ready one (from
        Google Play Services on Android, which renews it itself)."""
        if not refresh_token and not access_token:
            raise NotSignedIn("Sign in with Google first.")
        self._refresh_token = refresh_token
        self._client = client
        self._access_token: str | None = access_token or None
        self._files: dict[str, dict] | None = None  # name -> {"id", "version"}

    def _token(self) -> str:
        if self._access_token is None:
            client_id, secret = _client(self._client)
            status, answer = _form(_TOKEN_URL, {
                "client_id": client_id, "client_secret": secret,
                "refresh_token": self._refresh_token, "grant_type": "refresh_token"}, "the sign-in")
            if status != 200 or "access_token" not in answer:
                if answer.get("error") in ("invalid_grant", "unauthorized_client"):
                    raise NotSignedIn("The access to Google Drive was withdrawn. Please sign in again.")
                raise SyncError(f"Google refused the sign-in ({answer.get('error', status)}).")
            self._access_token = answer["access_token"]
        return self._access_token

    def _call(self, method: str, url: str, data: bytes | None = None, headers: dict | None = None,
              what: str = "the request") -> tuple[int, bytes]:
        all_headers = {"Authorization": f"Bearer {self._token()}", **(headers or {})}
        status, _, body = http_request(method, url, data, all_headers, what)
        if status == 401:
            raise NotSignedIn("The access to Google Drive was withdrawn. Please sign in again.")
        if status == 403 and b"storageQuotaExceeded" in body:
            raise SyncError("Your Google Drive is full.")
        if status == 403 and b"accessNotConfigured" in body:
            raise SyncError("This build of OTB has no Google Drive access set up.")
        if status == 429 or status >= 500:
            raise SyncError("Google Drive is busy. Try again in a minute.")
        return status, body

    def _list(self) -> dict[str, dict]:
        """name -> {"id", "version"} of the files in the app folder; of two
        files with the same name (two devices creating it at once) the older."""
        files: dict[str, dict] = {}
        page = ""
        while True:
            query = urllib.parse.urlencode({
                "spaces": "appDataFolder", "pageSize": "1000", "orderBy": "createdTime",
                "fields": "nextPageToken,files(id,name,version,modifiedTime)", **({"pageToken": page} if page else {})})
            status, body = self._call("GET", f"{_FILES_URL}?{query}", what="listing the files")
            if status != 200:
                raise SyncError(f"Google Drive answered {status} to listing the files.")
            answer = _json(body)
            for f in answer.get("files", []):
                files.setdefault(f["name"], {"id": f["id"], "version": str(f.get("version", "")),
                                             "modified": f.get("modifiedTime", "")})
            page = answer.get("nextPageToken", "")
            if not page:
                return files

    def check(self) -> None:
        """Signs in and reads the folder: raises SyncError with what is wrong."""
        self._files = self._list()

    def names(self) -> dict[str, str]:
        """The files in the folder: name -> when last changed (RFC 3339, UTC)."""
        self._files = self._list()
        return {name: info["modified"] for name, info in self._files.items()}

    def get(self, name: str) -> tuple[bytes | None, str | None]:
        """The file's content and version; (None, None) if it is not there."""
        if self._files is None:
            self._files = self._list()
        info = self._files.get(name)
        if info is None:
            return None, None
        status, body = self._call("GET", f"{_FILES_URL}/{info['id']}?alt=media", what=f"reading {name}")
        if status == 404:
            return None, None
        if status != 200:
            raise SyncError(f"Google Drive answered {status} to reading {name}.")
        return body, info["version"]

    def put(self, name: str, data: bytes, version: str | None, existed: bool) -> None:
        """Writes the file, only if it is still the version that was read
        (or still missing, existed False). Raises _Changed otherwise."""
        current = self._list()
        info = current.get(name)
        if (info is not None) != existed or (info is not None and version and info["version"] != version):
            self._files = current
            raise _Changed()
        if info is None:
            boundary = "otb-" + base64.b32encode(os.urandom(10)).decode().lower()
            metadata = json.dumps({"name": name, "parents": ["appDataFolder"]}).encode()
            body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode() + metadata
                    + f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode() + data
                    + f"\r\n--{boundary}--\r\n".encode())
            status, answer = self._call(
                "POST", f"{_UPLOAD_URL}?uploadType=multipart&fields=id,version", body,
                {"Content-Type": f"multipart/related; boundary={boundary}"}, f"writing {name}")
        else:
            status, answer = self._call(
                "PATCH", f"{_UPLOAD_URL}/{info['id']}?uploadType=media&fields=id,version", data,
                {"Content-Type": "application/octet-stream"}, f"writing {name}")
        if status != 200:
            raise SyncError(f"Google Drive answered {status} to writing {name}.")
        written = _json(answer)
        current[name] = {"id": written.get("id", info and info["id"]), "version": str(written.get("version", "")),
                         "modified": ""}
        self._files = current


# --- the base: each book as it was after the last sync -------------------

class SyncState:
    """The bases, in a folder of the device: <state>/<account>/<name> and
    <name>.notes; account: e.g. "google-drive" (signing in anew keeps them)."""

    def __init__(self, state_dir: str, account: str = "google-drive"):
        digest = hashlib.sha256(account.encode()).hexdigest()[:16]
        self.folder = os.path.join(state_dir, digest)

    def _path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def read(self, name: str) -> tuple[bytes | None, bytes | None]:
        result = []
        for path in (self._path(name), self._path(name + ".notes")):
            try:
                with open(path, "rb") as f:
                    result.append(f.read())
            except FileNotFoundError:
                result.append(None)
        return result[0], result[1]

    def write(self, name: str, book: bytes, notes: bytes | None) -> None:
        os.makedirs(self.folder, exist_ok=True)
        _write_atomic(self._path(name), book)
        if notes is None:
            try:
                os.unlink(self._path(name + ".notes"))
            except FileNotFoundError:
                pass
        else:
            _write_atomic(self._path(name + ".notes"), notes)


# --- merging ---------------------------------------------------------------

def _ident(e: BookEntry) -> tuple[int, int, int, int]:
    return e.key, e.from_square, e.to_square, e.promotion


def _fields(e: BookEntry | None):
    """What can change in an entry: weight, training (mastery and day, or
    another program's learn data) and the star."""
    if e is None:
        return None
    trained = unpack_mastery(e.learn)
    return e.weight, (trained if trained is not None else ("raw", e.learn)), is_starred(e.learn)


def _learn(trained, starred: bool) -> int:
    if trained[0] == "raw":
        return pack_mastery(0, 0, True) if starred else trained[1]
    mastery, day = trained
    return pack_mastery(mastery, day, starred) if starred or (mastery, day) != (0, 0) else 0


def _three_way(base, local, remote, both):
    """One value: what changed on one side only wins; both(local, remote)
    when both changed it differently."""
    if local == remote:
        return local
    if local == base:
        return remote
    if remote == base:
        return local
    return both(local, remote)


def _later_training(a, b):
    if a[0] == "raw":
        return b
    if b[0] == "raw":
        return a
    return max(a, b, key=lambda t: (t[1], t[0]))  # the more recent day, then the higher mastery


def merge_entries(base: list[BookEntry] | None, local: list[BookEntry],
                  remote: list[BookEntry]) -> list[BookEntry]:
    """The three-way merge of a book's moves (base None: the first sync, the
    union of both). Kept in the local order, Drive's new moves after."""
    base_by = {_ident(e): e for e in base or []}
    local_by = {_ident(e): e for e in local}
    remote_by = {_ident(e): e for e in remote}
    # only one side changed anything (nearly always): its copy as it is
    one_sided = base is not None and any(
        {i: _fields(e) for i, e in side.items()} == {i: _fields(e) for i, e in base_by.items()}
        for side in (local_by, remote_by))
    order = list(local_by) + [i for i in remote_by if i not in local_by]
    merged = []
    for ident in order:
        b, lo, r = base_by.get(ident), local_by.get(ident), remote_by.get(ident)
        fb, fl, fr = _fields(b), _fields(lo), _fields(r)
        if lo is None or r is None:
            present, changed = (lo, fl) if r is None else (r, fr)
            # added on one side, or deleted on one side and changed on the other: keep it;
            # deleted on one side and unchanged on the other: gone
            if b is None or changed != fb:
                merged.append(BookEntry(*ident, present.weight, present.learn))
            continue
        if fl == fr:
            weight, trained, starred = fl
        else:
            fb = fb or (None, None, None)
            weight = _three_way(fb[0], fl[0], fr[0], max)
            trained = _three_way(fb[1], fl[1], fr[1], _later_training)
            starred = _three_way(fb[2], fl[2], fr[2], lambda x, y: x or y)
        merged.append(BookEntry(*ident, weight, _learn(trained, starred)))
    return merged if one_sided else _reconnect(merged, (local, remote))


def _walk(entries: list[BookEntry]) -> dict[int, BookEntry | None]:
    """The positions reachable from the starting position through entries,
    each with the entry by which a shortest line reaches it (None: the
    starting position)."""
    by_key: dict[int, list[BookEntry]] = {}
    for e in entries:
        by_key.setdefault(e.key, []).append(e)
    reached: dict[int, BookEntry | None] = {START_KEY: None}
    queue = deque([(chess.Board(), START_KEY)])
    while queue:
        board, key = queue.popleft()
        for e in by_key.get(key, []):
            move = decode_move(board, e)
            if move is None:
                continue
            after = board.copy(stack=False)
            after.push(move)
            child = chess.polyglot.zobrist_hash(after)
            if child not in reached:
                reached[child] = e
                queue.append((after, child))
    return reached


def _reconnect(merged: list[BookEntry], sources: tuple[list[BookEntry], ...]) -> list[BookEntry]:
    """Moves the merge kept must stay reachable: one device deleted a line
    (1...c5) while the other worked further along it (the Najdorf), so the
    deep moves are kept but the moves leading there were deleted. The line
    from the start to each such position comes back, from the device that
    still has it; the rest of the deleted line stays deleted."""
    reached = _walk(merged)
    stranded = [e.key for e in merged if e.key not in reached]
    if not stranded:
        return merged
    present = {_ident(e) for e in merged}
    for source in sources:
        lines = _walk(source)
        for key in stranded:
            if key in reached or key not in lines:
                continue
            step = lines[key]
            while step is not None and _ident(step) not in present:  # back to the start
                merged.append(BookEntry(*_ident(step), step.weight, step.learn))
                present.add(_ident(step))
                step = lines[step.key]
        reached = _walk(merged)
        stranded = [key for key in stranded if key not in reached]
        if not stranded:
            break
    return merged


def _both_texts(a: str, b: str) -> str:
    if a in b or b in a:
        return max(a, b, key=len)
    return f"{a}\n\n{b}"


def merge_notes(base: dict[int, Note] | None, local: dict[int, Note],
                remote: dict[int, Note]) -> dict[int, Note]:
    """The three-way merge of the notes, position by position and text by
    text; a text both sides changed differently keeps both versions, or only
    the longer one if it contains the other."""
    base = base or {}
    merged = {}
    for key in list(local) + [k for k in remote if k not in local]:
        b, lo, r = base.get(key), local.get(key), remote.get(key)
        empty = Note("")
        texts = {}
        for kind in NOTE_KINDS:
            texts[kind] = _three_way((b or empty).get(kind), (lo or empty).get(kind), (r or empty).get(kind),
                                     _both_texts)
        if any(texts.values()):
            merged[key] = Note((lo or r).fen, **texts)
    return merged


# --- syncing a book ----------------------------------------------------------

@dataclass
class SyncResult:
    name: str
    received: int = 0  # moves and notes changed on the device
    sent: int = 0  # moves and notes changed on Drive
    created: bool = False  # the book was not on Drive yet
    empty: bool = False  # nothing in it and not on Drive: not uploaded
    replaced: str | None = None  # "mine" / "theirs": one copy replaced the other
    notes_aside: list[str] = field(default_factory=list)
    # the device's files as they were synced (file_stamps); None: changed meanwhile, to be synced again
    stamp: tuple | None = None

    def describe(self) -> str:
        if self.empty:
            return f"{self.name}: empty, not uploaded"
        if self.created:
            return f"{self.name}: uploaded"
        if self.replaced == "mine":
            return f"{self.name}: the copy on Google Drive replaced by this one"
        if self.replaced == "theirs":
            return f"{self.name}: replaced by the copy on Google Drive"
        if not (self.received or self.sent):
            return f"{self.name}: up to date"
        parts = []
        if self.received:
            parts.append(f"{self.received} change{'s' * (self.received != 1)} received")
        if self.sent:
            parts.append(f"{self.sent} sent")
        return f"{self.name}: {', '.join(parts)}"


def _notes_of(data: bytes | None, book_id: int | None) -> dict[int, Note] | None:
    """The notes in a notes file of the book with that ID; None if there is
    no such file, or it is another book's or unreadable."""
    if data is None:
        return None
    try:
        notes_id, _, notes = parse_notes(data)
    except ValueError:
        return None
    return notes if book_id is not None and notes_id == format_book_id(book_id) else None


def _count(before: list[BookEntry], after: list[BookEntry],
           notes_before: dict[int, Note], notes_after: dict[int, Note]) -> int:
    """How many moves and notes differ: added, deleted or changed, each once."""
    old = {_ident(e): (e.weight, e.learn) for e in before}
    new = {_ident(e): (e.weight, e.learn) for e in after}
    moves = sum(old.get(i) != new.get(i) for i in set(old) | set(new))
    return moves + sum(notes_before.get(k) != notes_after.get(k) for k in set(notes_before) | set(notes_after))


def _write_local_notes(book_path: str, notes: dict[int, Note], book_id: int, name: str, color: str | None,
                       result: SyncResult) -> None:
    """The device's notes file; another book's notes file in the way is
    renamed (kept), never overwritten."""
    path = notes_path(book_path)
    if notes and os.path.exists(path):
        with open(path, "rb") as f:
            if _notes_of(f.read(), book_id) is None:
                n = 1
                while os.path.exists(f"{path}.{n}.old"):
                    n += 1
                os.replace(path, f"{path}.{n}.old")
                result.notes_aside.append(f"{path}.{n}.old")
    if notes:
        _write_atomic(path, _notes_json(notes, book_id, name, color))
    elif os.path.exists(path):
        with open(path, "rb") as f:
            ours = _notes_of(f.read(), book_id) is not None
        if ours:
            os.unlink(path)  # all of this book's notes were deleted


@dataclass
class _Local:
    """The device's copy of a book, as read at one moment."""
    data: bytes
    notes_data: bytes | None
    entries: list[BookEntry]
    color: str | None
    book_id: int | None
    notes: dict[int, Note]
    stamp: tuple


def _read_local(book_path: str) -> _Local:
    with FILE_LOCK:
        stamp = file_stamps(book_path)
        with open(book_path, "rb") as f:
            data = f.read()
        try:
            with open(notes_path(book_path), "rb") as f:
                notes_data = f.read()
        except FileNotFoundError:
            notes_data = None
    entries, color, book_id = parse_book(data)
    return _Local(data, notes_data, entries, color, book_id, _notes_of(notes_data, book_id) or {}, stamp)


def _write_local(book_path: str, name: str, read: _Local, entries: list[BookEntry], notes: dict[int, Note],
                 color: str | None, book_id: int, result: SyncResult) -> None:
    """Brings the synced book to the device; only the files that differ are
    written. What the user changed since the copy was `read` stays: it is
    merged in, and the next sync sends it (result.stamp None)."""
    with FILE_LOCK:
        now = _read_local(book_path)
        changed = (now.data, now.notes_data) != (read.data, read.notes_data)
        if changed:
            if now.book_id not in (read.book_id, book_id):
                return  # another book was put in its place
            entries = merge_entries(read.entries, now.entries, entries)
            notes = merge_notes(read.notes, now.notes, notes)
            if now.color != read.color:
                color = now.color
        if _count(now.entries, entries, {}, {}) or (now.color, now.book_id) != (color, book_id):
            _write_atomic(book_path, book_bytes(entries, color, book_id))
        if now.book_id != book_id or (_notes_of(now.notes_data, book_id) or {}) != notes:
            _write_local_notes(book_path, notes, book_id, name, color, result)
        result.stamp = None if changed else file_stamps(book_path)


def _many(deleted: int, moves: int) -> bool:
    """Whether a sync deleting so many of a book's moves asks first."""
    return deleted > MANY_ANYWAY or (deleted > MANY_MOVES and deleted > MANY_SHARE * moves)


def sync_book(dav, state: SyncState, book_path: str, name: str,
              decision: str | None = None) -> SyncResult:
    """Syncs the device's book at book_path with the file `name` on Drive
    (dav: a GoogleDrive, or anything with its check, get and put);
    afterwards both hold the merged book. Raises Decision
    when the two are not copies of the same book, or the sync would delete
    unusually many moves (run again with the user's decision), SyncError when the sync can't be done."""
    for _ in range(ATTEMPTS):
        try:
            return _sync_once(dav, state, book_path, name, decision)
        except _Changed:
            continue  # another device synced meanwhile: merge with its copy
    raise SyncError(f"{name} kept changing on Google Drive; try again later.")


def _sync_once(dav, state: SyncState, book_path: str, name: str, decision: str | None) -> SyncResult:
    result = SyncResult(name)
    notes_name = os.path.basename(notes_path(name))
    try:
        read = _read_local(book_path)
    except OSError as error:
        raise SyncError(f"{name} can't be read: {error}") from None
    local, local_color, local_id, local_notes = read.entries, read.color, read.book_id, read.notes

    remote_data, remote_etag = dav.get(name)
    remote_notes_data, notes_etag = dav.get(notes_name)

    if remote_data is None and not local and not local_notes:
        result.stamp = read.stamp
        result.empty = True  # e.g. the book a new device starts with: not into the list of books on Drive
        return result
    if remote_data is None:  # not on Drive yet: upload this copy
        book_id = local_id if local_id is not None else _new_id()
        data = book_bytes(local, local_color, book_id)
        notes_data = _notes_json(local_notes, book_id, name, local_color)
        dav.put(name, data, None, existed=False)
        dav.put(notes_name, notes_data, notes_etag, existed=remote_notes_data is not None)
        # the book's ID: from now on it is known
        _write_local(book_path, name, read, local, local_notes, local_color, book_id, result)
        state.write(name, data, notes_data)
        result.created = True
        return result

    remote, remote_color, remote_id = parse_book(remote_data)
    remote_notes = _notes_of(remote_notes_data, remote_id) or {}
    same_book = local_id is not None and local_id == remote_id and local_color == remote_color
    base = base_notes = None
    if same_book:
        base_data, base_notes_data = state.read(name)
        if base_data is not None:
            base, _, base_id = parse_book(base_data)
            if base_id == local_id:
                base_notes = _notes_of(base_notes_data, base_id) or {}
            else:
                base = None
    else:
        colors_fit = local_color == remote_color or None in (local_color, remote_color)
        if decision is None:
            if local_id is None or remote_id is None:
                reason = (f"This device's {name} has not been synced before, so it can't be told whether it is "
                          "the same book as the one on Google Drive.")
            elif local_color != remote_color:
                reason = (f"{name} on Google Drive is a {remote_color or 'colorless'} book, "
                          f"the one here a {local_color or 'colorless'} book.")
            else:
                reason = f"{name} on Google Drive is a different book than the one here."
            empty = bool(remote) and not local
            if empty:
                reason += " The book here is empty."
            raise Decision(name, reason, can_merge=colors_fit, empty=empty)
        if decision == "mine":
            book_id = local_id if local_id is not None else _new_id()
            data = book_bytes(local, local_color, book_id)
            notes_data = _notes_json(local_notes, book_id, name, local_color)
            dav.put(name, data, remote_etag, existed=True)
            dav.put(notes_name, notes_data, notes_etag, existed=remote_notes_data is not None)
            _write_local(book_path, name, read, local, local_notes, local_color, book_id, result)
            state.write(name, data, notes_data)
            result.replaced = "mine"
            return result
        if decision == "theirs":
            book_id = remote_id if remote_id is not None else _new_id()
            data = book_bytes(remote, remote_color, book_id)
            notes_data = _notes_json(remote_notes, book_id, name, remote_color)
            if book_id != remote_id:
                dav.put(name, data, remote_etag, existed=True)
                dav.put(notes_name, notes_data, notes_etag, existed=remote_notes_data is not None)
            with FILE_LOCK:
                _write_atomic(book_path, data)
                _write_local_notes(book_path, remote_notes, book_id, name, remote_color, result)
                result.stamp = file_stamps(book_path)
            state.write(name, data, notes_data)
            result.replaced = "theirs"
            return result
        if decision != "merge" or not colors_fit:
            raise ValueError(f"no such decision: {decision}")

    book_id = remote_id if remote_id is not None else (local_id if local_id is not None else _new_id())
    color = local_color or remote_color
    if decision == "keep":
        base = base_notes = None  # nothing counts as deleted: both copies put together
    merged = merge_entries(base, local, remote)
    if base is not None and decision != "delete":
        kept = {_ident(e) for e in merged}
        deleted = sum(_ident(e) not in kept for e in remote)
        if _many(deleted, len(remote)):
            raise Decision(
                name, f"{deleted} of the {len(remote)} moves of {name} on Google Drive are no longer in the book here. "
                "Syncing deletes them on all your devices. Did you delete them, or is this an older copy of the book?",
                can_merge=False, deletes=deleted)
    merged_notes = merge_notes(base_notes, local_notes, remote_notes)
    data = book_bytes(merged, color, book_id)
    notes_data = _notes_json(merged_notes, book_id, name, color)

    result.sent = _count(remote, merged, remote_notes, merged_notes)
    if result.sent or remote_color != color or remote_id != book_id:
        dav.put(name, data, remote_etag, existed=True)
    if remote_notes_data is None or _notes_of(remote_notes_data, book_id) != merged_notes:
        dav.put(notes_name, notes_data, notes_etag, existed=remote_notes_data is not None)
    result.received = _count(local, merged, local_notes, merged_notes)
    _write_local(book_path, name, read, merged, merged_notes, color, book_id, result)
    state.write(name, data, notes_data)
    return result


# --- when to sync ------------------------------------------------------------

class AutoSync:
    """Tells an app when to sync by itself: shortly after the last change,
    and now and then while changes keep coming (training). The app asks
    every few seconds (due) and reports how each sync ended."""

    QUIET_S = 10  # after the last change
    LONGEST_S = 60  # after the first one, however many follow
    OFFLINE_S = 60  # offline: tried again after this time
    PROBLEM_S = 300  # another problem, e.g. the Drive is full

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._synced: dict[str, tuple] = {}  # book path -> its file_stamps after the last sync
        self._asking: dict[str, tuple] = {}  # a question is open: only a sync by hand, or after the next change
        self._seen: dict[str, tuple] = {}
        self._first: float | None = None  # when the first change not synced yet was seen, and the last one
        self._last = 0.0
        self._not_before = float("-inf")

    def unsynced(self, paths: list[str]) -> list[str]:
        """The books that changed since their last sync (or had none yet)."""
        stamps = {path: file_stamps(path) for path in paths}
        return [p for p, stamp in stamps.items() if stamp[0] is not None and self._synced.get(p) != stamp]

    def to_send(self, paths: list[str]) -> list[str]:
        """The unsynced books, without those waiting for the user's answer."""
        return [p for p in self.unsynced(paths) if self._asking.get(p) != file_stamps(p)]

    def waiting(self, paths: list[str]) -> list[str]:
        """The books whose sync waits for the user's answer."""
        return [p for p in paths if p in self._asking and self._asking[p] == file_stamps(p)]

    def due(self, paths: list[str]) -> list[str]:
        """The books to sync now."""
        books = self.to_send(paths)
        now = self._clock()
        seen = {path: file_stamps(path) for path in books}
        if not books:
            self._first = None
        elif self._first is None:
            self._first = self._last = now
        elif seen != self._seen:
            self._last = now
        self._seen = seen
        if not books or now < self._not_before:
            return []
        return books if now - self._last >= self.QUIET_S or now - self._first >= self.LONGEST_S else []

    def done(self, path: str, stamp: tuple | None) -> None:
        """The book was synced (stamp: SyncResult.stamp)."""
        self._asking.pop(path, None)
        if stamp is None:
            self._synced.pop(path, None)
        else:
            self._synced[path] = stamp
        self._first = None
        self._not_before = float("-inf")

    def asking(self, path: str) -> None:
        """The sync of the book needs the user's decision."""
        self._asking[path] = file_stamps(path)

    def failed(self, offline: bool) -> None:
        self._not_before = self._clock() + (self.OFFLINE_S if offline else self.PROBLEM_S)


# --- the books on Drive, for a device that does not have them yet ------------

@dataclass(frozen=True)
class DriveBook:
    """A book on Google Drive."""
    name: str  # its file name, e.g. "W_Najdorf.bin"
    color: str | None  # "White", "Black", "Both" or None (no marker)
    moves: int
    modified: str  # RFC 3339, UTC; "" if unknown

    @property
    def side(self) -> str | None:
        """The side it is a book for: its color, else what its name says; None: either."""
        if self.color in ("White", "Black"):
            return self.color
        if self.color is None:
            return {"W_": "White", "B_": "Black"}.get(self.name[:2].upper())
        return None


def list_books(dav) -> list[DriveBook]:
    """The books on Drive, the last changed first (dav: a GoogleDrive)."""
    books = []
    for name, modified in dav.names().items():
        if not name.lower().endswith(".bin") or not _is_file_name(name):
            continue
        data, _ = dav.get(name)
        if data is None:
            continue  # deleted this moment
        entries, color, _ = parse_book(data)
        books.append(DriveBook(name, color, len(entries), modified))
    return sorted(books, key=lambda book: book.modified, reverse=True)


def _is_file_name(name: str) -> bool:
    """Whether a book can be saved under this name on this device."""
    bad = '/\\:*?"<>|' if os.name == "nt" else "/\\"
    return not any(c in bad or ord(c) < 32 for c in name) and name.strip(". ") != ""


def open_book(dav, state: SyncState, book_path: str, name: str, replace: bool = False) -> SyncResult:
    """Brings the book `name` on Drive, with its notes, to this device at
    book_path; from then on sync_book keeps the two the same. A copy of the
    same book already there is synced, so no change made here is lost.
    Raises Occupied if another book with moves or notes is there, unless
    `replace` is set: then it is overwritten, with its notes."""
    if not _is_file_name(name):
        raise SyncError(f"{name} can't be saved under this name on this device.")
    data, version = dav.get(name)
    if data is None:
        raise SyncError(f"{name} is no longer on Google Drive.")
    entries, color, book_id = parse_book(data)
    if os.path.exists(book_path):
        with open(book_path, "rb") as f:
            local, local_color, local_id = parse_book(f.read())
        if local_id is not None and local_id == book_id and local_color == color:
            try:
                return sync_book(dav, state, book_path, name)
            except Decision:  # moves are missing here: the user is fetching them
                return sync_book(dav, state, book_path, name, "keep")
        if (local or os.path.exists(notes_path(book_path))) and not replace:
            raise Occupied()
    notes_name = os.path.basename(notes_path(name))
    notes_data, _ = dav.get(notes_name)
    notes = _notes_of(notes_data, book_id) or {}
    if book_id is None:  # not written by a sync: the ID makes it known from now on
        book_id = _new_id()
        data = book_bytes(entries, color, book_id)
        try:
            dav.put(name, data, version, existed=True)
        except _Changed:
            raise SyncError(f"{name} was just changed by another device; try again.") from None
    _write_atomic(book_path, data)
    if notes:
        _write_atomic(notes_path(book_path), _notes_json(notes, book_id, name, color))
    elif os.path.exists(notes_path(book_path)):
        os.unlink(notes_path(book_path))  # of the book that was here
    state.write(name, data, _notes_json(notes, book_id, name, color))
    return SyncResult(name, received=len(entries) + len(notes), replaced="theirs")


def _new_id() -> int:
    return random.SystemRandom().randrange(1, 1 << 32)
