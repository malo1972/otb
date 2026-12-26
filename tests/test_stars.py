"""Stars: moves the user marked as important. A starred move and every move
after it are on a star line, which train mode asks more often; the user's
first right move on a star line is rewarded."""
import random
import unittest

import chess

from tests.fixtures import board_after
from tests.test_mastery import DAY, WhiteBookTestCase
import otb_core as fmt


class PackingTest(unittest.TestCase):
    def test_star_bit(self):
        self.assertTrue(fmt.is_starred(fmt.pack_mastery(4, DAY, True)))
        self.assertFalse(fmt.is_starred(fmt.pack_mastery(4, DAY)))
        self.assertEqual(fmt.unpack_mastery(fmt.pack_mastery(4, DAY, True)), (4, DAY))

    def test_foreign_learn_data_has_no_star(self):
        for learn in (0, 0x12345679, fmt.COLOR_MARKER_MAGIC):
            self.assertFalse(fmt.is_starred(learn))


class StarTestCase(WhiteBookTestCase):
    def entry(self, line, san, book=None):
        book = book or self.book
        board = board_after(line)
        move = board.parse_san(san)
        return next(e for e, m in book.moves_at(board) if m == move)

    def star(self, line, san, on=True):
        self.book.set_starred(self.entry(line, san), on)


class StarTest(StarTestCase):
    def test_saved_in_the_file(self):
        self.star("e4", "c5")
        reopened = fmt.Book.open(self.path)
        self.assertTrue(reopened.is_starred(self.entry("e4", "c5", reopened)))
        self.assertFalse(reopened.is_starred(self.entry("e4", "e5", reopened)))

    def test_switched_off(self):
        self.star("e4", "c5")
        self.star("e4", "c5", False)
        self.assertEqual(self.entry("e4", "c5").learn, 0)  # nothing left
        self.assertFalse(fmt.Book.open(self.path).is_starred(self.entry("e4", "c5")))

    def test_keeps_mastery(self):
        board = board_after("e4 c5")
        self.book.record_training(board, board.parse_san("Nf3"), "right", DAY)
        self.star("e4 c5", "Nf3")
        self.assertEqual(self.mastery("e4 c5", "Nf3"), 1)
        self.star("e4 c5", "Nf3", False)
        self.assertEqual(self.mastery("e4 c5", "Nf3"), 1)

    def test_training_keeps_the_star(self):
        self.star("e4 c5", "Nf3")
        board = board_after("e4 c5")
        self.book.record_training(board, board.parse_san("Nf3"), "wrong", DAY)
        self.assertTrue(self.book.is_starred(self.entry("e4 c5", "Nf3")))

    def test_reset_keeps_the_star(self):
        self.star("e4 c5", "Nf3")
        board = board_after("e4 c5")
        self.book.record_training(board, board.parse_san("Nf3"), "right", DAY)
        self.assertEqual(self.book.reset_mastery(), 1)
        self.assertTrue(self.book.is_starred(self.entry("e4 c5", "Nf3")))
        self.assertEqual(self.mastery("e4 c5", "Nf3"), 0)
        self.assertEqual(self.book.reset_mastery(), 0)  # a star alone is no training progress

    def test_star_line(self):
        self.star("e4", "c5")
        self.assertFalse(self.book.line_starred(board_after("e4")))
        self.assertTrue(self.book.line_starred(board_after("e4 c5")))
        self.assertTrue(self.book.line_starred(board_after("e4 c5 Nf3 Nc6")))
        self.assertFalse(self.book.line_starred(board_after("e4 e5")))


class StarTrainingTest(StarTestCase):
    def master(self, line, san):
        for _ in range(10):
            board = board_after(line)
            self.book.record_training(board, board.parse_san(san), "right", DAY)

    def picks(self, line, seed=1):
        board = board_after(line)
        rng = random.Random(seed)
        return [board.san(self.book.training_move(board, chess.WHITE, DAY, rng)) for _ in range(400)]

    def test_star_line_comes_up_although_mastered(self):
        for line, san in (("e4 e5", "Nf3"), ("e4 c5", "Nf3"), ("e4 c5 Nf3 Nc6", "d4")):
            self.master(line, san)
        self.assertLess(self.picks("e4").count("c5"), 250)  # everything mastered: about even
        self.star("e4 c5 Nf3 Nc6", "d4")
        self.assertGreater(self.picks("e4").count("c5"), 350)

    def test_star_on_an_opponent_move_covers_the_line_after_it(self):
        for line, san in (("e4 e5", "Nf3"), ("e4 c5", "Nf3"), ("e4 c5 Nf3 Nc6", "d4")):
            self.master(line, san)
        self.star("e4", "c5")
        self.assertGreater(self.picks("e4").count("c5"), 350)


class StarRewardTest(StarTestCase):
    def session(self, line=""):
        return fmt.TrainingSession(self.book, chess.WHITE, board_after(line), DAY, random.Random(3))

    def test_first_move_on_the_star_line_only(self):
        self.star("e4 c5", "Nf3")
        session = self.session("e4 c5")
        session.answer(session.board.parse_san("Nf3"))
        self.assertTrue(session.found_star)
        session.opponent_move()
        session.answer(session.board.parse_san("d4"))
        self.assertFalse(session.found_star)  # later moves on the star line: no reward

    def test_again_after_restart(self):
        self.star("e4 c5", "Nf3")
        session = self.session("e4 c5")
        session.answer(session.board.parse_san("Nf3"))
        session.restart()
        session.answer(session.board.parse_san("Nf3"))
        self.assertTrue(session.found_star)

    def test_star_on_an_opponent_move(self):
        self.star("e4", "c5")
        session = self.session("e4 c5")
        self.assertFalse(session.found_star)
        session = self.session("e4")
        session.board.push_san("c5")  # as if the session had played it
        session.answer(session.board.parse_san("Nf3"))
        self.assertTrue(session.found_star)

    def test_wrong_move_no_reward(self):
        self.star("e4 c5", "Nf3")
        session = self.session("e4 c5")
        session.answer(session.board.parse_san("Nc3"))
        self.assertFalse(session.found_star)

    def test_no_reward_when_starting_on_the_star_line(self):
        self.star("e4", "c5")
        session = self.session("e4 c5")
        session.answer(session.board.parse_san("Nf3"))
        self.assertFalse(session.found_star)


class StarOnlyTest(StarTestCase):
    """Train Star mode: only star lines are asked and played."""

    def session(self, line=""):
        return fmt.TrainingSession(self.book, chess.WHITE, board_after(line), DAY, random.Random(3), star_only=True)

    def test_star_keys(self):
        self.star("e4 c5 Nf3", "Nc6")
        self.assertEqual(self.book.star_keys(), {chess.polyglot.zobrist_hash(board_after(line))
                                                 for line in ("", "e4", "e4 c5", "e4 c5 Nf3")})

    def test_only_moves_towards_the_star(self):
        self.star("e4 c5 Nf3", "Nc6")
        sans = lambda line: sorted(board_after(line).san(m) for _, m in self.book.star_moves_at(board_after(line)))
        self.assertEqual(sans(""), ["e4"])
        self.assertEqual(sans("e4"), ["c5"])
        self.assertEqual(sans("e4 c5 Nf3 Nc6"), ["d4"])  # on the star line: everything after it

    def test_a_star_line_from_the_start(self):
        self.star("e4 c5 Nf3", "Nc6")
        for seed in range(5):
            session = fmt.TrainingSession(self.book, chess.WHITE, chess.Board(), DAY, random.Random(seed), star_only=True)
            self.assertFalse(session.answer(session.board.parse_san("d4")))  # a book move, but no star line
            self.assertTrue(session.answer(session.board.parse_san("e4")))
            self.assertEqual(session.opponent_move(), board_after("e4").parse_san("c5"))  # never e5
            self.assertTrue(session.answer(session.board.parse_san("Nf3")))
            session.opponent_move()
            self.assertTrue(session.answer(session.board.parse_san("d4")))
            self.assertTrue(session.is_complete())

    def test_without_stars_nothing_to_train(self):
        self.assertFalse(self.book.has_stars())
        self.assertTrue(self.session().is_complete())
