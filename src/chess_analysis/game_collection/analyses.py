"""What the analysis of a game found, as it is stored with the game."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.move_classification import CATEGORIES_VERSION, Category

# Of a game that has no stored result: waiting for the analysis, or in it now.
PendingState = Literal["queued", "running"]
# How the analysis of a game ended; "skipped": the game is too short to be analysed.
FinishedState = Literal["ready", "failed", "skipped"]
AnalysisState = PendingState | FinishedState


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class PositionEvaluation(_Record):
    """The engine's judgement of one position of a game.

    From White's point of view: `cp` in centipawns or `mate`, the moves to mate,
    negative when Black mates. All fields are null where the game ends by mate or
    stalemate.
    """

    cp: int | None
    mate: int | None
    # The engine's best move, in UCI.
    best: str | None


class AnalysedMove(_Record):
    # In UCI.
    uci: str
    category: Category
    # What the move gives up in expected result (0 to 1).
    loss: float
    # The seconds on the mover's clock after the move; null when the game has none.
    clock: float | None


class GameAnalysis(_Record):
    state: FinishedState
    # Of the engine; null unless the state is "ready".
    depth: int | None = None
    # The version of the rules that gave the categories of the moves. An analysis
    # stored without one was made by the first rules.
    categories_version: int = 1
    # The moves of the game in order; empty unless the state is "ready".
    moves: tuple[AnalysedMove, ...] = ()
    # One more than the moves: from the initial position to the last one.
    positions: tuple[PositionEvaluation, ...] = ()
    # Some move was judged without knowing whether it is a book move.
    book_unknown: bool = False
    # Why the analysis failed, written for the user.
    problem: str | None = None

    @property
    def of_earlier_rules(self) -> bool:
        """Whether the rules that gave its categories have changed since. An analysis
        without categories, which is not ready, is of no rules.
        """
        return self.state == "ready" and self.categories_version < CATEGORIES_VERSION

    def shallower_than(self, depth: int) -> bool:
        """Whether the engine searched less deeply than `depth`. An analysis that is
        not ready has no depth.
        """
        return self.state == "ready" and self.depth < depth


class ErrorCounts(_Record):
    """How many of the user's moves fell into each of the categories of an error."""

    miss: int
    mistake: int
    blunder: int
