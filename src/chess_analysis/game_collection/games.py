"""The games of the collection and the filters of their list."""

import logging
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from operator import attrgetter
from typing import Literal

import chess
from pydantic import BaseModel, ConfigDict

from chess_analysis.chess_com import Accuracies, ArchiveGame
from chess_analysis.data_documents import describe_problem
from chess_analysis.game_accuracy import GameAccuracy, game_accuracy
from chess_analysis.game_collection.analyses import AnalysisState, ErrorCounts, GameAnalysis
from chess_analysis.move_classification import Category

TimeClass = Literal["bullet", "blitz", "rapid", "daily"]
Color = Literal["white", "black"]
UserResult = Literal["win", "draw", "loss"]
# The value of the opening filter that selects the games of no configured opening.
NO_OPENING = "none"

# chess.com's name of standard chess, and its result code of the winner.
STANDARD_RULES = "chess"
_WON = "win"

# What the accuracy of an analysis is computed from, of its positions and moves.
_CP, _MATE, _UCI = attrgetter("cp"), attrgetter("mate"), attrgetter("uci")
# By the uuid of a game, what its accuracy was computed from and the accuracy. Reading
# the games makes new objects every time, and computing the accuracy of them all anew
# would take about as long as reading them.
_accuracies: dict[str, tuple[tuple, GameAccuracy]] = {}

_log = logging.getLogger(__name__)


class Player(BaseModel):
    model_config = ConfigDict(frozen=True)

    username: str
    rating: int
    # chess.com's code, for example "win", "resigned" or "agreed".
    result: str


class GameSummary(BaseModel):
    """What the list of games says about a game."""

    model_config = ConfigDict(frozen=True)

    uuid: str
    url: str
    # Seconds since 1970 in UTC.
    end_time: int
    # One of `TimeClass`, unless chess.com adds another.
    time_class: str
    time_control: str
    rated: bool
    white: Player
    black: Player
    # The user's colour and result.
    color: Color
    result: UserResult
    # The configured opening that the game belongs to; null for none.
    opening_id: str | None = None
    # As chess.com's archive gives it; null while it gives none.
    chess_com_accuracy: Accuracies | None = None


class ListedGame(GameSummary):
    """An entry of the list of games, with how far its analysis is."""

    analysis_state: AnalysisState
    # Of the user's own moves; null unless the analysis is ready.
    error_counts: ErrorCounts | None
    # Of both sides; null unless the analysis is ready.
    accuracy: GameAccuracy | None


class Game(GameSummary):
    pgn: str
    # The key of the variant of a game of an opening; null while it is not known.
    variant_key: str | None = None
    # The `repertoire.split_move` up to which positions gave the key; null without one.
    variant_split_move: int | None = None
    # Null until an analysis of the game has ended.
    analysis: GameAnalysis | None = None

    def summary(self) -> ListedGame:
        """The game as the list shows it; one without a stored analysis counts as queued."""
        return ListedGame(
            # The values themselves, which are frozen: every request of the list would
            # pay for dumping them and validating the copies.
            **{name: getattr(self, name) for name in GameSummary.model_fields},
            analysis_state="queued" if self.analysis is None else self.analysis.state,
            error_counts=self._error_counts(),
            accuracy=self._accuracy(),
        )

    def _error_counts(self) -> ErrorCounts | None:
        if self.analysis is None or self.analysis.state != "ready":
            return None
        # White moves first: the games of the collection start from the initial position.
        own = self.analysis.moves[0 if self.color == "white" else 1 :: 2]
        made = Counter(move.category for move in own)
        return ErrorCounts(
            miss=made[Category.MISS],
            mistake=made[Category.MISTAKE],
            blunder=made[Category.BLUNDER],
        )

    def _accuracy(self) -> GameAccuracy | None:
        if self.analysis is None or self.analysis.state != "ready":
            return None
        cps = tuple(map(_CP, self.analysis.positions))
        source = (
            cps,
            tuple(map(_MATE, self.analysis.positions)),
            # They tell mate from stalemate when the last position has no evaluation,
            # the only one that can lack it. Left out elsewhere: every request pays.
            tuple(map(_UCI, self.analysis.moves)) if None in cps[-1:] else None,
        )
        remembered = _accuracies.get(self.uuid)
        if remembered is None or remembered[0] != source:
            remembered = source, game_accuracy(self.analysis.positions, self._final_board)
            _accuracies[self.uuid] = remembered
        return remembered[1]

    def _final_board(self) -> chess.Board:
        """The board after the last move of the analysis."""
        board = chess.Board()
        for move in self.analysis.moves:
            board.push(chess.Move.from_uci(move.uci))
        return board


@dataclass(frozen=True)
class GameFilter:
    """The conditions that a listed game meets; a condition that is None allows any."""

    time_class: TimeClass | None = None
    color: Color | None = None
    result: UserResult | None = None
    # An opening id, or `NO_OPENING`.
    opening_id: str | None = None

    def allows(self, game: GameSummary) -> bool:
        wanted_opening = None if self.opening_id == NO_OPENING else self.opening_id
        return (
            self.time_class in (None, game.time_class)
            and self.color in (None, game.color)
            and self.result in (None, game.result)
            and (self.opening_id is None or game.opening_id == wanted_opening)
        )


@dataclass(frozen=True)
class SelectedGames:
    games: tuple[Game, ...]
    # How many entries of an unexpected shape were left out.
    unreadable: int


def select_games(entries: Iterable[object], username: str) -> SelectedGames:
    """The games of an archive that belong in the collection of `username`.

    Variants and games from other starting positions are left out. An entry of an
    unexpected shape is left out too, with a log entry that repeats none of its values.
    """
    games = []
    unreadable = 0
    for number, entry in enumerate(entries, start=1):
        # Looked at first: a variant need not have the shape of a standard game.
        rules = entry.get("rules") if isinstance(entry, dict) else None
        if isinstance(rules, str) and rules != STANDARD_RULES:
            continue
        try:
            reported = ArchiveGame.model_validate(entry)
            if starts_from_the_initial_position(reported.initial_setup):
                games.append(_collected(reported, username))
        except ValueError as error:
            unreadable += 1
            _log.warning(
                "Pominięto partię nr %d z archiwum chess.com: %s",
                number,
                describe_problem(error),
            )
    return SelectedGames(games=tuple(games), unreadable=unreadable)


def starts_from_the_initial_position(setup: str) -> bool:
    """Whether the FEN `setup`, or none, is the usual position.

    Raises `ValueError` for a text that is no FEN.
    """
    if not setup:
        return True
    try:
        start = chess.Board(setup)
    except ValueError:
        # Without the message, which repeats the value.
        raise ValueError("initial_setup nie jest pozycją FEN") from None
    return start.epd() == chess.Board().epd()


def _collected(game: ArchiveGame, username: str) -> Game:
    sides = (("white", game.white, game.black), ("black", game.black, game.white))
    for color, own, opponent in sides:
        if own.username.casefold() == username.casefold():
            break
    else:
        raise ValueError("żaden z graczy nie jest użytkownikiem z konfiguracji")
    if own.result == _WON:
        result: UserResult = "win"
    else:
        # chess.com names many ways to lose and to draw; only the winner has "win".
        result = "loss" if opponent.result == _WON else "draw"
    return Game(
        **game.model_dump(exclude={"rules", "initial_setup", "accuracies"}),
        chess_com_accuracy=game.accuracies,
        color=color,
        result=result,
    )
