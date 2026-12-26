"""Open from Google Drive in the desktop app (File menu): MainWindow with an
in-memory Drive; dialogs are answered by the test."""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import otb
import otb_core as fmt
import otb_sync as sync
from tests.fixtures import board_after
from tests.test_sync import Device, FakeServer

_app = QApplication.instance() or QApplication([])
Yes, No = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


class OpenFromDriveWindowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-drive-window-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.server = FakeServer()
        for name, color, line in (("W_a.bin", "White", "e4 e5"), ("B_b.bin", "Black", "d4 d5")):
            pc = Device(self.dir, name, self.server, name)
            pc.create(line, color=color)
            pc.sync()
        otb._settings().clear()
        self.addCleanup(otb._settings().clear)
        otb._settings().setValue("google_refresh_token", "token")
        self.folder = os.path.join(self.dir, "new")
        os.makedirs(self.folder)
        empty = os.path.join(self.folder, "book.bin")
        fmt.Book.create(empty, "White")
        otb._settings().setValue("white_book", empty)
        otb._settings().setValue("book_folder", self.folder)
        for patch in (mock.patch.object(otb, "GoogleDrive", lambda token: self.server),
                      mock.patch.object(otb.MainWindow, "_sync_state_dir",
                                        staticmethod(lambda: os.path.join(self.dir, "state")))):
            patch.start()
            self.addCleanup(patch.stop)
        self.window = otb.MainWindow(None)
        self.addCleanup(self.window.close)
        self.settle()

    def settle(self):
        """Until the sync at the start, or after opening, is over."""
        end = time.monotonic() + 10
        _app.processEvents()
        while self.window._sync_state in (None, "syncing") and time.monotonic() < end:
            _app.processEvents()
            time.sleep(0.005)

    def choose(self, *names):
        """The user picks these books, one list after the other, then cancels."""
        names = list(names)
        self.lists = []

        def answer(dialog):
            self.lists.append([b.name for b in dialog.books])
            if not names:
                return QDialog.DialogCode.Rejected
            dialog.list.setCurrentRow(self.lists[-1].index(names.pop(0)))
            return QDialog.DialogCode.Accepted

        with mock.patch.object(otb.DriveBooksDialog, "exec", answer):
            self.window._open_from_drive()
        self.settle()

    def test_the_empty_start_book_stays_off_drive(self):
        self.assertNotIn("book.bin", self.server.files)

    def test_both_books(self):
        self.choose("W_a.bin", "B_b.bin")
        self.assertEqual(len(self.lists), 2)  # White, then the list again for Black
        self.assertEqual(self.window.book_side, "Black")
        self.assertEqual(self.window._book_slot("White"), os.path.join(self.folder, "W_a.bin"))
        self.assertEqual(self.window._book_slot("Black"), os.path.join(self.folder, "B_b.bin"))
        self.assertEqual(self.window._sync_state, "synced")

    def test_an_open_book_keeps_its_changes(self):
        self.choose("W_a.bin")
        board = board_after("")
        self.window.book.add_move(board, board.parse_san("c4"))
        self.choose("W_a.bin")
        self.assertEqual(len(self.window.book.entries), 3)

    def test_another_book_in_the_way(self):
        path = os.path.join(self.folder, "W_a.bin")
        other = fmt.Book.create(path, "White")
        board = board_after("")
        other.add_move(board, board.parse_san("Nf3"))
        with mock.patch.object(QMessageBox, "question", return_value=No):
            self.choose("W_a.bin")
        self.assertEqual(len(fmt.Book.open(path).entries), 1)
        with mock.patch.object(QMessageBox, "question", return_value=Yes):
            self.choose("W_a.bin")
        self.assertEqual(len(fmt.Book.open(path).entries), 2)

    def test_offline_is_told(self):
        with mock.patch.object(self.server, "names", side_effect=sync.Offline("no connection")), \
                mock.patch.object(QMessageBox, "warning") as warning:
            self.choose()
        self.assertIn("no connection", warning.call_args.args)

    def test_signing_in_on_a_new_computer_offers_the_books(self):
        otb._settings().setValue("google_refresh_token", "")

        def signs_in():
            otb._settings().setValue("google_refresh_token", "token")
            return True

        with mock.patch.object(self.window, "_google_drive_dialog", signs_in), \
                mock.patch.object(self.window, "_open_from_drive") as offered:
            self.window._google_drive_settings()
        offered.assert_called_once_with(offered=True)


if __name__ == "__main__":
    unittest.main()
