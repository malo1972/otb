"""Save line to book: which moves of a line are missing, adding them at
once, taking them out again; in the desktop's move list the color of new moves, the
right-click entry and the Undo box."""
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMenu, QMessageBox

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_core as fmt
from tests.fixtures import board_after

LINE = "e4 e5 Nf3 Nc6 Bb5"


class WithBook(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-line-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "W_test.bin")
        book = fmt.Book.create(self.path, "White")
        for played, san in (("", "e4"), ("", "e4"), ("e4", "e5")):  # e4 has weight 2
            board = board_after(played)
            book.add_move(board, board.parse_san(san))

    def saved(self):
        """(key, from, to, promotion, weight, learn) of the moves in the file."""
        return sorted((e.key, e.from_square, e.to_square, e.promotion, e.weight, e.learn)
                      for e in fmt.load_book(self.path)[0])


class AddLineTest(WithBook):
    def setUp(self):
        super().setUp()
        self.book = fmt.Book.open(self.path)

    def test_adds_only_what_is_missing(self):
        before = self.saved()
        moves = board_after(LINE).move_stack
        self.assertEqual(list(self.book.missing_moves(moves)), [3, 4, 5])
        added = self.book.add_line(moves)
        self.assertEqual(len(added), 3)
        self.assertEqual(self.book.missing_moves(moves), {})
        after = self.saved()
        self.assertEqual(len(after), 5)
        self.assertLessEqual(set(before), set(after))  # weights unchanged
        self.assertEqual(self.book.add_line(moves), [])
        self.assertEqual(self.saved(), after)

    def test_taken_out_again(self):
        before = self.saved()
        self.book.add_line(board_after(LINE).move_stack)
        self.book.delete(self.book.entries[2:])
        self.assertEqual(self.saved(), before)

    def test_repeated_position_and_castling(self):
        moves = board_after("e4 e5 Nf3 Nf6 Ng1 Ng8 Nf3 Nf6 Bc4 Bc5 O-O").move_stack
        missing = self.book.missing_moves(moves)
        added = self.book.add_line(moves)
        self.assertEqual(len(added), len(set(missing.values())))
        self.assertLess(len(added), len(missing))  # Nf3 Nf6 twice in the line
        self.assertEqual(self.book.missing_moves(moves), {})
        self.assertEqual(fmt.Book.open(self.path).missing_moves(moves), {})

    def test_transpositions_noticed(self):
        self.book.transposition_keys()
        self.book.add_line(board_after("e4 e5 Nf3 Nc6").move_stack)
        self.book.add_line(board_after("Nf3 Nc6 e4 e5").move_stack)
        self.assertEqual(self.book.transposition_keys(), fmt.Book.open(self.path).transposition_keys())
        self.assertTrue(self.book.transposition_keys())

    def test_writing_fails_nothing_kept(self):
        before = self.saved()
        moves = board_after(LINE).move_stack
        with mock.patch.object(fmt, "save_book", side_effect=OSError("full")), self.assertRaises(OSError):
            self.book.add_line(moves)
        self.assertEqual(self.saved(), before)
        self.assertEqual(list(self.book.missing_moves(moves)), [3, 4, 5])


class BridgeTest(WithBook):
    """The Android app's calls."""

    def setUp(self):
        super().setUp()
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "mobile/android/app/src/main/python")
        with mock.patch.object(sys, "path", [folder, *sys.path]):
            self.bridge = importlib.import_module("otb_bridge")
        self.bridge.open_book(self.path)
        self.line = self.uci(LINE)

    @staticmethod
    def uci(line):
        return " ".join(move.uci() for move in board_after(line).move_stack)

    def call(self, name, *args):
        return json.loads(getattr(self.bridge, name)(*args))

    def test_save_and_undo(self):
        before = self.saved()
        self.assertEqual(self.call("missing_moves", self.line), {"plies": [3, 4, 5], "new": [3, 4, 5]})
        self.assertEqual(self.call("save_line", self.line), {"added": 3})
        self.assertEqual(self.call("missing_moves", self.line), {"plies": [], "new": []})
        self.assertEqual(self.call("undo_save_line"), {"undone": True})
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.call("undo_save_line"), {"undone": False})  # once

    def test_no_undo_once_the_book_changed(self):
        self.call("save_line", self.line)
        self.call("add_move", self.line, "a7a6")
        self.assertEqual(self.call("undo_save_line"), {"undone": False})
        self.assertEqual(len(self.saved()), 6)
        self.call("save_line", self.uci(LINE + " a6 Ba4"))
        self.bridge.open_book(self.path)
        self.assertEqual(self.call("undo_save_line"), {"undone": False})

    def test_a_repeated_move_counts_once(self):
        line = self.uci("e4 e5 Nf3 Nf6 Ng1 Ng8 Nf3")
        missing = self.call("missing_moves", line)
        self.assertEqual(missing, {"plies": [3, 4, 5, 6, 7], "new": [3, 4, 5, 6]})
        self.assertEqual(self.call("save_line", line), {"added": len(missing["new"])})


class SaveLineWindowTest(WithBook):
    def setUp(self):
        super().setUp()
        self.w = otb.MainWindow(self.path)
        self.addCleanup(self.w.close)
        self.w.show()
        self.w._load_line(board_after(LINE).move_stack)

    def new_moves(self):
        table = self.w.line_table
        return [ply for ply in range(1, len(self.w.game_moves) + 1)
                if table.item((ply - 1) // 2, (ply - 1) % 2).data(table.NEW_ROLE)]

    def right_click(self, ply, choose="Save line", answer=QMessageBox.StandardButton.Yes):
        """The menu on this move, the question answered; returns the save
        entry's (text, enabled)."""
        found = []

        def chosen(menu, _pos):
            action = next((a for a in menu.actions() if a.text().startswith("Save line")), None)
            found.append(action and (action.text(), action.isEnabled()))
            return action if action and choose and action.isEnabled() else None

        table = self.w.line_table
        item = table.item((ply - 1) // 2, (ply - 1) % 2)
        with mock.patch.object(QMenu, "exec", chosen), \
                mock.patch.object(QMessageBox, "question", return_value=answer) as self.question:
            self.w._on_line_context_menu(table.visualItemRect(item).center())
        return found[0]

    def test_color_means_not_in_the_book(self):
        self.assertEqual(self.new_moves(), [3, 4, 5])
        self.w.goto_ply(0)  # wherever the board is
        self.assertEqual(self.new_moves(), [3, 4, 5])

    def test_current_move_blue_with_the_same_red(self):
        table = self.w.line_table
        cell = table.visualItemRect(table.item(2, 0))  # Bb5: the current move, not in the book
        image = table.viewport().grab(cell).toImage()
        colors = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
        self.assertIn(table.CURRENT_COLOR.name(), colors)
        self.assertIn(table.NEW_COLOR.name(), colors)

    def test_saves_up_to_the_clicked_move_in_view_mode(self):
        self.assertEqual(self.w.mode, "VIEW")
        self.assertEqual(self.right_click(4), ("Save line to book up to here (2 new moves)", True))
        self.assertEqual(len(self.saved()), 4)
        self.assertEqual(self.new_moves(), [5])
        self.assertEqual(self.w.ply, 5)  # the board stays where it was
        self.assertEqual(self.w._undo_note.label.text(), "2 moves saved to W_test")
        self.assertEqual(self.right_click(4), ("Save line to book up to here", False))
        self.assertEqual(self.right_click(5, None), ("Save line to book up to here (1 new move)", True))

    def test_asks_first(self):
        before = self.saved()
        self.right_click(5, answer=QMessageBox.StandardButton.No)
        self.assertEqual(self.question.call_args.args[1:3],
                         ("Saving Line", "Save 3 new moves to book.\n\nAre you sure?"))
        self.assertEqual(self.saved(), before)
        self.assertIsNone(self.w._undo_note)
        self.right_click(3)
        self.assertIn("Save 1 new move to book.", self.question.call_args.args[2])
        self.assertEqual(len(self.saved()), 3)

    def test_undo(self):
        before = self.saved()
        self.right_click(5)
        self.w.goto_ply(1)  # looking around keeps the box
        self.w._undo_note.undo_button.click()
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.new_moves(), [3, 4, 5])
        self.assertIsNone(self.w._undo_note)

    def test_undo_gone_once_the_book_changed(self):
        self.right_click(5)
        self.w._set_mode("BUILD")
        self.assertIsNotNone(self.w._undo_note)
        self.w.play_move(self.w.board.parse_san("a6"))
        self.assertIsNone(self.w._undo_note)

    def test_box_goes_away_by_itself(self):
        with mock.patch.object(otb.UndoNote, "SHOW_MS", 50):
            self.right_click(5)
        QTest.mouseMove(self.w._undo_note)  # the mouse on it doesn't keep it
        QTest.qWait(200)
        self.assertEqual(self.w.findChildren(otb.UndoNote), [])
        self.w.goto_ply(2)
        self.w._set_mode("TRAIN")  # no use of the deleted box

    def test_ok_closes_the_box_and_keeps_the_moves(self):
        self.right_click(5)
        QTest.mouseClick(self.w._undo_note.ok_button, Qt.MouseButton.LeftButton)
        QTest.qWait(50)
        self.assertEqual(self.w.findChildren(otb.UndoNote), [])
        self.assertEqual(len(self.saved()), 5)
        self.w.goto_ply(2)
        self.right_click(5)  # everything is saved: no new box
        self.assertEqual(self.w.findChildren(otb.UndoNote), [])

    def test_not_while_training(self):
        self.w.goto_ply(2)
        self.w._set_mode("TRAIN")
        self.assertIsNone(self.right_click(1))

    def test_writing_fails(self):
        with mock.patch.object(fmt, "save_book", side_effect=OSError("full")), \
                mock.patch.object(QMessageBox, "warning") as warning:
            self.right_click(5)
        warning.assert_called_once()
        self.assertIsNone(self.w._undo_note)
        self.assertEqual(self.new_moves(), [3, 4, 5])


if __name__ == "__main__":
    unittest.main()
