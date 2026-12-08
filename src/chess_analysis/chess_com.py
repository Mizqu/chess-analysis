"""Monthly game archives from the public chess.com API, and the page data of one game.

Requests go out one at a time. After status 429 nothing is sent for a while. No
error message about a request carries what chess.com sent or names a player,
except that of `ChessComUnknownUser`, which names the configured user.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from chess_analysis.config import ChessComConfig

# The published-data API, the only addresses that are asked.
_PLAYER_URL = "https://api.chess.com/pub/player"
# The unofficial address that the page of a finished game loads its data from.
_GAME_PAGE_URL = "https://www.chess.com/callback/live/game"
# What chess.com says about a game that is not finished, or that it does not have.
_GAME_NOT_FOUND = {"message": "Game is not found."}
_TIMEOUT_SECONDS = 30
_RATE_LIMIT_PAUSE_SECONDS = 60

_Text = Annotated[str, Field(min_length=1)]
_Percentage = Annotated[float, Field(ge=0, le=100)]


class ChessComError(Exception):
    """chess.com did not give what was asked; the message is written for the user."""


class ChessComOffline(ChessComError):
    """chess.com cannot be reached."""


class ChessComRateLimited(ChessComError):
    """chess.com limits the requests; nothing is sent for `retry_after` seconds."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(
            "chess.com ogranicza liczbę zapytań (429). "
            f"Następne najwcześniej za {max(1, round(retry_after))} s."
        )
        self.retry_after = retry_after


class ChessComUnknownUser(ChessComError):
    """chess.com has no player with the configured name."""


class ChessComGameNotFound(ChessComError):
    """chess.com has no data of the game: it is still on, or the number is unknown."""


class ChessComUnexpectedShape(ChessComError):
    """The response does not have the shape that the API documents."""


@dataclass(frozen=True, order=True)
class Month:
    """A calendar month in UTC, as chess.com divides the archives."""

    year: int
    month: int

    @classmethod
    def of(cls, moment: datetime) -> "Month":
        return cls(moment.year, moment.month)

    @classmethod
    def overlapping(cls, since: datetime, until: datetime) -> tuple["Month", ...]:
        """The months that the period from `since` to `until` overlaps, oldest first.

        Both times have their zone.
        """
        first = cls.of(since.astimezone(UTC))
        months = []
        month = cls.of(until.astimezone(UTC))
        while month >= first:
            months.append(month)
            month = month.previous()
        return tuple(reversed(months))

    def previous(self) -> "Month":
        if self.month == 1:
            return Month(self.year - 1, 12)
        return Month(self.year, self.month - 1)

    def __str__(self) -> str:
        return f"{self.year:04}-{self.month:02}"


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)


class ArchivePlayer(_Record):
    username: _Text
    rating: int
    # chess.com's code, for example "win", "resigned" or "agreed".
    result: _Text


class Accuracies(_Record):
    """How accurately each player moved, from 0 to 100, as chess.com computes it."""

    white: _Percentage
    black: _Percentage


class ArchiveGame(_Record):
    """The part of a game in an archive that is used."""

    uuid: _Text
    url: _Text
    # Seconds since 1970 in UTC.
    end_time: Annotated[int, Field(ge=0, lt=2**32)]
    time_class: _Text
    time_control: _Text
    rated: bool
    rules: _Text
    # The FEN that the game started from.
    initial_setup: str
    white: ArchivePlayer
    black: ArchivePlayer
    pgn: _Text
    # Only of a game that chess.com has reviewed.
    accuracies: Accuracies | None = None

    @field_validator("accuracies", mode="wrap")
    @classmethod
    def _no_accuracies_of_another_shape(cls, value, validate) -> Accuracies | None:
        """The game is worth more than its accuracies: they never make it unreadable."""
        try:
            return validate(value)
        except ValidationError:
            return None


@dataclass(frozen=True)
class MonthArchive:
    # As the API sent them; each one has the shape of `ArchiveGame` or an unexpected one.
    games: tuple[object, ...]
    # Identifies this content of the month in a later request.
    etag: str | None


class ChessCom:
    """The archives of the configured player. Safe to share between threads."""

    def __init__(
        self,
        settings: ChessComConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._username = settings.username
        # The API redirects an address with capital letters to this one.
        self._player_url = f"{_PLAYER_URL}/{settings.username.lower()}"
        self._http = httpx.Client(
            transport=transport,
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": settings.user_agent},
        )
        self._clock = clock
        # Held for a whole exchange, so that requests are serial.
        self._network = threading.Lock()
        self._paused_until = clock()

    def close(self) -> None:
        self._http.close()

    def pause_seconds(self) -> float:
        """How long nothing is sent because of an earlier status 429; 0 when not paused."""
        return max(0.0, self._paused_until - self._clock())

    def verify_player(self) -> None:
        """Raise `ChessComUnknownUser` unless chess.com has the player, or `ChessComError`."""
        response = self._get(f"{self._player_url}/games/archives")
        if response.status_code == httpx.codes.NOT_FOUND:
            raise ChessComUnknownUser(
                f"chess.com nie zna użytkownika „{self._username}” "
                "(chess_com.username w konfiguracji)."
            )
        _require_ok(response)

    def month_archive(self, month: Month, etag: str | None = None) -> MonthArchive | None:
        """The games of the month; None when they are still the ones that `etag` identifies.

        A month that chess.com answers with 404 has no games. Raises `ChessComError`.
        """
        headers = {} if etag is None else {"If-None-Match": etag}
        response = self._get(
            f"{self._player_url}/games/{month.year:04}/{month.month:02}", headers
        )
        if etag is not None and response.status_code == httpx.codes.NOT_MODIFIED:
            return None
        if response.status_code == httpx.codes.NOT_FOUND:
            return MonthArchive(games=(), etag=None)
        _require_ok(response)
        try:
            body = response.json()
        except ValueError:
            body = None
        games = body.get("games") if isinstance(body, dict) else None
        if not isinstance(games, list):
            raise ChessComUnexpectedShape(
                f"Odpowiedź chess.com o miesiącu {month} ma nieoczekiwany kształt."
            )
        return MonthArchive(games=tuple(games), etag=response.headers.get("ETag"))

    def game_page(self, number: int) -> dict:
        """The data of the page of a game on chess.com: the `game` object of the response.

        Nothing is kept: every call asks. Raises `ChessComGameNotFound` for the answer
        that a game gets while it is on, and `ChessComError`.
        """
        response = self._get(f"{_GAME_PAGE_URL}/{number}")
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code == httpx.codes.NOT_FOUND and body == _GAME_NOT_FOUND:
            raise ChessComGameNotFound(
                "Partia jeszcze trwa albo chess.com jej nie zna. Wyślij ją po zakończeniu."
            )
        _require_ok(response)
        game = body.get("game") if isinstance(body, dict) else None
        if not isinstance(game, dict):
            raise ChessComUnexpectedShape(
                "Odpowiedź chess.com o stronie partii ma nieoczekiwany kształt."
            )
        return game

    def _get(self, url: str, headers: dict[str, str] | None = None) -> httpx.Response:
        with self._network:
            if (remaining := self._paused_until - self._clock()) > 0:
                raise ChessComRateLimited(remaining)
            # The causes are suppressed: they carry the address with the player's name.
            try:
                response = self._http.get(url, headers=headers)
            except httpx.TransportError as error:
                raise ChessComOffline(
                    f"Brak połączenia z chess.com ({type(error).__name__})."
                ) from None
            except httpx.HTTPError as error:
                raise ChessComError(
                    f"Zapytanie do chess.com nie powiodło się ({type(error).__name__})."
                ) from None
            if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
                self._paused_until = self._clock() + _RATE_LIMIT_PAUSE_SECONDS
                raise ChessComRateLimited(_RATE_LIMIT_PAUSE_SECONDS)
            return response


def _require_ok(response: httpx.Response) -> None:
    if response.status_code != httpx.codes.OK:
        raise ChessComError(f"chess.com odpowiedział statusem {response.status_code}.")
