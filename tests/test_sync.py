"""Syncing books through Google Drive (core/otb_sync.py): merging,
deciding and conditional uploads with an in-memory Drive, and the Google
sign-in and Drive calls against a fake Google server."""
import json
import os
import shutil
import tempfile
import unittest

import chess

from tests.fixtures import board_after
import otb_core as fmt
import otb_sync as sync


class FakeServer:
    """Drive's app folder in memory; versions count the writes."""

    def __init__(self):
        self.files: dict[str, tuple[bytes, str]] = {}
        self.writes = 0
        self.before_put = None  # called once before the next put: another device at work

    def get(self, name):
        data, etag = self.files.get(name, (None, None))
        return data, etag

    def put(self, name, data, etag, existed):
        if self.before_put is not None:
            hook, self.before_put = self.before_put, None
            hook()
        current = self.files.get(name)
        if (current is not None) != existed or (current is not None and etag and current[1] != etag):
            raise sync._Changed()
        self.writes += 1
        self.files[name] = (data, f'"{self.writes}"')

    def check(self):
        pass

    def names(self):
        return {name: f"2026-12-{int(etag.strip(chr(34))):02d}T10:00:00.000Z"
                for name, (_, etag) in self.files.items()}


class Device:
    """One device: its book file and its sync state."""

    def __init__(self, root: str, label: str, server: FakeServer, name: str = "W_test.bin"):
        os.makedirs(os.path.join(root, label))
        self.path = os.path.join(root, label, "book.bin")
        self.state = sync.SyncState(os.path.join(root, label, "state"))
        self.server = server
        self.name = name

    def book(self) -> fmt.Book:
        return fmt.Book.open(self.path)

    def create(self, *lines, color="White"):
        book = fmt.Book.create(self.path, color)
        self.add(*lines, book=book)

    def add(self, *lines, book=None):
        book = book or self.book()
        for line in lines:
            board = chess.Board()
            for san in line.split():
                move = board.parse_san(san)
                book.add_move(board, move)
                board.push(move)

    def entry(self, line, san, book=None):
        book = book or self.book()
        board = board_after(line)
        move = board.parse_san(san)
        return next((e for e, m in book.moves_at(board) if m == move), None)

    def has(self, line, san):
        return self.entry(line, san) is not None

    def sync(self, decision=None):
        return sync.sync_book(self.server, self.state, self.path, self.name, decision)


class SyncTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-sync-")
        self.server = FakeServer()
        self.pc = Device(self.dir, "pc", self.server)
        self.phone = Device(self.dir, "phone", self.server)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def both_synced(self, *lines):
        """The PC uploads a book; the phone takes it over."""
        self.pc.create(*lines)
        self.assertTrue(self.pc.sync().created)
        shutil.copy(self.pc.path, self.phone.path)
        self.phone.sync()


class FirstSyncTest(SyncTestCase):
    def test_upload_gives_the_book_an_id(self):
        self.pc.create("e4 e5")
        self.assertIsNone(self.pc.book().book_id)
        result = self.pc.sync()
        self.assertTrue(result.created)
        self.assertIsNotNone(self.pc.book().book_id)
        self.assertIn("W_test.bin", self.server.files)
        self.assertIn("W_test.notes.json", self.server.files)
        self.assertEqual(self.pc.sync().describe(), "W_test.bin: up to date")

    def test_unknown_copy_asks(self):
        self.pc.create("e4 e5")
        self.pc.sync()
        self.phone.create("d4 d5")
        with self.assertRaises(sync.Decision) as asked:
            self.phone.sync()
        self.assertTrue(asked.exception.can_merge)

    def test_merge_decision(self):
        self.pc.create("e4 e5")
        self.pc.sync()
        self.phone.create("d4 d5")
        self.phone.sync("merge")
        self.assertTrue(self.phone.has("", "e4") and self.phone.has("", "d4"))
        self.pc.sync()
        self.assertTrue(self.pc.has("", "d4"))
        self.assertEqual(self.phone.book().book_id, self.pc.book().book_id)

    def test_mine_and_theirs(self):
        self.pc.create("e4 e5")
        self.pc.sync()
        self.phone.create("d4 d5")
        self.phone.sync("theirs")
        self.assertTrue(self.phone.has("", "e4"))
        self.assertFalse(self.phone.has("", "d4"))

        self.phone.create("c4")
        self.phone.sync("mine")
        self.pc.sync("theirs")
        self.assertTrue(self.pc.has("", "c4"))
        self.assertFalse(self.pc.has("", "e4"))

    def test_other_color_no_merge(self):
        self.pc.create("e4 e5")
        self.pc.sync()
        self.phone.create("e4 c5", color="Black")
        with self.assertRaises(sync.Decision) as asked:
            self.phone.sync()
        self.assertFalse(asked.exception.can_merge)


class MergeTest(SyncTestCase):
    def test_moves_added_on_both_devices(self):
        self.both_synced("e4 e5")
        self.pc.add("e4 c5")
        self.phone.add("d4 d5")
        self.pc.sync()
        result = self.phone.sync()
        self.assertTrue(self.phone.has("e4", "c5") and self.phone.has("", "d4"))
        # here: c5 and the higher weight of e4 (adding a line raises it); there: d4, d5
        self.assertEqual((result.received, result.sent), (2, 2))
        self.pc.sync()
        self.assertTrue(self.pc.has("", "d4"))

    def test_deleted_move_stays_deleted(self):
        self.both_synced("e4 e5", "d4 d5")
        book = self.pc.book()
        book.delete(book.moves_deleted_with(self.pc.entry("", "d4", book)))
        self.pc.sync()
        self.phone.sync()
        self.assertFalse(self.phone.has("", "d4"))
        self.assertFalse(self.phone.has("d4", "d5"))
        self.assertTrue(self.phone.has("", "e4"))

    def test_deleted_here_changed_there_is_kept(self):
        self.both_synced("e4 e5", "d4 d5")
        book = self.pc.book()
        book.delete([self.pc.entry("d4", "d5", book)])
        self.pc.sync()
        book = self.phone.book()
        book.set_weight(self.phone.entry("d4", "d5", book), 9)
        self.phone.sync()
        self.assertEqual(self.phone.entry("d4", "d5").weight, 9)

    def test_weights(self):
        self.both_synced("e4 e5")
        book = self.pc.book()
        book.set_weight(self.pc.entry("", "e4", book), 7)
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(self.phone.entry("", "e4").weight, 7)  # changed on one side
        book = self.pc.book()
        book.set_weight(self.pc.entry("", "e4", book), 3)
        book = self.phone.book()
        book.set_weight(self.phone.entry("", "e4", book), 5)
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(self.phone.entry("", "e4").weight, 5)  # both: the higher

    def test_star_switched_off_stays_off(self):
        self.both_synced("e4 e5")
        book = self.pc.book()
        book.set_starred(self.pc.entry("", "e4", book), True)
        self.pc.sync()
        self.phone.sync()
        self.assertTrue(self.phone.book().is_starred(self.phone.entry("", "e4")))
        book = self.phone.book()
        book.set_starred(self.phone.entry("", "e4", book), False)
        self.phone.sync()
        self.pc.sync()
        self.assertFalse(self.pc.book().is_starred(self.pc.entry("", "e4")))

    def test_mastery_more_recent_training_wins(self):
        self.both_synced("e4 e5")
        board = chess.Board()
        e4 = board.parse_san("e4")
        for _ in range(3):
            self.pc.book().record_training(board, e4, "right", 100)
        self.phone.book().record_training(board, e4, "right", 120)
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(self.phone.book().mastery(self.phone.entry("", "e4"), 120), 1)
        self.pc.sync()
        self.assertEqual(self.pc.book().mastery(self.pc.entry("", "e4"), 120), 1)


class SameMoveTest(SyncTestCase):
    """Both devices change the same move, each something else about it: both
    changes survive. Star and training share one field of the book file."""

    def setUp(self):
        super().setUp()
        self.both_synced("e4 e5")
        self.board = chess.Board()
        self.e4 = self.board.parse_san("e4")

    def star(self, device, starred=True):
        book = device.book()
        book.set_starred(device.entry("", "e4", book), starred)

    def train(self, device, times=1, day=100):
        for _ in range(times):
            device.book().record_training(self.board, self.e4, "right", day)

    def sync_all(self):
        self.pc.sync()
        self.phone.sync()
        self.pc.sync()

    def assert_e4(self, weight=None, mastery=None, starred=None, day=100):
        for device in (self.pc, self.phone):
            book, entry = device.book(), device.entry("", "e4")
            if weight is not None:
                self.assertEqual(entry.weight, weight)
            if mastery is not None:
                self.assertEqual(book.mastery(entry, day), mastery)
            if starred is not None:
                self.assertEqual(book.is_starred(entry), starred)

    def test_star_here_weight_there(self):
        self.star(self.pc)
        book = self.phone.book()
        book.set_weight(self.phone.entry("", "e4", book), 7)
        self.sync_all()
        self.assert_e4(weight=7, starred=True)

    def test_star_here_training_there(self):
        self.star(self.pc)
        self.train(self.phone, times=3)
        self.sync_all()
        self.assert_e4(mastery=3, starred=True)

    def test_training_here_star_there(self):
        self.train(self.pc, times=3)
        self.star(self.phone)
        self.sync_all()
        self.assert_e4(mastery=3, starred=True)

    def test_star_taken_away_here_training_there(self):
        self.star(self.pc)
        self.sync_all()
        self.star(self.pc, False)
        self.train(self.phone, times=2)
        self.sync_all()
        self.assert_e4(mastery=2, starred=False)

    def test_weight_here_training_there(self):
        book = self.pc.book()
        book.set_weight(self.pc.entry("", "e4", book), 7)
        self.train(self.phone, times=2)
        self.sync_all()
        self.assert_e4(weight=7, mastery=2, starred=False)


class ResetTrainingTest(SyncTestCase):
    """The PC resets the training progress, the phone trains on: the moves
    trained there keep their progress, all others are reset."""

    def test_reset_here_training_there(self):
        self.both_synced("e4 e5", "d4 d5")
        board = chess.Board()
        e4, d4 = board.parse_san("e4"), board.parse_san("d4")
        for move in (e4, d4):
            for _ in range(3):
                self.pc.book().record_training(board, move, "right", 100)
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(self.phone.book().mastery(self.phone.entry("", "d4"), 100), 3)
        self.pc.book().reset_mastery()
        self.phone.book().record_training(board, e4, "right", 100)
        self.pc.sync()
        self.phone.sync()
        self.pc.sync()
        for device in (self.pc, self.phone):
            self.assertEqual(device.book().mastery(device.entry("", "e4"), 100), 4)  # trained since
            self.assertEqual(device.book().mastery(device.entry("", "d4"), 100), 0)  # reset


class DeletedLineTest(SyncTestCase):
    """The PC deletes the Sicilian, the phone works on the Najdorf meanwhile:
    the Najdorf stays, with the moves leading to it; the rest of the
    Sicilian (the Dragon) is gone."""

    NAJDORF = "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3"
    DRAGON = "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6"

    def setUp(self):
        super().setUp()
        self.both_synced(self.NAJDORF, self.DRAGON, "e4 e5 Nf3 Nc6")
        book = self.pc.book()
        book.delete(book.moves_deleted_with(self.pc.entry("e4", "c5", book)))
        self.assertFalse(self.pc.has("e4", "c5"))
        self.pc.sync()

    def assert_najdorf_without_dragon(self, device):
        board = chess.Board()
        for san in self.NAJDORF.split():  # every move of the line, from the start
            self.assertIsNotNone(device.entry(self._sans(board), san), f"{san} missing")
            board.push_san(san)
        self.assertFalse(device.has("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3", "g6"))
        self.assertTrue(device.has("e4 e5 Nf3", "Nc6"))

    @staticmethod
    def _sans(board):
        replay = chess.Board()
        sans = []
        for move in board.move_stack:
            sans.append(replay.san(move))
            replay.push(move)
        return " ".join(sans)

    def test_trained_only_your_moves(self):
        # training changes White's moves only; Black's moves on the way stay as they were
        book = self.phone.book()
        board = chess.Board()
        for san in self.NAJDORF.split():
            if board.turn == chess.WHITE:
                self.phone.entry(self._sans(board), san, book).learn = fmt.pack_mastery(3, 400)
            board.push_san(san)
        book.save()
        self.phone.sync()
        self.assert_najdorf_without_dragon(self.phone)
        self.pc.sync()
        self.assert_najdorf_without_dragon(self.pc)

    def test_weight_deep_in_the_line_only(self):
        book = self.phone.book()
        book.set_weight(self.phone.entry("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6", "Be3", book), 7)
        self.phone.sync()
        self.assert_najdorf_without_dragon(self.phone)
        self.assertEqual(self.phone.entry("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6", "Be3").weight, 7)

    def test_built_on_in_build_mode(self):
        self.phone.add(self.NAJDORF + " e5")
        self.phone.sync()
        self.assert_najdorf_without_dragon(self.phone)
        self.assertTrue(self.phone.has(self.NAJDORF, "e5"))

    def test_deleted_on_both_devices(self):
        book = self.phone.book()
        book.delete(book.moves_deleted_with(self.phone.entry("e4", "c5", book)))
        self.phone.sync()
        self.pc.sync()
        for device in (self.pc, self.phone):
            self.assertFalse(device.has("e4", "c5"))
            self.assertFalse(device.has("e4 c5", "Nf3"))
            self.assertTrue(device.has("e4 e5 Nf3", "Nc6"))
            self.assertEqual(device.sync().describe(), "W_test.bin: up to date")

    def test_note_in_the_deleted_line(self):
        # a note alone does not bring the line back, but its text is not
        # lost: it shows again once the line is back in the book
        self.phone.book().set_note(board_after(self.NAJDORF), "English Attack")
        self.phone.sync()
        self.pc.sync()
        for device in (self.pc, self.phone):
            self.assertFalse(device.has("e4", "c5"))
            self.assertEqual(device.book().note(board_after(self.NAJDORF)), "English Attack")

    def test_untouched_line_stays_deleted(self):
        self.phone.add("e4 e5 Nf3 Nc6 Bb5")
        self.phone.sync()
        self.assertFalse(self.phone.has("e4", "c5"))
        self.assertFalse(self.phone.has("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3", "a6"))
        self.assertTrue(self.phone.has("e4 e5 Nf3 Nc6", "Bb5"))


class NotesTest(SyncTestCase):
    def test_notes_both_ways(self):
        self.both_synced("e4 e5")
        self.pc.book().set_note(board_after("e4"), "King's pawn")
        self.phone.book().set_note(board_after("e4 e5"), "Open game")
        self.pc.sync()
        self.phone.sync()
        self.pc.sync()
        for device in (self.pc, self.phone):
            book = device.book()
            self.assertEqual(book.note(board_after("e4")), "King's pawn")
            self.assertEqual(book.note(board_after("e4 e5")), "Open game")

    def test_a_training_hint_of_an_older_version_is_not_doubled(self):
        """OTB up to 1.7 has a hint beside the note; here it is part of the
        note, whichever device still writes it."""
        self.both_synced("e4 e5")
        self.pc.book().set_note(board_after("e4"), "King's pawn")
        self.pc.sync()
        path = fmt.notes_path(self.pc.path)
        with open(path, encoding="utf-8") as f:
            document = json.load(f)
        for note in document["notes"].values():
            note["hint"] = "Centre first"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(document, f)
        for device in (self.pc, self.phone, self.pc, self.phone):
            device.sync()
        for device in (self.pc, self.phone):
            self.assertEqual(device.book().note(board_after("e4")), "King's pawn\nCentre first")

    def test_same_note_changed_on_both_keeps_both(self):
        self.both_synced("e4 e5")
        self.pc.book().set_note(board_after("e4"), "PC")
        self.phone.book().set_note(board_after("e4"), "Phone")
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(self.phone.book().note(board_after("e4")), "Phone\n\nPC")

    def test_deleted_note_stays_deleted(self):
        self.both_synced("e4 e5")
        self.pc.book().set_note(board_after("e4"), "Old")
        self.pc.sync()
        self.phone.sync()
        self.phone.book().set_note(board_after("e4"), "")
        self.phone.sync()
        self.pc.sync()
        self.assertEqual(self.pc.book().note(board_after("e4")), "")
        self.assertFalse(os.path.exists(fmt.notes_path(self.pc.path)))


    def test_note_deleted_here_edited_there_is_kept(self):
        for deleting, editing in ((self.pc, self.phone), (self.phone, self.pc)):
            with self.subTest(deleting=os.path.basename(os.path.dirname(deleting.path))):
                if not os.path.exists(self.pc.path):
                    self.both_synced("e4 e5")
                self.pc.book().set_note(board_after("e4"), "Old")
                self.pc.sync()
                self.phone.sync()
                deleting.book().set_note(board_after("e4"), "")
                editing.book().set_note(board_after("e4"), "Edited")
                self.pc.sync()
                self.phone.sync()
                self.pc.sync()
                for device in (self.pc, self.phone):
                    self.assertEqual(device.book().note(board_after("e4")), "Edited")


class ConcurrentTest(SyncTestCase):
    def test_server_changed_meanwhile_merges_again(self):
        self.both_synced("e4 e5")
        self.pc.add("c4")
        self.phone.add("d4")
        self.server.before_put = lambda: self.pc.sync()  # the PC syncs just before the phone writes
        self.phone.sync()
        self.assertTrue(self.phone.has("", "c4"))
        self.pc.sync()
        self.assertTrue(self.pc.has("", "d4"))


class OpenFromDriveTest(SyncTestCase):
    """A device that does not have the books yet."""

    def open(self, device, name="W_test.bin", replace=False):
        return sync.open_book(self.server, device.state, device.path, name, replace)

    def upload(self):
        self.pc.create("e4 e5", "d4")
        self.pc.book().set_note(board_after("e4"), "King's pawn")
        self.pc.sync()

    def test_list(self):
        self.upload()
        black = Device(self.dir, "pc-black", self.server, "B_test.bin")
        black.create("c4 e5", color="Black")
        black.sync()
        books = sync.list_books(self.server)
        self.assertEqual([(b.name, b.color, b.side, b.moves) for b in books],
                         [("B_test.bin", "Black", "Black", 2), ("W_test.bin", "White", "White", 3)])

    def test_side_without_a_color(self):
        self.assertEqual(sync.DriveBook("b_x.bin", None, 1, "").side, "Black")
        self.assertIsNone(sync.DriveBook("x.bin", None, 1, "").side)
        self.assertIsNone(sync.DriveBook("WB_x.bin", "Both", 1, "").side)

    def test_open_brings_book_and_notes_and_syncs_from_then_on(self):
        self.upload()
        self.open(self.phone)
        self.assertTrue(self.phone.has("e4", "e5"))
        self.assertEqual(self.phone.book().note(board_after("e4")), "King's pawn")
        self.assertEqual(self.phone.sync().describe(), "W_test.bin: up to date")
        self.phone.add("c4")
        self.phone.sync()  # no question: it is known to be the same book
        self.pc.sync()
        self.assertTrue(self.pc.has("", "c4"))

    def test_deletion_after_opening_is_a_deletion(self):
        self.upload()
        self.open(self.phone)
        book = self.phone.book()
        book.delete(book.moves_deleted_with(self.phone.entry("", "d4", book)))
        self.phone.sync()
        self.pc.sync()
        self.assertFalse(self.pc.has("", "d4"))

    def test_the_same_book_here_is_merged_not_overwritten(self):
        self.upload()
        self.open(self.phone)
        self.phone.add("c4")
        self.open(self.phone)
        self.assertTrue(self.phone.has("", "c4"))

    def test_another_book_here_is_replaced_only_when_told(self):
        self.upload()
        self.phone.create("Nf3")
        self.phone.book().set_note(board_after("Nf3"), "Reti")
        with open(self.phone.path, "rb") as f:
            before = f.read()
        with self.assertRaises(sync.Occupied):
            self.open(self.phone)
        with open(self.phone.path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.open(self.phone, replace=True)
        self.assertFalse(self.phone.has("", "Nf3"))
        self.assertEqual(self.phone.book().note(board_after("Nf3")), "")
        self.assertIsNone(self.phone.book().notes_problem)

    def test_an_empty_book_here_makes_way(self):
        self.upload()
        self.phone.create()
        self.open(self.phone)
        self.assertTrue(self.phone.has("", "d4"))

    def test_gone_or_unusable_names(self):
        with self.assertRaisesRegex(sync.SyncError, "no longer"):
            self.open(self.phone, "W_gone.bin")
        with self.assertRaisesRegex(sync.SyncError, "this name"):
            self.open(self.phone, "../W_x.bin")

    def test_an_empty_book_is_not_uploaded(self):
        self.pc.create()
        self.assertTrue(self.pc.sync().empty)
        self.assertEqual(self.server.files, {})

    def test_an_empty_book_here_is_pointed_out(self):
        self.upload()
        self.phone.create()
        with self.assertRaises(sync.Decision) as asked:
            self.phone.sync()
        self.assertTrue(asked.exception.empty)
        self.assertIn("empty", asked.exception.reason)


class BrokenConnectionTest(unittest.TestCase):
    """A server that announces a file and closes the connection before
    sending it (IncompleteRead), the first `failures` times."""

    def serve(self, failures):
        import http.server
        import threading

        calls = {"n": 0}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                calls["n"] += 1
                body = b"x" * 1000
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("ETag", '"1"')
                self.end_headers()
                if calls["n"] > failures:
                    self.wfile.write(body)
                self.close_connection = True

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        return f"http://127.0.0.1:{server.server_port}/file", calls

    def setUp(self):
        self.sleep = sync.time.sleep
        sync.time.sleep = lambda s: None
        self.addCleanup(setattr, sync.time, "sleep", self.sleep)

    def test_tried_again(self):
        url, calls = self.serve(failures=1)
        status, _, body = sync.http_request("GET", url, what="reading W_e4.bin")
        self.assertEqual((status, len(body), calls["n"]), (200, 1000, 2))

    def test_gives_up_with_a_clear_message(self):
        url, calls = self.serve(failures=99)
        with self.assertRaises(sync.SyncError) as failed:
            sync.http_request("GET", url, what="reading W_e4.bin")
        self.assertIn("broke off during reading W_e4.bin", str(failed.exception))
        self.assertEqual(calls["n"], sync.TRIES)
