"""The book logic: moves per position, transpositions, build mode, weights,
deleting, PGN import, search by position. Runs through tests.adapters, so
the same tests check the code before and after it moves."""
import os
import shutil
import tempfile
import unittest

import chess

from tests.adapters import AppBook, CoreBook, open_book
from tests.fixtures import board_after, write_pgn
import otb_core as fmt


class BookTestCase(unittest.TestCase):
    adapter = CoreBook  # the App* copies below run every test through MainWindow

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-book-")
        self.path = os.path.join(self.dir, "W_test.bin")
        fmt.save_book(self.path, [], "White")
        self.pgn = write_pgn(self.dir)
        self.books = []

    def tearDown(self):
        for book in self.books:
            book.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def open(self):
        book = open_book(self.path, self.adapter)
        self.books.append(book)
        return book

    def imported(self, **filters):
        book = self.open()
        book.import_pgn(self.pgn, **filters)
        return book

    def file_bytes(self) -> bytes:
        with open(self.path, "rb") as f:
            return f.read()

    def assert_saved_canonically(self, book):
        """What's on disk is exactly what a full save of the book would write."""
        on_disk = self.file_bytes()
        entries, color = fmt.load_book(self.path)
        fmt.save_book(self.path, entries, color)
        self.assertEqual(on_disk, self.file_bytes())
        self.assertEqual(sorted(book.entry_tuples()),
                         sorted((e.key, e.from_square, e.to_square, e.promotion, e.weight, e.learn) for e in entries))


class ImportTest(BookTestCase):
    def test_import_all(self):
        book = self.open()
        self.assertEqual(book.import_pgn(self.pgn), (5, 5, 36))
        self.assertEqual(book.color, "White")
        self.assert_saved_canonically(book)

    def test_start_position_weights(self):
        moves = self.imported().moves_at(chess.Board())
        self.assertEqual({san: w for san, w, _ in moves}, {"e4": 2, "Nf3": 1, "d4": 2})
        weights = [w for _, w, _ in moves]
        self.assertEqual(weights, sorted(weights, reverse=True))

    def test_filter_player_as_white(self):
        book = self.open()
        self.assertEqual(book.import_pgn(self.pgn, players={"Alice"}, color="White")[:2], (3, 5))
        self.assertEqual({san for san, _, _ in book.moves_at(chess.Board())}, {"e4", "Nf3"})

    def test_filter_player_as_black(self):
        book = self.open()
        self.assertEqual(book.import_pgn(self.pgn, players={"Alice"}, color="Black")[:2], (1, 5))
        self.assertEqual({san for san, _, _ in book.moves_at(chess.Board())}, {"d4"})

    def test_filter_player_both_colors(self):
        book = self.open()
        self.assertEqual(book.import_pgn(self.pgn, players={"Alice"}, color="Both")[:2], (4, 5))

    def test_reimport_doubles_weights(self):
        book = self.imported()
        book.import_pgn(self.pgn)
        self.assertEqual({san: w for san, w, _ in book.moves_at(chess.Board())}, {"e4": 4, "Nf3": 2, "d4": 4})


class TranspositionTest(BookTestCase):
    def flags(self, book, line):
        return {san: t for san, _, t in book.moves_at(board_after(line))}

    def test_merge_points_are_marked(self):
        book = self.imported()
        self.assertTrue(self.flags(book, "e4 e5 Nf3")["Nc6"])
        self.assertTrue(self.flags(book, "Nf3 Nc6 e4")["e5"])
        self.assertTrue(self.flags(book, "d4 d5 c4")["e6"])
        self.assertTrue(self.flags(book, "d4 e6 c4")["d5"])

    def test_moves_after_merge_are_not_marked(self):
        book = self.imported()
        after_merge = book.moves_at(board_after("e4 e5 Nf3 Nc6"))
        self.assertEqual({san: (w, t) for san, w, t in after_merge}, {"Bc4": (2, False), "Bb5": (1, False)})
        self.assertFalse(self.flags(book, "")["e4"])

    def test_lines_to_merged_position(self):
        book = self.imported()
        lines, truncated = book.lines_to(board_after("e4 e5 Nf3 Nc6"))
        self.assertEqual(lines, ["1. Nf3 Nc6 2. e4 e5", "1. e4 e5 2. Nf3 Nc6"])
        self.assertFalse(truncated)

    def test_lines_to_limit(self):
        lines, truncated = self.imported().lines_to(board_after("e4 e5 Nf3 Nc6"), limit=1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(truncated)

    def test_new_transposition_while_building(self):
        """Marks appear as soon as a move creates a transposition, and match
        what a fresh load computes."""
        book = self.open()
        for line in ("e4 e5 Nf3 Nc6", "Nf3 Nc6 e4 e5"):
            board = chess.Board()
            for san in line.split():
                move = board.parse_san(san)
                book.add_move(board.copy(), move)
                board.push(move)
        self.assertTrue(self.flags(book, "e4 e5 Nf3")["Nc6"])
        fresh = self.open()
        for line in ("", "e4", "e4 e5", "e4 e5 Nf3", "Nf3", "Nf3 Nc6", "Nf3 Nc6 e4"):
            self.assertEqual(book.moves_at(board_after(line)), fresh.moves_at(board_after(line)), line)


class SearchTest(BookTestCase):
    def test_path_prefers_heavier_line(self):
        book = self.imported()
        path = book.path_to(board_after("Nf3 Nc6 e4 e5"))
        self.assertEqual(chess.Board().variation_san(path), "1. e4 e5 2. Nf3 Nc6")

    def test_path_to_start_and_unknown(self):
        book = self.imported()
        self.assertEqual(book.path_to(chess.Board()), [])
        self.assertIsNone(book.path_to(board_after("a4")))

    def test_path_to_deep_position(self):
        book = self.imported()
        path = book.path_to(board_after("e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7"))
        self.assertEqual(len(path), 10)


class BuildModeTest(BookTestCase):
    def test_add_new_and_existing_move(self):
        book = self.open()
        board = chess.Board()
        book.add_move(board.copy(), board.parse_san("e4"))
        self.assertEqual(book.moves_at(board), [("e4", 1, False)])
        book.add_move(board.copy(), board.parse_san("e4"))
        self.assertEqual(book.moves_at(board), [("e4", 2, False)])
        self.assert_saved_canonically(book)
        self.assertEqual(self.open().moves_at(board), [("e4", 2, False)])

    def test_add_castling_and_reload(self):
        book = self.open()
        board = chess.Board()
        for san in "e4 e5 Nf3 Nc6 Bc4 Bc5 O-O".split():
            move = board.parse_san(san)
            book.add_move(board.copy(), move)
            board.push(move)
        self.assert_saved_canonically(book)
        castling_position = board_after("e4 e5 Nf3 Nc6 Bc4 Bc5")
        self.assertEqual(self.open().moves_at(castling_position), [("O-O", 1, False)])

    def test_set_weight_reorders_and_persists(self):
        book = self.imported()
        start = chess.Board()
        book.set_weight(start, start.parse_san("Nf3"), 50)
        self.assertEqual(book.moves_at(start)[0], ("Nf3", 50, False))
        self.assertEqual(self.open().moves_at(start)[0], ("Nf3", 50, False))
        self.assertEqual(book.color, "White")


class DeleteTest(BookTestCase):
    def delete(self, line, san):
        book = self.imported()
        board = board_after(line)
        move = board.parse_san(san)
        count = book.deleted_with(board, move)
        book.delete(board, move)
        return book, count

    def test_delete_side_branch(self):
        book, count = self.delete("e4 e5 Nf3 Nc6", "Bb5")
        self.assertEqual(count, 6)  # Bb5 a6 Ba4 Nf6 O-O Be7
        self.assertEqual({san for san, _, _ in book.moves_at(board_after("e4 e5 Nf3 Nc6"))}, {"Bc4"})
        self.assert_saved_canonically(book)

    def test_delete_keeps_transposed_continuation(self):
        book, count = self.delete("", "Nf3")
        self.assertEqual(count, 4)  # Nf3 Nc6 e4 e5; the Italian is still reached via 1.e4
        self.assertEqual({san for san, _, _ in book.moves_at(chess.Board())}, {"e4", "d4"})
        after_merge = book.moves_at(board_after("e4 e5 Nf3 Nc6"))
        self.assertIn(("Bc4", 2, False), after_merge)
        self.assertFalse(self.flagged(book, "e4 e5 Nf3", "Nc6"))  # no longer a transposition

    def test_delete_main_line_keeps_other_move_order(self):
        book, count = self.delete("", "e4")
        # e4 e5 Nf3 Nc6; the merged position, and the Italian and the Spanish
        # after it, are still reached via 1.Nf3 Nc6 2.e4 e5
        self.assertEqual(count, 4)
        self.assertEqual({san for san, _, _ in book.moves_at(chess.Board())}, {"Nf3", "d4"})
        self.assertEqual({san for san, _, _ in book.moves_at(board_after("Nf3 Nc6 e4 e5"))}, {"Bc4", "Bb5"})
        path = book.path_to(board_after("e4 e5 Nf3 Nc6 Bc4 Bc5 O-O"))
        self.assertEqual(chess.Board().variation_san(path), "1. Nf3 Nc6 2. e4 e5 3. Bc4 Bc5 4. O-O")
        self.assert_saved_canonically(book)

    def test_delete_last_move_only(self):
        book, count = self.delete("e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O", "Be7")
        self.assertEqual(count, 1)
        self.assertEqual(book.color, "White")

    def flagged(self, book, line, san):
        return {s: t for s, _, t in book.moves_at(board_after(line))}[san]


# The same tests through the desktop app's code paths (see tests.adapters.AppBook)
for _cls in (ImportTest, TranspositionTest, SearchTest, BuildModeTest, DeleteTest):
    globals()["App" + _cls.__name__] = type("App" + _cls.__name__, (_cls,), {"adapter": AppBook})
del _cls


if __name__ == "__main__":
    unittest.main()
