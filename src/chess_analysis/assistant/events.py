"""What an answer consists of: text, lines for the board and one final event."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AnswerText:
    """The next piece of the answer."""

    text: str


@dataclass(frozen=True)
class LineMove:
    uci: str
    san: str
    # The position after the move, so that the board can show it.
    fen: str


@dataclass(frozen=True)
class ShownLine:
    """A line of legal moves from the position `fen`, to be shown on the board."""

    fen: str
    moves: tuple[LineMove, ...]
    caption: str


@dataclass(frozen=True)
class AnswerFailed:
    """The answer ended without being complete; `message` is written for the user."""

    kind: str
    message: str


@dataclass(frozen=True)
class AnswerCompleted:
    pass


AnswerEvent = AnswerText | ShownLine | AnswerFailed | AnswerCompleted
