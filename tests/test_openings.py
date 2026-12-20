"""Opening names from data/openings.tsv (Lichess' table)."""

import os
import unittest

import chess

from otb_core import OpeningNames

TABLE = os.path.join(os.path.dirname(__file__), "..", "data", "openings.tsv")


def line(*sans: str) -> chess.Board:
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board


class OpeningNamesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.names = OpeningNames.read(TABLE)

    def test_table_loads(self):
        self.assertGreater(len(self.names), 3000)

    def test_start_position_has_no_name(self):
        self.assertIsNone(self.names.of_line(chess.Board()))

    def test_named_position(self):
        self.assertEqual(self.names.of_line(line("e4", "e5", "Nf3", "Nc6", "Bb5")), ("C60", "Ruy Lopez"))

    def test_more_specific_name_later(self):
        eco, name = self.names.of_line(line("e4", "e5", "Nf3", "Nc6", "Bb5", "a6"))
        self.assertTrue(name.startswith("Ruy Lopez: Morphy Defense"), name)
        self.assertEqual(eco, "C70")

    def test_name_kept_beyond_the_table(self):
        board = line("e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "O-O", "Be7", "Re1", "b5", "Bb3", "d6",
                     "c3", "O-O", "h3", "Na5", "Bc2", "c5", "d4", "Qc7", "Nbd2")
        last = self.names.of_line(board)
        self.assertIsNotNone(last)
        board.push_san("Rd8")  # out of the table
        self.assertIsNone(self.names.at(board))
        self.assertEqual(self.names.of_line(board), last)

    def test_transposition_named(self):
        # the Queen's Gambit Declined reached by another move order
        direct = self.names.of_line(line("d4", "d5", "c4", "e6"))
        other = self.names.of_line(line("c4", "e6", "d4", "d5"))
        self.assertEqual(direct, other)

    def test_position_without_moves(self):
        board = line("e4", "e5", "Nf3", "Nc6", "Bb5")
        self.assertEqual(self.names.of_line(chess.Board(board.fen())), ("C60", "Ruy Lopez"))


if __name__ == "__main__":
    unittest.main()
