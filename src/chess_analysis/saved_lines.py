"""Keep the lines that the user saved from a board (games specification 4.6).

A line leads from the checkpoint position onwards. It belongs to the context in
which it was recorded, an opening or a game, and `path` tells how the board came
from the initial position to the checkpoint. Moves are kept in UCI.
"""

import uuid
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import chess
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from chess_analysis.data_documents import DataDocument
from chess_analysis.notation import numbered_line, read_uci_move

_LINES_FILE = "saved-lines.json"
_LINES_SCHEMA_VERSION = 1
# How many half-moves of a line its default name shows.
_NAMED_PLIES = 3


class SavedLineError(Exception):
    """A request about saved lines cannot be met; the message is written for the user."""


class UnknownLine(SavedLineError):
    pass


class IllegalLine(SavedLineError, ValueError):
    """The moves cannot be saved: one is illegal, or there is none after the checkpoint."""


class OpeningContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    opening_id: Annotated[str, Field(min_length=1)]


class GameContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    game_id: Annotated[str, Field(min_length=1)]


# Exactly one of the two: neither accepts the key of the other.
Context = OpeningContext | GameContext


class SavedLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    context: Context
    # From the initial position to the checkpoint.
    path: tuple[str, ...]
    # From the checkpoint onwards.
    moves: tuple[str, ...]
    # The user's name of the line; null while the default one applies.
    name: str | None
    note: str
    starred: bool
    # When the line was started.
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _the_line_can_be_played(self) -> "SavedLine":
        _read_line(self.path, self.moves)
        return self

    def checkpoint(self) -> chess.Board:
        """The position from which the line leads, with the path on the move stack."""
        board = chess.Board()
        _play(board, self.path)
        return board

    def ends_the_game(self) -> bool:
        """Whether the game ends by its rules after the last move of the line."""
        board = self.checkpoint()
        _play(board, self.moves)
        return game_is_over(board)

    def title(self) -> str:
        """The name of the user, or else the first moves, as in `8.Bd3 Bxd3 9.Qxd3…`."""
        if self.name is not None:
            return self.name
        board = self.checkpoint()
        first = [chess.Move.from_uci(uci) for uci in self.moves[:_NAMED_PLIES]]
        more = "…" if len(self.moves) > _NAMED_PLIES else ""
        return numbered_line(board, first) + more


def game_is_over(board: chess.Board) -> bool:
    """Whether the game on `board` is over: mate, stalemate or a draw by the rules.

    Draws are material that cannot mate, fifty moves of each side without a capture
    or a pawn move, and the third occurrence of a position, counted over the moves
    that led to `board`. As on chess.com, neither of the last two has to be claimed.
    """
    return (
        board.is_checkmate()
        or board.is_stalemate()
        or board.is_insufficient_material()
        or board.is_fifty_moves()
        or board.is_repetition()
    )


class _LinesFile(BaseModel):
    schema_version: Literal[_LINES_SCHEMA_VERSION]
    # In the order in which they were started.
    lines: tuple[SavedLine, ...]


class SavedLineStore:
    """Safe to share between threads.

    `now` dates the new lines. Raises `DataFileError` when the stored file has an
    unknown schema version; the methods raise it when the file cannot be used.
    """

    def __init__(self, data_dir: Path, *, now: Callable[[], datetime]) -> None:
        self._now = now
        self._document = DataDocument(
            data_dir / _LINES_FILE, _LinesFile, version=_LINES_SCHEMA_VERSION
        )

    def of_game(self, game_id: str) -> list[SavedLine]:
        """The lines recorded in the game, in the order in which they are listed."""
        context = GameContext(game_id=game_id)
        return _listed([line for line in self._lines() if line.context == context])

    def of_opening(
        self, opening_id: str, repertoire_positions: Collection[str]
    ) -> list[SavedLine]:
        """The lines of the opening, in the order in which they are listed.

        They are the lines recorded in the opening and those of games whose
        checkpoint is one of `repertoire_positions`, each the first four fields of
        a FEN.
        """
        context = OpeningContext(opening_id=opening_id)
        return _listed(
            [
                line
                for line in self._lines()
                if line.context == context
                or isinstance(line.context, GameContext)
                and line.checkpoint().epd() in repertoire_positions
            ]
        )

    def create(self, context: Context, path: Sequence[str], moves: Sequence[str]) -> SavedLine:
        """Save a new line of UCI moves. Raises `IllegalLine`."""
        path, moves = _read_line(path, moves)
        line = SavedLine(
            id=uuid.uuid4().hex,
            context=context,
            path=path,
            moves=moves,
            name=None,
            note="",
            starred=False,
            created_at=self._now(),
        )
        with self._document.changing():
            self._save([*self._lines(), line])
        return line

    def change(
        self,
        line_id: str,
        *,
        moves: Sequence[str] | None = None,
        name: str | None = None,
        note: str | None = None,
        starred: bool | None = None,
    ) -> SavedLine:
        """Change what is given and keep the rest.

        `moves` replace all moves after the checkpoint, and an empty `name` brings
        the default one back. Raises `UnknownLine` and `IllegalLine`.
        """
        with self._document.changing():
            lines = self._lines()
            index = _index_of(lines, line_id)
            changes: dict[str, object] = {}
            if moves is not None:
                _, changes["moves"] = _read_line(lines[index].path, moves)
            if name is not None:
                changes["name"] = name.strip() or None
            if note is not None:
                changes["note"] = note
            if starred is not None:
                changes["starred"] = starred
            lines[index] = lines[index].model_copy(update=changes)
            self._save(lines)
        return lines[index]

    def delete(self, line_id: str) -> None:
        """Raises `UnknownLine`."""
        with self._document.changing():
            lines = self._lines()
            del lines[_index_of(lines, line_id)]
            self._save(lines)

    def _lines(self) -> list[SavedLine]:
        stored = self._document.read()
        return [] if stored is None else list(stored.lines)

    def _save(self, lines: list[SavedLine]) -> None:
        self._document.write(
            _LinesFile(schema_version=_LINES_SCHEMA_VERSION, lines=tuple(lines))
        )


def _listed(lines: list[SavedLine]) -> list[SavedLine]:
    """Starred lines first, then from the newest; `lines` are in the order of starting."""
    # Reversed before sorting, so that of two lines of one instant the later comes first.
    return sorted(
        reversed(lines), key=lambda line: (line.starred, line.created_at), reverse=True
    )


def _index_of(lines: list[SavedLine], line_id: str) -> int:
    for index, line in enumerate(lines):
        if line.id == line_id:
            return index
    raise UnknownLine(f"Nie ma zapisanej linii {line_id!r}.")


def _read_line(
    path: Sequence[str], moves: Sequence[str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The path and the moves as played from the initial position, or `IllegalLine`."""
    if not moves:
        raise IllegalLine("Linia bez ruchów nie jest zapisywana.")
    board = chess.Board()
    return _play(board, path), _play(board, moves)


def _play(board: chess.Board, moves: Sequence[str]) -> tuple[str, ...]:
    """Push the UCI moves onto `board` and return them in their usual spelling."""
    played = []
    for text in moves:
        try:
            move = read_uci_move(board, text)
        except ValueError:
            number = len(board.move_stack) + 1
            raise IllegalLine(f"Nielegalny ruch {text!r} (półruch {number}).") from None
        board.push(move)
        played.append(move.uci())
    return tuple(played)
