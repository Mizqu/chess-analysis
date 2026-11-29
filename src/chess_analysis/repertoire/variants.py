"""Divide an opening into variants and give each a main line (specification 4.2).

The explorer's games give the variants and their probabilities. The user's own games
add the variants that they took often enough, with main lines that follow what the
opponents played in them (specification 4.13).

Probabilities are fractions, so that sums that are equal tie.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction

import chess

from chess_analysis.config import Opening, RepertoireConfig
from chess_analysis.explorer import OpeningName, PositionStatistics

Statistics = Callable[[chess.Board], PositionStatistics]
# The move that the repertoire plays for the user in a position.
OwnMove = Callable[[chess.Board], chess.Move]


@dataclass(frozen=True)
class Path:
    """A way through the tree from the starting position of the opening."""

    moves: tuple[chess.Move, ...]
    # The product of the shares of the opponent's moves.
    probability: Fraction
    # The key of the variant that the path belongs to.
    key: str
    # The last move is an opponent move too rare to be followed.
    ends_below_thresholds: bool


@dataclass(frozen=True)
class Group:
    """The paths of one variant."""

    key: str
    probability: Fraction
    paths: tuple[Path, ...]


@dataclass(frozen=True)
class PlayedGame:
    """A game of the user in the opening, under the key of the variant that it took."""

    key: str
    # From the initial position.
    moves: tuple[chess.Move, ...]


@dataclass(frozen=True)
class _Names:
    """The opening names met on a path."""

    first_variation: str | None = None
    deepest: str | None = None

    def then(self, opening: OpeningName | None) -> "_Names":
        if opening is None or not opening.name:
            return self
        variation = self.first_variation
        if variation is None and ":" in opening.name:
            variation = opening.name
        return _Names(variation, opening.name)

    def key(self, family: str, first_reply: str | None) -> str:
        """The name up to its first comma; a family alone gets the first reply added."""
        head = (self.first_variation or self.deepest or "").split(",")[0]
        if ":" in head:
            return head
        return " ".join(part for part in (head or family, first_reply) if part)


def opening_family(start: chess.Board, statistics: Statistics, fallback: str) -> str:
    """The family of the opening, from the last named position of its moves."""
    board = start.copy()
    while True:
        opening = statistics(board).opening
        if opening is not None and opening.name:
            return opening.name.split(",")[0].split(":")[0]
        if not board.move_stack:
            return fallback
        board.pop()


def game_variant_key(
    opening: Opening,
    moves: Sequence[chess.Move],
    settings: RepertoireConfig,
    statistics: Statistics,
) -> str:
    """The key of the variant of a game of `opening`, named like a path of the tree.

    `moves` are those of the game from the initial position, and begin with the
    moves of the opening. The positions up to the split move name the game.
    """
    start = opening.position()
    color = chess.WHITE if opening.color == "white" else chess.BLACK
    family = opening_family(start, statistics, opening.name)
    board = start.copy()
    names = _Names()
    first_reply = None
    # False once no game continues from a position: nothing after it adds a name.
    played_on = True
    for move in moves[len(start.move_stack) :]:
        if board.ply() >= 2 * settings.split_move:
            break
        if first_reply is None and board.turn != color:
            first_reply = _numbered(board, board.san(move))
        if played_on:
            position = statistics(board)
            names = names.then(position.opening)
            played_on = bool(position.moves)
            # A move that the explorer does not list has no name.
            entry = next((m for m in position.moves if m.uci == move.uci()), None)
            names = names.then(None if entry is None else entry.opening)
        board.push(move)
    return names.key(family, first_reply)


def tree_paths(
    start: chess.Board,
    color: chess.Color,
    family: str,
    settings: RepertoireConfig,
    statistics: Statistics,
    own_move: OwnMove,
    report: Callable[[Fraction], None],
) -> list[Path]:
    """Every path of the tree up to the split move.

    `color` is the user's. `report` receives, before each position is expanded,
    the probability of the paths already complete.
    """
    paths: list[Path] = []
    complete = Fraction(0)

    def end(moves, probability, names, first_reply, below=False) -> None:
        nonlocal complete
        paths.append(Path(moves, probability, names.key(family, first_reply), below))
        complete += probability

    def walk(board, moves, probability, names, first_reply) -> None:
        if (
            board.ply() >= 2 * settings.split_move
            or probability < Fraction(str(settings.min_path_share))
            or board.is_game_over()
        ):
            end(moves, probability, names, first_reply)
            return
        report(complete)
        position = statistics(board)
        names = names.then(position.opening)
        total = sum(entry.games for entry in position.moves)
        if not total:
            end(moves, probability, names, first_reply)
            return
        if board.turn == color:
            move = own_move(board)
            # A move that the explorer does not list has no name.
            entry = next((m for m in position.moves if m.uci == move.uci()), None)
            child_names = names.then(None if entry is None else entry.opening)
            walk(_after(board, move), (*moves, move), probability, child_names, first_reply)
            return
        for entry in sorted(position.moves, key=lambda entry: entry.uci):
            move = chess.Move.from_uci(entry.uci)
            share = Fraction(entry.games, total)
            reply = first_reply or _numbered(board, entry.san)
            child = (*moves, move), probability * share, names.then(entry.opening), reply
            if entry.games >= settings.min_move_games and share >= Fraction(
                str(settings.min_branch_share)
            ):
                walk(_after(board, move), *child)
            else:
                end(*child, below=True)

    walk(start, (), Fraction(1), _Names(), None)
    return paths


def grouped(paths: list[Path]) -> list[Group]:
    """The variants, most probable first; equally probable ones go by name."""
    members: dict[str, list[Path]] = {}
    for path in paths:
        members.setdefault(path.key, []).append(path)
    groups = [
        Group(key, sum((path.probability for path in found), Fraction(0)), tuple(found))
        for key, found in members.items()
    ]
    return sorted(groups, key=lambda group: (-group.probability, group.key))


def frequent_keys(keys: Iterable[str], min_games: int) -> list[tuple[str, int]]:
    """The keys of at least `min_games` games with their numbers of games.

    `keys` holds the variant key of each game. The keys of the most games come first;
    equally frequent ones go by name.
    """
    counted = [(key, games) for key, games in Counter(keys).items() if games >= min_games]
    return sorted(counted, key=lambda item: (-item[1], item[0]))


def main_line(
    start: chess.Board,
    group: Group,
    color: chess.Color,
    settings: RepertoireConfig,
    statistics: Statistics,
    own_move: OwnMove,
) -> tuple[chess.Move, ...]:
    """The line that stands for the variant, extended towards the target move."""
    followed = [path for path in group.paths if not path.ends_below_thresholds]
    if followed:
        moves = _along_largest_branches(group.paths, followed)
    else:
        moves = min(
            group.paths,
            key=lambda path: (-path.probability, [move.uci() for move in path.moves]),
        ).moves
    board = start.copy(stack=False)
    for move in moves:
        board.push(move)
    return _extended(board, color, settings, statistics, own_move)


def main_line_of_games(
    start: chess.Board,
    games: Sequence[PlayedGame],
    color: chess.Color,
    settings: RepertoireConfig,
    statistics: Statistics,
    own_move: OwnMove,
) -> tuple[chess.Move, ...]:
    """The line of a variant that the user's `games` took, extended towards the target move.

    Up to the split move the opponent plays what was played most often in these games in
    the position of the line, however they reached it. A position in which none of them
    has a move of the opponent ends their part of the line.
    """
    replies = _moves_by_position(games)
    board = start.copy(stack=False)
    while board.ply() < 2 * settings.split_move and not board.is_game_over():
        if board.turn == color:
            board.push(own_move(board))
        elif played := replies.get(board.epd()):
            board.push(min(played, key=lambda move: (-played[move], move.uci())))
        else:
            break
    return _extended(board, color, settings, statistics, own_move)


def _extended(
    board: chess.Board,
    color: chess.Color,
    settings: RepertoireConfig,
    statistics: Statistics,
    own_move: OwnMove,
) -> tuple[chess.Move, ...]:
    """Play on from `board` towards the target move while the explorer has enough games.

    Changes `board` and returns all of its moves.
    """
    while board.ply() < 2 * settings.target_move and not board.is_game_over():
        position = statistics(board)
        if position.games < settings.min_position_games or not position.moves:
            break
        if board.turn == color:
            board.push(own_move(board))
        else:
            common = min(position.moves, key=lambda entry: (-entry.games, entry.uci))
            board.push_uci(common.uci)
    return tuple(board.move_stack)


def _moves_by_position(games: Sequence[PlayedGame]) -> dict[str, Counter[chess.Move]]:
    """How often each move was played in each position (EPD) of the games."""
    played: dict[str, Counter[chess.Move]] = {}
    for game in games:
        board = chess.Board()
        for move in game.moves:
            played.setdefault(board.epd(), Counter())[move] += 1
            board.push(move)
    return played


def _along_largest_branches(
    paths: tuple[Path, ...], followed: list[Path]
) -> tuple[chess.Move, ...]:
    """Follow `followed`, taking each time the move that most of the variant goes through."""
    line: tuple[chess.Move, ...] = ()

    def through(move: chess.Move) -> Fraction:
        prefix = (*line, move)
        return sum(
            (path.probability for path in paths if path.moves[: len(prefix)] == prefix),
            Fraction(0),
        )

    # The user's positions offer one move only.
    while choices := {
        path.moves[len(line)]
        for path in followed
        if len(path.moves) > len(line) and path.moves[: len(line)] == line
    }:
        line = (*line, min(choices, key=lambda move: (-through(move), move.uci())))
    return line


def _after(board: chess.Board, move: chess.Move) -> chess.Board:
    child = board.copy()
    child.push(move)
    return child


def _numbered(board: chess.Board, san: str) -> str:
    """The move with its number, as in `2.Nf3` and `1...e5`."""
    dots = "." if board.turn == chess.WHITE else "..."
    return f"{board.fullmove_number}{dots}{san}"
