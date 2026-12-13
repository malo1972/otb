"""One interface for the book logic, so the same tests check it twice:

- CoreBook: the Book class of otb_core directly, as another front end
  (e.g. an Android app) would use it;
- AppBook: through the desktop app's own code paths (MainWindow, no window
  shown): the move list as displayed, play_move in build mode, Edit weight,
  Delete with its question, Search by FEN. Dialogs are answered automatically."""
from __future__ import annotations

import re
from unittest import mock

import chess
import chess.polyglot
from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox

import otb
import otb_core
from otb_core import Book, encode_move

_app = QApplication.instance() or QApplication([])


def _entry(book: Book, board: chess.Board, move: chess.Move) -> otb_core.BookEntry:
    code = encode_move(board, move)
    return next(e for e in book.entries_at(board) if (e.from_square, e.to_square, e.promotion) == code)


class CoreBook:
    def __init__(self, path: str):
        self.book = Book.open(path)

    @property
    def color(self) -> str | None:
        return self.book.color

    def entry_tuples(self):
        return [(e.key, e.from_square, e.to_square, e.promotion, e.weight, e.learn) for e in self.book.entries]

    def moves_at(self, board: chess.Board) -> list[tuple[str, int, bool]]:
        """(SAN, weight, leads to a transposition), as the move list shows them."""
        return [(board.san(move), entry.weight, self.book.leads_to_transposition(entry))
                for entry, move in self.book.moves_at(board)]

    def path_to(self, board: chess.Board):
        return self.book.path_to(chess.polyglot.zobrist_hash(board))

    def lines_to(self, board: chess.Board, limit: int = 500):
        move_lists, truncated = self.book.lines_to(chess.polyglot.zobrist_hash(board), limit)
        return sorted(chess.Board().variation_san(m) for m in move_lists), truncated

    def add_move(self, board: chess.Board, move: chess.Move) -> None:
        self.book.add_move(board, move)

    def set_weight(self, board: chess.Board, move: chess.Move, weight: int) -> None:
        self.book.set_weight(_entry(self.book, board, move), weight)

    def deleted_with(self, board: chess.Board, move: chess.Move) -> int:
        return len(self.book.moves_deleted_with(_entry(self.book, board, move)))

    def delete(self, board: chess.Board, move: chess.Move) -> None:
        self.book.delete(self.book.moves_deleted_with(_entry(self.book, board, move)))

    def import_pgn(self, pgn_path: str, players=None, color: str = "Both"):
        return self.book.import_pgn(pgn_path, None, players, color)

    def close(self) -> None:
        pass


class AppBook(CoreBook):
    def __init__(self, path: str):
        self.w = otb.MainWindow(path)

    @property
    def book(self) -> Book:
        return self.w.book

    def _go_to(self, board: chess.Board) -> None:
        self.w._load_line(board.move_stack)

    def moves_at(self, board: chess.Board):
        self._go_to(board)
        moves = []
        for i in range(self.w.move_list.count()):
            san, weight = re.fullmatch(r"(\S+) \((\d+)\)", self.w.move_list.item(i).text()).groups()
            moves.append((san, int(weight)))
        # a transposition is marked in the score sheet, after the move is played
        out = []
        for san, weight in moves:
            after = board.copy()
            after.push_san(san)
            self._go_to(after)
            row, col = divmod(len(after.move_stack) - 1, 2)
            marked = self.w.line_table.item(row, col).data(otb.LineTable.TRANSPOSITION_ROLE)
            out.append((san, weight, bool(marked)))
        self._go_to(board)
        return out

    def path_to(self, board: chess.Board):
        self._go_to(chess.Board())
        message = self.w._search_fen(board.fen())
        return None if message.startswith("Position not found") else list(self.w.game_moves)

    def add_move(self, board: chess.Board, move: chess.Move) -> None:
        self._go_to(board)
        self.w.mode = "BUILD"
        self.w.play_move(move)

    def set_weight(self, board: chess.Board, move: chess.Move, weight: int) -> None:
        self._go_to(board)
        with mock.patch.object(QInputDialog, "getInt", return_value=(weight, True)):
            self.w._edit_weight(_entry(self.book, board, move))

    def _ask_delete(self, board, move, answer):
        """Runs Delete; returns how many moves the question says go with it."""
        self._go_to(board)
        asked = []

        def question(parent, title, text, *args):
            asked.append(text)
            return answer

        with mock.patch.object(QMessageBox, "question", side_effect=question):
            self.w._delete_move(_entry(self.book, board, move))
        following = re.search(r"and (\d+) following", asked[0])
        return 1 + (int(following.group(1)) if following else 0)

    def deleted_with(self, board: chess.Board, move: chess.Move) -> int:
        return self._ask_delete(board, move, QMessageBox.StandardButton.No)

    def delete(self, board: chess.Board, move: chess.Move) -> None:
        self._ask_delete(board, move, QMessageBox.StandardButton.Yes)

    def import_pgn(self, pgn_path: str, players=None, color: str = "Both"):
        result = self.book.import_pgn(pgn_path, None, players, color)
        self.w.refresh()
        return result

    def close(self) -> None:
        self.w.deleteLater()


def open_book(path: str, adapter=CoreBook):
    return adapter(path)
