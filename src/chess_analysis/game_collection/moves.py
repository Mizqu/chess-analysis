"""Read the moves of a game from its PGN."""

import io

import chess
import chess.pgn


class _MainLine(chess.pgn.BaseVisitor[tuple[chess.Move, ...]]):
    def begin_game(self) -> None:
        self._moves: list[chess.Move] = []

    def begin_variation(self) -> chess.pgn.SkipType:
        return chess.pgn.SKIP

    def visit_move(self, board: chess.Board, move: chess.Move) -> None:
        self._moves.append(move)

    def handle_error(self, error: Exception) -> None:
        # The moves before the unreadable one stand. python-chess would log the error
        # with the headers of the game, which name the players.
        pass

    def result(self) -> tuple[chess.Move, ...]:
        return tuple(self._moves)


def main_line_moves(pgn: str) -> tuple[chess.Move, ...]:
    """The moves played in a game, from its starting position, up to any unreadable one."""
    return chess.pgn.read_game(io.StringIO(pgn), Visitor=_MainLine) or ()
