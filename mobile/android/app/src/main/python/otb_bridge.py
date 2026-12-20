# Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
"""Bridge between the Flutter app and the shared book logic (core/otb_core.py).
Called from Kotlin (MainActivity) through Chaquopy; every function takes and
returns plain strings, the results as JSON.

A position is given as its line from the starting position: UCI moves
separated by spaces ("" = starting position)."""

import json
import os
import pkgutil
import zipfile

import chess
import chess.polyglot

from otb_core import (
    MAX_WEIGHT,
    Book,
    OpeningNames,
    TrainingSession,
    load_book,
    mastery_day,
    notes_path,
    read_package,
    scan_pgn_players,
    unpack_package,
)

_book: Book | None = None


def open_book(path: str) -> str:
    """Opens a Polyglot book; it stays open for book_moves."""
    global _book, _session
    _book = Book.open(path)
    _session = None  # a training belongs to the book it started in
    return json.dumps({"color": _book.color, "entries": len(_book.entries),
                       "notes_problem": _book.notes_problem})


def inspect_book(path: str) -> str:
    """What a picked file is, without opening it as the book:
    {"package": true, "color": ..., "name": "Najdorf.bin", "notes": 12} for
    an .otb file (book with notes), {"package": false, "color": ...} for a
    Polyglot book. Raises ValueError for a damaged package."""
    if zipfile.is_zipfile(path):
        manifest, _, _ = read_package(path)
        return json.dumps({"package": True, "color": manifest.get("color"),
                           "name": manifest.get("name"), "notes": manifest.get("notes", 0)})
    _, color = load_book(path)
    return json.dumps({"package": False, "color": color})


def install_book(picked: str, path: str) -> str:
    """Makes a picked file (checked with inspect_book) the book at `path`:
    a package is unpacked there with its notes; a plain book replaces the
    file, and notes left from the book it replaces are removed."""
    if zipfile.is_zipfile(picked):
        unpack_package(picked, path)
        os.unlink(picked)
    else:
        os.replace(picked, path)
        try:
            os.unlink(notes_path(path))
        except FileNotFoundError:
            pass
    return "{}"


def export_package(path: str) -> str:
    """Writes the open book with its notes as one .otb file."""
    _book.export_package(path)
    return "{}"


def note(line: str) -> str:
    """The texts on the position after `line`: {"text": note, "hint":
    training hint} ("" where there is none)."""
    board = _board(line)
    if _book is None:
        return json.dumps({"text": "", "hint": ""})
    return json.dumps({"text": _book.note(board, "text"), "hint": _book.note(board, "hint")})


def set_note(line: str, text: str, kind: str) -> str:
    """Writes the note ("text") or the training hint ("hint") on the
    position after `line`; "" removes it."""
    _book.set_note(_board(line), text, kind)
    return "{}"


def book_moves(line: str) -> str:
    """The book moves of the position after `line`, most weighted first:
    [{"uci": "g1f3", "san": "Nf3", "weight": 12, "mastery": 3}, ...].
    Castling is given as the king's own move (e1g1), the way the board
    expects it."""
    if _book is None:
        return "[]"
    board = chess.Board()
    for uci in line.split():
        board.push_uci(uci)
    today = mastery_day()
    moves = []
    for entry, move in _book.moves_at(board):
        san = board.san(move)
        moves.append({
            "uci": board.parse_san(san).uci(),
            "san": san,
            "weight": entry.weight,
            "mastery": _book.mastery(entry, today),
        })
    return json.dumps(moves)


# --- train mode: the rules are in otb_core.TrainingSession -----------------

_session: TrainingSession | None = None


def reset_mastery() -> str:
    """Erases all training progress of the open book: {"moves": 2}."""
    return json.dumps({"moves": _book.reset_mastery()})


def train_start(line: str, user_color: str) -> str:
    """Starts training in the position after `line`; the user plays
    user_color ("White" or "Black")."""
    global _session
    color = chess.WHITE if user_color == "White" else chess.BLACK
    _session = TrainingSession(_book, color, _board(line))
    return "{}"


def train_next() -> str:
    """The next step of the line: {"complete": true} (no book move left),
    {"user": true} (the user's turn) or {"opponent": "e7e5"} (the other
    side's move, already played in the session)."""
    if _session.is_complete():
        return json.dumps({"complete": True})
    if _session.user_to_move():
        return json.dumps({"user": True})
    return json.dumps({"opponent": _session.opponent_move().uci()})


def train_answer(uci: str) -> str:
    """The user's move: {"right": true} or {"right": false}."""
    return json.dumps({"right": _session.answer(_session.board.parse_uci(uci))})


def train_hint() -> str:
    """The user's book moves, to be shown as arrows: {"moves": ["g1f3", ...]}."""
    return json.dumps({"moves": [move.uci() for move in _session.hint()]})


def train_restart() -> str:
    """Back to where the training started, for the next line."""
    _session.restart()
    return "{}"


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


# --- opening names -------------------------------------------------------

_openings: OpeningNames | None = None


def opening(line: str) -> str:
    """The opening `line` is in (the most specific name along it):
    {"eco": "C70", "name": "Ruy Lopez: Morphy Defense"}, or null. The table
    (data/openings.tsv, Lichess' names) is packed next to this module."""
    global _openings
    if _openings is None:
        _openings = OpeningNames(pkgutil.get_data(__name__, "openings.tsv").decode("utf-8"))
    found = _openings.of_line(_board(line))
    return json.dumps(None if found is None else {"eco": found[0], "name": found[1]})
