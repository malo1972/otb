"""The desktop app's engine and evaluation fields in the status bar, with a
stand-in for Stockfish that says what the test tells it to."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import chess
from PyQt6.QtCore import QObject, QPoint, Qt, pyqtSignal
from PyQt6.QtTest import QTest

import tests.adapters  # noqa: F401  (the QApplication)
import otb
import otb_core as fmt

otb_engine_worker = otb.EngineWorker  # the real one: the tests put a stand-in there


class FakeWorker(QObject):
    moves_found = pyqtSignal(object, object)
    evaluation_updated = pyqtSignal(object, str)
    error = pyqtSignal(str)

    def __init__(self, _path):
        super().__init__()
        self.board = None
        self.lines = self.seconds = None
        self.starts = 0

    def start(self, board):
        self.board = board.copy()
        self.starts += 1

    def stop(self):
        pass

    quit_engine = stop

    def say(self, san, text, board=None):
        board = board or self.board
        self.evaluation_updated.emit(board, text)
        self.moves_found.emit(board, [(board.parse_san(san), 0.1)])


class EngineWindowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-engine-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        for patch in (mock.patch.object(otb, "EngineWorker", FakeWorker),
                      mock.patch.object(otb.MainWindow, "_engine_path", staticmethod(lambda: "stockfish"))):
            patch.start()
            self.addCleanup(patch.stop)
        path = os.path.join(self.dir, "W_test.bin")
        fmt.Book.create(path, "White")
        self.w = otb.MainWindow(path)
        self.addCleanup(self.w.close)
        self.w.show()

    def click(self, widget):
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)

    def line(self):
        return [move.uci() for move in self.w.game_moves]

    def test_the_engine_field_switches_the_evaluation_plays(self):
        w = self.w
        self.assertFalse(w.eval_field.isVisible())
        self.click(w.engine_toggle)
        self.assertTrue(w.engine_active)
        w.engine_worker.say("e4", "+0.35 (18)")
        self.assertTrue(w.eval_field.isVisible())
        self.click(w.eval_field)
        self.assertEqual(self.line(), ["e2e4"])
        self.assertTrue(w.engine_active)
        self.assertEqual(w.engine_worker.board, w.board)  # it goes on with the new position
        self.assertEqual(w.book.moves_at(chess.Board()), [])  # view mode saves nothing
        self.click(w.eval_field)  # nothing known yet
        self.assertEqual(self.line(), ["e2e4"])
        w.engine_worker.say("c5", "+0.30 (12)")
        self.click(w.engine_toggle)
        self.assertFalse(w.engine_active)
        self.assertFalse(w.eval_field.isVisible())
        self.assertEqual(self.line(), ["e2e4"])

    def test_the_better_the_move_the_thicker_its_arrow(self):
        w = self.w
        self.click(w.engine_toggle)
        e4, d4, a4 = (w.board.parse_san(san) for san in ("e4", "d4", "a4"))
        w.engine_worker.moves_found.emit(w.board.copy(), [(e4, 0.1), (d4, 0.0), (a4, -0.5)])
        self.assertEqual(w.board_widget.engine_arrows,
                         [(chess.E2, chess.E4, 1.0), (chess.D2, chess.D4, 0.75), (chess.A2, chess.A4, 0.15)])
        self.click(w.eval_field)  # plays the best one
        self.assertEqual(self.line(), ["e2e4"])
        self.assertEqual(w.board_widget.engine_arrows, [])

    def test_no_engine_lines_no_arrow(self):
        w = self.w
        w.engine_lines = 0
        self.click(w.engine_toggle)
        self.assertEqual(w.engine_worker.lines, 1)  # the evaluation needs one
        w.engine_worker.say("e4", "+0.35 (18)")
        self.assertEqual(w.board_widget.engine_arrows, [])
        self.assertEqual(w.eval_field.text(), "+0.35 (18)")
        self.click(w.eval_field)  # still plays the best move
        self.assertEqual(self.line(), ["e2e4"])

    def test_winning_chances(self):
        """As Lichess: the same for a piece up or a mate near the end of the scale."""
        score = otb.chess.engine
        self.assertEqual(otb.winning_chances(score.Cp(0)), 0)
        self.assertAlmostEqual(otb.winning_chances(score.Cp(100)), 0.182, 3)
        self.assertEqual(otb.winning_chances(score.Cp(5000)), otb.winning_chances(score.Cp(1000)))
        self.assertGreater(otb.winning_chances(score.Mate(1)), otb.winning_chances(score.Mate(9)))
        self.assertGreater(otb.winning_chances(score.Mate(30)), otb.winning_chances(score.Cp(900)))
        self.assertLess(otb.winning_chances(score.Mate(0)), -0.95)  # mated

    def test_a_move_that_moved_up_counts_once(self):
        e4, d4, c4 = (chess.Board().parse_san(san) for san in ("e4", "d4", "c4"))
        # the new depth's first choice is the last depth's second
        ranked = otb_engine_worker._ranked({1: (d4, 0.2), 2: (d4, 0.1), 3: (c4, 0.0)})
        self.assertEqual(ranked, [(d4, 0.2), (c4, 0.0)])
        self.assertEqual(otb_engine_worker._ranked({2: (d4, 0.1), 1: (e4, 0.2)}), [(e4, 0.2), (d4, 0.1)])

    def test_the_engine_menu(self):
        w = self.w
        self.assertEqual([a.text() for a in w.menuBar().actions()], ["File", "View", "Search", "Engine", "Help"])
        menu = w.menuBar().actions()[3].menu()
        lines, seconds = (action.defaultWidget().slider for action in menu.actions())
        before = w.engine_lines, w.engine_seconds
        self.addCleanup(lambda: (w._set_engine_lines(before[0]), w._set_engine_seconds(before[1])))
        self.assertEqual(before, (1, 4))
        lines.setValue(3)  # engine off: only kept
        self.click(w.engine_toggle)
        worker = w.engine_worker
        self.assertEqual((worker.lines, worker.seconds), (3, 4))
        starts = worker.starts
        seconds.setValue(5)  # the position is searched anew
        self.assertEqual((worker.lines, worker.seconds, worker.starts), (3, 12, starts + 1))
        again = otb.MainWindow(w.book.path)
        self.addCleanup(again.close)
        self.assertEqual((again.engine_lines, again.engine_seconds), (3, 12))

    def test_a_click_on_the_slider_or_a_number_chooses_it_and_the_menu_stays(self):
        w = self.w
        before = w.engine_lines
        self.addCleanup(lambda: w._set_engine_lines(before))
        menu = w.menuBar().actions()[3].menu()
        menu.popup(w.mapToGlobal(w.rect().center()))
        self.addCleanup(menu.close)
        row = menu.actions()[0].defaultWidget()
        area = row.numbers.parentWidget()
        window, left = menu.windowHandle(), Qt.MouseButton.LeftButton
        # from the slider's top to the numbers' bottom, over the whole width
        for y in (0, row.slider.height() // 2, row.slider.height() + 1, area.height() - 1):
            for index, x in ((2, area.width() * 2 // 3), (0, 0), (1, area.width() // 3 + 20), (3, area.width() - 1)):
                # through the window, as the mouse does it: to the menu if nobody takes it
                QTest.mouseClick(window, left, pos=area.mapTo(menu, QPoint(x, y)))
                self.assertEqual((w.engine_lines, row.slider.value()), (index, index), (x, y))
                self.assertTrue(menu.isVisible())
        QTest.mousePress(window, left, pos=area.mapTo(menu, QPoint(area.width() - 5, 8)))  # drag it
        QTest.mouseMove(window, area.mapTo(menu, QPoint(area.width() // 3, 8)))
        self.assertEqual(w.engine_lines, 1)
        QTest.mouseRelease(window, left, pos=area.mapTo(menu, QPoint(area.width() // 3, 8)))
        self.assertTrue(menu.isVisible())
        QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=row.mapTo(menu, QPoint(30, 12)))
        self.assertTrue(menu.isVisible())  # a click on the name does nothing

    def test_late_news_about_the_position_before_is_ignored(self):
        w = self.w
        self.click(w.engine_toggle)
        w.engine_worker.say("e4", "+0.35 (18)")
        before = w.board.copy()
        self.click(w.eval_field)
        w.engine_worker.say("d4", "+0.36 (19)", before)
        self.assertEqual(w.eval_field.text(), "")
        self.click(w.eval_field)
        self.assertEqual(self.line(), ["e2e4"])

    def test_build_mode_saves_the_move(self):
        w = self.w
        w._set_mode("BUILD")
        self.click(w.engine_toggle)
        w.engine_worker.say("d4", "+0.30 (18)")
        self.click(w.eval_field)
        self.assertEqual([move.uci() for _entry, move in w.book.moves_at(chess.Board())], ["d2d4"])

    def test_the_engine_works_while_training(self):
        w = self.w
        for san in ("e4", "d4"):
            w.book.add_played_move(chess.Board(), chess.Board().parse_san(san))
        self.click(w.engine_toggle)
        for mode in ("TRAIN", "STAR", "TRAIN"):
            w._set_mode(mode)
            self.assertTrue(w.engine_active)  # stays on
            self.assertTrue(w.engine_toggle.isEnabled())
        w._on_engine_key()
        self.assertFalse(w.engine_active)
        self.click(w.engine_toggle)
        self.assertTrue(w._your_turn)  # switching does not disturb the training
        w.engine_worker.say("c4", "+0.20 (18)")
        self.click(w.eval_field)  # not in the book: a wrong answer
        self.assertEqual(self.line(), [])
        QTest.qWait(700)
        self.assertEqual(w.engine_worker.board, chess.Board())
        w.engine_worker.say("e4", "+0.35 (18)")
        self.click(w.eval_field)
        self.assertEqual(self.line(), ["e2e4"])
        self.assertEqual(w.engine_worker.board, w.board)

    def test_an_underpromotion_is_played_as_such(self):
        w = self.w
        board = chess.Board()
        for san in "e4 d5 exd5 c6 dxc6 Qa5 cxb7 Kd8".split():
            board.push_san(san)
        w._load_line(board.move_stack)
        self.click(w.engine_toggle)
        w.engine_worker.say("bxc8=N", "+3.00 (10)")
        self.click(w.eval_field)
        self.assertEqual(self.line()[-1], "b7c8n")


if __name__ == "__main__":
    unittest.main()
