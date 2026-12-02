"""Decode the move list that chess.com sends for a game on its game page.

Each move takes two characters of a fixed alphabet. The first is the square that the
piece leaves, the second the square it goes to; a second character past the squares
is a promotion that also gives the target square (finished game import
specification 4.2, point 6). A castling is the move of the king by two squares.
"""

import chess

# The index of a character is its code. Squares are 0-63 with a1 = 0, column first.
_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!?{~}(^)[_]@#$"
_SQUARES = 64
_PROMOTION_PIECES = (chess.QUEEN, chess.KNIGHT, chess.ROOK, chess.BISHOP)
# Each promotion piece has three codes: capture to the left, straight on, to the right.
_CODES_PER_PIECE = 3
_ROWS_OF_BLACK_PAWNS = 16
_ROW = 8


class UnreadableMoves(ValueError):
    """The move list is not a legal game from the initial position."""


def decode_move_list(move_list: str) -> list[chess.Move]:
    """The moves of a game that starts from the initial position.

    Raises `UnreadableMoves` for an odd length, a character that is not in the
    alphabet, or a move that is not legal. The message repeats no part of the input.
    """
    if len(move_list) % 2:
        raise UnreadableMoves("zapis ruchów ma nieparzystą długość")
    board = chess.Board()
    moves = []
    for at in range(0, len(move_list), 2):
        first = _ALPHABET.find(move_list[at])
        second = _ALPHABET.find(move_list[at + 1])
        if not 0 <= first < _SQUARES or second < 0:
            raise UnreadableMoves("zapis ruchów ma nieznany znak albo pole")
        promotion = None
        if second >= _SQUARES:
            piece, side = divmod(second - _SQUARES, _CODES_PER_PIECE)
            if piece >= len(_PROMOTION_PIECES):
                raise UnreadableMoves("zapis ruchów ma nieznany znak albo pole")
            promotion = _PROMOTION_PIECES[piece]
            forward = -_ROW if first < _ROWS_OF_BLACK_PAWNS else _ROW
            second = first + forward + side - 1
            if not 0 <= second < _SQUARES:
                raise UnreadableMoves("zapis ruchów ma nieznane pole")
        move = chess.Move(first, second, promotion)
        if move not in board.legal_moves:
            raise UnreadableMoves("zapis ruchów ma nielegalny ruch")
        board.push(move)
        moves.append(move)
    return moves
