"""Import one finished game from the data of its chess.com page (finished game import
specification 4.2).

The game is made into a record of the shape that a monthly archive has and stored the
way the archive's games are. Nothing is stored for a game that is not finished, that
is not the user's, or whose moves cannot be read. The data of the page are neither kept
nor logged: they name the players.
"""

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

import chess
from pydantic import BaseModel, ConfigDict, Field

from chess_analysis.chess_com import (
    ChessCom,
    ChessComGameNotFound,
    ChessComUnexpectedShape,
)
from chess_analysis.chess_com_move_list import UnreadableMoves, decode_move_list
from chess_analysis.data_documents import describe_problem
from chess_analysis.game_collection.games import (
    STANDARD_RULES,
    select_games,
    starts_from_the_initial_position,
)
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import Synchronization

# The number of a game on chess.com, as a part of a pattern.
GAME_NUMBER = r"[1-9][0-9]{0,19}"
# The pages that chess.com shows for a finished game on the site; the number is in one
# of two groups (specification 5.1).
_ADDRESS = re.compile(
    r"https://www\.chess\.com/"
    rf"(?:(?:game/live|live/game|game)/({GAME_NUMBER})"
    rf"|analysis/game/live/({GAME_NUMBER})(?:/(?:review|analysis))?)"
    r"/?(?:[?#]\S*)?"
)
_CANONICAL_URL = "https://www.chess.com/game/live/{number}"
_STANDARD_TYPE_NAME = "Standard Chess"
_MILLISECONDS = 1000
# chess.com's clock is in tenths of a second.
_TENTHS_PER_SECOND = 10
_SECONDS_PER_MINUTE = 60
# A game lasts its base time plus this many increments (chess.com's rule for the class).
_INCREMENTS_PER_GAME = 40
_BULLET_BELOW_SECONDS = 180
_BLITZ_BELOW_SECONDS = 600
_WON = "win"
# The `gameEndReason` that chess.com gives. Another reason is not read.
_END_REASONS = frozenset(
    {
        "resigned",
        "checkmated",
        "timeout",
        "abandoned",
        "agreed",
        "repetition",
        "stalemate",
        "insufficient",
        "50move",
        "timevsinsufficient",
        "doubleforfeit",
    }
)
# What the archive says for the reasons whose code differs.
_ARCHIVE_CODE = {"doubleforfeit": "aborted"}
_PGN_RESULT = {"white": "1-0", "black": "0-1", None: "1/2-1/2"}

_NOT_AN_ADDRESS = "To nie jest adres partii na żywo z chess.com"
_ONLY_STANDARD = "Zbiór przyjmuje tylko standardowe szachy od zwykłej pozycji"
_NOT_FINISHED = "Partia jeszcze trwa. Wyślij ją po zakończeniu."
_UNREADABLE_MOVES = "Nie udało się odczytać ruchów partii z chess.com"
_UNEXPECTED_SHAPE = "Odpowiedź chess.com o stronie partii ma nieoczekiwany kształt."
_HTTP_UNPROCESSABLE = 422
_HTTP_CONFLICT = 409

_log = logging.getLogger(__name__)


class GameRefused(Exception):
    """The game is not imported for a reason of the request; the message is for the user."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class GameStillOn(GameRefused):
    """The game is not over yet."""


@dataclass(frozen=True)
class Imported:
    uuid: str
    # False when the collection had the game.
    added: bool


def game_number(address: str) -> int | None:
    """The number of the game that `address` is a page of; None when it is none."""
    found = _ADDRESS.fullmatch(address)
    return None if found is None else int(found.group(1) or found.group(2))


def canonical_url(number: int) -> str:
    """The `url` of a game in the collection, as the archive writes it."""
    return _CANONICAL_URL.format(number=number)


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class _TimeControl(_Record):
    baseMs: int
    incrementMs: int = 0


class _Headers(_Record):
    Event: str
    Site: str
    Date: str
    White: Annotated[str, Field(min_length=1)]
    Black: Annotated[str, Field(min_length=1)]
    WhiteElo: int
    BlackElo: int
    TimeControl: str
    Termination: str


class GamePage(_Record):
    """The `game` object of a page's response, as far as it is read."""

    id: int
    uuid: Annotated[str, Field(min_length=1)]
    isRated: bool
    type: str
    typeName: str
    initialSetup: str
    moveList: str
    moveTimestamps: str
    plyCount: Annotated[int, Field(ge=0)]
    endTime: Annotated[int, Field(ge=0, lt=2**32)]
    timeControl: _TimeControl
    gameEndReason: str
    colorOfWinner: Literal["white", "black"] | None = None
    pgnHeaders: _Headers


def read_page(page: dict) -> GamePage:
    """The data of a game's page, when the game is standard chess from the usual position.

    Raises `GameRefused` for another game, and `ChessComUnexpectedShape` for data that
    cannot be read. The messages name no player.
    """
    # Looked at first: a variant need not have the shape of a standard game.
    kind, name, setup = page.get("type"), page.get("typeName"), page.get("initialSetup")
    try:
        if isinstance(kind, str) and (kind, name) != (STANDARD_RULES, _STANDARD_TYPE_NAME):
            raise GameRefused(_HTTP_UNPROCESSABLE, _ONLY_STANDARD)
        if isinstance(setup, str) and not starts_from_the_initial_position(setup):
            raise GameRefused(_HTTP_UNPROCESSABLE, _ONLY_STANDARD)
        return GamePage.model_validate(page)
    except ValueError as error:
        # A validation error is one too. `describe_problem` gives no value of the data.
        _log.warning(
            "Strona partii chess.com ma nieoczekiwany kształt: %s", describe_problem(error)
        )
        raise ChessComUnexpectedShape(_UNEXPECTED_SHAPE) from None


def archive_record(game: GamePage) -> dict:
    """The record that a monthly archive has for the game.

    Raises `ChessComUnexpectedShape` for moves, clocks or a result that cannot be read.
    """
    headers = game.pgnHeaders
    try:
        white, black = _result_codes(game)
        base, increment = _whole_seconds(game.timeControl)
        pgn = _pgn(game)
    except (UnreadableMoves, ValueError) as error:
        _log.warning("Nie odczytano ruchów partii %s: %s", game.uuid, error)
        raise ChessComUnexpectedShape(_UNREADABLE_MOVES) from None
    return {
        "uuid": game.uuid,
        "url": canonical_url(game.id),
        "end_time": game.endTime,
        "time_class": _time_class(base, increment),
        "time_control": f"{base}+{increment}" if increment else str(base),
        "rated": game.isRated,
        "rules": STANDARD_RULES,
        "initial_setup": chess.STARTING_FEN,
        "white": {"username": headers.White, "rating": headers.WhiteElo, "result": white},
        "black": {"username": headers.Black, "rating": headers.BlackElo, "result": black},
        "pgn": pgn,
    }


def _whole_seconds(control: _TimeControl) -> tuple[int, int]:
    """The base and the increment in seconds; `ValueError` for a fraction of a second."""
    if control.baseMs % _MILLISECONDS or control.incrementMs % _MILLISECONDS:
        raise ValueError("czas partii w ułamkach sekundy")
    return control.baseMs // _MILLISECONDS, control.incrementMs // _MILLISECONDS


def _time_class(base: int, increment: int) -> str:
    duration = base + _INCREMENTS_PER_GAME * increment
    if duration < _BULLET_BELOW_SECONDS:
        return "bullet"
    return "blitz" if duration < _BLITZ_BELOW_SECONDS else "rapid"


def _result_codes(game: GamePage) -> tuple[str, str]:
    """The codes of the white and of the black player, as the archive gives them."""
    if game.gameEndReason not in _END_REASONS:
        raise ValueError("nieznany gameEndReason")
    code = _ARCHIVE_CODE.get(game.gameEndReason, game.gameEndReason)
    if game.gameEndReason == "doubleforfeit" or game.colorOfWinner is None:
        return code, code
    return (_WON, code) if game.colorOfWinner == "white" else (code, _WON)


def _pgn(game: GamePage) -> str:
    """The record of the game with its moves and the clocks after them."""
    moves = decode_move_list(game.moveList)
    if len(moves) != game.plyCount:
        raise ValueError("liczba ruchów różni się od plyCount")
    clocks = game.moveTimestamps.split(",")
    # One entry is more than the plies: the clock of the player on the move at the end.
    if len(clocks) < len(moves) or not all(_is_tenths(clock) for clock in clocks):
        raise ValueError("zegary nie pasują do ruchów")
    headers = game.pgnHeaders
    result = _PGN_RESULT[game.colorOfWinner]
    tags = (
        ("Event", headers.Event),
        ("Site", headers.Site),
        ("Date", headers.Date),
        ("Round", "-"),
        ("White", headers.White),
        ("Black", headers.Black),
        ("Result", result),
        ("WhiteElo", str(headers.WhiteElo)),
        ("BlackElo", str(headers.BlackElo)),
        ("TimeControl", headers.TimeControl),
        ("Termination", headers.Termination),
        ("Link", canonical_url(game.id)),
    )
    board = chess.Board()
    played = []
    for ply, (move, tenths) in enumerate(zip(moves, clocks, strict=False)):
        number = f"{ply // 2 + 1}." if ply % 2 == 0 else f"{ply // 2 + 1}..."
        played.append(f"{number} {board.san(move)} {{[%clk {_clock(int(tenths))}]}}")
        board.push(move)
    lines = [f'[{name} "{_escaped(value)}"]' for name, value in tags]
    return "\n".join([*lines, "", " ".join([*played, result]), ""])


def _escaped(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _is_tenths(text: str) -> bool:
    return text.isascii() and text.isdecimal()


def _clock(tenths: int) -> str:
    """`h:mm:ss.d` as chess.com writes it, without the tenth when it is 0."""
    seconds, tenth = divmod(tenths, _TENTHS_PER_SECOND)
    minutes, seconds = divmod(seconds, _SECONDS_PER_MINUTE)
    hours, minutes = divmod(minutes, _SECONDS_PER_MINUTE)
    return f"{hours}:{minutes:02}:{seconds:02}" + (f".{tenth}" if tenth else "")


class GamePageImport:
    """Imports one game at a time. Safe to share between threads.

    `analyse_first` is called with the `uuid` of a game that was stored, before its
    analysis is woken. `game_over` is called with the number of a game whose import
    ended, also in a failure, unless the answer was that the game is still on.
    """

    def __init__(
        self,
        username: str,
        client: ChessCom,
        store: GameStore,
        synchronization: Synchronization,
        *,
        analyse_first: Callable[[str], None],
        game_over: Callable[[int], None],
    ) -> None:
        self._username = username
        self._client = client
        self._store = store
        self._synchronization = synchronization
        self._analyse_first = analyse_first
        self._game_over = game_over
        # Held for a whole import, so that a game that is sent twice at once is asked once.
        self._importing = threading.Lock()

    def import_game(self, address: str) -> Imported:
        """Store the finished game that `address` is the page of, or find it stored.

        Raises `GameRefused`, `ChessComError` and `DataFileError`; then the collection
        is as it was.
        """
        number = game_number(address)
        if number is None:
            raise GameRefused(_HTTP_UNPROCESSABLE, _NOT_AN_ADDRESS)
        with self._importing:
            try:
                imported = self._import(number)
            except (GameStillOn, ChessComGameNotFound):
                # What chess.com says of a game that is on, so the game stays in progress
                # (game preparation specification 7).
                raise
            except Exception:
                self._game_over(number)
                raise
            self._game_over(number)
            return imported

    def _import(self, number: int) -> Imported:
        if (known := self._store.game_at(canonical_url(number))) is not None:
            return Imported(known.uuid, added=False)
        data = self._client.game_page(number)
        # Before anything else is read: nothing of a game that is on is used.
        if data.get("isFinished") is not True:
            raise GameStillOn(_HTTP_CONFLICT, _NOT_FINISHED)
        page = read_page(data)
        if page.id != number:
            raise ChessComUnexpectedShape(_UNEXPECTED_SHAPE)
        self._require_users_game(page)
        selected = select_games([archive_record(page)], self._username).games
        if len(selected) != 1:
            raise ChessComUnexpectedShape(_UNEXPECTED_SHAPE)
        game = selected[0]
        added = self._synchronization.add_game(
            game, before_announcing=lambda stored: self._analyse_first(stored.uuid)
        )
        return Imported(game.uuid, added=added)

    def _require_users_game(self, page: GamePage) -> None:
        players = (page.pgnHeaders.White, page.pgnHeaders.Black)
        if self._username.casefold() not in (player.casefold() for player in players):
            raise GameRefused(_HTTP_UNPROCESSABLE, f"To nie jest partia konta {self._username}")
