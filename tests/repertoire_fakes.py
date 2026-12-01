"""A stand-in explorer and engine, filled by each test with a small tree of positions.

Positions are addressed by the SAN moves that reach them from the initial position,
and shared between move orders, as in the real explorer and engine.
"""

import contextlib
import threading
import time
from collections.abc import Iterator, Sequence

import chess
import httpx
from chess.engine import Cp, Mate, PovScore

from chess_analysis.config import Opening, RepertoireConfig
from chess_analysis.engine import Abandonment, Analysis, Line
from chess_analysis.explorer import MoveStatistics, OpeningName, PositionStatistics
from chess_analysis.repertoire.building import build_repertoire
from chess_analysis.repertoire.variants import PlayedGame

ENGLISH = Opening(id="english", name="Partia angielska", moves=["c4"], color="white")
CARO_KANN = Opening(id="caro-kann", name="Obrona Caro-Kann", moves=["e4", "c6"], color="black")

# A few plies of tree and line, so that a test describes only the positions it is about.
SETTINGS = {
    "variant_count": 5,
    "split_move": 2,
    "min_move": 1,
    "target_move": 2,
    "min_branch_share": 0.05,
    "min_path_share": 0.01,
    "min_own_move_share": 0.05,
    "max_own_move_loss": 0.03,
    "min_mistake_share": 0.03,
    "opponent_mistake_loss": 0.05,
    "min_move_games": 100,
    "min_position_games": 50,
}


def board_after(line: str) -> chess.Board:
    board = chess.Board()
    for san in line.split():
        board.push_san(san)
    return board


class Explorer:
    """Statistics of the positions that a test describes; every other one has no games."""

    def __init__(self) -> None:
        self._moves: dict[str, dict[chess.Move, tuple[int, int, int]]] = {}
        self._names: dict[str, str] = {}
        # (position, refresh) of every request, in order.
        self.requests: list[tuple[str, bool]] = []

    def add(self, line: str, **moves: int | tuple[int, int, int]) -> None:
        """Describe the moves played after `line`: games, or (white wins, draws, black wins).

        A move is given by its SAN; `O_O` stands for `O-O`.
        """
        board = board_after(line)
        described = {}
        for san, games in moves.items():
            counts = (0, games, 0) if isinstance(games, int) else games
            described[board.parse_san(san.replace("_", "-"))] = counts
        self._moves[board.epd()] = described

    def name(self, line: str, name: str) -> None:
        self._names[board_after(line).epd()] = name

    def _opening(self, board: chess.Board) -> OpeningName | None:
        name = self._names.get(board.epd())
        return None if name is None else OpeningName(eco="A00", name=name)

    def statistics(self, board: chess.Board, *, refresh: bool = False) -> PositionStatistics:
        self.requests.append((board.epd(), refresh))
        moves = []
        for move, (white, draws, black) in self._moves.get(board.epd(), {}).items():
            child = board.copy()
            child.push(move)
            moves.append(
                MoveStatistics(
                    uci=move.uci(),
                    san=board.san(move),
                    white=white,
                    draws=draws,
                    black=black,
                    opening=self._opening(child),
                )
            )
        moves.sort(key=lambda entry: -(entry.white + entry.draws + entry.black))
        return PositionStatistics(
            white=sum(move.white for move in moves),
            draws=sum(move.draws for move in moves),
            black=sum(move.black for move in moves),
            opening=self._opening(board),
            moves=tuple(moves),
        )

    def requested(self, line: str) -> int:
        position = board_after(line).epd()
        return sum(1 for requested, _ in self.requests if requested == position)


class Lichess:
    """Answers the application's explorer from the positions of a stand-in explorer."""

    def __init__(self) -> None:
        self.explorer = Explorer()
        self.explorer.name("c4", "English Opening")
        self.explorer.name("c4 e5", "English Opening: King's English Variation")
        self.explorer.name("c4 c5", "English Opening: Symmetrical Variation")
        self.explorer.add("c4", e5=600, c5=400)
        self.explorer.add("c4 e5", Nc3=(600, 0, 400), g3=(700, 0, 300))
        self.explorer.add("c4 c5", Nc3=1000)
        self.requests: list[httpx.Request] = []
        self.status = 200
        # Cleared by a test that wants the answers to wait.
        self.open = threading.Event()
        self.open.set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert self.open.wait(timeout=10)
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        found = self.explorer.statistics(chess.Board(request.url.params["fen"]))
        return httpx.Response(200, json=found.model_dump(mode="json"))


class Engine:
    """Scores moves as a test says, from the mover's point of view; every other move is level."""

    # How many analyses of one game the engine takes at once.
    processes = 1

    def __init__(self) -> None:
        self._scores: dict[tuple[str, chess.Move], chess.engine.Score] = {}
        # (position, depth, number of lines) of every analysis, in order.
        self.analyses: list[tuple[str, int, int]] = []
        # How many blocks hold deferrable analyses back now.
        self.holding_back = 0

    def close(self) -> None:
        pass

    @contextlib.contextmanager
    def holding_back_deferrable(self) -> Iterator[None]:
        self.holding_back += 1
        try:
            yield
        finally:
            self.holding_back -= 1

    def rate(self, line: str, **moves: int | chess.engine.Score) -> None:
        """Score moves after `line`: centipawns, or a `Cp` or `Mate` score."""
        board = board_after(line)
        for san, score in moves.items():
            move = board.parse_san(san.replace("_", "-"))
            self._scores[board.epd(), move] = Cp(score) if isinstance(score, int) else score

    def wait_while_holding_back(self, abandonment: Abandonment) -> None:
        while self.holding_back:
            abandonment.check()
            time.sleep(0.01)

    def analyse(
        self,
        board: chess.Board,
        depth: int,
        lines: int,
        abandonment: Abandonment | None = None,
        *,
        deferrable: bool = False,
    ) -> Analysis:
        if deferrable:
            self.wait_while_holding_back(abandonment or Abandonment())
        return self._answer(board, depth, self._ranked(board)[:lines])

    def evaluate_moves(self, board: chess.Board, depth: int, moves) -> Analysis:
        ranked = self._ranked(board)
        wanted = set(moves) | set(ranked[:1])
        return self._answer(board, depth, [move for move in ranked if move in wanted])

    def _score(self, board: chess.Board, move: chess.Move) -> chess.engine.Score:
        return self._scores.get((board.epd(), move), Cp(0))

    def _ranked(self, board: chess.Board) -> list[chess.Move]:
        by_name = sorted(board.legal_moves, key=chess.Move.uci)
        return sorted(by_name, key=lambda move: self._score(board, move), reverse=True)

    def _answer(self, board: chess.Board, depth: int, moves: list[chess.Move]) -> Analysis:
        self.analyses.append((board.epd(), depth, len(moves)))
        lines = []
        for move in moves:
            score = PovScore(PovScore(self._score(board, move), board.turn).white(), chess.WHITE)
            lines.append(Line(score, self._variation(board, move)))
        return Analysis(tuple(lines))

    def _variation(self, board: chess.Board, first: chess.Move) -> tuple[chess.Move, ...]:
        """Eight plies: `first`, then the best move of every following position."""
        board = board.copy(stack=False)
        moves = [first]
        board.push(first)
        while len(moves) < 8 and (ranked := self._ranked(board)):
            moves.append(ranked[0])
            board.push(ranked[0])
        return tuple(moves)


def build(
    explorer: Explorer,
    engine: Engine,
    opening: Opening = ENGLISH,
    *,
    choices: dict[str, str] | None = None,
    own_games: Sequence[PlayedGame] = (),
    min_own_games: int = 3,
    refresh: bool = False,
    report=lambda progress: None,
    **changes,
):
    """Build a repertoire from the stand-ins with `SETTINGS`, changed by `changes`."""
    return build_repertoire(
        opening,
        RepertoireConfig(**(SETTINGS | changes)),
        depth=20,
        explorer=explorer,
        engine=engine,
        choices=choices or {},
        own_games=own_games,
        min_own_games=min_own_games,
        refresh=refresh,
        report=report,
    )


def line_text(variant) -> str:
    """The main line of a variant as SAN moves."""
    return " ".join(move.san for move in variant.moves)
