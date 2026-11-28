"""Practise a variant: the user plays their moves of its main line.

The application plays the moves of the opening and the opponent's moves. Only the
stored repertoire is read, so practising needs no explorer, engine or assistant.
A session lasts as long as the application runs.
"""

import random
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

import chess
from pydantic import BaseModel, ConfigDict

from chess_analysis.config import Opening
from chess_analysis.notation import LineMove, NamedMove, named_move, read_uci_move
from chess_analysis.practice.progress import ProgressStore, VariantProgress
from chess_analysis.repertoire.model import Repertoire, Variant
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore

# The mistake in one position from which on the right move is shown.
_MISTAKES_BEFORE_HINT = 2


class PracticeError(Exception):
    """A request about practising cannot be met; the message is written for the user."""


class UnknownVariant(PracticeError):
    pass


class UnknownSession(PracticeError):
    pass


class SessionOver(PracticeError):
    """The session takes no more moves."""


class IllegalMove(PracticeError):
    pass


class SessionState(BaseModel):
    """What the user may know about a session: nothing of the line that is still to come."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    opening_id: str
    variant_id: str
    variant_name: str
    color: Literal["white", "black"]
    # The position on the board.
    fen: str
    # Every move played, from the initial position.
    moves: tuple[LineMove, ...]
    # Of the position on the board; none when the session is finished.
    legal_moves: tuple[NamedMove, ...]
    # Whether the latest move was the repertoire's; null before the first one.
    correct: bool | None
    # In the whole session.
    mistakes: int
    # The right move, only after a second mistake in the position on the board.
    hint: NamedMove | None
    # The board shows the target position.
    finished: bool
    # The saved progress of the variant; null until the session is finished.
    progress: VariantProgress | None
    # Why the finished session could not be saved.
    progress_error: str | None


@dataclass(frozen=True)
class _Session:
    id: str
    opening: Opening
    color: Literal["white", "black"]
    variant_id: str
    variant_name: str
    # The moves of the opening and then of the main line, from the initial position.
    line: tuple[LineMove, ...]
    # How many moves of the line are on the board.
    played: int
    correct: bool | None = None
    mistakes: int = 0
    mistakes_here: int = 0
    progress: VariantProgress | None = None
    progress_error: str | None = None

    @property
    def finished(self) -> bool:
        return self.played == len(self.line)

    def board(self) -> chess.Board:
        return chess.Board(self.line[self.played - 1].fen)


class PracticeSessions:
    """Safe to share between threads.

    `chance` draws the variant when the user leaves the choice open, and `today`
    dates the finished runs.
    """

    def __init__(
        self,
        repertoires: RepertoireStore,
        progress: ProgressStore,
        *,
        chance: random.Random,
        today: Callable[[], date],
    ) -> None:
        self._repertoires = repertoires
        self._progress = progress
        self._chance = chance
        self._today = today
        self._lock = threading.Lock()
        self._sessions: dict[str, _Session] = {}

    def start(
        self, opening: Opening, repertoire: Repertoire, variant_id: str | None
    ) -> SessionState:
        """Practise a variant of `repertoire`, the stored repertoire of `opening`.

        Without a `variant_id` the variant is drawn, each as likely as its share.
        Raises `UnknownVariant`.
        """
        with self._lock:
            variant = self._variant(repertoire, variant_id)
            session = _Session(
                id=uuid.uuid4().hex,
                opening=opening,
                color=repertoire.color,
                variant_id=variant.id,
                variant_name=variant.name,
                line=(*repertoire.opening_moves, *variant.moves),
                played=len(repertoire.opening_moves),
            )
            return self._keep(self._reply(session))

    def play(self, session_id: str, uci: str) -> SessionState:
        """Judge the user's move, given in UCI, in the position of the session.

        A wrong move leaves the position as it is. Raises `UnknownSession`,
        `SessionOver` and `IllegalMove`.
        """
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise UnknownSession(
                    "Nie ma takiego ćwiczenia (aplikacja mogła zostać uruchomiona ponownie). "
                    "Zacznij ćwiczenie od nowa."
                )
            if session.finished:
                raise SessionOver("To ćwiczenie jest już zakończone.")
            if not self._line_still_holds(session):
                raise SessionOver(
                    "Repertuar został przebudowany i linia tego wariantu się zmieniła. "
                    "Zacznij ćwiczenie od nowa."
                )
            board = session.board()
            try:
                move = read_uci_move(board, uci)
            except ValueError:
                raise IllegalMove(f"Nielegalny ruch: {uci!r}.") from None
            # Compared as moves: castling can be written in more than one way.
            if move != board.parse_uci(session.line[session.played].uci):
                return self._keep(
                    replace(
                        session,
                        correct=False,
                        mistakes=session.mistakes + 1,
                        mistakes_here=session.mistakes_here + 1,
                    )
                )
            advanced = replace(session, played=session.played + 1, correct=True, mistakes_here=0)
            return self._keep(self._reply(advanced))

    def _variant(self, repertoire: Repertoire, variant_id: str | None) -> Variant:
        if variant_id is None:
            if not repertoire.variants:
                raise UnknownVariant("Repertuar nie ma wariantów do przećwiczenia.")
            [drawn] = self._chance.choices(
                repertoire.variants, weights=[variant.share for variant in repertoire.variants]
            )
            return drawn
        for variant in repertoire.variants:
            if variant.id == variant_id:
                return variant
        raise UnknownVariant(f"Nie ma wariantu {variant_id!r}.")

    def _line_still_holds(self, session: _Session) -> bool:
        """Whether the repertoire as stored now still plays the line of the session."""
        repertoire = self._repertoires.load(session.opening)
        if repertoire is None:
            return False
        return any(
            variant.id == session.variant_id
            and (*repertoire.opening_moves, *variant.moves) == session.line
            for variant in repertoire.variants
        )

    def _reply(self, session: _Session) -> _Session:
        """Play the opponent's moves up to the user's turn; at the end, save the run."""
        own_turn = chess.WHITE if session.color == "white" else chess.BLACK
        while not session.finished and session.board().turn != own_turn:
            session = replace(session, played=session.played + 1)
        if not session.finished:
            return session
        try:
            progress = self._progress.record_run(
                session.opening.id,
                session.variant_id,
                mistakes=session.mistakes,
                day=self._today(),
            )
        except DataFileError as error:
            return replace(session, progress_error=str(error))
        return replace(session, progress=progress)

    def _keep(self, session: _Session) -> SessionState:
        self._sessions[session.id] = session
        board = session.board()
        legal = () if session.finished else board.legal_moves
        hint = None
        if session.mistakes_here >= _MISTAKES_BEFORE_HINT:
            right = session.line[session.played]
            hint = NamedMove(uci=right.uci, san=right.san)
        return SessionState(
            session_id=session.id,
            opening_id=session.opening.id,
            variant_id=session.variant_id,
            variant_name=session.variant_name,
            color=session.color,
            fen=session.line[session.played - 1].fen,
            moves=session.line[: session.played],
            legal_moves=tuple(named_move(board, move) for move in legal),
            correct=session.correct,
            mistakes=session.mistakes,
            hint=hint,
            finished=session.finished,
            progress=session.progress,
            progress_error=session.progress_error,
        )
