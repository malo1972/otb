"""Syncing by itself: changes made while a sync is at work, the question
before many moves are deleted, when to sync (AutoSync), and the desktop
window and the Android bridge doing it, with an in-memory Drive."""
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import chess
from PyQt6.QtWidgets import QApplication

import otb
import otb_core as fmt
import otb_sync as sync
from tests.fixtures import board_after
from tests.test_sync import Device, FakeServer, SyncTestCase

_app = QApplication.instance() or QApplication([])
FIRST_MOVES = [m.uci() for m in chess.Board().legal_moves]


def add_many(device, count):
    """`count` moves: every first move, and answers to it."""
    book = device.book()
    board, added = chess.Board(), 0
    for first in list(board.legal_moves):
        for move in [None, *board_after(board.san(first)).legal_moves]:
            if added == count:
                return
            if move is None:
                book.add_move(board, first)
            else:
                board.push(first)
                book.add_move(board, move)
                board.pop()
            added += 1


class ChangedMeanwhileTest(SyncTestCase):
    """The user goes on while the sync waits for Google."""

    def during_the_upload(self, change):
        self.server.before_put = change
        return self.pc.sync()

    def test_a_move_played_meanwhile_stays_and_goes_next_time(self):
        self.both_synced("e4 e5")
        self.phone.add("c4")
        self.phone.sync()
        self.pc.add("d4")
        result = self.during_the_upload(lambda: self.pc.add("Nf3"))
        self.assertIsNone(result.stamp)
        for san in ("c4", "d4", "Nf3"):
            self.assertTrue(self.pc.has("", san), san)
        self.assertEqual(self.pc.sync().sent, 1)
        self.phone.sync()
        self.assertTrue(self.phone.has("", "Nf3"))

    def test_a_move_deleted_meanwhile_stays_deleted(self):
        self.both_synced("e4 e5")
        self.pc.add("d4")

        def delete():
            book = self.pc.book()
            book.delete([self.pc.entry("", "d4", book)])

        self.during_the_upload(delete)
        self.assertFalse(self.pc.has("", "d4"))
        self.pc.sync()
        self.phone.sync()
        self.assertFalse(self.pc.has("", "d4") or self.phone.has("", "d4"))

    def test_training_and_notes_meanwhile(self):
        self.both_synced("e4 e5")
        self.phone.add("c4")
        self.phone.sync()
        self.pc.add("d4")

        def work():
            book = self.pc.book()
            book.record_training(chess.Board(), chess.Move.from_uci("e2e4"), "right", 360)
            book.set_note(chess.Board(), "typed meanwhile")

        self.during_the_upload(work)
        self.assertTrue(self.pc.has("", "c4"))
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(fmt.unpack_mastery(self.phone.entry("", "e4").learn), (1, 360))
        self.assertEqual(self.phone.book().note(chess.Board()), "typed meanwhile")

    def test_the_first_upload(self):
        self.pc.create("e4")
        self.during_the_upload(lambda: self.pc.add("d4"))
        self.assertTrue(self.pc.has("", "d4"))
        self.assertEqual(self.pc.sync().sent, 1)

    def test_another_book_put_in_its_place_is_left_alone(self):
        self.both_synced("e4 e5")
        self.pc.add("d4")

        def replace():
            self.pc.create("c4")
            self.pc.book().set_note(chess.Board(), "another one")  # gives it an ID of its own

        self.assertIsNone(self.during_the_upload(replace).stamp)
        self.assertTrue(self.pc.has("", "c4"))
        self.assertFalse(self.pc.has("", "e4"))
        with self.assertRaises(sync.Decision):
            self.pc.sync()

    def test_an_open_book_and_syncs_in_another_thread(self):
        self.both_synced("e4 e5")
        book = self.pc.book()  # the open one: changed here, synced there
        stop, errors = threading.Event(), []

        def syncing():
            try:
                while not stop.is_set():
                    self.pc.sync()
                    self.phone.sync()
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        thread = threading.Thread(target=syncing)
        thread.start()
        for uci in FIRST_MOVES:
            book.add_move(chess.Board(), chess.Move.from_uci(uci))
            phone = self.phone.book()
            phone.add_move(board_after("e4"), chess.Move.from_uci("e7e6"))
        stop.set()
        thread.join()
        self.assertEqual(errors, [])
        self.pc.sync()
        self.phone.sync()
        self.pc.sync()
        for device in (self.pc, self.phone):
            self.assertEqual(len(device.book().moves_at(chess.Board())), 20)
            self.assertTrue(device.has("e4", "e6"))
        self.assertEqual(self.pc.entry("", "d4").weight, 1)
        self.assertEqual(self.pc.entry("", "e4").weight, 2)


class ManyDeletesTest(SyncTestCase):
    def old_copy_put_back(self, added):
        self.both_synced("e4 e5")
        old = self.pc.path + ".old"
        shutil.copy(self.pc.path, old)
        add_many(self.pc, added)
        self.pc.sync()
        self.phone.sync()
        shutil.copy(old, self.pc.path)

    def test_an_old_copy_asks_and_changes_nothing(self):
        self.old_copy_put_back(40)
        before = dict(self.server.files)
        with self.assertRaises(sync.Decision) as asked:
            self.pc.sync()
        self.assertGreater(asked.exception.deletes, 30)
        self.assertEqual(self.server.files, before)

    def test_keep(self):
        self.old_copy_put_back(40)
        moves = len(self.phone.book().entries)
        self.pc.sync("keep")
        self.phone.sync()
        self.assertEqual(len(self.pc.book().entries), moves)
        self.assertEqual(len(self.phone.book().entries), moves)
        self.assertEqual(self.pc.sync().describe(), "W_test.bin: up to date")

    def test_delete_everywhere_asks_once(self):
        self.old_copy_put_back(40)
        self.pc.sync("delete")
        self.phone.sync()  # not asked again there
        self.assertEqual(len(self.phone.book().entries), 2)

    def test_a_few_moves_don_t_ask(self):
        self.old_copy_put_back(15)
        self.pc.sync()
        self.assertEqual(len(self.pc.book().entries), 2)

    def test_how_many(self):
        self.assertFalse(sync._many(20, 30))
        self.assertTrue(sync._many(21, 30))
        self.assertFalse(sync._many(21, 5000))
        self.assertFalse(sync._many(100, 5000))
        self.assertTrue(sync._many(101, 5000))  # a big book: 5 % would be 250 moves

    def test_open_from_drive_brings_them_back(self):
        self.old_copy_put_back(40)
        sync.open_book(self.server, self.pc.state, self.pc.path, self.pc.name)
        self.assertEqual(len(self.pc.book().entries), len(self.phone.book().entries))


class NoteTextsTest(SyncTestCase):
    def test_a_text_containing_the_other_is_not_doubled(self):
        self.both_synced("e4 e5")
        self.pc.book().set_note(chess.Board(), "Castle")
        self.phone.book().set_note(chess.Board(), "Castle short")
        self.pc.sync()
        self.phone.sync()
        self.assertEqual(self.phone.book().note(chess.Board()), "Castle short")


class AutoSyncTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-auto-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "a.bin")
        self.now = 1000.0
        self.auto = sync.AutoSync(lambda: self.now)
        self.book = fmt.Book.create(self.path, "White")
        self.auto.done(self.path, fmt.file_stamps(self.path))

    def change(self):
        self.book.add_move(chess.Board(), chess.Move.from_uci("e2e4"))

    def due_after(self, seconds):
        self.now += seconds
        return bool(self.auto.due([self.path]))

    def test_ten_seconds_after_the_last_change(self):
        self.assertFalse(self.due_after(100))
        self.change()
        self.assertFalse(self.due_after(0))
        self.assertFalse(self.due_after(6))
        self.change()
        self.assertFalse(self.due_after(6))
        self.assertTrue(self.due_after(10))
        self.auto.done(self.path, fmt.file_stamps(self.path))
        self.assertFalse(self.due_after(100))

    def test_every_minute_while_changes_go_on(self):
        synced = 0
        for _ in range(100):  # a training: an answer every 4 seconds
            self.change()
            if self.due_after(4):
                synced += 1
                self.auto.done(self.path, fmt.file_stamps(self.path))
        self.assertIn(synced, (5, 6))

    def test_offline_waits_a_minute(self):
        self.change()
        self.due_after(0)
        self.assertTrue(self.due_after(10))
        self.auto.failed(offline=True)
        self.assertFalse(self.due_after(50))
        self.assertTrue(self.due_after(11))

    def test_a_question_waits_for_the_user_or_the_next_change(self):
        self.change()
        self.auto.asking(self.path)
        self.assertFalse(self.due_after(0) or self.due_after(1000))
        self.assertEqual(self.auto.unsynced([self.path]), [self.path])
        self.assertEqual(self.auto.to_send([self.path]), [])
        self.change()
        self.assertEqual(self.auto.to_send([self.path]), [self.path])

    def test_changed_during_the_sync(self):
        self.auto.done(self.path, None)
        self.assertEqual(self.auto.unsynced([self.path]), [self.path])


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="otb-auto-window-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.server = FakeServer()
        self.phone = Device(self.dir, "phone", self.server, "book.bin")
        self.phone.create("e4 e5 Nf3", "d4 d5")
        self.phone.sync()
        self.path = os.path.join(self.dir, "book.bin")
        shutil.copy(self.phone.path, self.path)
        otb._settings().clear()
        self.addCleanup(otb._settings().clear)
        otb._settings().setValue("google_refresh_token", "token")
        otb._settings().setValue("white_book", self.path)
        for patch in (mock.patch.object(otb, "GoogleDrive", lambda token: self.server),
                      mock.patch.object(otb.MainWindow, "_sync_state_dir",
                                        staticmethod(lambda: os.path.join(self.dir, "state"))),
                      mock.patch.object(sync.AutoSync, "QUIET_S", 0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.window = otb.MainWindow(self.path)
        self.addCleanup(self.window.close)
        self.window._sync_watch.stop()  # the test asks itself
        self.settle()
        self.assertEqual(self.window._sync_state, "synced")

    def settle(self):
        end = time.monotonic() + 10
        _app.processEvents()
        while self.window._sync_state in (None, "syncing") and time.monotonic() < end:
            _app.processEvents()
            time.sleep(0.005)

    def play(self, san):
        self.window.book.add_move(chess.Board(), chess.Board().parse_san(san))

    def test_a_change_is_sent_without_locking_the_window(self):
        self.play("c4")
        self.window._check_synced()
        self.assertEqual(self.window._sync_state, "syncing")
        self.assertTrue(self.window.centralWidget().isEnabled())
        self.settle()
        self.assertEqual(self.window._sync_state, "synced")
        self.phone.sync()
        self.assertTrue(self.phone.has("", "c4"))

    def test_a_training_goes_on(self):
        self.window._set_mode("TRAIN")
        training = self.window.training
        self.phone.add("b3")
        self.phone.sync()
        self.play("c4")
        self.window._check_synced()
        self.settle()
        self.assertIs(self.window.training, training)
        self.assertEqual(self.window._sync_state, "synced")
        self.assertEqual(len(self.window.book.moves_at(chess.Board())), 4)  # b3 is there

    def test_many_deletes_wait_for_a_sync_by_hand(self):
        old = self.path + ".old"
        shutil.copy(self.path, old)
        add_many(self.phone, 40)
        self.phone.sync()
        self.window._sync_books(quiet=True)
        self.settle()
        shutil.copy(old, self.path)
        self.window._check_synced()
        self.settle()
        self.assertEqual(self.window._sync_state, "problem")  # needs the user
        self.window._check_synced()
        self.assertEqual(self.window._sync_state, "problem")  # not asked for again and again
        with mock.patch.object(self.window, "_ask_sync_decision", return_value=None):  # not now
            self.window._sync_books()
            self.settle()
        self.assertEqual(self.window._sync_state, "problem")
        with mock.patch.object(self.window, "_ask_sync_decision", return_value="keep") as asked:
            self.window._sync_books()
            self.settle()
        self.assertGreater(asked.call_args.args[0].deletes, 20)
        self.assertEqual(self.window._sync_state, "synced")
        self.assertEqual(len(self.window.book.entries), len(self.phone.book().entries))

    def test_a_sync_by_hand_during_one_in_the_background(self):
        self.play("c4")
        self.window._check_synced()
        with mock.patch.object(self.window, "_sync_books", wraps=self.window._sync_books) as by_hand:
            self.window._sync_books()
            self.settle()
            self.assertEqual(by_hand.call_count, 2)  # the click, and again once the other was done
        self.settle()
        self.assertEqual(self.window._sync_state, "synced")

    def test_offline(self):
        with mock.patch.object(self.server, "check", side_effect=sync.Offline("no connection")):
            self.play("c4")
            self.window._check_synced()
            self.settle()
            self.assertEqual(self.window._sync_state, "offline")
            self.window._check_synced()
            self.assertEqual(self.window._sync_state, "offline")  # not again at once

    def test_closing_sends_the_rest(self):
        self.play("c4")
        self.window.close()
        self.assertTrue(self.window.sync_on_exit())
        self.phone.sync()
        self.assertTrue(self.phone.has("", "c4"))

    def test_closing_during_a_sync(self):
        self.play("c4")
        self.window._check_synced()
        self.play("b3")
        self.window.close()
        self.assertTrue(self.window.sync_on_exit())
        self.phone.sync()
        self.assertTrue(self.phone.has("", "b3"))

    def test_closing_does_not_wait_for_ever(self):
        self.play("c4")
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(otb, "EXIT_SYNC_S", 0.2), \
                mock.patch.object(self.server, "check", side_effect=lambda: release.wait(5)):
            self.assertFalse(self.window.sync_on_exit())

    def test_the_mode_changed_during_a_sync_stays(self):
        """Train left while the window's sync runs: it must not go on
        training behind View mode; and the other
        way round, training goes on with the merged book."""
        w = self.window
        w._set_mode("TRAIN")
        self.assertIsNotNone(w.training)
        w._sync_books(quiet=True)
        self.assertEqual(w._sync_state, "syncing")
        w._set_mode("VIEW")
        self.settle()
        self.assertIsNone(w.training)
        w._sync_books(quiet=True)
        self.assertEqual(w._sync_state, "syncing")
        w._set_mode("TRAIN")
        self.settle()
        self.assertIs(w.training.book, w.book)

    def test_closing_with_everything_synced_asks_google_nothing(self):
        with mock.patch.object(self.server, "check") as check:
            self.assertTrue(self.window.sync_on_exit())
        check.assert_not_called()


class BridgeTest(SyncTestCase):
    """The Android app's bridge (the same calls the app makes)."""

    def setUp(self):
        super().setUp()
        folder = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                              "mobile", "android", "app", "src", "main", "python")
        sys.path.insert(0, folder)
        self.addCleanup(sys.path.remove, folder)
        self.bridge = importlib.import_module("otb_bridge")
        self.bridge._auto_sync = None
        patch = mock.patch.object(sync, "GoogleDrive", lambda *a, **k: self.server)
        patch.start()
        self.addCleanup(patch.stop)
        self.both_synced("e4 e5", "d4")

    def check(self):
        return json.loads(self.bridge.sync_check(json.dumps([self.phone.path])))

    def sync(self, decision=""):
        return json.loads(self.bridge.sync_book(
            "token", "access", os.path.join(self.dir, "bridge"), self.phone.path, self.phone.name, decision))

    def test_change_sync_and_refresh(self):
        self.bridge.open_book(self.phone.path)
        self.assertEqual(self.sync()["status"], "ok")
        self.assertEqual(self.check()["unsynced"], [])
        self.bridge.train_start("", "White")
        self.bridge.add_move("", "c2c4")
        self.assertEqual(self.check()["send"], [self.phone.path])
        self.pc.add("b3")
        self.pc.sync()
        self.sync()
        self.assertEqual(self.check()["unsynced"], [])
        self.assertTrue(json.loads(self.bridge.refresh_book())["changed"])
        self.assertFalse(json.loads(self.bridge.refresh_book())["changed"])
        self.assertIn("b3", [m["san"] for m in json.loads(self.bridge.book_moves(""))])
        self.assertIsNotNone(self.bridge._session)  # the training goes on

    def unsaved(self):
        return json.loads(self.bridge.is_unsaved(self.phone.path))["unsaved"]

    def test_unsaved_until_synced_or_exported(self):
        """Open Book warns before it replaces a book with changes that are only in the app."""
        path = self.phone.path
        self.assertTrue(self.unsaved())  # never saved from the app
        self.sync()
        self.assertFalse(self.unsaved())
        self.bridge.open_book(path)
        self.assertFalse(self.unsaved())
        self.bridge.add_move("", "c2c4")
        self.assertTrue(self.unsaved())
        self.bridge.mark_saved(path, False)  # exported; there are no notes to leave out
        self.assertFalse(self.unsaved())
        self.bridge.set_note("", "a note")
        self.assertTrue(self.unsaved())
        self.bridge.mark_saved(path, False)  # the book alone: its note would be lost
        self.assertTrue(self.unsaved())
        self.bridge.mark_saved(path, True)
        self.assertFalse(self.unsaved())

    def test_unsaved_after_opening_a_file_or_a_new_book(self):
        path = self.phone.path
        picked = path + ".picked"
        shutil.copy(self.pc.path, picked)
        self.bridge.install_book(picked, path)
        self.bridge.open_book(path)
        self.assertFalse(self.unsaved())
        self.bridge.add_move("", "c2c4")
        self.assertTrue(self.unsaved())
        self.bridge.new_book(path, "White")  # empty: nothing to lose
        self.assertFalse(self.unsaved())

    def test_many_deletes(self):
        self.sync()
        old = self.phone.path + ".old"
        shutil.copy(self.phone.path, old)
        add_many(self.pc, 40)
        self.pc.sync()
        self.sync()
        shutil.copy(old, self.phone.path)
        answer = self.sync()
        self.assertEqual(answer["status"], "decide")
        self.assertGreater(answer["deletes"], 20)
        self.assertEqual(self.check()["send"], [])
        self.assertEqual(self.check()["waiting"], [self.phone.path])
        self.assertEqual(self.sync("keep")["status"], "ok")
        self.assertEqual(self.check()["waiting"], [])
        self.assertEqual(self.check()["unsynced"], [])


if __name__ == "__main__":
    unittest.main()
