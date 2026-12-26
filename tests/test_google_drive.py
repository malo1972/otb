"""The Google side of the sync (core/otb_sync.py) against a fake Google
server on this machine: the device sign-in, the access token, and the
Drive calls on the hidden app folder (list, download, create, update),
including a file that changed meanwhile and a withdrawn access."""
import os
import tempfile
import base64
import hashlib
import http.server
import json
import threading
import unittest
import urllib.parse
import urllib.request

import otb_sync as sync


class FakeGoogle(http.server.BaseHTTPRequestHandler):
    """Just enough of Google's OAuth and Drive v3 endpoints."""

    state: dict = {}

    def log_message(self, *args):
        pass

    def _send(self, status, body=b"", content_type="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def _authorized(self):
        if self.headers.get("Authorization") != f"Bearer {self.state['access']}":
            self._send(401, {"error": {"code": 401}})
            return False
        return True

    def do_POST(self):
        path = urllib.parse.urlparse(self.path)
        if path.path == "/device/code":
            form = urllib.parse.parse_qs(self._body().decode())
            assert form["scope"] == [sync.DRIVE_SCOPE]
            return self._send(200, {"device_code": "dev-1", "user_code": "ABCD-EFGH",
                                    "verification_url": "https://www.google.com/device",
                                    "interval": 5, "expires_in": 1800})
        if path.path == "/token":
            form = urllib.parse.parse_qs(self._body().decode())
            if form["grant_type"] == ["authorization_code"]:
                assert form["code"] == ["auth-1"] and form["client_id"] == ["desktop-client"]
                verifier = form["code_verifier"][0].encode()
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).decode().rstrip("=")
                if challenge != self.state["challenge"]:
                    return self._send(400, {"error": "invalid_grant"})
                return self._send(200, {"access_token": self.state["access"], "refresh_token": self.state["refresh"]})
            if form["grant_type"] == ["refresh_token"]:
                if form["refresh_token"] != [self.state["refresh"]]:
                    return self._send(400, {"error": "invalid_grant"})
                self.state["tokens"] += 1
                return self._send(200, {"access_token": self.state["access"], "expires_in": 3600})
            self.state["polls"] += 1
            if self.state["polls"] < 2:
                return self._send(428, {"error": "authorization_pending"})
            return self._send(200, {"access_token": self.state["access"], "refresh_token": self.state["refresh"]})
        if path.path == "/revoke":
            self.state["revoked"] = True
            return self._send(200, {})
        if path.path == "/upload/files" and self._authorized():
            body = self._body()
            boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
            parts = body.split(b"--" + boundary)
            metadata = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n"))
            content = parts[2].split(b"\r\n\r\n", 1)[1][:-2]
            assert metadata["parents"] == ["appDataFolder"]
            file_id = f"id{len(self.state['files']) + 1}"
            self.state["files"][file_id] = {"name": metadata["name"], "data": content, "version": 1}
            return self._send(200, {"id": file_id, "version": "1"})
        return None

    def do_PATCH(self):
        path = urllib.parse.urlparse(self.path)
        if path.path.startswith("/upload/files/") and self._authorized():
            f = self.state["files"][path.path.rsplit("/", 1)[1]]
            f["data"] = self._body()
            f["version"] += 1
            return self._send(200, {"id": path.path.rsplit("/", 1)[1], "version": str(f["version"])})
        return None

    def do_GET(self):
        path = urllib.parse.urlparse(self.path)
        if not self._authorized():
            return None
        if path.path == "/files":
            query = urllib.parse.parse_qs(path.query)
            assert query["spaces"] == ["appDataFolder"]
            return self._send(200, {"files": [{"id": i, "name": f["name"], "version": str(f["version"]),
                                               "modifiedTime": "2026-12-26T10:00:00.000Z"}
                                              for i, f in self.state["files"].items()]})
        if path.path.startswith("/files/"):
            f = self.state["files"].get(path.path.rsplit("/", 1)[1])
            if f is None:
                return self._send(404, {})
            return self._send(200, f["data"], "application/octet-stream")
        return self._send(404, {})


class GoogleTestCase(unittest.TestCase):
    def setUp(self):
        FakeGoogle.state = {"access": "acc-1", "refresh": "ref-1", "files": {}, "polls": 0, "tokens": 0}
        server = http.server.HTTPServer(("127.0.0.1", 0), FakeGoogle)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        saved = {name: getattr(sync, name) for name in
                 ("_DEVICE_URL", "_TOKEN_URL", "_REVOKE_URL", "_FILES_URL", "_UPLOAD_URL", "CLIENTS")}
        for name, value in saved.items():
            self.addCleanup(setattr, sync, name, value)
        sync._DEVICE_URL, sync._TOKEN_URL, sync._REVOKE_URL = f"{base}/device/code", f"{base}/token", f"{base}/revoke"
        sync._FILES_URL, sync._UPLOAD_URL = f"{base}/files", f"{base}/upload/files"
        sync.CLIENTS = {"desktop": ("desktop-client", "secret"), "device": ("device-client", "secret")}
        self.state = FakeGoogle.state


class SignInTest(GoogleTestCase):
    def test_device_flow(self):
        code = sync.start_sign_in()
        self.assertEqual((code.user_code, code.interval), ("ABCD-EFGH", 5))
        self.assertIsNone(sync.poll_sign_in(code.device_code))  # not yet allowed
        self.assertEqual(sync.poll_sign_in(code.device_code), "ref-1")

    def test_browser(self):
        def browser(url):  # the user allows access; Google sends the browser back
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            self.assertEqual((query["scope"], query["client_id"]), ([sync.DRIVE_SCOPE], ["desktop-client"]))
            self.state["challenge"] = query["code_challenge"][0]
            back = query["redirect_uri"][0] + "/?" + urllib.parse.urlencode({"state": query["state"][0],
                                                                              "code": "auth-1"})
            threading.Thread(target=lambda: pages.append(urllib.request.urlopen(back).read())).start()

        pages = []
        self.assertEqual(sync.browser_sign_in(browser), "ref-1")
        self.assertIn(b"OTB is signed in", pages[0])

    def test_browser_refused(self):
        def browser(url):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            back = query["redirect_uri"][0] + "/?" + urllib.parse.urlencode({"state": query["state"][0],
                                                                              "error": "access_denied"})
            threading.Thread(target=lambda: urllib.request.urlopen(back).read()).start()

        with self.assertRaises(sync.SyncError) as failed:
            sync.browser_sign_in(browser)
        self.assertIn("not allowed", str(failed.exception))

    def test_browser_cancelled(self):
        with self.assertRaises(sync.SyncError):
            sync.browser_sign_in(lambda url: None, cancelled=lambda: True)

    def test_sign_out(self):
        sync.sign_out("ref-1")
        self.assertTrue(self.state["revoked"])

    def test_secrets_come_from_a_file_outside_the_source(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(sync._read_secrets([folder]), {})
            with open(os.path.join(folder, sync.SECRETS_FILE), "w", encoding="utf-8") as f:
                f.write('{"desktop": "from the file"}')
            self.assertEqual(sync._read_secrets(["/nowhere", folder]), {"desktop": "from the file"})

    def test_without_the_secret_the_sign_in_explains(self):
        sync.CLIENTS = {"desktop": ("desktop-client", ""), "device": ("", "")}
        with self.assertRaisesRegex(sync.SyncError, "no Google Drive access"):
            sync._client("desktop")

    def test_no_client_set_up(self):
        sync.CLIENTS = {"desktop": ("", ""), "device": ("", "")}
        with self.assertRaises(sync.SyncError):
            sync.start_sign_in()


class DriveTest(GoogleTestCase):
    def test_create_read_update(self):
        drive = sync.GoogleDrive("ref-1")
        drive.check()
        self.assertEqual(drive.get("W_e4.bin"), (None, None))
        drive.put("W_e4.bin", b"\x00\x01book", None, existed=False)
        data, version = sync.GoogleDrive("ref-1").get("W_e4.bin")
        self.assertEqual((data, version), (b"\x00\x01book", "1"))
        drive.put("W_e4.bin", b"changed", version, existed=True)
        self.assertEqual(sync.GoogleDrive("ref-1").get("W_e4.bin"), (b"changed", "2"))
        self.assertEqual(self.state["tokens"], 3)  # one access token per GoogleDrive (per sync), not per call

    def test_changed_meanwhile(self):
        drive = sync.GoogleDrive("ref-1")
        drive.put("W_e4.bin", b"one", None, existed=False)
        _, version = drive.get("W_e4.bin")
        sync.GoogleDrive("ref-1").put("W_e4.bin", b"other device", version, existed=True)
        with self.assertRaises(sync._Changed):
            drive.put("W_e4.bin", b"mine", version, existed=True)
        with self.assertRaises(sync._Changed):
            drive.put("W_e4.bin", b"mine", None, existed=False)  # created by another device

    def test_ready_access_token(self):  # Android: from Play Services
        drive = sync.GoogleDrive(access_token="acc-1")
        drive.put("W_e4.bin", b"one", None, existed=False)
        self.assertEqual(drive.get("W_e4.bin"), (b"one", "1"))
        self.assertEqual(self.state["tokens"], 0)
        with self.assertRaises(sync.NotSignedIn):
            sync.GoogleDrive(access_token="expired").check()

    def test_access_withdrawn(self):
        with self.assertRaises(sync.NotSignedIn):
            sync.GoogleDrive("someone else's").check()
        with self.assertRaises(sync.NotSignedIn):
            sync.GoogleDrive("")

    def test_a_whole_sync(self):
        import os
        import shutil
        import tempfile

        import chess

        import otb_core as fmt
        folder = tempfile.mkdtemp(prefix="otb-drive-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "W_e4.bin")
        book = fmt.Book.create(path, "White")
        board = chess.Board()
        book.add_move(board, board.parse_san("e4"))
        state = sync.SyncState(os.path.join(folder, "state"))
        self.assertTrue(sync.sync_book(sync.GoogleDrive("ref-1"), state, path, "W_e4.bin").created)
        self.assertEqual([(b.name, b.moves, b.modified) for b in sync.list_books(sync.GoogleDrive("ref-1"))],
                         [("W_e4.bin", len(book.entries), "2026-12-26T10:00:00.000Z")])
        self.assertEqual(sync.sync_book(sync.GoogleDrive("ref-1"), state, path, "W_e4.bin").describe(),
                         "W_e4.bin: up to date")
        self.assertEqual(sorted(f["name"] for f in self.state["files"].values()),
                         ["W_e4.bin", "W_e4.notes.json"])
