"""The desktop app's notes: the note box follows the board, shows and
writes its note in every mode; .otb packages load and export."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import chess
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_core as fmt
from tests.fixtures import board_after


class NotesWindowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-notes-window-")
        self.path = os.path.join(self.dir, "W_test.bin")
        book = fmt.Book.create(self.path, "White")
        board = chess.Board()
        for san in ("e4", "e5", "Nf3"):
            move = board.parse_san(san)
            book.add_move(board, move)
            board.push(move)
        self.w = otb.MainWindow(self.path)
        self.w.show()

    def tearDown(self):
        self.w.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def go(self, line):
        self.w._load_line(board_after(line).move_stack)

    def type_note(self, text):
        self.w.note_edit.setFocus()
        self.w.note_edit.setPlainText(text)

    def test_a_note_written_in_build_mode_is_kept(self):
        self.w._set_mode("BUILD")
        self.go("e4")
        self.type_note("Main line")
        self.go("e4 e5")  # leaving the position writes the note at once
        self.assertEqual(fmt.Book.open(self.path).note(board_after("e4")), "Main line")
        self.assertEqual(self.w.note_edit.toPlainText(), "")
        self.go("e4")
        self.assertEqual(self.w.note_edit.toPlainText(), "Main line")

    def test_written_after_a_pause(self):
        self.w._set_mode("BUILD")
        self.type_note("Start")
        QTest.qWait(otb.NOTE_SAVE_DELAY_MS + 200)
        self.assertEqual(fmt.Book.open(self.path).note(chess.Board()), "Start")

    def test_one_note_in_every_mode(self):
        w = self.w
        for mode in ("VIEW", "BUILD", "TRAIN", "STAR"):
            w._set_mode(mode)
            self.assertTrue(w.note_edit.isVisible())
            self.assertFalse(w.note_edit.isReadOnly())
            QTest.mouseClick(w.note_edit.viewport(), Qt.MouseButton.LeftButton)
            QTest.keyClicks(w.note_edit, mode[0])
            w.note_edit.clearFocus()
        self.assertEqual(sorted(w.note_edit.toPlainText()), sorted("VBTS"))
        w._flush_note()
        self.assertEqual(sorted(fmt.Book.open(self.path).note(chess.Board())), sorted("VBTS"))
        self.assertEqual(len(w.book.moves_at(chess.Board())), 1)

    def test_training_waits_while_a_note_is_written(self):
        w = self.w
        w.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(w))
        w._set_mode("TRAIN")
        w.play_move(chess.Move.from_uci("e2e4"))
        QTest.mouseClick(w.note_edit.viewport(), Qt.MouseButton.LeftButton)
        QTest.keyClicks(w.note_edit, "King's pawn")
        QTest.qWait(1600)  # the tick, then the other side's move would come
        self.assertEqual(w.ply, 1)
        self.assertEqual(w.note_edit.toPlainText(), "King's pawn")
        QTest.keyClick(w.note_edit, Qt.Key.Key_Escape)
        QTest.qWait(500)
        self.assertEqual(w.ply, 2)
        self.assertEqual(fmt.Book.open(self.path).note(board_after("e4")), "King's pawn")

    def test_arrow_keys_edit_the_note_not_the_line(self):
        self.w._set_mode("BUILD")
        self.go("e4 e5")
        self.type_note("ab")
        QTest.keyClick(self.w.note_edit, Qt.Key.Key_Left)
        QTest.keyClick(self.w.note_edit, Qt.Key.Key_Home)
        QTest.keyClicks(self.w.note_edit, "fevts")  # shortcuts of the board and the modes too
        self.assertEqual(self.w.ply, 2)
        self.assertEqual(self.w.mode, "BUILD")
        self.assertEqual(self.w.note_edit.toPlainText(), "fevtsab")

    def test_the_note_has_the_keys_only_after_a_click_into_it(self):
        w, edit = self.w, self.w.note_edit
        w.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(w))

        def press(key):  # as typed: to whatever has the focus
            QTest.keyClicks(QApplication.focusWidget() or w, key)

        self.assertFalse(edit.hasFocus())
        press("b")
        self.assertEqual(w.mode, "BUILD")
        self.assertFalse(edit.hasFocus())
        elsewhere = (w.board_widget, w.move_list.viewport(), w.line_table.viewport(), w.statusBar(),
                     w.opening_label, w.btn_start)
        text = ""
        for widget in elsewhere:
            with self.subTest(widget=type(widget).__name__):
                QTest.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton)
                self.assertTrue(edit.hasFocus())
                press("v")
                text += "v"
                self.assertEqual((w.mode, len(edit.toPlainText())), ("BUILD", len(text)))
                QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
                self.assertFalse(edit.hasFocus())
                press("v")
                self.assertEqual((w.mode, len(edit.toPlainText())), ("VIEW", len(text)))
                press("t")
                self.assertEqual(w.mode, "TRAIN")
                self.assertFalse(edit.hasFocus())
                press("b")
                self.assertEqual(w.mode, "BUILD")
                w.goto_start()

    def test_the_mode_menu_by_key_arrows_and_mouse(self):
        def by_key(menu):
            QTest.keyClick(menu, Qt.Key.Key_B)

        def by_arrows(menu):
            for key in (Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Return):
                QTest.keyClick(menu, key)

        def by_mouse(menu):
            pos = menu.actionGeometry(menu.actions()[3]).center()
            QTest.mouseMove(menu, pos)
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=pos)

        for use, mode in ((by_key, "BUILD"), (by_arrows, "TRAIN"), (by_mouse, "STAR")):
            with self.subTest(mode=mode):
                QTimer.singleShot(50, lambda: use(QApplication.activePopupWidget()))
                self.w._show_mode_menu()
                self.assertEqual(self.w.mode, mode)

    def test_keys_change_the_mode_and_flip_the_board(self):
        self.w.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(self.w))  # shortcuts need that
        for key, mode in (("b", "BUILD"), ("t", "TRAIN"), ("v", "VIEW"), ("S", "STAR"), ("V", "VIEW")):
            QTest.keyClicks(self.w, key)
            self.assertEqual(self.w.mode, mode)
        bottom = self.w.board_widget.orientation
        QTest.keyClicks(self.w, "f")
        self.assertNotEqual(self.w.board_widget.orientation, bottom)

    def test_another_books_notes_warn_and_stay_off(self):
        other = fmt.Book.create(os.path.join(self.dir, "B_other.bin"), "Black")
        other.set_note(chess.Board(), "Not yours")
        shutil.copy(fmt.notes_path(other.path), fmt.notes_path(self.path))
        with mock.patch.object(QMessageBox, "warning") as warning:
            w = otb.MainWindow(self.path)
            QTest.qWait(50)
        warning.assert_called_once()
        self.assertIn("B_other.bin", warning.call_args.args[2])
        self.assertEqual(w.note_edit.toPlainText(), "")
        w.close()

    def test_export_and_load_a_package(self):
        self.w._set_mode("BUILD")
        self.type_note("Start note")
        package = os.path.join(self.dir, "out.otb")
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(package, "")):
            self.w._export_package_dialog()
        folder = os.path.join(self.dir, "books")
        os.mkdir(folder)
        otb._settings().setValue("book_folder", folder)
        try:
            with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(package, "")):
                self.w._load_book_dialog("White")
        finally:
            otb._settings().remove("book_folder")
        self.assertEqual(self.w.book.path, os.path.join(folder, "W_test.bin"))
        self.assertEqual(self.w.book.note(chess.Board()), "Start note")


if __name__ == "__main__":
    unittest.main()
