"""The desktop board: moving a piece by two clicks and by dragging, also a
piece that is selected already."""
import os
import shutil
import tempfile
import unittest

import chess
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_core as fmt


class BoardMouseTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-board-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        path = os.path.join(self.dir, "W_test.bin")
        fmt.Book.create(path, "White")
        self.w = otb.MainWindow(path)
        self.addCleanup(self.w.close)
        self.w.show()
        self.board = self.w.board_widget
        self.at = {}
        for x in range(4, self.board.width(), 8):
            for y in range(4, self.board.height(), 8):
                square = self.board._square_at(QPoint(x, y))
                if square is not None:
                    self.at.setdefault(square, []).append(QPoint(x, y))

    def point(self, name):
        points = self.at[chess.parse_square(name)]
        return points[len(points) // 2]

    def click(self, name):
        QTest.mouseClick(self.board, Qt.MouseButton.LeftButton, pos=self.point(name))

    def drag(self, start, end):
        QTest.mousePress(self.board, Qt.MouseButton.LeftButton, pos=self.point(start))
        QTest.mouseMove(self.board, self.point(end))
        self.assertTrue(self.board.dragging)
        QTest.mouseRelease(self.board, Qt.MouseButton.LeftButton, pos=self.point(end))
        self.assertFalse(self.board.dragging)

    def line(self):
        return [move.uci() for move in self.w.game_moves]

    def test_two_clicks(self):
        self.click("e2")
        self.click("e4")
        self.assertEqual(self.line(), ["e2e4"])

    def test_drag(self):
        self.drag("e2", "e4")
        self.assertEqual(self.line(), ["e2e4"])

    def test_drag_the_selected_piece(self):
        self.click("e2")
        self.assertEqual(self.board.selected, chess.E2)
        self.drag("e2", "e4")
        self.assertEqual(self.line(), ["e2e4"])
        self.assertIsNone(self.board.selected)

    def test_a_second_click_deselects(self):
        self.click("e2")
        self.click("e2")
        self.assertIsNone(self.board.selected)
        self.click("e4")
        self.assertEqual(self.line(), [])

    def test_after_a_drag_to_a_wrong_square_the_piece_can_be_dragged_again(self):
        self.click("e2")
        self.drag("e2", "e5")
        self.assertEqual((self.line(), self.board.selected), ([], chess.E2))
        self.drag("e2", "e4")
        self.assertEqual(self.line(), ["e2e4"])


if __name__ == "__main__":
    unittest.main()
