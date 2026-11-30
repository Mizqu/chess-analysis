"""Build the repertoire of an opening from explorer statistics and engine analyses."""

import hashlib
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from typing import Literal

import chess
from pydantic import BaseModel, ConfigDict

from chess_analysis.config import Opening, RepertoireConfig
from chess_analysis.engine import Engine
from chess_analysis.explorer import Explorer, PositionStatistics
from chess_analysis.notation import line_moves, named_move
from chess_analysis.repertoire.mistakes import find_mistakes
from chess_analysis.repertoire.model import (
    AssessedChoice,
    CandidateMove,
    Mistake,
    OwnPosition,
    Repertoire,
    Variant,
    without_history,
)
from chess_analysis.repertoire.own_move import (
    Recommendation,
    judged_loss,
    loss_of,
    recommend,
)
from chess_analysis.repertoire.variants import (
    Group,
    PlayedGame,
    frequent_keys,
    grouped,
    main_line,
    main_line_of_games,
    opening_family,
    tree_paths,
)


class BuildProgress(BaseModel):
    """How far a build is.

    The stages follow each other: `tree` counts percent of the games divided into
    variants, `lines` and `mistakes` count finished variants.
    """

    model_config = ConfigDict(frozen=True)

    stage: Literal["tree", "lines", "mistakes"]
    done: int
    total: int


@dataclass(frozen=True)
class _PlannedVariant:
    key: str
    # Of the explorer's games.
    share: Fraction
    from_own_games: bool
    # Asks the explorer and the engine, so it runs when the line's turn comes.
    main_line: Callable[[], tuple[chess.Move, ...]]


@dataclass(frozen=True)
class _MainLine:
    variant: _PlannedVariant
    moves: tuple[chess.Move, ...]
    # One more than the moves: from the starting position to the target position.
    positions: list[chess.Board]
    own_positions: tuple[OwnPosition, ...]
    mistakes: Future[tuple[Mistake, ...]]


class _Decisions:
    """What one build learns about positions, each asked about once."""

    def __init__(
        self,
        settings: RepertoireConfig,
        depth: int,
        explorer: Explorer,
        engine: Engine,
        choices: Mapping[str, str],
        refresh: bool,
    ) -> None:
        self._settings = settings
        self._depth = depth
        self._explorer = explorer
        self._engine = engine
        self._choices = choices
        self._refresh = refresh
        self._statistics: dict[str, PositionStatistics] = {}
        self._recommendations: dict[str, Recommendation] = {}
        # By position, the losses of the choices that the main lines show.
        self._chosen_losses: dict[str, float] = {}

    def statistics(self, board: chess.Board) -> PositionStatistics:
        position = board.epd()
        if position not in self._statistics:
            self._statistics[position] = self._explorer.statistics(board, refresh=self._refresh)
        return self._statistics[position]

    def own_move(self, board: chess.Board) -> chess.Move:
        """The user's choice for the position, or else the recommended move."""
        # A chosen position needs no analysis to continue the tree.
        return self._choice(board) or self._recommendation(board).move

    def own_position(self, ply: int, board: chess.Board) -> OwnPosition:
        recommendation = self._recommendation(board)
        chosen = self._choice(board)
        loss = loss_of(
            without_history(board),
            chosen or recommendation.move,
            recommendation,
            self._engine,
            self._depth,
        )
        if chosen is not None:
            self._chosen_losses[board.epd()] = loss
        return OwnPosition(
            ply=ply,
            recommended=named_move(board, recommendation.move),
            out_of_practice=recommendation.out_of_practice,
            chosen=None if chosen is None else named_move(board, chosen),
            loss=loss,
            warning=chosen is not None and self._loses_too_much(loss),
            candidates=tuple(
                CandidateMove(uci=move.uci(), san=board.san(move), loss=lost)
                for move, lost in recommendation.candidates
            ),
        )

    def assessed_choices(self) -> tuple[AssessedChoice, ...]:
        """Every choice with its loss, also one that no main line passes through.

        Asked for after the last own position, so that a choice on a main line
        loses the same in both places.
        """
        return tuple(self._assessed(position, uci) for position, uci in self._choices.items())

    def _assessed(self, position: str, uci: str) -> AssessedChoice:
        loss = self._chosen_losses.get(position)
        if loss is None:
            # The engine alone judges it: the explorer is not asked about the position.
            board = chess.Board(f"{position} 0 1")
            loss = judged_loss(board, board.parse_uci(uci), self._engine, self._depth)
        return AssessedChoice(
            position=position, move=uci, loss=loss, warning=self._loses_too_much(loss)
        )

    def _loses_too_much(self, loss: float) -> bool:
        return loss > self._settings.max_own_move_loss

    def _choice(self, board: chess.Board) -> chess.Move | None:
        uci = self._choices.get(board.epd())
        return None if uci is None else board.parse_uci(uci)

    def _recommendation(self, board: chess.Board) -> Recommendation:
        position = board.epd()
        if position not in self._recommendations:
            self._recommendations[position] = recommend(
                without_history(board),
                self.statistics(board),
                self._engine,
                self._depth,
                self._settings,
            )
        return self._recommendations[position]


def _planned_variants(
    groups: list[Group],
    own_games: Sequence[PlayedGame],
    min_own_games: int,
    start: chess.Board,
    color: chess.Color,
    settings: RepertoireConfig,
    known: _Decisions,
) -> list[_PlannedVariant]:
    """The variants selected from the explorer, then those that the user's games add.

    `groups` are all variants of the explorer's tree, most probable first.
    """
    line_arguments = (color, settings, known.statistics, known.own_move)
    planned = [
        _PlannedVariant(
            group.key, group.probability, False, partial(main_line, start, group, *line_arguments)
        )
        for group in groups[: settings.variant_count]
    ]
    selected = {variant.key for variant in planned}
    # A key that the tree does not hold has no share of the explorer's games.
    shares = {group.key: group.probability for group in groups}
    for key, _ in frequent_keys((game.key for game in own_games), min_own_games):
        if key in selected:
            continue
        taken = [game for game in own_games if game.key == key]
        planned.append(
            _PlannedVariant(
                key,
                shares.get(key, Fraction(0)),
                True,
                partial(main_line_of_games, start, taken, *line_arguments),
            )
        )
    return planned


def build_repertoire(
    opening: Opening,
    settings: RepertoireConfig,
    *,
    depth: int,
    explorer: Explorer,
    engine: Engine,
    choices: Mapping[str, str],
    own_games: Sequence[PlayedGame],
    min_own_games: int,
    refresh: bool,
    report: Callable[[BuildProgress], None],
) -> Repertoire:
    """Build the variants of `opening`, analysing at `depth`.

    `choices` maps a position (the first four FEN fields) to the user's move in
    UCI. `own_games` are the user's games of this opening: every variant that at
    least `min_own_games` of them took joins those selected from the explorer.
    `refresh` asks the explorer again for positions it has cached. The same
    arguments and the same cached data give the same repertoire, whatever the order
    of the games. Raises `ExplorerError` and `EngineError`.
    """
    color = chess.WHITE if opening.color == "white" else chess.BLACK
    start = opening.position()
    known = _Decisions(settings, depth, explorer, engine, choices, refresh)

    def report_tree(complete: Fraction) -> None:
        report(BuildProgress(stage="tree", done=int(complete * 100), total=100))

    report_tree(Fraction(0))
    family = opening_family(start, known.statistics, opening.name)
    paths = tree_paths(
        start, color, family, settings, known.statistics, known.own_move, report_tree
    )
    report_tree(Fraction(1))
    planned = _planned_variants(
        grouped(paths),
        own_games,
        min_own_games,
        start,
        color,
        settings,
        known,
    )

    variants = []
    abandoned = threading.Event()
    # The mistakes of a line are analysed while the next lines wait for the explorer.
    with ThreadPoolExecutor(max_workers=1) as background:
        try:
            lines: list[_MainLine] = []
            for count, variant in enumerate(planned):
                report(BuildProgress(stage="lines", done=count, total=len(planned)))
                moves = variant.main_line()
                positions = [start]
                for move in moves:
                    positions.append(positions[-1].copy())
                    positions[-1].push(move)
                own = tuple(
                    known.own_position(ply, board)
                    for ply, board in enumerate(positions)
                    if board.turn == color and not board.is_game_over()
                )
                # Asked for here, so that only this thread talks to the explorer.
                for board in positions:
                    if board.turn != color and not board.is_game_over():
                        known.statistics(board)
                mistakes = background.submit(
                    find_mistakes,
                    positions,
                    color,
                    settings,
                    known.statistics,
                    engine,
                    depth,
                    abandoned,
                )
                lines.append(_MainLine(variant, moves, positions, own, mistakes))
            report(BuildProgress(stage="lines", done=len(planned), total=len(planned)))
            assessed_choices = known.assessed_choices()

            for count, line in enumerate(lines):
                report(BuildProgress(stage="mistakes", done=count, total=len(lines)))
                variants.append(
                    Variant(
                        id=hashlib.sha256(line.variant.key.encode("utf-8")).hexdigest()[:12],
                        name=line.variant.key,
                        share=float(line.variant.share),
                        from_own_games=line.variant.from_own_games,
                        low_data=line.positions[-1].ply() // 2 < settings.min_move,
                        moves=line_moves(start, line.moves),
                        own_positions=line.own_positions,
                        mistakes=line.mistakes.result(),
                    )
                )
            report(BuildProgress(stage="mistakes", done=len(lines), total=len(lines)))
        except BaseException:
            # A failed build leaves no analyses running behind it.
            abandoned.set()
            raise

    return Repertoire(
        opening_id=opening.id,
        color=opening.color,
        opening_moves=line_moves(start.root(), start.move_stack),
        start_fen=start.fen(),
        requested_variants=settings.variant_count,
        coverage=float(sum((variant.share for variant in planned), Fraction(0))),
        variants=tuple(variants),
        assessed_choices=assessed_choices,
    )
