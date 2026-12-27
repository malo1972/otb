"""Copying a FEN or PGN from the score sheet and the Transpositions dialog:
the clipboard, and the box that confirms it and goes away by itself."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import chess
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_core as fmt
from tests.fixtures import board_after


class CopyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-copy-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        path = os.path.join(self.dir, "W_test.bin")
        fmt.Book.create(path, "White")
        self.w = otb.MainWindow(path)
        self.addCleanup(self.w.close)
        self.w.show()
        self.w._load_line(board_after("e4 e5").move_stack)

    @staticmethod
    def choose(text):
        """The context menu, with this entry clicked."""
        return mock.patch.object(QMenu, "exec", lambda menu, _pos: next(
            (action for action in menu.actions() if action.text() == text), None))

    def notes(self, window):
        return window.findChildren(otb.CopiedNote)

    def confirmed(self, window):
        """One box, inside the window, gone after its second."""
        (note,) = self.notes(window)
        self.assertTrue(note.isVisible())
        self.assertTrue(window.rect().contains(note.geometry()))
        QTest.qWait(otb.CopiedNote.SHOW_MS + 200)
        self.assertEqual(self.notes(window), [])

    def test_score_sheet(self):
        table = self.w.line_table
        pos = table.visualItemRect(table.item(0, 1)).center()
        with self.choose("Copy FEN"):
            self.w._on_line_context_menu(pos)
        self.assertEqual(QApplication.clipboard().text(), board_after("e4 e5").fen())
        self.confirmed(self.w)
        with self.choose("Copy PGN"):
            self.w._on_line_context_menu(pos)
        self.assertEqual(QApplication.clipboard().text(), "1. e4 e5 *\n")
        self.confirmed(self.w)

    def test_nothing_chosen_nothing_said(self):
        table = self.w.line_table
        with self.choose("no such entry"):
            self.w._on_line_context_menu(table.visualItemRect(table.item(0, 0)).center())
        self.assertEqual(self.notes(self.w), [])

    def test_transpositions_dialog(self):
        moves = [chess.Move.from_uci("e2e4")]
        dialog = otb.TranspositionsDialog([("1. e4", moves)], False, lambda _moves: None, self.w, moves)
        dialog.show()
        self.addCleanup(dialog.close)
        with self.choose("Copy PGN"):
            dialog._on_context_menu(dialog.list_widget.visualItemRect(dialog.list_widget.item(0)).center())
        self.assertEqual(QApplication.clipboard().text(), "1. e4 *\n")
        self.confirmed(dialog)


if __name__ == "__main__":
    unittest.main()
