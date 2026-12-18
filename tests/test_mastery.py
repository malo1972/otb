"""Mastery: how well the user knows their book moves (train mode), stored in
the learn field of the Polyglot entries."""
import datetime
import os
import random
import shutil
import tempfile
import unittest

import chess

from tests.fixtures import board_after
import otb_core as fmt

DAY = 100  # a fixed "today" for the tests


class PackingTest(unittest.TestCase):
    def test_round_trip(self):
        learn = fmt.pack_mastery(7, DAY)
        self.assertEqual(fmt.unpack_mastery(learn), (7, DAY))
        self.assertEqual(learn >> 24, fmt.MASTERY_MARK)

    def test_clamped(self):
        self.assertEqual(fmt.unpack_mastery(fmt.pack_mastery(15, DAY))[0], 10)
        self.assertEqual(fmt.unpack_mastery(fmt.pack_mastery(-2, DAY))[0], 0)

    def test_foreign_learn_data_counts_as_untrained(self):
        for learn in (0, 0x12345678, fmt.COLOR_MARKER_MAGIC):
            self.assertEqual(fmt.mastery_of(learn, DAY), 0)

    def test_forgetting(self):
        learn = fmt.pack_mastery(8, DAY)
        self.assertEqual(fmt.mastery_of(learn, DAY + 13), 8)
        self.assertEqual(fmt.mastery_of(learn, DAY + 14), 7)
        self.assertEqual(fmt.mastery_of(learn, DAY + 5 * 14), 3)
        self.assertEqual(fmt.mastery_of(learn, DAY + 1000), 0)

    def test_need(self):
        self.assertEqual(fmt.mastery_need(0, DAY), 1.0)
        self.assertEqual(fmt.mastery_need(fmt.pack_mastery(5, DAY), DAY), 0.5)
        self.assertEqual(fmt.mastery_need(fmt.pack_mastery(10, DAY), DAY), fmt.MASTERY_MIN_NEED)

    def test_day(self):
        self.assertEqual(fmt.mastery_day(fmt.MASTERY_EPOCH), 0)
        self.assertEqual(fmt.mastery_day(fmt.MASTERY_EPOCH + datetime.timedelta(days=3)), 3)


class WhiteBookTestCase(unittest.TestCase):
    """A White book: 1.e4 e5 2.Nf3 and 1.e4 c5 2.Nf3 Nc6 3.d4, 1.d4 d5 2.c4."""

    LINES = ("e4 e5 Nf3", "e4 c5 Nf3 Nc6 d4", "d4 d5 c4")

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-mastery-")
        self.path = os.path.join(self.dir, "W_test.bin")
        book = fmt.Book.create(self.path, "White")
        for line in self.LINES:
            board = chess.Board()
            for san in line.split():
                move = board.parse_san(san)
                book.add_move(board, move)
                board.push(move)
        self.book = fmt.Book.open(self.path)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def mastery(self, line, san, book=None):
        book = book or self.book
        board = board_after(line)
        move = board.parse_san(san)
        entry = next(e for e, m in book.moves_at(board) if m == move)
        return book.mastery(entry, DAY)


class TrainingTest(WhiteBookTestCase):
    def test_right_raises_only_the_played_move(self):
        board = chess.Board()
        self.book.record_training(board, board.parse_san("e4"), "right", DAY)
        self.book.record_training(board, board.parse_san("e4"), "right", DAY)
        self.assertEqual(self.mastery("", "e4"), 2)
        self.assertEqual(self.mastery("", "d4"), 0)

    def test_wrong_and_hint_lower_every_book_move(self):
        board = chess.Board()
        for _ in range(5):
            self.book.record_training(board, board.parse_san("e4"), "right", DAY)
            self.book.record_training(board, board.parse_san("d4"), "right", DAY)
        self.book.record_training(board, None, "wrong", DAY)
        self.assertEqual((self.mastery("", "e4"), self.mastery("", "d4")), (2, 2))
        self.book.record_training(board, None, "hint", DAY)
        self.assertEqual((self.mastery("", "e4"), self.mastery("", "d4")), (1, 1))
        self.book.record_training(board, None, "wrong", DAY)
        self.assertEqual(self.mastery("", "e4"), 0)  # not below 0

    def test_written_to_the_file(self):
        board = board_after("e4 e5")
        self.book.record_training(board, board.parse_san("Nf3"), "right", DAY)
        reopened = fmt.Book.open(self.path)
        self.assertEqual(self.mastery("e4 e5", "Nf3", reopened), 1)
        # weights and moves unchanged
        self.assertEqual(
            sorted((e.key, e.from_square, e.to_square, e.weight) for e in reopened.entries),
            sorted((e.key, e.from_square, e.to_square, e.weight) for e in self.book.entries),
        )
        self.assertEqual(reopened.color, "White")

    def test_building_keeps_mastery(self):
        board = chess.Board()
        self.book.record_training(board, board.parse_san("e4"), "right", DAY)
        self.book.add_move(chess.Board(), chess.Move.from_uci("e2e4"))  # weight + 1
        self.assertEqual(self.mastery("", "e4", fmt.Book.open(self.path)), 1)

    def test_reset(self):
        board = chess.Board()
        self.book.record_training(board, board.parse_san("e4"), "right", DAY)
        self.book.record_training(board, board.parse_san("d4"), "right", DAY)
        foreign = next(e for e in self.book.entries if e.key != fmt.START_KEY)
        foreign.learn = 0x12345678  # another program's learn data
        self.book.save()
        self.assertEqual(self.book.reset_mastery(), 2)
        reopened = fmt.Book.open(self.path)
        self.assertEqual((self.mastery("", "e4", reopened), self.mastery("", "d4", reopened)), (0, 0))
        self.assertIn(0x12345678, [e.learn for e in reopened.entries])
        self.assertEqual(reopened.color, "White")
        self.assertEqual(self.book.reset_mastery(), 0)

    def test_training_move_prefers_lines_still_to_learn(self):
        # After 1.e4 the user's moves after ...e5 are mastered, after ...c5 not
        for _ in range(10):
            board = board_after("e4 e5")
            self.book.record_training(board, board.parse_san("Nf3"), "right", DAY)
        board = board_after("e4")
        rng = random.Random(1)
        picks = [board.san(self.book.training_move(board, chess.WHITE, DAY, rng)) for _ in range(400)]
        self.assertGreater(picks.count("c5"), 300)
        self.assertGreater(picks.count("e5"), 0)  # mastered lines still come up now and then

    def test_training_move_follows_weight_when_all_is_equal(self):
        board = chess.Board()
        self.book.add_move(board, board.parse_san("e4"))  # e4 now weight 3, d4 weight 1
        board = board_after("e4")
        rng = random.Random(2)
        # Black to move after 1.e4: equal need, e5 and c5 have the same weight
        picks = [board.san(self.book.training_move(board, chess.WHITE, DAY, rng)) for _ in range(400)]
        self.assertTrue(150 < picks.count("e5") < 250)

    def test_training_move_at_the_end_of_the_book(self):
        board = board_after("e4 e5 Nf3")
        self.assertIsNone(self.book.training_move(board, chess.WHITE, DAY))



class TrainingSessionTest(WhiteBookTestCase):
    """The same White book; the user plays White."""

    def session(self, line=""):
        return fmt.TrainingSession(self.book, chess.WHITE, board_after(line), DAY, random.Random(3))

    def move(self, session, san):
        return session.board.parse_san(san)

    def test_a_whole_line(self):
        session = self.session("e4 c5")
        self.assertTrue(session.user_to_move())
        self.assertTrue(session.answer(self.move(session, "Nf3")))
        self.assertEqual(session.opponent_move(), board_after("e4 c5 Nf3").parse_san("Nc6"))
        self.assertTrue(session.answer(self.move(session, "d4")))
        self.assertTrue(session.is_complete())
        session.restart()
        self.assertEqual(session.board, board_after("e4 c5"))
        self.assertEqual(self.mastery("e4 c5", "Nf3"), 1)
        self.assertEqual(self.mastery("e4 c5 Nf3 Nc6", "d4"), 1)

    def test_any_book_move_is_right(self):
        for san in ("e4", "d4"):
            session = self.session()
            self.assertTrue(session.answer(self.move(session, san)))

    def test_wrong_move_leaves_the_board(self):
        session = self.session()
        self.assertFalse(session.answer(self.move(session, "c4")))
        self.assertEqual(session.board, chess.Board())

    def test_only_the_first_answer_counts(self):
        session = self.session("e4 e5")
        self.assertFalse(session.answer(self.move(session, "Nc3")))  # wrong: -3 from 0 stays 0
        self.assertTrue(session.answer(self.move(session, "Nf3")))  # right after a mistake: no point
        self.assertEqual(self.mastery("e4 e5", "Nf3"), 0)
        session.restart()
        self.assertTrue(session.answer(self.move(session, "Nf3")))  # a new line: counts again
        self.assertEqual(self.mastery("e4 e5", "Nf3"), 1)

    def test_hint_costs_once(self):
        board = board_after("e4 e5")
        for _ in range(5):
            self.book.record_training(board, board.parse_san("Nf3"), "right", DAY)
        session = self.session("e4 e5")
        self.assertEqual([session.board.san(m) for m in session.hint()], ["Nf3"])
        session.hint()  # shown again: no second penalty
        self.assertTrue(session.answer(self.move(session, "Nf3")))  # after the hint: no point
        self.assertEqual(self.mastery("e4 e5", "Nf3"), 4)

    def test_turns(self):
        session = self.session("e4")
        self.assertFalse(session.user_to_move())
        with self.assertRaises(ValueError):
            session.answer(self.move(session, "e5"))
        session = self.session()
        with self.assertRaises(ValueError):
            session.opponent_move()

    def test_complete_at_the_end_of_the_book(self):
        session = self.session("e4 e5 Nf3")
        self.assertTrue(session.is_complete())
        self.assertIsNone(session.opponent_move())



class CastlingTrainingTest(WhiteBookTestCase):
    """Polyglot stores castling as king takes rook (e1h1); the user plays
    the king's two-square move (e1g1), and that must count as right."""

    LINES = ("e4 e5 Nf3 Nc6 Bc4 Bc5 O-O",)
    BEFORE = "e4 e5 Nf3 Nc6 Bc4 Bc5"

    def test_stored_the_polyglot_way(self):
        board = board_after(self.BEFORE)
        entry, move = self.book.moves_at(board)[0]
        self.assertEqual(chess.square_name(entry.to_square), "h1")
        self.assertEqual(move.uci(), "e1g1")

    def test_castling_is_right(self):
        session = fmt.TrainingSession(self.book, chess.WHITE, board_after(self.BEFORE),
                                      DAY, random.Random(3))
        self.assertEqual([m.uci() for m in session.hint()], ["e1g1"])
        self.assertTrue(session.answer(chess.Move.from_uci("e1g1")))
        self.assertEqual(self.mastery(self.BEFORE, "O-O"), 0)  # after the hint: no point

    def test_king_onto_the_rook_is_castling_too(self):
        session = fmt.TrainingSession(self.book, chess.WHITE, board_after(self.BEFORE),
                                      DAY, random.Random(3))
        self.assertTrue(session.answer(chess.Move.from_uci("e1h1")))
        self.assertEqual(session.board, board_after(self.BEFORE + " O-O"))
        self.assertEqual(self.mastery(self.BEFORE, "O-O"), 1)


if __name__ == "__main__":
    unittest.main()
