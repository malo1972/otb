"""The Polyglot file: reading, writing, single-entry patches, colour marker,
move encoding."""
import os
import struct
import tempfile
import unittest

import chess

from tests.fixtures import board_after
import otb_core as fmt


def entry(key, frm, to, promo=0, weight=1, learn=0):
    return fmt.BookEntry(key, frm, to, promo, weight, learn)


class FileFormatTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-format-")
        self.path = os.path.join(self.dir, "book.bin")
        self.entries = [entry(30, 12, 28, weight=5), entry(10, 6, 21, weight=2),
                        entry(30, 11, 27, weight=7), entry(20, 1, 18)]

    def read(self) -> bytes:
        with open(self.path, "rb") as f:
            return f.read()

    def test_round_trip_with_color(self):
        fmt.save_book(self.path, self.entries, "Black")
        loaded, color = fmt.load_book(self.path)
        self.assertEqual(color, "Black")
        as_tuples = lambda es: sorted((e.key, e.from_square, e.to_square, e.promotion, e.weight, e.learn) for e in es)
        self.assertEqual(as_tuples(loaded), as_tuples(self.entries))

    def test_marker_first_then_sorted_by_key(self):
        fmt.save_book(self.path, self.entries, "White")
        data = self.read()
        self.assertEqual(len(data), 16 * 5)
        key, _, _, learn = struct.unpack_from(">QHHI", data, 0)
        self.assertEqual((key, learn), (0, fmt.COLOR_MARKER_MAGIC))
        keys = [struct.unpack_from(">Q", data, i)[0] for i in range(16, len(data), 16)]
        self.assertEqual(keys, sorted(keys))

    def test_no_color_no_marker(self):
        fmt.save_book(self.path, self.entries)
        self.assertEqual(len(self.read()), 16 * 4)
        self.assertIsNone(fmt.load_book(self.path)[1])

    def test_missing_file_is_empty_book(self):
        self.assertEqual(fmt.load_book(os.path.join(self.dir, "nope.bin")), ([], None))

    def test_patch_new_entry_matches_full_save(self):
        fmt.save_book(self.path, self.entries, "White")
        new = entry(30, 3, 30, weight=1)
        self.assertTrue(fmt.patch_book(self.path, new, True, len(self.entries) + 1))
        patched = self.read()
        fmt.save_book(self.path, self.entries + [new], "White")
        self.assertEqual(patched, self.read())

    def test_patch_weight_matches_full_save(self):
        fmt.save_book(self.path, self.entries, None)
        self.entries[2].weight = 99
        self.assertTrue(fmt.patch_book(self.path, self.entries[2], False, len(self.entries)))
        patched = self.read()
        fmt.save_book(self.path, self.entries, None)
        self.assertEqual(patched, self.read())

    def test_patch_refuses_unexpected_file(self):
        fmt.save_book(self.path, self.entries, None)
        before = self.read()
        self.assertFalse(fmt.patch_book(self.path, entry(5, 1, 2), True, len(self.entries) + 3))
        self.assertEqual(self.read(), before)


class MoveEncodingTest(unittest.TestCase):
    def test_castling_is_king_takes_rook(self):
        board = board_after("e4 e5 Nf3 Nc6 Bc4 Bc5")
        move = board.parse_san("O-O")
        self.assertEqual(fmt.encode_move(board, move), (chess.E1, chess.H1, 0))
        decoded = fmt.decode_move(board, entry(0, chess.E1, chess.H1))
        self.assert_same_move(board, decoded, move)

    def test_queenside_castling(self):
        board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")
        move = board.parse_san("O-O-O")
        self.assertEqual(fmt.encode_move(board, move), (chess.E8, chess.A8, 0))
        self.assert_same_move(board, fmt.decode_move(board, entry(0, chess.E8, chess.A8)), move)

    def assert_same_move(self, board, decoded, move):
        """python-chess accepts castling as king-takes-rook (e1h1) too: same
        move, same SAN, same resulting position."""
        self.assertIsNotNone(decoded)
        self.assertEqual(board.san(decoded), board.san(move))
        after_decoded, after_move = board.copy(), board.copy()
        after_decoded.push(decoded)
        after_move.push(move)
        self.assertEqual(after_decoded.fen(), after_move.fen())

    def test_promotion(self):
        board = chess.Board("8/P6k/8/8/8/8/8/K7 w - - 0 1")
        move = chess.Move(chess.A7, chess.A8, promotion=chess.QUEEN)
        self.assertEqual(fmt.encode_move(board, move), (chess.A7, chess.A8, 4))
        self.assertEqual(fmt.decode_move(board, entry(0, chess.A7, chess.A8, 4)), move)

    def test_illegal_entry_decodes_to_none(self):
        self.assertIsNone(fmt.decode_move(chess.Board(), entry(0, chess.E2, chess.E5)))


if __name__ == "__main__":
    unittest.main()
