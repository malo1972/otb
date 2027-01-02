# Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
"""Bridge between the Flutter app and the shared book logic (core/otb_core.py).
Called from Kotlin (MainActivity) through Chaquopy; every function takes and
returns plain strings, the results as JSON.

A position is given as its line from the starting position: UCI moves
separated by spaces ("" = starting position)."""

import hashlib
import json
import os
import pkgutil
import sys
import zipfile

import chess
import chess.polyglot

from otb_core import (
    MAX_WEIGHT,
    Book,
    OpeningNames,
    TrainedLines,
    TrainingSession,
    load_book,
    notes_path,
    parse_notes,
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
    _trained_lines(path).clear()
    _write_saved(path, _content(path))  # the user has the file it came from
    return "{}"


def _content(path: str) -> str:
    """Tells one state of a book and its notes from another."""
    digest = hashlib.sha256()
    for name in (path, notes_path(path)):
        try:
            with open(name, "rb") as f:
                data = f.read()
        except FileNotFoundError:
            data = b""
        digest.update(b"%d:" % len(data) + data)
    return digest.hexdigest()


def _write_saved(path: str, content: str) -> None:
    with open(path + ".saved", "w", encoding="ascii") as f:
        f.write(content)


def _has_notes(path: str) -> bool:
    try:
        with open(notes_path(path), "rb") as f:
            return bool(parse_notes(f.read())[2])
    except FileNotFoundError:
        return False
    except ValueError:
        return True  # unreadable, but there is something


def mark_saved(path: str, with_notes: bool) -> str:
    """The book was exported or shared: there is a copy outside the app. Not
    if it has notes and they were left out."""
    if with_notes or not _has_notes(path):
        _write_saved(path, _content(path))
    return "{}"


def is_unsaved(path: str) -> str:
    """{"unsaved": whether replacing the book would lose something}: it has
    moves or notes, and changed since it was last opened from a file,
    exported, shared or synced."""
    if not os.path.exists(path) or not (load_book(path)[0] or _has_notes(path)):
        return json.dumps({"unsaved": False})
    try:
        with open(path + ".saved", encoding="ascii") as f:
            saved = f.read()
    except FileNotFoundError:
        saved = ""
    return json.dumps({"unsaved": saved != _content(path)})


def export_package(path: str) -> str:
    """Writes the open book with its notes as one .otb file."""
    _book.export_package(path)
    return "{}"


def note(line: str) -> str:
    """The note on the position after `line`: {"text": note, or ""}."""
    board = _board(line)
    if _book is None:
        return json.dumps({"text": ""})
    return json.dumps({"text": _book.note(board)})


def set_note(line: str, text: str) -> str:
    """Writes the note on the position after `line`; "" removes it."""
    _book.set_note(_board(line), text)
    return "{}"


def book_moves(line: str) -> str:
    """The book moves of the position after `line`, most weighted first:
    [{"uci": "g1f3", "san": "Nf3", "weight": 12, "star": true}, ...];
    star: the move is starred or the line to it already is (a star line);
    starred: the move itself is starred.
    Castling is given as the king's own move (e1g1), the way the board
    expects it."""
    if _book is None:
        return "[]"
    board = chess.Board()
    for uci in line.split():
        board.push_uci(uci)
    on_star_line = _book.line_starred(board)
    moves = []
    for entry, move in _book.moves_at(board):
        san = board.san(move)
        moves.append({
            "uci": board.parse_san(san).uci(),
            "san": san,
            "weight": entry.weight,
            "star": on_star_line or _book.is_starred(entry),
            "starred": _book.is_starred(entry),
        })
    return json.dumps(moves)


# --- train mode: the rules are in otb_core.TrainingSession -----------------

_session: TrainingSession | None = None


def _trained_lines(path: str) -> TrainedLines:
    """The training round of the book at `path`: a file next to it, in the
    app's own folder."""
    return TrainedLines(path + ".round")


def _round() -> dict:
    """The training round: lines trained of all lines from the start."""
    return {"trained": _session.trained, "lines": _session.lines, "done": _session.round_done}


def debug_state() -> str:
    """What the core has open, for a problem report: the book, and the
    training session's variables. No notes."""
    state = {"python": sys.version, "python_chess": chess.__version__, "book": None, "training": None}
    if _book is not None:
        state["book"] = {
            "path": _book.path, "color": _book.color, "entries": len(_book.entries),
            "notes": len(_book.notes), "notes_problem": _book.notes_problem,
            "changed_outside": _book.changed_outside(), "has_stars": _book.has_stars(),
            "files_sha256": _content(_book.path),
        }
    if _session is not None:
        state["training"] = {
            "line": [move.uci() for move in _session.board.move_stack], "fen": _session.board.fen(),
            "start_fen": _session.start.fen(),
            "variables": {name: repr(value)[:500] for name, value in vars(_session).items()},
        }
    return json.dumps(state)


def reset_mastery() -> str:
    """Erases all training progress of the open book, its training round
    too: {"moves": 2}."""
    _trained_lines(_book.path).clear()
    return json.dumps({"moves": _book.reset_mastery()})


def train_start(line: str, user_color: str, star_only: bool = False) -> str:
    """Starts training in the position after `line`; the user plays
    user_color ("White" or "Black"); star_only: Stars mode, star lines
    only. {"stars": the book has star lines} and the round (see _round)."""
    global _session
    color = chess.WHITE if user_color == "White" else chess.BLACK
    _session = TrainingSession(_book, color, _board(line), star_only=bool(star_only),
                               trained_lines=_trained_lines(_book.path))
    return json.dumps({"stars": _book.has_stars(), **_round()})


def train_next() -> str:
    """The next step of the line: {"complete": true} with the round, "clean"
    (no mistake, no hint) and "joined" (other lines go on from here),
    {"user": true} (the user's turn) or {"opponent": "e7e5"} (the other
    side's move, already played in the session)."""
    if _session.is_complete():
        return json.dumps({"complete": True, "clean": _session.clean, "joined": _session.joined, **_round()})
    if _session.user_to_move():
        return json.dumps({"user": True})
    return json.dumps({"opponent": _session.opponent_move().uci()})


def train_answer(uci: str) -> str:
    """The user's move: {"right": true/false, "star": it is the first
    right move onto a star line of this training line (the reward), "other":
    right, but its lines are all trained: the board stays, the user's other
    book move is asked}."""
    right = _session.answer(_session.board.parse_uci(uci))
    return json.dumps({"right": right, "star": right and _session.found_star, "other": _session.other_move and right})


def train_hint() -> str:
    """The user's book moves, to be shown as arrows: {"moves": ["g1f3", ...]}."""
    return json.dumps({"moves": [move.uci() for move in _session.hint()]})


def train_restart() -> str:
    """Back to where the training started, for the next line: the round."""
    _session.restart()
    return json.dumps(_round())


def train_new_round() -> str:
    """All lines are trained: the same lines again. The round."""
    _session.new_round()
    return json.dumps(_round())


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


def star_state(line: str) -> str:
    """The star of the last move of `line` (the move that led to the
    position): {"book": it is a book move, "own": it is starred, "line":
    an earlier move is (the position is on a star line)}."""
    if _book is None or not line.strip():
        return json.dumps({"book": False, "own": False, "line": False})
    *before, last = line.split()
    board = _board(" ".join(before))
    entry = _entry(" ".join(before), last)
    return json.dumps({"book": entry is not None, "own": entry is not None and _book.is_starred(entry),
                       "line": _book.line_starred(board)})


def toggle_star(line: str) -> str:
    """Stars the last move of `line` or takes its star away; then as
    star_state."""
    if _book is not None and line.strip():
        *before, last = line.split()
        entry = _entry(" ".join(before), last)
        if entry is not None:
            _book.set_starred(entry, not _book.is_starred(entry))
    return star_state(line)


def add_move(line: str, uci: str) -> str:
    """Adds the move to the book, or raises its weight by one; moves of the
    line that are not in the book yet are added too."""
    board = _board(line)
    _book.add_played_move(board, board.parse_uci(uci))
    return "{}"


def missing_moves(line: str) -> str:
    """The plies (1 = the first move) of `line` whose move is not in the
    book: {"plies": [3, 4, 5], "new": [3, 4, 5]}. new leaves out a move that
    came before in the line already (a repeated position)."""
    missing = _book.missing_moves(_board(line).move_stack) if _book is not None else {}
    seen = set()
    new = [ply for ply, move in missing.items() if not (move in seen or seen.add(move))]
    return json.dumps({"plies": list(missing), "new": new})


_saved_line = None  # (book, its number of moves, the moves added), for undo_save_line


def save_line(line: str) -> str:
    """Adds the moves of `line` that are not in the book yet."""
    global _saved_line
    added = _book.add_line(_board(line).move_stack)
    _saved_line = (_book, len(_book.entries), added)
    return json.dumps({"added": len(added)})


def undo_save_line() -> str:
    """Takes the moves of the last save_line out again; {"undone": false} if
    moves came or went since (they could follow the line's moves) or another
    book is open."""
    global _saved_line
    saved, _saved_line = _saved_line, None
    if saved is None or saved[0] is not _book:
        return json.dumps({"undone": False})
    _book.take_outside_changes()
    if len(_book.entries) != saved[1]:
        return json.dumps({"undone": False})
    _book.delete(saved[2])
    return json.dumps({"undone": True})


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
    _trained_lines(path).clear()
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


# --- Sync Books (core/otb_sync.py): Google Drive ----------------------------

def sign_in_start() -> str:
    """Starts Google's device sign-in: {"device_code", "user_code",
    "verification_url", "interval", "expires_in"} or {"error": ...}."""
    from otb_sync import SyncError, start_sign_in

    try:
        code = start_sign_in()
    except SyncError as error:
        return json.dumps({"error": str(error)})
    return json.dumps({"device_code": code.device_code, "user_code": code.user_code,
                       "verification_url": code.verification_url, "interval": code.interval,
                       "expires_in": code.expires_in})


def sign_in_poll(device_code: str) -> str:
    """{"token": refresh token} once allowed, {"waiting": true} meanwhile,
    {"error": ...} when refused or expired."""
    from otb_sync import SyncError, poll_sign_in

    try:
        token = poll_sign_in(device_code)
    except SyncError as error:
        return json.dumps({"error": str(error)})
    return json.dumps({"token": token} if token else {"waiting": True})


def sign_out(token: str) -> str:
    from otb_sync import sign_out as withdraw

    withdraw(token)
    return json.dumps({"ok": True})


_auto_sync = None  # otb_sync.AutoSync: when to sync by itself


def _auto():
    global _auto_sync
    if _auto_sync is None:
        from otb_sync import AutoSync
        _auto_sync = AutoSync()
    return _auto_sync


def sync_check(paths_json: str) -> str:
    """Which of the books (a JSON list of paths) changed since their last
    sync: {"unsynced": [paths], "send": [those not waiting for the user's
    answer], "due": [those to be synced now by itself], "waiting": [those
    whose sync waits for the user's answer]}."""
    paths, auto = json.loads(paths_json), _auto()
    return json.dumps({"unsynced": auto.unsynced(paths), "send": auto.to_send(paths), "due": auto.due(paths),
                       "waiting": auto.waiting(paths)})


def sync_failed() -> str:
    """A sync could not even start (no access token): not tried again at once."""
    _auto().failed(offline=True)
    return "{}"


def refresh_book() -> str:
    """Takes what a sync in the background brought into the open book; a
    training goes on. {"changed": there was something}."""
    return json.dumps({"changed": _book is not None and _book.take_outside_changes()})


def sync_book(token: str, kind: str, state_dir: str, path: str, name: str, decision: str) -> str:
    """Syncs the book file at `path` with `name` on Google Drive. kind:
    "access" (token: an access token from Play Services) or "device" (a
    refresh token from the code sign-in).
    decision: "" or the user's answer to a question asked before ("merge",
    "mine", "theirs"; if "deletes" was not 0: "keep", "delete"). Returns
    {"status": "ok", "text": what happened}, {"status": "decide",
    "reason": ..., "can_merge": ..., "empty": ..., "deletes": moves},
    {"status": "signed_out", "text": ...} (sign in again) or
    {"status": "error", "text": ...}. Afterwards reopen the book or call
    refresh_book. Runs in a thread of its own (MainActivity), so the book
    can be used meanwhile; it touches only the files."""
    from otb_sync import Decision, SyncState, file_stamps
    from otb_sync import sync_book as sync

    def work(drive):
        drive.check()
        try:
            result = sync(drive, SyncState(state_dir), path, name, decision or None)
        except Decision as question:
            _auto().asking(path)
            return {"status": "decide", "reason": question.reason, "can_merge": question.can_merge,
                    "empty": question.empty, "deletes": question.deletes}
        _auto().done(path, result.stamp)
        content = _content(path)
        if file_stamps(path) == result.stamp:  # not changed again meanwhile
            _write_saved(path, content)
        return {"status": "ok", "text": result.describe()}

    answer = _on_drive(token, kind, work, name)
    status = json.loads(answer)["status"]
    if status not in ("ok", "decide"):
        _auto().failed(status == "offline")
    return answer


def drive_books(token: str, kind: str) -> str:
    """The books on Google Drive (token, kind: see sync_book): {"status":
    "ok", "books": [{name, side, moves, modified}]} or a problem as there."""
    from otb_sync import list_books

    return _on_drive(token, kind, lambda drive: {"status": "ok", "books": [
        {"name": b.name, "side": b.side, "moves": b.moves, "modified": b.modified} for b in list_books(drive)]})


def open_drive_book(token: str, kind: str, state_dir: str, path: str, name: str, replace: bool) -> str:
    """Copies the book `name` on Google Drive, with its notes, to `path`.
    {"status": "ok"}, {"status": "occupied"} (another book is there: ask,
    then call again with replace) or a problem as from sync_book."""
    from otb_sync import Occupied, SyncState, open_book as fetch

    def work(drive):
        try:
            text = fetch(drive, SyncState(state_dir), path, name, bool(replace)).describe()
            _trained_lines(path).clear()  # of the book that was here
            _write_saved(path, _content(path))
            return {"status": "ok", "text": text}
        except Occupied:
            return {"status": "occupied"}

    return _on_drive(token, kind, work, name)


def _on_drive(token: str, kind: str, work, name: str = "") -> str:
    """The JSON of what work(drive) returns, or of what went wrong."""
    from otb_sync import GoogleDrive, NotSignedIn, Offline, SyncError

    try:
        return json.dumps(work(GoogleDrive(access_token=token) if kind == "access" else GoogleDrive(token, "device")))
    except NotSignedIn as error:
        return json.dumps({"status": "signed_out", "text": str(error)})
    except Offline as error:
        return json.dumps({"status": "offline", "text": str(error)})
    except (SyncError, OSError) as error:
        return json.dumps({"status": "error", "text": f"{name}: {error}" if name else str(error)})
