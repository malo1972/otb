"""Training rounds: from the position where the training starts, every line
is asked until the user got through it once without a mistake or a hint."""
import importlib
import json
import os
import random
import sys
import unittest
from unittest import mock

import chess

from tests.fixtures import board_after
from tests.test_mastery import DAY, WhiteBookTestCase
import otb_core as fmt


class RoundTestCase(WhiteBookTestCase):
    def setUp(self):
        super().setUp()
        self.rounds = os.path.join(self.dir, "rounds", "test.json")

    def session(self, line="", star_only=False, seed=3):
        return fmt.TrainingSession(self.book, chess.WHITE, board_after(line), DAY, random.Random(seed),
                                   star_only, fmt.TrainedLines(self.rounds))

    def count(self, session):
        return session.trained, session.lines

    def play(self, session, choose=None, mistake=False):
        """Plays one line; choose(sans) picks the user's move. Its moves."""
        while not session.is_complete():
            if not session.user_to_move():
                session.opponent_move()
                continue
            if mistake:
                self.assertFalse(session.answer(chess.Move.from_uci("a2a3")))
                mistake = False
            moves = {session.board.san(m): m for m in session.book_moves()}
            wanted = choose(sorted(moves)) if choose else sorted(moves)[0]
            self.assertTrue(session.answer(moves[wanted]))
            if session.other_move:
                self.assertTrue(session.answer(next(m for san, m in moves.items() if san != wanted)))
        return chess.Board().variation_san(session.board.move_stack)


class CountTest(RoundTestCase):
    def test_lines_from_a_position(self):
        self.assertEqual(self.count(self.session()), (0, 3))
        self.assertEqual(self.count(self.session("e4")), (0, 2))
        self.assertEqual(self.count(self.session("e4 c5")), (0, 1))
        self.assertEqual(self.count(self.session("e4 e5 Nf3")), (0, 0))  # the end of the book
        self.assertFalse(self.session("e4 e5 Nf3").round_done)

    def test_every_line_once(self):
        session = self.session()
        lines = []
        for n in range(1, 4):
            lines.append(self.play(session))
            self.assertEqual(self.count(session), (n, 3))
            self.assertFalse(session.joined)
            session.restart()
        self.assertEqual(sorted(lines), ["1. d4 d5 2. c4", "1. e4 c5 2. Nf3 Nc6 3. d4", "1. e4 e5 2. Nf3"])
        self.assertTrue(session.round_done)
        self.assertTrue(session.is_complete())
        self.assertEqual(session.board, chess.Board())

    def test_new_round_takes_only_the_lines_from_here(self):
        session = self.session()
        while not session.round_done:
            self.play(session)
            session.restart()
        session = self.session("e4")
        self.assertTrue(session.round_done)  # not started anew by itself
        session.new_round()
        self.assertEqual(self.count(session), (0, 2))
        self.assertFalse(session.is_complete())
        self.assertEqual(self.count(self.session()), (1, 3))  # 1.d4 stays trained

    def test_trained_lines_count_from_every_position(self):
        self.play(self.session("e4 c5"))
        self.assertEqual(self.count(self.session("e4")), (1, 2))
        self.assertEqual(self.count(self.session()), (1, 3))

    def test_a_mistake_or_a_hint_brings_the_line_again_at_the_end(self):
        session = self.session("e4")
        first = self.play(session, mistake=True)
        self.assertFalse(session.clean)
        self.assertEqual(self.count(session), (0, 2))
        session.restart()
        self.assertTrue(session.clean)
        second = self.play(session)
        self.assertNotEqual(first, second)
        session.restart()
        session.opponent_move()
        session.hint()
        self.assertEqual(self.play(session), first)
        self.assertEqual(self.count(session), (1, 2))
        session.restart()
        self.assertEqual(self.play(session), first)
        self.assertEqual(self.count(session), (2, 2))

    def test_the_least_known_line_first(self):
        for _ in range(5):
            board = board_after("e4 e5")
            self.book.record_training(board, board.parse_san("Nf3"), "right", DAY)
        for seed in range(6):
            session = self.session("e4", seed=seed)
            self.assertEqual(session.board.san(self.opponent(session)), "c5")

    def opponent(self, session):
        move = session.opponent_move()
        session.board.pop()
        return move


class OwnMovesTest(RoundTestCase):
    def test_the_other_own_move_is_asked(self):
        session = self.session()
        self.assertEqual(self.play(session, lambda sans: "d4" if "d4" in sans else sans[0]), "1. d4 d5 2. c4")
        session.restart()
        self.assertTrue(session.answer(chess.Move.from_uci("d2d4")))
        self.assertTrue(session.other_move)
        self.assertEqual(session.board, chess.Board())  # not played
        self.assertEqual([m.uci() for m in session.hint()], ["e2e4"])
        self.assertTrue(session.answer(chess.Move.from_uci("e2e4")))
        self.assertFalse(session.other_move)
        self.assertEqual(len(session.board.move_stack), 1)

    def test_not_knowing_the_other_move_costs_the_known_one_nothing(self):
        session = self.session()
        self.play(session, lambda sans: "d4" if "d4" in sans else sans[0])
        session.restart()
        session.answer(chess.Move.from_uci("d2d4"))
        self.assertEqual(self.mastery("", "d4"), 2)
        self.assertFalse(session.answer(chess.Move.from_uci("a2a3")))
        self.assertEqual(self.mastery("", "d4"), 2)
        self.assertFalse(session.clean)


class TranspositionTest(RoundTestCase):
    # two move orders into one position with two lines after it
    LINES = ("d4 d5 c4 e6 Nc3", "d4 e6 c4 d5 Nc3", "d4 d5 c4 e6 Nc3 Nf6 Bg5", "d4 d5 c4 e6 Nc3 c5 e3")

    def test_the_lines_after_it_are_asked_once(self):
        session = self.session()
        self.assertEqual(self.count(session), (0, 3))
        lines, joined = [], []
        while not session.round_done:
            before = session.trained
            lines.append(self.play(session))
            joined.append(session.joined)
            self.assertEqual(session.trained, before + 1)
            session.restart()
        self.assertEqual(len(lines), 3)
        self.assertEqual(joined, [False, False, True])
        self.assertTrue(any(line.startswith("1. d4 d5") for line in lines))
        self.assertTrue(any(line.startswith("1. d4 e6") for line in lines))

    def test_moves_going_round_in_circles_end(self):
        for line in ("Nf3 Nf6 Ng1 Ng8", "Nf3 Nf6 Ng1 Ng8 e4"):
            board = chess.Board()
            for san in line.split():
                self.book.add_move(board, board.parse_san(san))
                board.push_san(san)
        for seed in range(5):
            rng = random.Random(seed)
            session = fmt.TrainingSession(self.book, chess.WHITE, chess.Board(), DAY, rng)
            for _ in range(session.lines):
                self.play(session, rng.choice)
                session.restart()
            self.assertTrue(session.round_done)


class StarRoundTest(RoundTestCase):
    def setUp(self):
        super().setUp()
        board = board_after("e4")
        self.book.set_starred(next(e for e, m in self.book.moves_at(board) if board.san(m) == "c5"), True)

    def test_star_lines_only_and_shared_with_train(self):
        session = self.session(star_only=True)
        self.assertEqual(self.count(session), (0, 1))
        self.assertEqual(self.play(session), "1. e4 c5 2. Nf3 Nc6 3. d4")
        self.assertEqual(self.count(session), (1, 1))
        self.assertEqual(self.count(self.session()), (1, 3))

    def test_trained_in_train_counts_in_stars(self):
        self.play(self.session("e4 c5"))
        self.assertTrue(self.session(star_only=True).round_done)


class ChangedBookTest(RoundTestCase):
    def test_new_and_deleted_lines(self):
        self.play(self.session("e4 c5"))
        board = board_after("e4 e6")
        self.book.add_played_move(board, board.parse_san("d4"))
        self.assertEqual(self.count(self.session("e4")), (1, 3))
        entry = next(e for e, m in self.book.moves_at(board_after("e4")) if m.uci() == "c7c5")
        self.book.delete([entry, *self.book.moves_deleted_with(entry)])
        self.assertEqual(self.count(self.session("e4")), (0, 2))

    def test_the_line_asked_is_deleted_meanwhile(self):
        session = self.session("e4")
        for entry, _ in self.book.moves_at(board_after("e4")):
            self.book.delete([entry, *self.book.moves_deleted_with(entry)])
        self.assertIsNone(session.opponent_move())
        self.assertTrue(session.is_complete())
        session.restart()
        self.assertEqual(self.count(session), (0, 0))


class FileTest(RoundTestCase):
    def test_goes_on_after_closing(self):
        self.play(self.session())
        self.book = fmt.Book.open(self.path)
        self.assertEqual(self.count(self.session()), (1, 3))

    def test_two_windows(self):
        one, two = fmt.TrainedLines(self.rounds), fmt.TrainedLines(self.rounds)
        one.change(add=[(1, 2, 3, 0)])
        two.change(add=[(4, 5, 6, 0)])
        self.assertEqual(fmt.TrainedLines(self.rounds).ends, {(1, 2, 3, 0), (4, 5, 6, 0)})

    def test_damaged_file(self):
        os.makedirs(os.path.dirname(self.rounds))
        for text in ("", "[]", '{"trained": ["x"]}', '{"trained": 5}'):
            with open(self.rounds, "w") as f:
                f.write(text)
            self.assertEqual(self.count(self.session()), (0, 3))

    def test_clear(self):
        self.play(self.session())
        fmt.TrainedLines(self.rounds).clear()
        fmt.TrainedLines(self.rounds).clear()
        self.assertEqual(self.count(self.session()), (0, 3))


class WindowTest(WhiteBookTestCase):
    def setUp(self):
        super().setUp()
        import otb
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.wait = QTest.qWait
        self.otb = otb
        self.w = otb.MainWindow(self.path)
        self.w.show()
        self.addCleanup(self.w.close)

    def test_a_round(self):
        w = self.w
        w._load_line(board_after("e4 c5").move_stack)
        w._set_mode("TRAIN")
        self.assertEqual(w.round_progress.text(), "0/1")
        self.assertTrue(w.line_table.item(0, 1).data(self.otb.LineTable.START_ROLE))
        self.assertIsNone(w.line_table.item(0, 0).data(self.otb.LineTable.START_ROLE))
        w.play_move(chess.Move.from_uci("g1f3"))
        self.wait(1500)
        w.play_move(chess.Move.from_uci("d2d4"))
        self.wait(1000)
        self.assertEqual(w.train_label.text(), "Line complete")
        self.assertEqual(w.round_progress.text(), "1/1")
        self.wait(1800)
        self.assertEqual(w.train_label.text(), "The line is trained")
        self.assertTrue(w.btn_new_round.isVisible())
        w._set_mode("VIEW")
        w._set_mode("TRAIN")
        self.assertEqual(w.round_progress.text(), "1/1")
        w.btn_new_round.click()
        self.assertEqual(w.round_progress.text(), "0/1")
        self.assertFalse(w.btn_new_round.isVisible())
        self.assertTrue(w.btn_hint.isVisible())
        self.assertTrue(w._your_turn)

    def test_the_other_own_move(self):
        w = self.w
        entry = next(e for e, m in w.book.moves_at(board_after("d4 d5")))
        w._trained_lines(w.book.path).change(add=[fmt._entry_id(entry)])
        w._set_mode("TRAIN")
        self.assertEqual(w.round_progress.text(), "1/3")
        w.play_move(chess.Move.from_uci("d2d4"))
        self.assertIn("other move", w.train_label.text())
        self.wait(1200)
        self.assertEqual(w.board, chess.Board())
        w.play_move(chess.Move.from_uci("e2e4"))
        self.assertEqual([m.uci() for m in w.game_moves], ["e2e4"])

    def test_reset(self):
        w = self.w
        w._set_mode("TRAIN")
        w._trained_lines(w.book.path).change(add=[fmt._entry_id(e) for e in w.book.entries])
        w.goto_start()
        self.assertEqual(w.round_progress.text(), "3/3")
        with mock.patch.object(self.otb.QMessageBox, "question",
                               return_value=self.otb.QMessageBox.StandardButton.Yes):
            w._reset_training()
        self.assertEqual(w.round_progress.text(), "0/3")


class BridgeTest(WhiteBookTestCase):
    """The Android app's calls."""

    def setUp(self):
        super().setUp()
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "mobile/android/app/src/main/python")
        with mock.patch.object(sys, "path", [folder, *sys.path]):
            self.bridge = importlib.import_module("otb_bridge")
        self.bridge.open_book(self.path)

    def call(self, name, *args):
        return json.loads(getattr(self.bridge, name)(*args))

    def test_a_round(self):
        self.assertEqual(self.call("train_start", "e2e4 c7c5", "White", False),
                         {"stars": False, "trained": 0, "lines": 1, "done": False})
        self.assertEqual(self.call("train_next"), {"user": True})
        self.assertEqual(self.call("train_answer", "g1f3"), {"right": True, "star": False, "other": False})
        self.assertEqual(self.call("train_next"), {"opponent": "b8c6"})
        self.call("train_answer", "d2d4")
        self.assertEqual(self.call("train_next"), {"complete": True, "clean": True, "joined": False,
                                                   "trained": 1, "lines": 1, "done": True})
        self.assertTrue(self.call("train_restart")["done"])
        self.assertTrue(self.call("train_next")["complete"])
        self.assertEqual(self.call("train_new_round"), {"trained": 0, "lines": 1, "done": False})
        self.assertEqual(self.call("train_next"), {"user": True})

    def test_a_new_book_starts_a_new_round(self):
        rounds = self.bridge._trained_lines(self.path)
        rounds.change(add=[(1, 2, 3, 0)])
        self.bridge.new_book(self.path, "White")
        self.assertEqual(self.bridge._trained_lines(self.path).ends, set())


if __name__ == "__main__":
    unittest.main()
