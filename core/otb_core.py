# Copyright (C) 2026 [www.gambitgear.ch]
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""OTB's book logic, without any user interface: the Polyglot file format
and the Book class (moves per position, transpositions, build mode,
deleting, PGN import, search, mastery), and the TrainingSession of train
mode. Depends only on python-chess, so it can be
shared by the desktop app (otb.py) and other front ends."""

from __future__ import annotations

import datetime
import functools
import json
import os
import random
import re
import struct
import tempfile
import threading
import zipfile
from collections import deque
from dataclasses import dataclass

import chess
import chess.pgn
import chess.polyglot

# --------------------------------------------------------------------------
# Polyglot book: minimal self-contained reader/writer keyed on Zobrist hash.
# --------------------------------------------------------------------------

PROMO_TO_CODE = {None: 0, chess.KNIGHT: 1, chess.BISHOP: 2, chess.ROOK: 3, chess.QUEEN: 4}
CODE_TO_PROMO = {v: k for k, v in PROMO_TO_CODE.items()}

# The Polyglot format has no header, so the repertoire color is stored in a
# marker entry with key 0. Engines and GUIs look entries up by the hash of a
# real position, which is never 0, so they ignore it; sorted by key it is the
# first entry of the file. Its weight field holds the color, its learn field
# a magic value telling it apart from other tools' key-0 entries.
COLOR_MARKER_MAGIC = 0x4F544231  # "OTB1"
BOOK_COLORS = {1: "White", 2: "Black", 3: "Both"}  # marker weight -> color
BOOK_COLOR_PREFIXES = {"White": "W_", "Black": "B_", "Both": "WB_"}  # file name prefix of new books

# A book's ID, given when it gets its first note: a second key-0 entry, its
# move and weight fields holding a random 32-bit number, its learn field
# BOOK_ID_MAGIC. The notes file carries the same ID, so notes never show
# with a book they were not written for (see Book.notes).
BOOK_ID_MAGIC = 0x4F544249  # "OTBI"

MAX_WEIGHT = 0xFFFF  # polyglot stores the weight as an unsigned 16-bit value

# Mastery: how reliably the user knows one of their book moves, 0 (not at
# all) to 10 (always right), learned in train mode. Stored in the entry's
# 32-bit learn field, which the Polyglot format leaves to programs for
# learning data:
#   bits 31-24  MASTERY_MARK, telling OTB's data apart from other programs'
#   bits 23-20  mastery 0-10
#   bits 19-4   day of the last training, counted from MASTERY_EPOCH
#   bits 3-1    free
#   bit 0       the star: the user marked the move as important (STAR_BIT)
# A learn field without the mark (0, or another program's data) counts as
# mastery 0, never trained, no star. A starred move that was never trained
# holds the mark with mastery 0 and day 0.
MASTERY_MARK = 0x4D  # "M"
MASTERY_MAX = 10
MASTERY_EPOCH = datetime.date(2026, 1, 1)
MASTERY_DECAY_DAYS = 14  # mastery drops by one per 14 days without training
MASTERY_STEP = {"right": +1, "wrong": -3, "hint": -1}
# A training round starts with the lines whose moves have the largest "need",
# 1 - mastery/10.
MASTERY_MIN_NEED = 0.03
# Star lines: a starred move and every move after it in the book are "on a
# star line"; the user's moves on star lines have a need of at least
# STAR_MIN_NEED, so a round asks them early even when mastered.
STAR_BIT = 0x1
STAR_MIN_NEED = 0.5


def mastery_day(date: datetime.date | None = None) -> int:
    """The day number stored in the learn field (today if date is None)."""
    days = ((date or datetime.date.today()) - MASTERY_EPOCH).days
    return max(0, min(days, 0xFFFF))


def pack_mastery(mastery: int, day: int, starred: bool = False) -> int:
    mastery = max(0, min(mastery, MASTERY_MAX))
    return (MASTERY_MARK << 24) | (mastery << 20) | ((day & 0xFFFF) << 4) | (STAR_BIT if starred else 0)


def is_starred(learn: int) -> bool:
    return learn >> 24 == MASTERY_MARK and bool(learn & STAR_BIT)


def unpack_mastery(learn: int) -> tuple[int, int] | None:
    """(stored mastery, day of the last training), or None without OTB's mark."""
    if learn >> 24 != MASTERY_MARK:
        return None
    return min((learn >> 20) & 0xF, MASTERY_MAX), (learn >> 4) & 0xFFFF


def mastery_of(learn: int, today: int) -> int:
    """The mastery as of day `today`: the stored value minus what was forgotten
    since the last training."""
    stored = unpack_mastery(learn)
    if stored is None:
        return 0
    mastery, day = stored
    return max(0, mastery - max(0, today - day) // MASTERY_DECAY_DAYS)


def mastery_need(learn: int, today: int) -> float:
    return max(MASTERY_MIN_NEED, 1 - mastery_of(learn, today) / MASTERY_MAX)


@dataclass
class BookEntry:
    key: int
    from_square: int
    to_square: int
    promotion: int  # polyglot code 0-4
    weight: int
    learn: int
    resulting_key: int | None = None  # cache: hash of the position after this move.
        # Not part of the Polyglot file format -- computed once, either at
        # creation time (we already have a real board then) or backfilled
        # by walking the book once after loading from disk.


def encode_move(board: chess.Board, move: chess.Move) -> tuple[int, int, int]:
    """Move -> (from_square, to_square, promotion_code) in Polyglot's own
    encoding, where castling is king-captures-own-rook."""
    to_square = move.to_square
    if board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        to_square = chess.square(7 if board.is_kingside_castling(move) else 0, rank)
    return move.from_square, to_square, PROMO_TO_CODE[move.promotion]


def standard_move(board: chess.Board, move: chess.Move) -> chess.Move:
    """Castling as the king's two-square move (e1g1, e1c1). python-chess
    also takes king-captures-rook (e1h1) as castling, and Polyglot books
    store it that way; everything the book hands out or compares uses
    this one form."""
    if board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        file = 6 if board.is_kingside_castling(move) else 2
        return chess.Move(move.from_square, chess.square(file, rank))
    return move


def decode_move(board: chess.Board, entry: BookEntry) -> chess.Move | None:
    """BookEntry -> legal chess.Move on the given board, or None if it no
    longer applies. Undoes Polyglot's king-captures-rook castling quirk."""
    promo = CODE_TO_PROMO.get(entry.promotion)
    move = chess.Move(entry.from_square, entry.to_square, promotion=promo)
    if move not in board.legal_moves:
        return None
    return standard_move(board, move)


def _write_atomic(path: str, data: bytes) -> None:
    """Writes the whole file or nothing: a temporary file next to it, then
    renamed over it, so a crash or a full disk never leaves half a file."""
    folder = os.path.dirname(os.path.abspath(path))
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".otb-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def read_book_file(path: str) -> tuple[list[BookEntry], str | None, int | None]:
    """The entries, the repertoire color ("White", "Black", "Both"; None
    without a color marker) and the book ID (None if it has none)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return [], None, None
    return parse_book(data)


def parse_book(data: bytes) -> tuple[list[BookEntry], str | None, int | None]:
    """A book file's bytes -> (entries, color, book ID), as read_book_file."""
    entries: list[BookEntry] = []
    color = book_id = None
    for offset in range(0, len(data) - 15, 16):
        key, mv, weight, learn = struct.unpack_from(">QHHI", data, offset)
        if key == 0 and learn == COLOR_MARKER_MAGIC:
            color = BOOK_COLORS.get(weight)
            continue
        if key == 0 and learn == BOOK_ID_MAGIC:
            book_id = (mv << 16) | weight
            continue
        to_sq = mv & 0x3F
        from_sq = (mv >> 6) & 0x3F
        promo = (mv >> 12) & 0x7
        entries.append(BookEntry(key, from_sq, to_sq, promo, weight, learn))
    return entries, color, book_id


def load_book(path: str) -> tuple[list[BookEntry], str | None]:
    """Returns the entries and the repertoire color ("White", "Black",
    "Both"), or None if the book has no color marker."""
    entries, color, _ = read_book_file(path)
    return entries, color


def _pack_entry(e: BookEntry) -> bytes:
    return struct.pack(">QHHI", e.key, (e.promotion << 12) | (e.from_square << 6) | e.to_square, e.weight, e.learn)


def _marker_records(color: str | None, book_id: int | None) -> bytes:
    """The key-0 entries in front of the moves: color marker, then book ID."""
    records = b""
    if color is not None:
        weight = next(w for w, name in BOOK_COLORS.items() if name == color)
        records += struct.pack(">QHHI", 0, 0, weight, COLOR_MARKER_MAGIC)
    if book_id is not None:
        records += struct.pack(">QHHI", 0, book_id >> 16, book_id & 0xFFFF, BOOK_ID_MAGIC)
    return records


def book_bytes(entries: list[BookEntry], color: str | None = None, book_id: int | None = None) -> bytes:
    """The book file's content: markers, then the entries sorted by position key."""
    ordered = sorted(entries, key=lambda e: e.key)
    return _marker_records(color, book_id) + b"".join(map(_pack_entry, ordered))


def save_book(path: str, entries: list[BookEntry], color: str | None = None,
              book_id: int | None = None) -> None:
    _write_atomic(path, book_bytes(entries, color, book_id))


def patch_book(path: str, entry: BookEntry, is_new: bool, records_before: int) -> bool:
    """Writes one new entry or one changed weight into the book file without
    re-packing the whole book, leaving the file exactly as save_book would.
    records_before is the number of 16-byte records the file must hold; if
    it doesn't, or the file isn't sorted as expected, nothing is written and
    False is returned -- the caller then falls back to save_book."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    if len(data) != records_before * 16:
        return False

    def key_at(i: int) -> int:
        return struct.unpack_from(">Q", data, i * 16)[0]

    def bisect(after_equal: bool) -> int:
        lo, hi = 0, records_before
        while lo < hi:
            mid = (lo + hi) // 2
            if key_at(mid) < entry.key or (after_equal and key_at(mid) == entry.key):
                lo = mid + 1
            else:
                hi = mid
        return lo

    record = _pack_entry(entry)
    end = bisect(after_equal=True)  # a stable sort puts a new entry last among its key
    if is_new:
        _write_atomic(path, data[:end * 16] + record + data[end * 16:])
        return True
    for i in range(bisect(after_equal=False), end):
        if data[i * 16:i * 16 + 10] == record[:10]:  # same key and move
            with open(path, "r+b") as f:
                f.seek(i * 16)
                f.write(record)
            return True
    return False


# --------------------------------------------------------------------------
# PGN files
# --------------------------------------------------------------------------

_PLAYER_TAG = re.compile(r'^\[(White|Black)\s+"(.*)"\]\s*$')


def scan_pgn_players(path: str) -> dict[str, list[int]]:
    """Player name -> [games as White, games as Black] for a PGN file. Reads
    only the tag lines, so it is much faster than parsing the games."""
    players: dict[str, list[int]] = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith(("[White ", "[Black ")):
                continue
            match = _PLAYER_TAG.match(line)
            if match is None:
                continue
            name = match.group(2).replace('\\"', '"').replace("\\\\", "\\")  # as python-chess reads it
            players.setdefault(name, [0, 0])[match.group(1) == "Black"] += 1
    return players


# --------------------------------------------------------------------------
# Notes: one text per position, in a JSON file next to the book
# (Najdorf.bin -> Najdorf.notes.json), keyed by the position's Polyglot key
# like the book itself, so a note always belongs to a position, whatever
# the move order; it is shown and written in every mode. The file carries
# the book's ID; notes whose ID is not the book's are not shown
# (Book.notes_problem says why).
#
# Package: book and notes in one file for passing a book on, a zip with the
# extension .otb holding book.bin, notes.json (if there are notes) and
# otb.json (what the package is).
# --------------------------------------------------------------------------

NOTES_FORMAT = "otb-notes"
PACKAGE_FORMAT = "otb-package"
FORMAT_VERSION = 1
PACKAGE_EXTENSION = ".otb"
MAX_PACKAGE_MEMBER = 256 * 1024 * 1024  # an unpacked book or notes file larger than this is refused


@dataclass(frozen=True)
class Note:
    """The note on one position."""
    fen: str
    text: str = ""


def notes_path(book_path: str) -> str:
    """The notes file belonging to a book file."""
    base, ext = os.path.splitext(book_path)
    return (base if ext.lower() == ".bin" else book_path) + ".notes.json"


def format_book_id(book_id: int | None) -> str | None:
    return None if book_id is None else f"{book_id:08x}"


def _notes_json(notes: dict[int, Note], book_id: int | None, name: str, color: str | None) -> bytes:
    document = {
        "format": NOTES_FORMAT,
        "version": FORMAT_VERSION,
        "book_id": format_book_id(book_id),
        "book": name,
        "color": color,
        "notes": {f"{key:016x}": {"fen": note.fen, "text": note.text}
                  for key, note in sorted(notes.items())},
    }
    return (json.dumps(document, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def parse_notes(data: bytes) -> tuple[str | None, dict, dict[int, Note]]:
    """A notes file -> (its book ID, its header, key -> Note).
    Raises ValueError if it is not a notes file OTB can read."""
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"not a notes file: {error}") from None
    if not isinstance(document, dict) or document.get("format") != NOTES_FORMAT:
        raise ValueError("not a notes file")
    if not isinstance(document.get("version"), int) or document["version"] > FORMAT_VERSION:
        raise ValueError("notes file of a newer OTB version")
    notes: dict[int, Note] = {}
    raw = document.get("notes")
    if not isinstance(raw, dict):
        raise ValueError("notes file without notes")
    for key, note in raw.items():
        try:
            # up to 1.7 a position also had a training hint: part of its note now
            text, hint = (t if isinstance(t, str) and t.strip() else "" for t in (note.get("text"), note.get("hint")))
            if hint and hint not in text:
                text = f"{text}\n{hint}" if text else hint
            if text:
                notes[int(key, 16)] = Note(str(note.get("fen", "")), text)
        except (AttributeError, TypeError, ValueError):
            continue  # one damaged note: skip it, keep the others
    book_id = document.get("book_id")
    return (book_id if isinstance(book_id, str) else None), document, notes


def read_package(path: str) -> tuple[dict, bytes, bytes | None]:
    """An .otb file -> (its otb.json, book.bin, notes.json or None).
    Raises ValueError if it is not a package OTB can read."""
    try:
        with zipfile.ZipFile(path) as package:
            names = set(package.namelist())
            if "otb.json" not in names or "book.bin" not in names:
                raise ValueError("not an OTB book package")

            def member(name: str) -> bytes:
                if package.getinfo(name).file_size > MAX_PACKAGE_MEMBER:
                    raise ValueError(f"{name} is too large")
                return package.read(name)

            manifest = json.loads(member("otb.json").decode("utf-8"))
            book_data = member("book.bin")
            notes_data = member("notes.json") if "notes.json" in names else None
    except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError, KeyError) as error:
        raise ValueError(f"not an OTB book package ({error})") from None
    if not isinstance(manifest, dict) or manifest.get("format") != PACKAGE_FORMAT:
        raise ValueError("not an OTB book package")
    if not isinstance(manifest.get("version"), int) or manifest["version"] > FORMAT_VERSION:
        raise ValueError("book package of a newer OTB version")
    if len(book_data) % 16:
        raise ValueError("the book in the package is damaged")
    if notes_data is not None:
        parse_notes(notes_data)  # raises ValueError if damaged
    return manifest, book_data, notes_data


def unpack_package(path: str, book_path: str) -> dict:
    """Writes the book of an .otb file to book_path and its notes next to it.
    A notes file already there belonged to the book being replaced: it is
    replaced too, or removed if the package has no notes, so the book never
    meets notes that are not its own. Returns the otb.json."""
    manifest, book_data, notes_data = read_package(path)
    _write_atomic(book_path, book_data)
    target = notes_path(book_path)
    if notes_data is not None:
        _write_atomic(target, notes_data)
    elif os.path.exists(target):
        os.unlink(target)
    return manifest


# --------------------------------------------------------------------------
# Opening names
# --------------------------------------------------------------------------

class OpeningNames:
    """ECO codes and names of openings by position, from a table of
    tab-separated lines "eco, name, position" (position: chess.Board.epd(),
    so a transposition gets the name too); lines starting with # are
    comments. OTB ships Lichess' table (data/openings.tsv)."""

    def __init__(self, table: str):
        """table: the file's text."""
        self._by_position: dict[str, tuple[str, str]] = {}
        for line in table.splitlines():
            if line.startswith("#") or not line.strip():
                continue
            eco, name, position = line.split("\t")
            self._by_position[position] = (eco, name)

    @classmethod
    def read(cls, path: str) -> OpeningNames:
        with open(path, encoding="utf-8") as file:
            return cls(file.read())

    def __len__(self) -> int:
        return len(self._by_position)

    def at(self, board: chess.Board) -> tuple[str, str] | None:
        """(eco, name) of the board's position, if it is named."""
        return self._by_position.get(board.epd())

    def of_line(self, board: chess.Board) -> tuple[str, str] | None:
        """The opening the line leading to the board is in: the most
        specific name along its moves, i.e. that of the last named
        position (later moves out of the table keep it)."""
        board = board.copy()
        while True:
            found = self.at(board)
            if found is not None or not board.move_stack:
                return found
            board.pop()


# --------------------------------------------------------------------------
# The book: entries, their caches, and every change to them. Every change is
# written to the file at once (build mode has no "save" step).
# --------------------------------------------------------------------------

START_KEY = chess.polyglot.zobrist_hash(chess.Board())


# Held while a book's files are read and written again: a sync in the
# background (otb_sync, another thread) and a move played meanwhile must not
# put back each other's old copy.
FILE_LOCK = threading.RLock()


def _locked(change):
    """A Book method that changes the files: holds FILE_LOCK from reading
    what changed there (take_outside_changes) to writing."""
    @functools.wraps(change)
    def locked(*args, **kwargs):
        with FILE_LOCK:
            return change(*args, **kwargs)
    return locked


def file_stamps(path: str) -> tuple:
    """What tells a written book or notes file from the one before (OTB
    writes a new file each time, so its inode changes too); None: missing."""
    stamps = []
    for p in (path, notes_path(path)):
        try:
            info = os.stat(p)
            stamps.append((info.st_mtime_ns, info.st_size, info.st_ino))
        except OSError:
            stamps.append(None)
    return tuple(stamps)


class Book:
    def __init__(self, path: str, entries: list[BookEntry] | None = None, color: str | None = None,
                 book_id: int | None = None):
        self.path = path
        self.entries: list[BookEntry] = entries if entries is not None else []
        self.color = color  # "White", "Black", "Both" or None (no marker yet)
        self.book_id = book_id  # given with the first note; None until then
        # position key -> its note, from the notes file next to the book
        self.notes: dict[int, Note] = {}
        # why the notes file next to the book is not used (another book's
        # notes, unreadable), for a warning; None if all is well
        self.notes_problem: str | None = None
        self._stamp = self._file_stamp()  # the files as this Book knows them, see changed_outside
        self._key_index: dict[int, list[BookEntry]] | None = None  # see _entries_by_key
        self._transposition_cache: set[int] | None = None  # see transposition_keys
        self._transposition_state: tuple[dict[int, int], set[int]] | None = None

    @classmethod
    def open(cls, path: str, report=None) -> Book:
        """Loads the book file (a missing file is an empty book).
        report(fraction_done) is called now and then while it is prepared."""
        stamp = file_stamps(path)  # before reading: a write meanwhile is noticed later
        entries, color, book_id = read_book_file(path)
        book = cls(path, entries, color, book_id)
        book._load_notes()
        book._stamp = stamp
        book._backfill_resulting_keys(report)
        return book

    @classmethod
    def create(cls, path: str, color: str | None) -> Book:
        """Writes an empty book (replacing any file at path, and the notes of
        the book it replaces)."""
        save_book(path, [], color)
        try:
            os.unlink(notes_path(path))
        except FileNotFoundError:
            pass
        return cls(path, [], color)

    @_locked
    def save(self) -> None:
        save_book(self.path, self.entries, self.color, self.book_id)
        self._stamp = self._file_stamp()

    # Another program may write the same book: a second OTB window, a file
    # copied over it. Every change made here starts with take_outside_changes,
    # so it goes into the file as it is now and never puts an old copy back.

    def _file_stamp(self) -> tuple:
        return file_stamps(self.path)

    def changed_outside(self) -> bool:
        """Whether another program has written the book or its notes since
        this Book last read or wrote them (a missing book file: no)."""
        stamp = self._file_stamp()
        return stamp != self._stamp and stamp[0] is not None

    @_locked
    def take_outside_changes(self) -> bool:
        """Reads the files again if another program changed them; True if
        so. Entries that are still in the book stay the same objects, so
        what the caller holds stays valid."""
        if not self.changed_outside():
            return False
        fresh = Book.open(self.path)
        known = {_entry_id(e): e for e in self.entries}
        entries = []
        for new in fresh.entries:
            entry = known.get(_entry_id(new))
            if entry is None:
                entry = new
            else:
                entry.weight, entry.learn, entry.resulting_key = new.weight, new.learn, new.resulting_key
            entries.append(entry)
        self.entries = entries
        self.color, self.book_id = fresh.color, fresh.book_id
        self.notes, self.notes_problem = fresh.notes, fresh.notes_problem
        self._stamp = fresh._stamp
        self._key_index = None
        self._transposition_cache = None
        self._transposition_state = None
        return True

    def _patch(self, entry: BookEntry, is_new: bool, records_before: int) -> bool:
        if not patch_book(self.path, entry, is_new, records_before):
            return False
        self._stamp = self._file_stamp()
        return True

    @_locked
    def set_color(self, color: str) -> None:
        """Writes the color marker; the book keeps its old color if writing fails."""
        self.take_outside_changes()
        save_book(self.path, self.entries, color, self.book_id)
        self.color = color
        self._stamp = self._file_stamp()

    def _records(self) -> int:
        """The number of 16-byte records in the file: moves and key-0 markers."""
        return len(self.entries) + (self.color is not None) + (self.book_id is not None)

    # --- notes ---------------------------------------------------------

    def _load_notes(self) -> None:
        path = notes_path(self.path)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except FileNotFoundError:
            return
        except OSError as error:
            self.notes_problem = f"The notes file could not be read: {error}"
            return
        try:
            book_id, header, notes = parse_notes(data)
        except ValueError as error:
            self.notes_problem = f"The notes file {os.path.basename(path)} can't be used ({error})."
            return
        if book_id is None or book_id != format_book_id(self.book_id):
            other = header.get("book") or "another book"
            color = header.get("color")
            self.notes_problem = (
                f"The notes file {os.path.basename(path)} belongs to another book "
                f"({other}{f', {color}' if color else ''}), so its notes are not shown."
            )
            return
        self.notes = notes

    def note(self, board: chess.Board) -> str:
        """The note on the position, or ""."""
        note = self.notes.get(chess.polyglot.zobrist_hash(board))
        return note.text if note is not None else ""

    @_locked
    def set_note(self, board: chess.Board, text: str) -> None:
        """Writes the note on the position; "" removes it. The book gets its ID first if it has none.
        Another book's notes file in the way is moved aside (renamed), never
        overwritten."""
        self.take_outside_changes()
        key = chess.polyglot.zobrist_hash(board)
        notes = dict(self.notes)
        if text.rstrip():
            notes[key] = Note(board.fen(), text.rstrip())
        else:
            notes.pop(key, None)
        if notes == self.notes:
            return
        if self.book_id is None:
            book_id = random.SystemRandom().randrange(1, 1 << 32)
            save_book(self.path, self.entries, self.color, book_id)
            self.book_id = book_id
        if self.notes_problem is not None and os.path.exists(notes_path(self.path)):
            self._move_notes_aside()
        self._write_notes(notes)
        self._stamp = self._file_stamp()
        self.notes = notes
        self.notes_problem = None

    def _write_notes(self, notes: dict[int, Note]) -> None:
        path = notes_path(self.path)
        if not notes:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            return
        _write_atomic(path, _notes_json(notes, self.book_id, os.path.basename(self.path), self.color))

    def _move_notes_aside(self) -> None:
        """Renames the notes file next to the book, e.g. to
        Najdorf.notes.json.1.old, so they are kept but not used."""
        path = notes_path(self.path)
        n = 1
        while os.path.exists(f"{path}.{n}.old"):
            n += 1
        os.replace(path, f"{path}.{n}.old")

    # --- package: book and notes in one .otb file ----------------------

    def export_package(self, path: str) -> None:
        """Writes book and notes as one .otb file (a zip)."""
        with open(self.path, "rb") as f:
            book_data = f.read()
        manifest = {
            "format": PACKAGE_FORMAT,
            "version": FORMAT_VERSION,
            "name": os.path.basename(self.path),
            "color": self.color,
            "book_id": format_book_id(self.book_id),
            "notes": len(self.notes),
        }
        folder = os.path.dirname(os.path.abspath(path))
        fd, temp = tempfile.mkstemp(dir=folder, prefix=".otb-", suffix=".tmp")
        os.close(fd)
        try:
            with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as package:
                package.writestr("otb.json", json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
                package.writestr("book.bin", book_data)
                if self.notes:
                    package.writestr("notes.json", _notes_json(
                        self.notes, self.book_id, os.path.basename(self.path), self.color))
            os.replace(temp, path)
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise

    # --- reading -------------------------------------------------------

    def _entries_by_key(self) -> dict[int, list[BookEntry]]:
        """Position key -> its entries. Built once and kept, so looking up a
        position doesn't scan the whole book; replacing entries resets it,
        appending an entry updates it in place."""
        if self._key_index is None:
            index: dict[int, list[BookEntry]] = {}
            for e in self.entries:
                index.setdefault(e.key, []).append(e)
            self._key_index = index
        return self._key_index

    def entries_at(self, board: chess.Board) -> list[BookEntry]:
        return list(self._entries_by_key().get(chess.polyglot.zobrist_hash(board), []))

    def moves_at(self, board: chess.Board) -> list[tuple[BookEntry, chess.Move]]:
        """The book moves in this position, most weighted first (equal
        weights in book order). Entries that don't fit the position are left out."""
        out = []
        for entry in sorted(self.entries_at(board), key=lambda e: e.weight, reverse=True):
            move = decode_move(board, entry)
            if move is not None:
                out.append((entry, move))
        return out

    def leads_to_transposition(self, entry: BookEntry) -> bool:
        return entry.resulting_key in self.transposition_keys()

    def transposition_keys(self) -> set[int]:
        """Positions reached by more than one distinct edge -- i.e. the
        actual merge point where two move orders first converge.

        Deliberately in-degree, not path count: once two lines converge,
        every entry AFTER that merge point gets deduplicated down to a
        single stored edge by add_move (same key + same move = same entry,
        just a higher weight). A cumulative path count would treat that
        single shared edge as "reachable 2 ways" and keep marking every
        move for the rest of the shared line; in-degree instead only flags
        the specific node where the convergence actually happens, which is
        what should be marked -- not its downstream continuation.

        Walks the cached resulting_key edges instead of replaying moves on
        a board -- no move generation or hashing, so it stays fast for
        books with hundreds of thousands of entries. Computed once and
        then kept up to date by add_move."""
        if self._transposition_cache is not None:
            return self._transposition_cache
        entries_by_key = self._entries_by_key()

        in_degree: dict[int, int] = {}
        expanded: set[int] = {START_KEY}
        queue: deque[int] = deque([START_KEY])
        self._transposition_state = (in_degree, expanded)  # for _add_to_transposition_cache

        while queue:
            key = queue.popleft()
            for e in entries_by_key.get(key, []):
                child_key = e.resulting_key
                if child_key is None:
                    continue  # not reachable from the start position
                in_degree[child_key] = in_degree.get(child_key, 0) + 1
                if child_key not in expanded:
                    expanded.add(child_key)
                    queue.append(child_key)

        self._transposition_cache = {key for key, count in in_degree.items() if count > 1}
        return self._transposition_cache

    def lines_to(self, target_key: int, limit: int = 500) -> tuple[list[list[chess.Move]], bool]:
        """All move sequences from the starting position to target_key,
        found by walking resulting_key edges backwards. Returns at most
        `limit` lines (path counts can explode combinatorially) plus a flag
        telling whether the result was truncated."""
        entries_by_result: dict[int, list[BookEntry]] = {}
        for e in self.entries:
            if e.resulting_key is not None:
                entries_by_result.setdefault(e.resulting_key, []).append(e)

        paths: list[list[BookEntry]] = []
        on_path: set[int] = set()
        reversed_path: list[BookEntry] = []

        def walk(key: int) -> bool:
            # returns False once the limit is hit, to stop the whole search
            if key == START_KEY:
                paths.append(list(reversed(reversed_path)))
                return len(paths) < limit
            on_path.add(key)  # guards against cycles (e.g. Nf3 Nf6 Ng1 Ng8)
            for e in entries_by_result.get(key, []):
                if e.key in on_path:
                    continue
                reversed_path.append(e)
                keep_going = walk(e.key)
                reversed_path.pop()
                if not keep_going:
                    on_path.discard(key)
                    return False
            on_path.discard(key)
            return True

        truncated = not walk(target_key)

        move_lists: list[list[chess.Move]] = []
        for path in paths:
            board = chess.Board()
            moves: list[chess.Move] = []
            for e in path:
                move = decode_move(board, e)
                if move is None:
                    break  # stale/colliding entry -- drop this line
                moves.append(move)
                board.push(move)
            else:
                move_lists.append(moves)
        return move_lists, truncated

    def path_to(self, target_key: int) -> list[chess.Move] | None:
        """The most weighted line in the book from the starting position to
        the position with target_key, or None if the book never reaches it.

        Among all shortest move orders (transpositions have equal length;
        restricting to shortest also keeps cycles like Nf3 Nf6 Ng1 Ng8 out),
        picks the one with the highest total weight. Breadth-first over the
        cached resulting_key edges gives the distances, then one pass in BFS
        order keeps the best-scoring incoming edge per position."""
        entries_by_key = self._entries_by_key()
        dist: dict[int, int] = {START_KEY: 0}
        order: list[int] = []
        queue: deque[int] = deque([START_KEY])
        while queue:
            key = queue.popleft()
            if target_key in dist and dist[key] >= dist[target_key]:
                break  # every predecessor of the target is already expanded
            order.append(key)
            for e in entries_by_key.get(key, []):
                child_key = e.resulting_key
                if child_key is not None and child_key not in dist:
                    dist[child_key] = dist[key] + 1
                    queue.append(child_key)
        if target_key not in dist:
            return None

        best: dict[int, int] = {START_KEY: 0}
        parent: dict[int, tuple[int, BookEntry] | None] = {START_KEY: None}
        for key in order:
            for e in entries_by_key.get(key, []):
                child_key = e.resulting_key
                if child_key is None or dist.get(child_key) != dist[key] + 1:
                    continue
                score = best[key] + e.weight
                if score > best.get(child_key, -1):
                    best[child_key] = score
                    parent[child_key] = (key, e)

        path: list[BookEntry] = []
        key = target_key
        while parent[key] is not None:
            key, e = parent[key]
            path.append(e)
        board = chess.Board()
        moves: list[chess.Move] = []
        for e in reversed(path):
            move = decode_move(board, e)
            if move is None:
                return None  # stale/colliding entry
            moves.append(move)
            board.push(move)
        return moves

    # --- changing ------------------------------------------------------

    @_locked
    def add_played_move(self, board_before: chess.Board, move: chess.Move) -> None:
        """Build mode, a move played on the board: add_move, and before it
        every move of the line leading there that is not in the book yet
        (played in view mode, say) -- without them the new move could not
        be reached from the starting position."""
        self.add_line(board_before.move_stack, board_before.root())
        self.add_move(board_before, move)

    def missing_moves(self, moves: list[chess.Move],
                      start: chess.Board | None = None) -> dict[int, tuple[int, int, int, int]]:
        """The moves of a line that are not in the book: ply (1 = the first
        move) -> what tells the move from others (see _entry_id). A position
        repeated in the line can name the same move twice."""
        board = start.copy() if start is not None else chess.Board()
        missing = {}
        for ply, move in enumerate(moves, start=1):
            move_id = (chess.polyglot.zobrist_hash(board), *encode_move(board, move))
            if not any(_entry_id(e) == move_id for e in self._entries_by_key().get(move_id[0], [])):
                missing[ply] = move_id
            board.push(move)
        return missing

    @_locked
    def add_line(self, moves: list[chess.Move], start: chess.Board | None = None) -> list[BookEntry]:
        """Saves a line: adds its moves that are not in the book yet and
        returns them (delete() takes them out again). Moves already there
        stay as they are, weight included. Written at once: all or none."""
        self.take_outside_changes()
        missing = self.missing_moves(moves, start)
        if not missing:
            return []
        before = len(self.entries)
        board = start.copy() if start is not None else chess.Board()
        added_ids = set()
        for ply, move in enumerate(moves, start=1):
            if ply in missing and missing[ply] not in added_ids:
                added_ids.add(missing[ply])
                self.add_move(board, move, save=False)
            board.push(move)
        added = self.entries[before:]
        try:
            self.save()
        except OSError:
            del self.entries[before:]  # the book stays as it is in the file
            self._key_index = None
            self._transposition_cache = None
            raise
        return added

    @_locked
    def add_move(
        self,
        board_before: chess.Board,
        move: chess.Move,
        save: bool = True,
        index: dict[tuple[int, int, int, int], BookEntry] | None = None,
    ) -> None:
        """Build mode: adds the move to the book, or raises its weight by
        one if it is there already, and writes the change to the file.

        index: optional (key, from, to, promo) -> entry lookup for bulk
        imports, which saves building the per-move candidate list."""
        if save:
            self.take_outside_changes()
        key = chess.polyglot.zobrist_hash(board_before)
        from_sq, to_sq, promo = encode_move(board_before, move)
        if index is not None:
            existing = index.get((key, from_sq, to_sq, promo))
        else:
            existing = next(
                (e for e in self._entries_by_key().get(key, [])
                 if e.from_square == from_sq and e.to_square == to_sq and e.promotion == promo),
                None,
            )
        records_before = self._records()
        if existing is not None:
            existing.weight = min(existing.weight + 1, MAX_WEIGHT)
        else:
            # push/pop instead of copy(): copy() duplicates the whole move stack
            board_before.push(move)
            resulting_key = chess.polyglot.zobrist_hash(board_before)
            board_before.pop()
            entry = BookEntry(key, from_sq, to_sq, promo, 1, 0, resulting_key)
            self.entries.append(entry)
            if self._key_index is not None:
                self._key_index.setdefault(key, []).append(entry)
            if index is not None:
                index[(key, from_sq, to_sq, promo)] = entry
                self._transposition_cache = None  # bulk import: recompute once afterwards
            else:
                self._add_to_transposition_cache(entry)
        if save and not self._patch(existing or entry, existing is None, records_before):
            self.save()

    @_locked
    def set_weight(self, entry: BookEntry, weight: int) -> None:
        self.take_outside_changes()
        entry.weight = weight
        self.save()

    # --- training ------------------------------------------------------

    def mastery(self, entry: BookEntry, today: int | None = None) -> int:
        return mastery_of(entry.learn, mastery_day() if today is None else today)

    @_locked
    def record_training(
        self, board: chess.Board, move: chess.Move | None, result: str, today: int | None = None
    ) -> None:
        """Train mode: the user's answer in the position on `board`.
        "right": `move` (a book move) gains a point of mastery. "wrong" and
        "hint": every book move in the position loses points -- the user knew
        none of them. Written to the file at once."""
        self.take_outside_changes()
        today = mastery_day() if today is None else today
        step = MASTERY_STEP[result]
        if result == "right":
            changed = [entry for entry, book_move in self.moves_at(board) if book_move == move]
        else:
            changed = [entry for entry, _ in self.moves_at(board)]
        records = self._records()
        for entry in changed:
            entry.learn = pack_mastery(mastery_of(entry.learn, today) + step, today, is_starred(entry.learn))
            if not self._patch(entry, False, records):
                self.save()
                break  # save wrote every entry, including the others

    @_locked
    def reset_mastery(self) -> int:
        """Erases all training progress: every move's mastery back to 0.
        Only OTB's mastery data is cleared; other programs' learn data stays.
        Returns the number of moves that had any; the file is written only then.
        Stars stay."""
        self.take_outside_changes()
        trained = [e for e in self.entries if unpack_mastery(e.learn) not in (None, (0, 0))]
        for entry in trained:
            entry.learn = pack_mastery(0, 0, True) if is_starred(entry.learn) else 0
        if trained:
            self.save()
        return len(trained)

    # --- stars ---------------------------------------------------------

    def is_starred(self, entry: BookEntry) -> bool:
        return is_starred(entry.learn)

    @_locked
    def set_starred(self, entry: BookEntry, starred: bool) -> None:
        """Stars the move or takes its star away; written to the file at once.
        Keeps the move's mastery (another program's learn data is replaced)."""
        self.take_outside_changes()
        if is_starred(entry.learn) == starred:
            return
        stored = unpack_mastery(entry.learn) or (0, 0)
        if starred or stored != (0, 0):
            entry.learn = pack_mastery(*stored, starred)
        else:
            entry.learn = 0  # nothing left of OTB's data
        if not self._patch(entry, False, self._records()):
            self.save()

    def line_starred(self, board: chess.Board) -> bool:
        """Whether the line that led to board (its moves from the root)
        passes a starred move: board is then on a star line."""
        position = board.root()
        for move in board.move_stack:
            if any(book_move == move and is_starred(e.learn) for e, book_move in self.moves_at(position)):
                return True
            position.push(move)
        return False

    def has_stars(self) -> bool:
        return any(is_starred(e.learn) for e in self.entries)

    def star_keys(self) -> set[int]:
        """The positions from which a starred move can still be reached
        (a starred move's own position included)."""
        before: dict[int, list[int]] = {}
        for e in self.entries:
            if e.resulting_key is not None:
                before.setdefault(e.resulting_key, []).append(e.key)
        found = {e.key for e in self.entries if is_starred(e.learn)}
        todo = list(found)
        while todo:
            for key in before.get(todo.pop(), []):
                if key not in found:
                    found.add(key)
                    todo.append(key)
        return found

    def star_moves_at(self, board: chess.Board) -> list[tuple[BookEntry, chess.Move]]:
        """The book moves in this position that are on a star line or lead
        to one: what Stars mode asks and plays."""
        moves = self.moves_at(board)
        if self.line_starred(board):
            return moves
        keys = self.star_keys()
        return [(e, m) for e, m in moves if is_starred(e.learn) or e.resulting_key in keys]

    def moves_deleted_with(self, entry: BookEntry) -> list[BookEntry]:
        """entry plus every entry that can no longer be reached once entry is
        gone. Positions still reachable by another move order (transpositions)
        are kept. The entry's own position counts as a root, so its subtree is
        found even if the start position does not lead there."""
        entries_by_key = self._entries_by_key()
        roots = {START_KEY, entry.key}
        before = self._reachable_keys(entries_by_key, roots)
        after = self._reachable_keys(entries_by_key, roots, skip=entry)
        lost = before - after
        return [entry] + [e for e in self.entries if e.key in lost]

    @_locked
    def delete(self, doomed: list[BookEntry]) -> None:
        self.take_outside_changes()
        doomed_ids = {id(e) for e in doomed}  # list.remove per entry would be quadratic
        self.entries = [e for e in self.entries if id(e) not in doomed_ids]
        self._key_index = None
        self._transposition_cache = None
        self.save()

    @_locked
    def import_pgn(
        self, pgn_path: str, report=None, players: set[str] | None = None, color: str = "Both"
    ) -> tuple[int, int, int] | None:
        """Adds all games of a PGN file, every variation included, and saves
        the book. Returns (games imported, games in the file, moves added/updated).

        players: if given and not empty, only games in which one of them
        had `color` ("White", "Black", "Both" = either) are imported.
        report(fraction_done, game_count) -> keep_going is called every
        few games; returns None if it asks to stop: the book is then left
        unsaved and half-imported in memory, so open it again."""
        def wanted(headers) -> bool:
            return (color != "Black" and headers.get("White") in players) or (
                color != "White" and headers.get("Black") in players)

        imported = 0
        game_count = 0
        move_count = 0
        total_size = os.path.getsize(pgn_path) or 1
        self.take_outside_changes()
        index = {(e.key, e.from_square, e.to_square, e.promotion): e for e in self.entries}
        with open(pgn_path, encoding="utf-8", errors="replace") as f:
            while True:
                if report is not None and game_count % 20 == 0 and game_count:
                    if not report(min(f.tell() / total_size, 1.0), game_count):
                        return None
                if players:
                    # headers first: skipping a game is much cheaper than parsing it
                    offset = f.tell()
                    headers = chess.pgn.read_headers(f)
                    if headers is None:
                        break
                    if not wanted(headers):
                        game_count += 1
                        continue
                    f.seek(offset)
                game = chess.pgn.read_game(f)
                if game is None:
                    break
                game_count += 1
                imported += 1
                move_count += self._import_game_tree(game, game.board(), index)
        self.save()
        return imported, game_count, move_count

    # --- internals -----------------------------------------------------

    def _import_game_tree(
        self, node: chess.pgn.GameNode, board: chess.Board, index: dict[tuple[int, int, int, int], BookEntry]
    ) -> int:
        count = 0
        for child in node.variations:
            move = child.move
            self.add_move(board, move, save=False, index=index)
            count += 1
            board.push(move)
            count += self._import_game_tree(child, board, index)
            board.pop()
        return count

    def _backfill_resulting_keys(self, report=None) -> None:
        """Entries created this session (played moves, PGN import) already
        have resulting_key cached at creation time. Entries just loaded
        from a .bin file don't -- the Polyglot format has no such field --
        so walk the book once from the starting position to fill them in.

        report(fraction_done) is called periodically for progress display.
        Zobrist hashing dominates the cost, so each position's key travels
        with its board through the queue instead of being hashed twice."""
        if all(e.resulting_key is not None for e in self.entries):
            return  # nothing to backfill

        entries_by_key = self._entries_by_key()
        total = len(self.entries) or 1
        processed = 0
        start = chess.Board()
        visited: set[int] = {START_KEY}
        queue: deque[tuple[chess.Board, int]] = deque([(start, START_KEY)])

        while queue:
            board, key = queue.popleft()
            for e in entries_by_key.get(key, []):
                processed += 1
                if report is not None and processed % 2000 == 0:
                    report(min(processed / total, 1.0))
                move = decode_move(board, e)
                if move is None:
                    continue
                board.push(move)
                child_key = chess.polyglot.zobrist_hash(board)
                if e.resulting_key is None:
                    e.resulting_key = child_key
                if child_key not in visited:
                    visited.add(child_key)
                    queue.append((board.copy(stack=False), child_key))  # history not needed, copying it is slow
                board.pop()

    def _add_to_transposition_cache(self, entry: BookEntry) -> None:
        """Updates the transposition cache for one newly added entry, so
        entering a move doesn't recompute the whole book: the same walk as
        transposition_keys, continued from the new edge."""
        if self._transposition_cache is None:
            return  # will be computed from scratch when next asked for
        in_degree, expanded = self._transposition_state
        if entry.key not in expanded:
            return  # not reachable from the start position
        entries_by_key = self._entries_by_key()
        pending = [entry]
        while pending:
            child_key = pending.pop().resulting_key
            if child_key is None:
                continue
            in_degree[child_key] = in_degree.get(child_key, 0) + 1
            if in_degree[child_key] > 1:
                self._transposition_cache.add(child_key)
            if child_key not in expanded:
                expanded.add(child_key)
                pending.extend(entries_by_key.get(child_key, []))

    @staticmethod
    def _reachable_keys(entries_by_key: dict[int, list[BookEntry]],
                        roots: set[int], skip: BookEntry | None = None) -> set[int]:
        """Positions reachable from `roots` via cached resulting_key edges,
        ignoring the entry `skip`."""
        reached = set(roots)
        queue: deque[int] = deque(roots)
        while queue:
            key = queue.popleft()
            for e in entries_by_key.get(key, []):
                if e is skip or e.resulting_key is None or e.resulting_key in reached:
                    continue
                reached.add(e.resulting_key)
                queue.append(e.resulting_key)
        return reached


# --------------------------------------------------------------------------
# Train mode
# --------------------------------------------------------------------------

def _entry_id(e: BookEntry) -> tuple[int, int, int, int]:
    return e.key, e.from_square, e.to_square, e.promotion


class TrainedLines:
    """The lines trained in the current round of one book, each known by its
    last move (see TrainingSession). Kept in a file of the device, so a round
    goes on after the app was closed; not synced. path None: in memory only."""

    def __init__(self, path: str | None = None):
        self._path = path
        self.ends: set[tuple[int, int, int, int]] = set()
        self._load()

    def _load(self) -> None:
        if self._path is None:
            return
        self.ends = set()
        try:
            with open(self._path, encoding="utf-8") as f:
                for text in json.load(f)["trained"]:
                    key, from_square, to_square, promotion = text.split("-")
                    self.ends.add((int(key, 16), int(from_square), int(to_square), int(promotion)))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.ends = set()  # damaged: the round starts anew

    def change(self, add=(), remove=()) -> None:
        """Adds and takes away lines, in the file as it is now: a second
        window may train the same book."""
        with FILE_LOCK:
            self._load()
            self.ends = (self.ends | set(add)) - set(remove)
            if self._path is None:
                return
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            texts = [f"{key:016x}-{a}-{b}-{promotion}" for key, a, b, promotion in sorted(self.ends)]
            _write_atomic(self._path, json.dumps({"trained": texts}).encode())

    def clear(self) -> None:
        """Forgets the round: another book, or the training progress is reset."""
        self.ends = set()
        if self._path is not None:
            try:
                os.unlink(self._path)
            except FileNotFoundError:
                pass


class TrainingSession:
    """Train mode without any user interface: the user plays their side of
    the book from memory, the session plays the other side.

    A session starts in a position (any position of the book) and walks one
    line from there: on the user's turn, answer() checks their move -- any
    book move is right -- and on the other side's turn opponent_move() plays
    the book move that leads to the line to be asked. At the end of the line
    is_complete(); restart() goes back to the starting position for the next.

    Round: every line from the starting position is asked until the user got
    through it once without a mistake or a hint; the least known lines come
    first, those with a mistake again at the end. `trained` of `lines` lines
    are done; when all are, round_done is set until new_round().

    A line is known by its last move: a move after which the book ends, or
    one into a position that another move order reaches too. The moves after
    such a position belong to the lines of one move order only; the others
    end there (`joined`). So every line is asked once, however many move
    orders there are, and the lines trained count from every starting
    position they can be reached from, in Train and in Stars mode.

    Mastery: only the first answer per move counts -- right (+1), wrong (-3)
    or asking for the hint (-1). Trying again after a mistake, or playing
    the move the hint showed, changes nothing more."""

    def __init__(
        self,
        book: Book,
        user_color: chess.Color,
        start: chess.Board,
        today: int | None = None,
        rng: random.Random | None = None,
        star_only: bool = False,
        trained_lines: TrainedLines | None = None,
    ):
        self.book = book
        self.star_only = star_only  # Stars mode: star lines only
        self.user_color = user_color
        self.start = start.copy()
        self.today = today
        self.rng = rng or random
        self.trained_lines = trained_lines if trained_lines is not None else TrainedLines()
        self._failed: dict[tuple[int, int, int, int], int] = {}  # lines with mistakes: how often
        self._star_at_start = book.line_starred(start)
        self.restart()

    def restart(self) -> None:
        """Back to the starting position, for the next line."""
        self.board = self.start.copy()
        self._answered = False  # the user's move in this position has been scored
        self.other_move = False  # the last answer was right, but its lines are done: another one is asked
        # the line has reached a star line (no reward for one the start is on already)
        self._star_found = self._star_at_start
        self.found_star = False  # the last answer was the user's first move on a star line
        self.clean = True  # no mistake and no hint in this line
        self.joined = False  # the line ended in a position other lines go on from
        self._count_lines()
        self._pick_target()

    def new_round(self) -> None:
        """Every line from the starting position is to be trained again."""
        _, moves = self._walk(self._state(self.start))
        self.trained_lines.change(remove={_entry_id(e) for e, _, _ in moves})
        self._failed.clear()
        self.restart()

    @property
    def round_done(self) -> bool:
        return self.lines > 0 and not self._open

    # A state is a position key and whether the line is on a star line (only
    # told apart in Stars mode, where the moves asked depend on it).

    def _state(self, board: chess.Board) -> tuple[int, bool]:
        return chess.polyglot.zobrist_hash(board), self.star_only and self.book.line_starred(board)

    def _walk(self, state: tuple[int, bool]):
        """The moves that can come up from a state, nearest first: how each
        state is reached (state -> state before and move), and the list of
        (move, state before, state after). Works on the stored position keys
        only (no boards), so it stays fast for big books."""
        by_key = self.book._entries_by_key()
        star_keys = self.book.star_keys() if self.star_only else set()
        reached: dict[tuple[int, bool], tuple | None] = {state: None}
        moves = []
        todo = deque([state])
        while todo:
            before = todo.popleft()
            key, star = before
            for e in by_key.get(key, []):
                if e.resulting_key is None:
                    continue
                starred = self.star_only and (star or is_starred(e.learn))
                if self.star_only and not starred and e.resulting_key not in star_keys:
                    continue
                after = (e.resulting_key, starred)
                moves.append((e, before, after))
                if after not in reached:
                    reached[after] = (before, e)
                    todo.append(after)
        return reached, moves

    def _count_lines(self) -> None:
        """Finds the lines from the starting position: `lines`, `trained`,
        and the last moves of those still to be asked."""
        start = self._state(self.start)
        _, moves = self._walk(start)
        into: dict[int, dict[tuple[int, int, int, int], None]] = {}  # position -> the moves into it
        for e, _, _ in moves:
            into.setdefault(e.resulting_key, {})[_entry_id(e)] = None
        goes_on = {e.key for e, _, _ in moves}
        done = self.trained_lines.ends
        self.lines = self.trained = 0
        self._open: set[tuple[int, int, int, int]] = set()
        for key, ends in into.items():
            # one move order (the shortest, if it is still open) goes on with the lines after it
            count = len(ends) - (1 if key in goes_on and key != start[0] else 0)
            still = [end for end in ends if end not in done]
            trained = min(len(ends) - len(still), count)
            self.lines += count
            self.trained += trained
            if count > trained:
                self._open.update(still[trained - count:])

    def _pick_target(self) -> None:
        """Chooses the line to ask next, of those that can be reached from
        the board: without a mistake so far, least known, else at random."""
        self._target = None
        reached, moves = self._walk(self._state(self.board))
        if not any(_entry_id(e) in self._open for e, _, _ in moves):
            return
        today = mastery_day() if self.today is None else self.today
        turns = {self._state(self.board): self.board.turn}
        needs: dict[tuple[int, bool], tuple[float, int]] = {self._state(self.board): (0.0, 0)}

        def with_move(e: BookEntry, before: tuple[int, bool]) -> tuple[float, int]:
            total, count = needs[before]
            if turns[before] != self.user_color:
                return total, count
            need = mastery_need(e.learn, today)
            if before[1] or is_starred(e.learn):
                need = max(need, STAR_MIN_NEED)
            return total + need, count + 1

        goes_on = {e.key for e, _, _ in moves}
        best, choice = None, []
        for e, before, after in moves:
            total, count = with_move(e, before)
            if reached[after] is not None and after not in needs:
                needs[after] = (total, count)
                turns[after] = not turns[before]
            end = _entry_id(e)
            if end not in self._open:
                continue
            rank = (self._failed.get(end, 0), e.resulting_key in goes_on, -round(total / max(count, 1), 1))
            if best is None or rank < best:
                best, choice = rank, []
            if rank == best and end not in choice:
                choice.append(end)
        self._target = self.rng.choice(choice)

    def _open_after(self, entry: BookEntry, board: chess.Board) -> set[tuple[int, int, int, int]]:
        """The lines still to be asked that end with this move or after it."""
        if entry.resulting_key is None:
            return set()
        starred = self.star_only and (self._state(board)[1] or is_starred(entry.learn))
        _, moves = self._walk((entry.resulting_key, starred))
        return self._open & ({_entry_id(entry)} | {_entry_id(e) for e, _, _ in moves})

    def _play(self, entry: BookEntry, move: chess.Move) -> None:
        """Plays a book move on the session's board; it may end the line. If
        the user's own choice left the line asked, another one goes on here."""
        ahead = self._open_after(entry, self.board)
        self.board.push(move)
        self._answered = False
        end = _entry_id(entry)
        if end == self._target or not ahead - {end}:
            self._target = None
            self.joined = bool(self.book.moves_at(self.board))
            if end in self._open:
                if self.clean:
                    self.trained_lines.change(add=[end])
                    self._count_lines()
                else:
                    self._failed[end] = self._failed.get(end, 0) + 1
        elif self._target not in ahead:
            self._pick_target()

    def _moves(self) -> list[tuple[BookEntry, chess.Move]]:
        return self.book.star_moves_at(self.board) if self.star_only else self.book.moves_at(self.board)

    def user_to_move(self) -> bool:
        return self.board.turn == self.user_color

    def book_moves(self) -> list[chess.Move]:
        """The book moves in the current position (star_only: those on or
        towards a star line)."""
        return [move for _, move in self._moves()]

    def is_complete(self) -> bool:
        """The line is done, or there is none to ask from the starting
        position (no book moves there, or round_done)."""
        return self._target is None or not self.book_moves()

    def opponent_move(self) -> chess.Move | None:
        """The other side's book move, played on the session's board; None
        when the line is complete. Only on the other side's turn."""
        if self.user_to_move():
            raise ValueError("it is the user's turn")
        moves = self._moves()
        while self._target is not None:
            reached, ahead = self._walk(self._state(self.board))
            found = next(((e, before) for e, before, _ in ahead if _entry_id(e) == self._target), None)
            if found is not None:
                entry, before = found
                while reached[before] is not None:
                    before, entry = reached[before]
                move = next((m for e, m in moves if _entry_id(e) == _entry_id(entry)), None)
                if move is not None:
                    self._play(entry, move)
                    return move
            self._open.discard(self._target)  # deleted meanwhile, or no legal move
            self._pick_target()
        return None

    def answer(self, move: chess.Move) -> bool:
        """The user's move: True (a book move, played on the session's
        board) or False (anything else; the board stays as it is). True with
        other_move set: right, but all lines after it are trained while those
        after another book move are not -- the board stays as it is, too."""
        if not self.user_to_move():
            raise ValueError("it is not the user's turn")
        if move in self.board.legal_moves:
            move = standard_move(self.board, move)
        entry = next((e for e, m in self._moves() if m == move), None)
        asked_again, self.other_move = self.other_move, False
        self.found_star = False
        if entry is None:
            self.clean = False
            self._score("wrong", move, asked_again)
            self.other_move = asked_again
            return False
        self._score("right", move, asked_again)
        if not self._open_after(entry, self.board) and self._target is not None:
            self._answered = False
            self.other_move = True
            return True
        self._play(entry, move)
        if not self._star_found and self.book.line_starred(self.board):
            self._star_found = self.found_star = True  # rewarded once per line
        return True

    def hint(self) -> list[chess.Move]:
        """The user's book moves with lines still to be asked, to be shown;
        costs mastery (once per move)."""
        self.clean = False
        self._score("hint", None, self.other_move)
        moves = self._moves()
        return [m for e, m in moves if self._open_after(e, self.board)] or [m for _, m in moves]

    def _score(self, result: str, move: chess.Move | None, asked_again: bool) -> None:
        """asked_again: the user already played another right move here, so a
        mistake is not held against it."""
        if self._answered:
            return
        self._answered = True
        if result == "right" or not asked_again:
            self.book.record_training(self.board, move, result, self.today)
