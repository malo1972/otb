"""Problem reports of the desktop app: what the log keeps of a run that
crashed, hung or was killed (real processes), and what the report holds."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import zipfile
from unittest import mock

import chess
from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_core as fmt
import otb_diagnostics as diagnostics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EndOfRunTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-runs-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def run_otb(self, code: str):
        """A process that starts the log as OTB does and then runs code. On
        Linux without a core dump: the computer's crash collection is not for tests."""
        script = textwrap.dedent("""
            import ctypes, os, sys, time
            sys.path.insert(0, sys.argv[1])
            import otb_diagnostics as d
            d.start(sys.argv[2], "test")
            if sys.platform == "linux":
                ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
            def crash_here():
            """) + textwrap.indent(textwrap.dedent(code), "    ") + "\ncrash_here()\n"
        process = subprocess.run([sys.executable, "-c", script, ROOT, self.dir], timeout=30,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return process.returncode

    def log(self):
        with open(os.path.join(self.dir, "otb.log"), encoding="utf-8") as f:
            return f.read()

    def pending(self):
        path = os.path.join(self.dir, "pending")
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_closed_run_leaves_nothing(self):
        self.assertEqual(self.run_otb("d.finish()"), 0)
        self.assertEqual(sorted(os.listdir(self.dir)), ["otb.log", "runs.json"])
        self.run_otb("d.finish()")
        self.assertEqual(self.pending(), "")

    def test_crash_is_offered_with_the_place(self):
        self.assertNotEqual(self.run_otb("import faulthandler; faulthandler._sigsegv()"), 0)
        self.run_otb("d.finish()")
        self.assertIn("crashed", self.pending())
        self.assertIn("crash_here", self.log())
        with open(os.path.join(self.dir, "last.crash"), encoding="utf-8") as f:
            self.assertIn("crash_here", f.read())

    def test_abort_as_by_qt(self):
        self.assertNotEqual(self.run_otb("os.abort()"), 0)
        self.run_otb("d.finish()")
        self.assertIn("crashed", self.pending())
        self.assertIn("crash_here", self.log())

    @unittest.skipUnless(sys.platform == "win32", "minidumps are Windows'")
    def test_minidump(self):
        self.run_otb("import faulthandler; faulthandler._read_null()")
        self.run_otb("d.finish()")
        with open(os.path.join(self.dir, "last.dmp"), "rb") as f:
            self.assertEqual(f.read(4), b"MDMP")

    def test_killed_run_is_only_logged(self):
        """Logging out or switching off is not a problem to ask about."""
        self.run_otb("os._exit(1)")
        self.run_otb("d.finish()")
        self.assertEqual(self.pending(), "")
        self.assertIn("ended without being closed", self.log())

    def test_hang_then_killed(self):
        self.run_otb("d.HANG_S = 1; d.still_running(); time.sleep(2); os._exit(1)")
        self.run_otb("d.finish()")
        self.assertIn("did not react", self.pending())
        self.assertIn("crash_here", self.log())

    def test_hang_that_ended_is_logged(self):
        self.run_otb("d.HANG_S = 1; d.still_running(); time.sleep(2); d.still_running(); d.finish()")
        self.run_otb("d.finish()")
        self.assertEqual(self.pending(), "")
        self.assertIn("did not react for more than", self.log())

    def test_second_window_is_not_taken_for_a_crash(self):
        running = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import otb_diagnostics as d\n"
             "d.start(sys.argv[2], 'test'); print('on', flush=True); sys.stdin.read(); d.finish()", ROOT, self.dir],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            running.stdout.readline()
            self.run_otb("d.finish()")
            self.assertNotIn("ended without", self.log())
        finally:
            running.communicate(timeout=20)
        self.assertEqual(sorted(os.listdir(self.dir)), ["otb.log", "runs.json"])


class ReportTest(unittest.TestCase):
    TOKEN = "1//0abcdefghijklmnopqrstuvwxyz"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-report-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        store = os.path.join(self.dir, "settings.ini")
        settings = QSettings(store, QSettings.Format.IniFormat)
        settings.setValue("google_refresh_token", self.TOKEN)
        settings.setValue("old_password", "hunter2")
        for patch in (mock.patch.object(otb, "_settings", lambda: QSettings(store, QSettings.Format.IniFormat)),
                      mock.patch.object(otb.MainWindow, "_sync_books"),
                      mock.patch.object(otb.MainWindow, "_report_folder", lambda *_: self.dir),
                      mock.patch.object(otb.MainWindow, "_show_report"),
                      mock.patch.object(diagnostics, "_folder", os.path.join(self.dir, "logs"))):
            patch.start()
            self.addCleanup(patch.stop)
        os.mkdir(os.path.join(self.dir, "logs"))
        self.book = os.path.join(self.dir, "W_Test.bin")
        book = fmt.Book.create(self.book, "White")
        board = chess.Board()
        for san in ("e4", "c6", "d4", "d5"):
            move = board.parse_san(san)
            book.add_move(board, move)
            board.push(move)
        book.set_note(board, "my private note")
        self.window = self.open_window()

    def open_window(self):
        window = otb.MainWindow(self.book)
        window._sync_watch.stop()
        self.addCleanup(window.deleteLater)
        return window

    def play(self, *sans):
        for san in sans:
            self.window.play_move(self.window.board.parse_san(san))

    def report(self, books=False, text="the board is wrong"):
        def answer(dialog):
            dialog.edit.setPlainText(text)
            dialog.books.setChecked(books)
            dialog.memory.setChecked(False)
            dialog.accept()
            return QDialog.DialogCode.Accepted

        with mock.patch.object(otb.ReportDialog, "exec", answer), \
                mock.patch.object(diagnostics, "_linux_details", lambda _work: {"journal.txt": "quiet"}):
            self.window.report_problem()
        (path,) = [n for n in os.listdir(self.dir) if n.endswith(".zip")]
        with zipfile.ZipFile(os.path.join(self.dir, path)) as file:
            return {name: file.read(name) for name in file.namelist()}

    def test_report_holds_the_state(self):
        self.play("e4", "c6")
        files = self.report()
        state = json.loads(files["state.json"])
        self.assertEqual(state["line"]["moves"], ["e2e4", "c7c6"])
        self.assertEqual(state["line"]["fen"], self.window.board.fen())
        self.assertTrue(files["screen.png"].startswith(b"\x89PNG"))
        report = files["report.txt"].decode()
        self.assertIn("the board is wrong", report)
        self.assertIn("(nothing found)", report)
        self.assertIn('line "e2e4 c7c6" at ply 2', files["log.txt"].decode())
        self.assertFalse([name for name in files if name.startswith("books/")])

    def test_no_secrets_and_no_notes(self):
        self.play("e4", "c6", "d4", "d5")
        self.assertEqual(self.window.note_edit.toPlainText(), "my private note")
        diagnostics.log(f"refused: {self.TOKEN} and Bearer ya29.abc-def")
        everything = b"".join(content for name, content in self.report().items() if name != "screen.png")
        for secret in (self.TOKEN.encode(), b"ya29", b"hunter2", b"my private note"):
            self.assertNotIn(secret, everything)

    def test_books_if_ticked(self):
        files = self.report(books=True)
        with open(self.book, "rb") as f:
            self.assertEqual(files["books/open/W_Test.bin"], f.read())
        self.assertIn(b"my private note", files["books/open/W_Test.notes.json"])

    def test_the_dialog_s_texts_never_overlap(self):
        with mock.patch.object(diagnostics, "memory_images", lambda: (["core"], 5_000_000)):
            dialog = otb.ReportDialog("It ran into an error.", self.window)
        self.addCleanup(dialog.close)
        dialog.show()
        for size in ((100, 100), (900, 300), (500, 900), (100, 100)):
            dialog.resize(*size)
            for _ in range(3):
                QApplication.processEvents()
            end = 0
            for i in range(dialog.layout().count()):
                widget = dialog.layout().itemAt(i).widget()
                self.assertGreaterEqual(widget.y(), end, size)
                if widget.hasHeightForWidth():
                    self.assertGreaterEqual(widget.height(), widget.heightForWidth(widget.width()), size)
                end = widget.geometry().bottom() + 1
            self.assertLessEqual(end, dialog.height())

    def test_inconsistencies(self):
        self.play("e4")
        self.assertEqual(self.window._inconsistencies(), [])
        self.window.board = chess.Board()
        found = "\n".join(self.window._inconsistencies())
        self.assertIn("The board has", found)
        self.assertIn("The pieces drawn", found)

    def test_training_is_consistent(self):
        self.window._set_mode("TRAIN")
        self.assertEqual(self.window._inconsistencies(), [])
        self.assertIsNotNone(self.window._state_now()["training"])

    def test_training_begins_again_where_it_was_started(self):
        self.play("e4", "c6")
        self.window._set_mode("TRAIN")
        self.play("d4")
        self.assertEqual(self.window.ply, 3)
        self.window._save_session()
        again = self.open_window()
        again._restore_session()
        self.assertEqual((again.mode, again.ply, again._train_start), ("TRAIN", 2, 2))
        self.assertEqual(len(again.game_moves), 2)

    def test_clicks_and_keys_are_logged(self):
        log = otb.InputLog(QApplication.instance())
        self.addCleanup(log.deleteLater)
        self.window.show()
        self.addCleanup(self.window.hide)
        window = self.window.windowHandle()
        log._window_changed(window)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=self.window.board_widget.geometry().center())
        QTest.keyClick(window, Qt.Key.Key_F)
        self.window.note_edit.setFocus()
        with mock.patch.object(QApplication, "focusWidget", lambda: self.window.note_edit):
            QTest.keyClick(window, Qt.Key.Key_Q)
        self.window.menuBar().actions()[1].menu().actions()[0].menu().actions()[0].trigger()
        text = diagnostics.read_log()
        self.assertIn("Menu: Slow", text)
        self.assertIn("Mouse LeftButton down on", text)
        self.assertIn("Shortcut F", text)
        self.assertIn("Key in a text", text)
        self.assertNotIn("'Q'", text)

    def test_error_in_a_slot_is_kept_and_asked_about(self):
        hooks = sys.excepthook, otb.threading.excepthook, sys.unraisablehook
        watch = otb.Watch(QApplication.instance())
        try:
            watch.window = self.window
            with mock.patch.object(self.window, "report_problem") as ask, mock.patch.object(sys, "stderr", None):
                otb.QTimer.singleShot(0, lambda: 1 / 0)
                end = time.monotonic() + 5
                while not ask.called and time.monotonic() < end:
                    QApplication.processEvents()
            ask.assert_called_once()
        finally:
            watch.stop()
            sys.excepthook, otb.threading.excepthook, sys.unraisablehook = hooks
        self.assertIn("ZeroDivisionError", diagnostics.pending())
        self.assertIn("ZeroDivisionError", diagnostics.read_log())


if __name__ == "__main__":
    unittest.main()
