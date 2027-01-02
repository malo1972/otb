"""Help > Check for Update: comparing versions, reading GitHub's and the Snap
Store's answers, the checked download, and the window's questions."""
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
from unittest import mock

from PyQt6.QtWidgets import QMessageBox

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_update as update

SETUP = b"the installer" * 100_000
SHA = hashlib.sha256(SETUP).hexdigest()
URL = f"{update.REPO_URL}/releases/download/v9.10/OTB-Setup.exe"
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


class Answer(io.BytesIO):
    def __init__(self, body: bytes):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body))}


def github(version="v9.10", digest=f"sha256:{SHA}", url=URL):
    return {"tag_name": version, "assets": [{"name": "OTB-Setup.exe", "browser_download_url": url, "digest": digest}]}


def answering(value):
    return mock.patch.object(update, "_open", lambda *args: Answer(json.dumps(value).encode()))


class LookTest(unittest.TestCase):
    def test_versions(self):
        for version, current, newer in (("1.9", "1.8", True), ("1.10", "1.9", True), ("1.8.1", "1.8", True),
                                        ("2.0", "1.99", True), ("1.8", "1.8", False), ("1.8.0", "1.8", False),
                                        ("1.7.1", "1.8", False), ("1.9", "1.10", False)):
            self.assertEqual(update.is_newer(version, current), newer, (version, current))
        for odd in ("", "1.9-beta", "nightly"):
            self.assertRaises(update.UpdateError, update.is_newer, odd, "1.8")
        update.is_newer("1.0", otb.APP_VERSION)

    def test_github(self):
        with answering(github()):
            found = update.latest_release()
        self.assertEqual((found.version, found.installer, found.sha256), ("9.10", URL, SHA))
        for odd in (github(digest=None), github(url="https://example.com/OTB-Setup.exe"), {"tag_name": "v9.10"}):
            with answering(odd):  # nothing to run that can't be checked
                self.assertEqual(update.latest_release().installer, "")

    def test_snap_store_counts_stable_only(self):
        def entry(risk, version):
            return {"channel": {"track": "latest", "risk": risk}, "version": version}
        with answering({"channel-map": [entry("edge", "9.9"), entry("stable", "1.8")]}):
            self.assertEqual(update.latest_snap().version, "1.8")
        with answering({"channel-map": []}):
            self.assertRaises(update.UpdateError, update.latest_snap)

    def test_no_answer(self):
        for error in (urllib.error.URLError("no host"), TimeoutError(),
                      urllib.error.HTTPError("", 403, "", {}, io.BytesIO())):
            with mock.patch.object(update, "_open", side_effect=error):
                self.assertRaises(update.UpdateError, update.latest_release)
        with mock.patch.object(update, "_open", lambda *args: Answer(b"<html>")):
            self.assertRaises(update.UpdateError, update.latest_release)


class InTemp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="otb-update-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.folder = os.path.join(folder, "update")
        patch = mock.patch.object(update, "_folder", lambda: self.folder)
        patch.start()
        self.addCleanup(patch.stop)


class DownloadTest(InTemp):
    def download(self, body=SETUP, **kwargs):
        with mock.patch.object(update, "_open", lambda *args: Answer(body)):
            return update.download_installer(update.Release("9.10", "", URL, SHA), **kwargs)

    def test_whole(self):
        percents = []
        path = self.download(progress=percents.append)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), SETUP)
        self.assertEqual(percents[-1], 100)

    def test_damaged_or_cancelled_leaves_nothing(self):
        self.assertRaises(update.UpdateError, self.download, SETUP[:-1])
        self.assertFalse(os.path.exists(self.folder))
        self.assertRaises(update.Cancelled, self.download, cancelled=lambda: True)
        self.assertFalse(os.path.exists(self.folder))

    def test_installer_gets_a_clean_environment(self):
        with mock.patch.dict(os.environ, {"_PYI_ARCHIVE_FILE": "x"}), \
                mock.patch.object(update.subprocess, "Popen") as popen:
            update.run_installer("OTB-Setup.exe")
        self.assertIn("/SILENT", popen.call_args.args[0])
        self.assertNotIn("_PYI_ARCHIVE_FILE", popen.call_args.kwargs["env"])


class WindowTest(InTemp):
    def setUp(self):
        super().setUp()
        self.window = otb.MainWindow(os.path.join(os.path.dirname(self.folder), "W_test.bin"))
        self.addCleanup(self.window.close)

    def check(self, version="v9.10", reply=YES, snap=False, installed=False, body=SETUP):
        """What the user saw: {"question", "info", "warning", "url"}"""
        seen = {}

        def box(kind, answer):
            return lambda parent, title, text, *rest: (seen.__setitem__(kind, text), answer)[1]

        def opened(url, *args):
            if url == update.GITHUB_LATEST:
                return Answer(json.dumps(github(version)).encode())
            if url == update.SNAP_LATEST:
                return Answer(json.dumps({"channel-map": [
                    {"channel": {"track": "latest", "risk": "stable"}, "version": version[1:]}]}).encode())
            return Answer(body)

        with mock.patch.object(update, "_open", opened), \
                mock.patch.object(update, "has_installer", lambda: installed), \
                mock.patch.object(otb.diagnostics, "in_snap", lambda: snap), \
                mock.patch.object(QMessageBox, "question", box("question", reply)), \
                mock.patch.object(QMessageBox, "information", box("info", None)), \
                mock.patch.object(QMessageBox, "warning", box("warning", None)), \
                mock.patch.object(QMessageBox, "exec", lambda b: seen.__setitem__("steps", b.informativeText())), \
                mock.patch.object(otb.QApplication, "quit", lambda: seen.__setitem__("quit", True)), \
                mock.patch.object(otb.QDesktopServices, "openUrl",
                                  lambda url: seen.__setitem__("url", url.toString())):
            self.window.check_for_update()
        return seen

    def test_latest_already(self):
        seen = self.check(f"v{otb.APP_VERSION}", installed=True)
        self.assertEqual(list(seen), ["info"])

    def test_no(self):
        seen = self.check(reply=NO, installed=True)
        self.assertEqual(list(seen), ["question"])
        self.assertIn("9.10", seen["question"])
        self.assertEqual(self.window.update_installer, "")

    def test_windows_downloads_and_closes(self):
        seen = self.check(installed=True)
        self.assertTrue(seen["quit"])
        self.assertTrue(os.path.exists(self.window.update_installer))

    def test_windows_damaged_download_runs_nothing(self):
        seen = self.check(installed=True, body=b"x")
        self.assertIn("damaged", seen["warning"])
        self.assertNotIn("quit", seen)
        self.assertEqual(self.window.update_installer, "")

    def test_snap_opens_the_store(self):
        seen = self.check(snap=True)
        self.assertEqual(seen["url"], "snap://opening-tree-builder")
        self.assertIn("snap refresh opening-tree-builder", seen["steps"])

    def test_source_opens_the_page(self):
        self.assertEqual(self.check()["url"], f"{update.REPO_URL}/releases/latest")


if __name__ == "__main__":
    unittest.main()
