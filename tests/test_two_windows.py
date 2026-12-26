"""The same book open twice (two OTB windows): a change made in one never
puts an old copy of the book back over what the other one saved."""
import os
import shutil
import tempfile
import unittest

import chess
from PyQt6.QtWidgets import QApplication

import otb
import otb_core as fmt
from tests.fixtures import board_after

_app = QApplication.instance() or QApplication([])


class TwoBooksTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-two-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "W_x.bin")
        book = fmt.Book.create(self.path, "White")
        for line, san in (("", "e4"), ("e4", "e5"), ("e4", "c5"), ("e4 e5", "Nf3")):
            self.add(book, line, san)
        self.a, self.b = fmt.Book.open(self.path), fmt.Book.open(self.path)

    def add(self, book, line, san):
        board = board_after(line)
        book.add_move(board, board.parse_san(san))

    def entry(self, book, line, san):
        board = board_after(line)
        return next((e for e, m in book.moves_at(board) if m == board.parse_san(san)), None)

    def file(self):
        return fmt.Book.open(self.path)

    def test_own_changes_are_not_outside_changes(self):
        self.add(self.a, "", "d4")
        self.a.set_note(board_after("e4"), "note")
        self.a.set_weight(self.entry(self.a, "", "e4"), 7)
        self.a.set_starred(self.entry(self.a, "", "e4"), True)
        self.assertFalse(self.a.changed_outside())
        self.assertTrue(self.b.changed_outside())

    def test_every_change_keeps_the_other_windows_move(self):
        e4, c5 = (self.entry(self.b, *x) for x in (("", "e4"), ("e4", "c5")))
        board = board_after("")
        changes = {
            "move": lambda: self.add(self.b, "", "c4"),
            "weight": lambda: self.b.set_weight(e4, 9),
            "star": lambda: self.b.set_starred(e4, True),
            "training": lambda: self.b.record_training(board, board.parse_san("e4"), "right"),
            "color": lambda: self.b.set_color("Both"),
            "note": lambda: self.b.set_note(board_after("e4"), "from b"),
            "reset": lambda: self.b.reset_mastery(),
            "delete": lambda: self.b.delete([c5]),
        }
        for number, (name, change) in enumerate(changes.items()):
            with self.subTest(name):
                san = ("a3", "b3", "g3", "h3", "f4", "Nc3", "a4", "h4")[number]
                self.add(self.a, "", san)
                change()
                self.assertIsNotNone(self.entry(self.file(), "", san))
        after = self.file()
        self.assertEqual((self.entry(after, "", "e4").weight, after.color), (9, "Both"))
        self.assertTrue(after.is_starred(self.entry(after, "", "e4")))
        self.assertIsNone(self.entry(after, "e4", "c5"))
        self.assertEqual(after.note(board_after("e4")), "from b")

    def test_a_move_deleted_there_does_not_come_back(self):
        c5 = self.entry(self.b, "e4", "c5")
        self.a.delete([self.entry(self.a, "e4", "c5")])
        self.b.set_weight(c5, 5)
        self.assertIsNone(self.entry(self.file(), "e4", "c5"))

    def test_notes_of_both(self):
        self.a.set_note(board_after("e4"), "from a")
        self.b.set_note(board_after("e4 e5"), "from b")
        self.assertEqual(len(self.file().notes), 2)

    def test_entries_stay_the_same_objects(self):
        e4 = self.entry(self.b, "", "e4")
        self.a.set_weight(self.entry(self.a, "", "e4"), 5)
        self.assertTrue(self.b.take_outside_changes())
        self.assertIs(self.entry(self.b, "", "e4"), e4)
        self.assertEqual(e4.weight, 5)

    def test_the_window_shows_the_other_ones_change(self):
        window = otb.MainWindow(self.path)
        self.addCleanup(window.close)
        self.add(self.a, "", "d4")
        self.a.set_note(chess.Board(), "from the other window")
        window._watch_book()
        labels = [window.move_list.item(i).text() for i in range(window.move_list.count())]
        self.assertIn("d4 (1)", labels)
        self.assertEqual(window.note_edit.toPlainText(), "from the other window")
