"""Opening statistics from the Lichess Opening Explorer, cached on disk.

The explorer has two databases: the games of players on Lichess, filtered as
configured, and the games of masters. A cached position never goes to the network,
so whatever was built from the cache works offline. Requests to both databases go
out one at a time, `explorer.request_interval_seconds` apart. The token is sent in
the request header and kept nowhere else: no cache entry, error message or log line
contains it.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import chess
import httpx
from pydantic import BaseModel, ConfigDict, NonNegativeInt

from chess_analysis.config import ExplorerConfig
from chess_analysis.json_files import write_json

TOKEN_VARIABLE = "LICHESS_TOKEN"

_PLAYER_GAMES_PATH = "/lichess"
_MASTER_GAMES_PATH = "/masters"
# Only the counts are asked for, with no example games.
# The API default of 12 moves leaves games out of the per-move counts.
_PLAYER_COUNTS = {"moves": 250, "topGames": 0, "recentGames": 0}
_MASTER_COUNTS = {"moves": 250, "topGames": 0}
_TIMEOUT_SECONDS = 30
# The wait that the explorer asks for after status 429.
_RATE_LIMIT_PAUSE_SECONDS = 60
_CACHE_DIRECTORY = "explorer_cache"
_CACHE_SCHEMA_VERSION = 1

_log = logging.getLogger(__name__)


class ExplorerError(Exception):
    """Statistics could not be obtained; the message is written for the user."""

    kind: ClassVar[str] = "failed"


class ExplorerUnauthorized(ExplorerError):
    """There is no usable Lichess token, or Lichess rejected it."""

    kind = "unauthorized"


class ExplorerRateLimited(ExplorerError):
    """Lichess still limits the requests after the pause and one retry."""

    kind = "rate_limited"


class ExplorerOffline(ExplorerError):
    """The explorer cannot be reached."""

    kind = "offline"


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class OpeningName(_Record):
    eco: str
    name: str


class _GameCounts(_Record):
    """How the counted games ended."""

    white: NonNegativeInt
    draws: NonNegativeInt
    black: NonNegativeInt

    @property
    def games(self) -> int:
        return self.white + self.draws + self.black


class MoveStatistics(_GameCounts):
    # Standard UCI: castling is the king's move of two files.
    uci: str
    san: str
    # The name of the position that the move leads to.
    opening: OpeningName | None


class PositionStatistics(_GameCounts):
    opening: OpeningName | None
    # In the explorer's order.
    moves: tuple[MoveStatistics, ...]

    def share(self, move: MoveStatistics) -> float:
        """The part of the games with a move from this position that play `move`."""
        total = sum(other.games for other in self.moves)
        return move.games / total if total else 0.0


class _ReportedMove(_GameCounts):
    # The explorer writes castling as the king taking its own rook.
    uci: str
    opening: OpeningName | None


class _ReportedPosition(_GameCounts):
    """The part of an explorer response that is used; player games are dropped."""

    opening: OpeningName | None
    moves: list[_ReportedMove]


@dataclass(frozen=True)
class _Database:
    """One of the explorer's databases: its address and what every question to it says."""

    url: str
    parameters: dict[str, str | int]

    def question(self, position: str) -> dict[str, str | int]:
        return {**self.parameters, "fen": position}


def _read_response(board: chess.Board, body: bytes) -> PositionStatistics:
    try:
        reported = _ReportedPosition.model_validate_json(body)
        moves = []
        for entry in reported.moves:
            move = board.parse_uci(entry.uci)
            moves.append(
                MoveStatistics(
                    uci=move.uci(),
                    san=board.san(move),
                    white=entry.white,
                    draws=entry.draws,
                    black=entry.black,
                    opening=entry.opening,
                )
            )
    except ValueError as error:
        raise ExplorerError("Niezrozumiała odpowiedź explorera Lichess.") from error
    return PositionStatistics(
        white=reported.white,
        draws=reported.draws,
        black=reported.black,
        opening=reported.opening,
        moves=tuple(moves),
    )


def _usable_token(token: str | None) -> str | None:
    """The token as it can be sent in a header, or None."""
    token = (token or "").strip()
    # Anything else makes the HTTP library fail with the token in its message.
    if token and token.isascii() and token.isprintable() and " " not in token:
        return token
    return None


class Explorer:
    """Statistics of a position, from the player games or from the master games.

    Safe to share between threads. `clock` and `sleep` measure and make the pauses
    between requests.
    """

    def __init__(
        self,
        config: ExplorerConfig,
        data_dir: Path,
        token: str | None,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        url = config.url.rstrip("/")
        self._players = _Database(
            url + _PLAYER_GAMES_PATH,
            {
                "variant": "standard",
                # Sorted, so that the order in the configuration does not change the cache key.
                "ratings": ",".join(str(rating) for rating in sorted(set(config.ratings))),
                "speeds": ",".join(sorted(set(config.speeds))),
                **_PLAYER_COUNTS,
            },
        )
        self._masters = _Database(url + _MASTER_GAMES_PATH, _MASTER_COUNTS)
        self._interval = config.request_interval_seconds
        self._directory = data_dir / _CACHE_DIRECTORY
        self._token = _usable_token(token)
        self._http = httpx.Client(transport=transport, timeout=_TIMEOUT_SECONDS)
        self._clock = clock
        self._sleep = sleep
        # Held for a whole exchange with the explorer, including its pauses.
        self._network = threading.Lock()
        # Windows cannot replace a file while it is open for reading.
        self._files = threading.Lock()
        self._next_request_at = clock()

    def close(self) -> None:
        self._http.close()

    def cached(self, board: chess.Board) -> PositionStatistics | None:
        """The player games stored for the position, without asking the explorer."""
        return self._stored(self._players, board)

    def cached_master_statistics(self, board: chess.Board) -> PositionStatistics | None:
        """The master games stored for the position, without asking the explorer."""
        return self._stored(self._masters, board)

    def statistics(self, board: chess.Board, *, refresh: bool = False) -> PositionStatistics:
        """The player games of the position, from the cache or else from the explorer.

        `refresh` asks the explorer even for a cached position and replaces the entry.
        The call can block for the pauses between requests. Raises `ExplorerError`.
        """
        return self._statistics(self._players, board, refresh)

    def master_statistics(self, board: chess.Board) -> PositionStatistics:
        """The master games of the position, from the cache or else from the explorer.

        The call can block for the pauses between requests. Raises `ExplorerError`.
        """
        return self._statistics(self._masters, board, refresh=False)

    def _stored(self, database: _Database, board: chess.Board) -> PositionStatistics | None:
        path = self._entry(database, board)
        try:
            with self._files:
                text = path.read_text(encoding="utf-8")
            entry = json.loads(text)
            if entry["schema_version"] != _CACHE_SCHEMA_VERSION:
                return None
            return PositionStatistics.model_validate(entry["statistics"])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as error:
            _log.warning("Pominięto nieczytelny wpis cache explorera %s: %s", path, error)
            return None

    def _statistics(
        self, database: _Database, board: chess.Board, refresh: bool
    ) -> PositionStatistics:
        if not refresh and (found := self._stored(database, board)) is not None:
            return found
        with self._network:
            # Another thread may have fetched the position while this one waited.
            if not refresh and (found := self._stored(database, board)) is not None:
                return found
            statistics = self._fetch(database, board)
            self._store(database, board, statistics)
            return statistics

    def _entry(self, database: _Database, board: chess.Board) -> Path:
        # The first four FEN fields: move counters do not change the statistics, so
        # transpositions share an entry. The address and the filters are part of the
        # key, so a changed configuration never reads old entries.
        query = {"url": database.url, "params": database.question(board.epd())}
        key = hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()
        return self._directory / f"{key}.json"

    def _store(
        self, database: _Database, board: chess.Board, statistics: PositionStatistics
    ) -> None:
        entry = {
            "schema_version": _CACHE_SCHEMA_VERSION,
            "position": board.epd(),
            "statistics": statistics.model_dump(mode="json"),
        }
        try:
            with self._files:
                write_json(self._entry(database, board), entry)
        except OSError as error:
            raise ExplorerError(
                f"Nie można zapisać cache explorera w {self._directory}: {error}"
            ) from error

    def _fetch(self, database: _Database, board: chess.Board) -> PositionStatistics:
        if self._token is None:
            raise ExplorerUnauthorized(
                f"Brak poprawnego tokenu Lichess: ustaw zmienną środowiskową {TOKEN_VARIABLE} "
                "i uruchom aplikację ponownie."
            )
        response = self._send(database, board)
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            self._next_request_at = self._clock() + max(_RATE_LIMIT_PAUSE_SECONDS, self._interval)
            response = self._send(database, board)
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise ExplorerRateLimited(
                f"Limit zapytań Lichess (429) także po {_RATE_LIMIT_PAUSE_SECONDS} s przerwy. "
                "Spróbuj ponownie później."
            )
        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise ExplorerUnauthorized(
                "Lichess odrzucił token (401). Sprawdź zmienną środowiskową "
                f"{TOKEN_VARIABLE} i uruchom aplikację ponownie."
            )
        if response.status_code != httpx.codes.OK:
            raise ExplorerError(f"Explorer Lichess odpowiedział statusem {response.status_code}.")
        return _read_response(board, response.content)

    def _send(self, database: _Database, board: chess.Board) -> httpx.Response:
        """Send one request, no sooner than the pause after the previous one allows."""
        while (wait := self._next_request_at - self._clock()) > 0:
            self._sleep(wait)
        # The causes are suppressed: they carry the request with its token.
        try:
            return self._http.get(
                database.url,
                params=database.question(board.fen()),
                headers={"Authorization": f"Bearer {self._token}"},
            )
        except httpx.TransportError as error:
            raise ExplorerOffline(
                f"Brak połączenia z explorerem Lichess ({type(error).__name__})."
            ) from None
        except httpx.HTTPError as error:
            raise ExplorerError(
                f"Zapytanie do explorera Lichess nie powiodło się ({type(error).__name__})."
            ) from None
        finally:
            self._next_request_at = self._clock() + self._interval
