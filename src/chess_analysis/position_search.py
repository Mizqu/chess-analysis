"""Find the collected games in which a position occurred (position games specification 4.1).

A position is the first four fields of a FEN, a capture in passing counting only
while it is legal, so the order of the moves does not matter. The search reads the
collected games alone: it asks neither the network nor the engine. It names the
months of its range before the current one that may still lack games.

The moves of a collected game never change, so its positions are worked out once,
when a search first meets it, and are kept in memory. The games themselves are read
anew for every search, so that it knows the new ones and the finished analyses.
"""

import threading
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import chess

from chess_analysis.catalog.variant_games import Record, record
from chess_analysis.chess_com import Month
from chess_analysis.config import MAX_SEARCH_DAYS, MAX_SEARCH_MOVE
from chess_analysis.game_analysis.game_moves import read_game
from chess_analysis.game_collection.games import Color, Game
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import Category
from chess_analysis.settings import SettingsStore

# "initial_position" and "out_of_range": the position is one that is not searched.
SearchState = Literal["searched", "initial_position", "out_of_range"]

# No search looks at a later position, whatever its move number.
_DEEPEST_PLY = 2 * MAX_SEARCH_MOVE


def _position(board: chess.Board) -> Hashable:
    """The position of `board`: equal for two boards whose `epd()` is equal.

    Made of its bitboards, which cost a small part of writing the EPD of every
    position of every game.
    """
    return (
        board.pawns,
        board.knights,
        board.bishops,
        board.rooks,
        board.queens,
        board.kings,
        board.occupied_co[chess.WHITE],
        board.occupied_co[chess.BLACK],
        board.turn,
        board.clean_castling_rights(),
        board.ep_square if board.has_legal_en_passant() else None,
    )


_INITIAL_POSITION = _position(chess.Board())


@dataclass(frozen=True)
class NextMove:
    san: str
    # Of the game's analysis; None unless it is ready.
    category: Category | None


@dataclass(frozen=True)
class Match:
    """A game in which the position occurred."""

    game: Game
    # The number of moves of the game, White's and Black's, that first led to the position.
    ply: int
    # The move that the game continued with; None when it has none that can be read.
    next_move: NextMove | None
    # The game ended in the position. False when its record cannot be read further.
    ended: bool

    @property
    def move_number(self) -> int:
        """The number of the move of the game that first led to the position."""
        return (self.ply + 1) // 2


@dataclass(frozen=True)
class SearchResult:
    state: SearchState
    # The range of the search, as the user chose it.
    days: int
    max_move: int
    # The months of the range before the current one, "YYYY-MM", that may still lack
    # games.
    missing_months: tuple[str, ...]
    # How the found games ended.
    record: Record
    # Newest first.
    games: tuple[Match, ...]


@dataclass(frozen=True)
class _Positions:
    """What a search needs of the moves of one game."""

    # Each position up to the deepest ply, with the first ply that led to it.
    first_plies: dict[Hashable, int]
    # From the initial position, as far as the record can be read.
    moves: tuple[chess.Move, ...]
    # Whether the record was read to its end.
    complete: bool


class PositionSearch:
    """Safe to share between threads.

    `now` gives the time from which the days of the range are counted back, and
    `incomplete_months` the months between two times that may still lack games.
    """

    def __init__(
        self,
        games: GameStore,
        settings: SettingsStore,
        *,
        now: Callable[[], datetime],
        incomplete_months: Callable[[datetime, datetime], Iterable[Month]],
    ) -> None:
        self._games = games
        self._settings = settings
        self._now = now
        self._incomplete_months = incomplete_months
        # By the uuid of the game.
        self._positions: dict[str, _Positions] = {}
        # So that searches that run at once do not work out the same positions.
        self._working_out = threading.Lock()

    def find(
        self, board: chess.Board, color: Color, *, exclude: str | None = None
    ) -> SearchResult:
        """The games in which the user had `color` and the position of `board` occurred.

        `exclude` is the uuid of a game to leave out. Raises `DataFileError` when the
        range that the user chose cannot be read.
        """
        chosen = self._settings.position_search()
        now = self._now()
        since = now - timedelta(days=chosen.days)
        # Before the games are read, so that no month whose games the search missed,
        # because it was completed meanwhile, counts as complete.
        incomplete = self._incomplete_months(since, now)
        # The current month cannot be complete before it ends, so it is not named.
        current = Month.of(now.astimezone(UTC))
        missing = tuple(str(month) for month in incomplete if month != current)
        state: SearchState = "searched"
        matches: tuple[Match, ...] = ()
        if _position(board) == _INITIAL_POSITION:
            state = "initial_position"
        elif board.ply() > 2 * chosen.max_move:
            state = "out_of_range"
        else:
            matches = self._matches(board, color, chosen.max_move, now, since, exclude)
        return SearchResult(
            state=state,
            days=chosen.days,
            max_move=chosen.max_move,
            missing_months=missing,
            record=record(match.game for match in matches),
            games=matches,
        )

    def _matches(
        self,
        board: chess.Board,
        color: Color,
        max_move: int,
        now: datetime,
        since: datetime,
        exclude: str | None,
    ) -> tuple[Match, ...]:
        """The matches of the position of `board` in the games that ended from `since`
        to `now` and up to Black's move `max_move`, newest first.
        """
        position = _position(board)
        # Every game that any range reaches, so that a later search with another colour
        # or more days has no positions of these games left to work out.
        reachable = self._games.games(since=now - timedelta(days=MAX_SEARCH_DAYS))
        worked_out = self._positions_of(reachable)
        earliest = since.timestamp()
        return tuple(
            _match(game, positions, ply, board)
            for game, positions in zip(reachable, worked_out, strict=True)
            if game.color == color
            and game.end_time >= earliest
            and game.uuid != exclude
            and (ply := positions.first_plies.get(position)) is not None
            and ply <= 2 * max_move
        )

    def _positions_of(self, games: list[Game]) -> list[_Positions]:
        """The positions of each of `games`, worked out for those not met before."""
        with self._working_out:
            for game in games:
                if game.uuid not in self._positions:
                    self._positions[game.uuid] = _work_out(game)
            return [self._positions[game.uuid] for game in games]


def _work_out(game: Game) -> _Positions:
    played = read_game(game.pgn)
    moves = tuple(move.move for move in played.moves)
    board = chess.Board()
    first_plies: dict[Hashable, int] = {}
    for ply, move in enumerate(moves[:_DEEPEST_PLY], start=1):
        board.push(move)
        first_plies.setdefault(_position(board), ply)
    return _Positions(first_plies, moves, played.complete)


def _match(game: Game, positions: _Positions, ply: int, board: chess.Board) -> Match:
    """The match of `game`, which first reached the position of `board` at `ply`."""
    next_move = None
    if ply < len(positions.moves):
        analysis = game.analysis
        category = None
        if analysis is not None and analysis.state == "ready":
            # The move at index `ply` is the one after that many moves.
            category = analysis.moves[ply].category
        # The position is the game's, so the move reads the same on `board`.
        next_move = NextMove(san=board.san(positions.moves[ply]), category=category)
    return Match(
        game=game,
        ply=ply,
        next_move=next_move,
        ended=positions.complete and ply == len(positions.moves),
    )
