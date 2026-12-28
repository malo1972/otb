"""Notes on positions (a JSON file next to the book, tied to it by the book
ID) and .otb packages (book and notes in one file)."""
import json
import os
import shutil
import tempfile
import unittest
import zipfile

import chess
import chess.polyglot

from tests.fixtures import board_after
import otb_core as fmt


class NotesTestCase(unittest.TestCase):
    LINES = ("e4 e5 Nf3 Nc6", "Nf3 Nc6 e4 e5", "d4 d5")

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-notes-")
        self.path = self.make_book("W_test.bin", "White", self.LINES)
        self.book = fmt.Book.open(self.path)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make_book(self, name, color, lines):
        path = os.path.join(self.dir, name)
        book = fmt.Book.create(path, color)
        for line in lines:
            board = chess.Board()
            for san in line.split():
                move = board.parse_san(san)
                book.add_move(board, move)
                board.push(move)
        return path

    def reopen(self, path=None):
        return fmt.Book.open(path or self.path)


class NotesTest(NotesTestCase):
    def test_saved_and_read_again(self):
        board = board_after("e4 e5")
        self.book.set_note(board, "Open game: play Nf3.")
        self.assertEqual(self.reopen().note(board), "Open game: play Nf3.")
        self.assertEqual(self.reopen().note(board_after("d4")), "")

    def test_a_note_belongs_to_the_position_not_the_move_order(self):
        self.book.set_note(board_after("e4 e5 Nf3 Nc6"), "Four knights idea")
        self.assertEqual(self.reopen().note(board_after("Nf3 Nc6 e4 e5")), "Four knights idea")

    def test_the_first_note_gives_the_book_an_id(self):
        self.assertIsNone(self.book.book_id)
        self.book.set_note(chess.Board(), "Start")
        book = self.reopen()
        self.assertIsNotNone(book.book_id)
        with open(fmt.notes_path(self.path), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["book_id"], fmt.format_book_id(book.book_id))

    def test_the_book_stays_a_plain_polyglot_book(self):
        self.book.set_note(chess.Board(), "Start")
        with chess.polyglot.open_reader(self.path) as reader:
            moves = {entry.move for entry in reader.find_all(chess.Board())}
        self.assertEqual({m.uci() for m in moves}, {"e2e4", "g1f3", "d2d4"})

    def test_building_after_the_id_keeps_the_file_whole(self):
        self.book.set_note(chess.Board(), "Start")
        board = board_after("d4 d5")
        self.book.add_move(board, board.parse_san("c4"))
        book = self.reopen()
        self.assertEqual(os.path.getsize(self.path), 16 * book._records())
        self.assertEqual(len(book.entries), len(self.book.entries))
        self.assertEqual(book.note(chess.Board()), "Start")
        book.set_color("Both")
        self.assertEqual(self.reopen().book_id, book.book_id)

    def test_removing_the_last_note_removes_the_file(self):
        self.book.set_note(chess.Board(), "Start")
        self.book.set_note(chess.Board(), "  ")
        self.assertFalse(os.path.exists(fmt.notes_path(self.path)))
        self.assertEqual(self.reopen().note(chess.Board()), "")

    def test_an_old_training_hint_becomes_part_of_the_note(self):
        """Files up to 1.7 have two texts per position."""
        self.book.set_note(chess.Board(), "Start")
        path = fmt.notes_path(self.path)

        def key(line):
            return f"{chess.polyglot.zobrist_hash(board_after(line)):016x}"

        with open(path, encoding="utf-8") as f:
            document = json.load(f)
        document["notes"] = {
            key("e4"): {"fen": "", "text": "King's pawn", "hint": "Centre first"},
            key("e4 e5"): {"fen": "", "hint": "Open game"},
            key("e4 c5"): {"fen": "", "text": "The Sicilian, of course", "hint": "Sicilian"},
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(document, f)
        book = self.reopen()
        self.assertEqual(book.note(board_after("e4")), "King's pawn\nCentre first")
        self.assertEqual(book.note(board_after("e4 e5")), "Open game")
        self.assertEqual(book.note(board_after("e4 c5")), "The Sicilian, of course")
        book.set_note(board_after("e4"), "")  # gone for good
        with open(path, encoding="utf-8") as f:
            stored = json.load(f)["notes"]
        self.assertNotIn(key("e4"), stored)
        self.assertEqual(stored[key("e4 e5")]["text"], "Open game")
        self.assertNotIn("hint", stored[key("e4 e5")])

    def test_notes_path(self):
        self.assertEqual(fmt.notes_path("/x/Najdorf.bin"), "/x/Najdorf.notes.json")
        self.assertEqual(fmt.notes_path("/x/Najdorf.BIN"), "/x/Najdorf.notes.json")


class MixUpTest(NotesTestCase):
    def other_books_notes_next_to_ours(self):
        other = fmt.Book.open(self.make_book("B_other.bin", "Black", ("e4 c5",)))
        other.set_note(chess.Board(), "Not yours")
        shutil.copy(fmt.notes_path(other.path), fmt.notes_path(self.path))

    def test_another_books_notes_are_not_shown(self):
        self.other_books_notes_next_to_ours()
        book = self.reopen()
        self.assertEqual(book.notes, {})
        self.assertIn("B_other.bin", book.notes_problem)
        self.assertIn("Black", book.notes_problem)

    def test_a_book_with_an_id_and_another_books_notes(self):
        self.book.set_note(board_after("d4"), "Ours")
        self.other_books_notes_next_to_ours()
        book = self.reopen()
        self.assertEqual(book.note(board_after("d4")), "")
        self.assertIsNotNone(book.notes_problem)

    def test_the_other_books_notes_are_moved_aside_not_overwritten(self):
        self.other_books_notes_next_to_ours()
        book = self.reopen()
        book.set_note(chess.Board(), "Ours")
        aside = fmt.notes_path(self.path) + ".1.old"
        with open(aside, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["book"], "B_other.bin")
        book = self.reopen()
        self.assertIsNone(book.notes_problem)
        self.assertEqual(book.note(chess.Board()), "Ours")

    def test_a_damaged_notes_file(self):
        with open(fmt.notes_path(self.path), "w") as f:
            f.write("{not json")
        book = self.reopen()
        self.assertEqual(book.notes, {})
        self.assertIn("can't be used", book.notes_problem)

    def test_a_new_book_does_not_take_over_old_notes(self):
        self.book.set_note(chess.Board(), "Old")
        book = fmt.Book.create(self.path, "White")
        self.assertEqual(book.notes, {})
        self.assertFalse(os.path.exists(fmt.notes_path(self.path)))


class PackageTest(NotesTestCase):
    def test_round_trip(self):
        self.book.set_note(board_after("e4"), "King's pawn")
        package = os.path.join(self.dir, "test.otb")
        self.book.export_package(package)
        target = os.path.join(self.dir, "unpacked.bin")
        manifest = fmt.unpack_package(package, target)
        self.assertEqual(manifest["name"], "W_test.bin")
        self.assertEqual(manifest["color"], "White")
        book = self.reopen(target)
        self.assertEqual(book.book_id, self.book.book_id)
        self.assertEqual(book.color, "White")
        self.assertEqual(len(book.entries), len(self.book.entries))
        self.assertEqual(book.note(board_after("e4")), "King's pawn")
        self.assertIsNone(book.notes_problem)

    def test_without_notes_old_notes_at_the_target_go(self):
        package = os.path.join(self.dir, "plain.otb")
        self.book.export_package(package)
        with zipfile.ZipFile(package) as z:
            self.assertNotIn("notes.json", z.namelist())
        other = fmt.Book.open(self.make_book("old.bin", "Black", ("e4 c5",)))
        other.set_note(chess.Board(), "Old")
        fmt.unpack_package(package, other.path)
        self.assertFalse(os.path.exists(fmt.notes_path(other.path)))

    def test_not_a_package(self):
        for content in (b"not a zip", b""):
            path = os.path.join(self.dir, "bad.otb")
            with open(path, "wb") as f:
                f.write(content)
            with self.assertRaises(ValueError):
                fmt.read_package(path)
        path = os.path.join(self.dir, "other.otb")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("readme.txt", "hello")
        with self.assertRaises(ValueError):
            fmt.read_package(path)

    def test_a_failed_unpack_leaves_the_target_alone(self):
        self.book.set_note(chess.Board(), "Mine")
        path = os.path.join(self.dir, "bad.otb")
        with open(path, "wb") as f:
            f.write(b"garbage")
        with self.assertRaises(ValueError):
            fmt.unpack_package(path, self.path)
        self.assertEqual(self.reopen().note(chess.Board()), "Mine")


if __name__ == "__main__":
    unittest.main()
