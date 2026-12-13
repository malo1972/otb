# Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
"""Bridge between the Flutter app and the shared book logic (core/otb_core.py).
Called from Kotlin (MainActivity) through Chaquopy; every function takes and
returns plain strings, the results as JSON.

A position is given as its line from the starting position: UCI moves
separated by spaces ("" = starting position)."""

import json

import chess
import chess.polyglot

from otb_core import MAX_WEIGHT, Book, load_book, scan_pgn_players

_book: Book | None = None


def open_book(path: str) -> str:
    """Opens a Polyglot book; it stays open for book_moves."""
    global _book
    _book = Book.open(path)
    return json.dumps({"color": _book.color, "entries": len(_book.entries)})


def book_color(path: str) -> str:
    """The color marker of a book file ("White", "Black", "Both" or null),
    without replacing the open book: used to check a picked file."""
    _, color = load_book(path)
    return json.dumps({"color": color})


def book_moves(line: str) -> str:
    """The book moves of the position after `line`, most weighted first:
    [{"uci": "g1f3", "san": "Nf3", "weight": 12}, ...]. Castling is given
    as the king's own move (e1g1), the way the board expects it."""
    if _book is None:
        return "[]"
    board = chess.Board()
    for uci in line.split():
        board.push_uci(uci)
    moves = []
    for entry, move in _book.moves_at(board):
        san = board.san(move)
        moves.append({"uci": board.parse_san(san).uci(), "san": san, "weight": entry.weight})
    return json.dumps(moves)


# --- build mode: every change is written to the book file at once ----------


def _board(line: str) -> chess.Board:
    board = chess.Board()
    for uci in line.split():
        board.push_uci(uci)
    return board


def _entry(line: str, uci: str):
    """The book entry of the move `uci` after `line` (None if not in the book)."""
    board = _board(line)
    move = board.parse_uci(uci)
    for entry, book_move in _book.moves_at(board):
        if book_move == move:
            return entry
    return None


def add_move(line: str, uci: str) -> str:
    """Adds the move to the book, or raises its weight by one."""
    board = _board(line)
    _book.add_move(board, board.parse_uci(uci))
    return "{}"


def set_weight(line: str, uci: str, weight: str) -> str:
    entry = _entry(line, uci)
    if entry is not None:
        _book.set_weight(entry, max(1, min(int(weight), MAX_WEIGHT)))
    return "{}"


def delete_count(line: str, uci: str) -> str:
    """How many following moves would go with the move (for the question)."""
    entry = _entry(line, uci)
    following = len(_book.moves_deleted_with(entry)) - 1 if entry is not None else 0
    return json.dumps({"following": following})


def delete_move(line: str, uci: str) -> str:
    """Deletes the move and every move that can no longer be reached."""
    entry = _entry(line, uci)
    if entry is not None:
        _book.delete(_book.moves_deleted_with(entry))
    return "{}"


def pgn_players(path: str) -> str:
    """The players of a PGN file, most games first: [{"name", "games"}]."""
    players = scan_pgn_players(path)
    ranked = sorted(players.items(), key=lambda p: (-sum(p[1]), p[0].lower()))
    return json.dumps([{"name": name, "games": sum(counts)} for name, counts in ranked])


def import_pgn(path: str, players_json: str, color: str) -> str:
    """Imports the PGN file into the open book. players_json: a JSON list of
    names (empty = every game); color: "White", "Black" or "Both"."""
    global _book
    players = set(json.loads(players_json))
    try:
        result = _book.import_pgn(path, None, players or None, color)
    except Exception:
        _book = Book.open(_book.path)  # drop the half-done import
        raise
    imported, games, moves = result
    return json.dumps({"imported": imported, "games": games, "moves": moves})


def new_book(path: str, color: str) -> str:
    """Writes an empty book with the color marker ("White" or "Black"),
    replacing any file at path; open_book then opens it."""
    Book.create(path, color)
    return "{}"


def transpositions_to(line: str) -> str:
    """Every move order from the starting position to the position after
    `line`, as the desktop's Transpositions window lists them:
    {"lines": [{"uci": [...], "san": [...]}, ...], "truncated": bool}
    (at most 500 lines)."""
    return _move_orders(chess.polyglot.zobrist_hash(_board(line)))


def _move_orders(key: int) -> str:
    paths, truncated = _book.lines_to(key)
    lines = []
    for moves in paths:
        board = chess.Board()
        ucis, sans = [], []
        for move in moves:
            sans.append(board.san(move))
            ucis.append(move.uci())
            board.push(move)
        lines.append({"uci": ucis, "san": sans})
    return json.dumps({"lines": lines, "truncated": truncated})


def transposition_plies(line: str) -> str:
    """The plies of `line` after which the position is reached by more than
    one move order of the book: {"plies": [3, 6, ...]} (1 = after the first
    move)."""
    if _book is None:
        return json.dumps({"plies": []})
    keys = _book.transposition_keys()
    board = chess.Board()
    plies = []
    for ply, uci in enumerate(line.split(), start=1):
        board.push_uci(uci)
        if chess.polyglot.zobrist_hash(board) in keys:
            plies.append(ply)
    return json.dumps({"plies": plies})
