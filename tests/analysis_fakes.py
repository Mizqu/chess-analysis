"""Stand-ins for the engine and the explorer that the analysis of games asks."""

import chess
from repertoire_fakes import Engine, Explorer

from chess_analysis.explorer import ExplorerOffline, PositionStatistics


class GameEngine(Engine):
    """Scores moves as a test says; each line is the one move that it scores."""

    def __init__(self) -> None:
        super().__init__()
        # What the engine and the explorer were asked for, in order.
        self.asked: list[str] = []
        self.deferrable: list[bool] = []

    def analyse(self, board, depth, lines, abandonment=None, *, deferrable=False):
        if abandonment is not None:
            abandonment.check()
        self.asked.append("analysis")
        self.deferrable.append(deferrable)
        return super().analyse(board, depth, lines)

    def wait_while_holding_back(self, abandonment) -> None:
        abandonment.check()
        self.asked.append("wait")

    def _variation(self, board: chess.Board, first: chess.Move) -> tuple[chess.Move, ...]:
        return (first,)


class BothDatabases(Explorer):
    """The player games, and in `masters` the master games."""

    def __init__(self, asked: list[str] | None = None) -> None:
        super().__init__()
        self.masters = Explorer()
        self.offline = False
        self._asked = [] if asked is None else asked

    def statistics(self, board, *, refresh: bool = False) -> PositionStatistics:
        self._answerable("players")
        return super().statistics(board, refresh=refresh)

    def master_statistics(self, board) -> PositionStatistics:
        self._answerable("masters")
        return self.masters.statistics(board)

    def _answerable(self, database: str) -> None:
        self._asked.append(database)
        if self.offline:
            raise ExplorerOffline("Brak połączenia z explorerem Lichess.")
