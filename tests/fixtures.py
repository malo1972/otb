"""Small hand-made test data: games with transpositions, castling and a
shared position reached by several move orders."""
import os

import chess

# Two move orders into the same Italian position, a Spanish branch, castling,
# and a Queen's Gambit reached two ways. Players for the import filter:
# Alice plays White in games 1-3, Black in game 4; Bob the other side.
PGN = """\
[White "Alice"]
[Black "Bob"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 *

[White "Alice"]
[Black "Bob"]

1. Nf3 Nc6 2. e4 e5 3. Bc4 Bc5 *

[White "Alice"]
[Black "Bob"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 *

[White "Bob"]
[Black "Alice"]

1. d4 d5 2. c4 e6 3. Nc3 Nf6 *

[White "Carol"]
[Black "Dave"]

1. d4 e6 2. c4 d5 3. Nf3 Nf6 *
"""


def write_pgn(folder: str, text: str = PGN) -> str:
    path = os.path.join(folder, "games.pgn")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def board_after(san_moves: str) -> chess.Board:
    board = chess.Board()
    for san in san_moves.split():
        board.push_san(san)
    return board
