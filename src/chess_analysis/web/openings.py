"""Routes that describe the configured openings and their repertoires."""

from typing import Literal

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from chess_analysis.config import Opening
from chess_analysis.notation import NamedMove, named_move, played_moves
from chess_analysis.practice.progress import ProgressStore, VariantProgress
from chess_analysis.repertoire.build_jobs import BuildJobs, BuildState
from chess_analysis.repertoire.explanations import ExplanationStore
from chess_analysis.repertoire.model import AssessedChoice, Repertoire
from chess_analysis.repertoire.storage import Choice, DataFileError, RepertoireStore


class RepertoireSummary(BaseModel):
    variant_count: int
    requested_variants: int
    coverage: float


class OpeningSummary(BaseModel):
    id: str
    name: str
    color: Literal["white", "black"]
    moves: list[NamedMove]
    fen: str
    # Null while the opening is not built.
    repertoire: RepertoireSummary | None
    # Null when no build has run since the application started.
    build: BuildState | None
    # By variant id; a variant that was never practised to its end is absent.
    practice: dict[str, VariantProgress]


class OpeningList(BaseModel):
    openings: list[OpeningSummary]


class ChoiceAssessment(BaseModel):
    loss: float
    # The move loses more than a recommended move may.
    warning: bool


class SavedChoice(BaseModel):
    """The user's own move in a position, whether or not a main line passes through it."""

    # With the move number of the game in which it was saved, or 1 when that is unknown.
    fen: str
    move: NamedMove
    # Null until a build that succeeds has evaluated this move in this position.
    assessment: ChoiceAssessment | None


class RepertoireView(Repertoire):
    name: str
    # As saved now; the variants follow them after a build that succeeds.
    choices: list[SavedChoice]
    # Shown as part of `choices`.
    assessed_choices: tuple[AssessedChoice, ...] = Field(default=(), exclude=True)


def find_opening(openings: list[Opening], opening_id: str) -> Opening:
    """The configured opening; an unknown id is answered with 404."""
    for opening in openings:
        if opening.id == opening_id:
            return opening
    raise HTTPException(404, detail=f"Nie ma debiutu {opening_id!r}.")


def built_repertoire(store: RepertoireStore, opening: Opening) -> Repertoire:
    """The repertoire of the opening; one not built yet is answered with 404."""
    repertoire = store.load(opening)
    if repertoire is None:
        raise HTTPException(404, detail="Debiut nie jest jeszcze zbudowany.")
    return repertoire


def openings_router(
    openings: list[Opening],
    store: RepertoireStore,
    explanations: ExplanationStore,
    builds: BuildJobs,
    progress: ProgressStore,
) -> APIRouter:
    router = APIRouter(prefix="/api/openings")

    def summarize(opening: Opening) -> OpeningSummary:
        position = opening.position()
        repertoire = store.load(opening)
        return OpeningSummary(
            id=opening.id,
            name=opening.name,
            color=opening.color,
            moves=played_moves(position.root(), position.move_stack),
            fen=position.fen(),
            repertoire=None
            if repertoire is None
            else RepertoireSummary(
                variant_count=len(repertoire.variants),
                requested_variants=repertoire.requested_variants,
                coverage=repertoire.coverage,
            ),
            build=builds.state(opening.id),
            practice=progress.load(opening.id),
        )

    @router.get("")
    def list_openings() -> OpeningList:
        return OpeningList(openings=[summarize(opening) for opening in openings])

    @router.get("/{opening_id}")
    def show_repertoire(opening_id: str) -> RepertoireView:
        opening = find_opening(openings, opening_id)
        repertoire = built_repertoire(store, opening)
        try:
            choices = store.choices(opening.id)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        assessed = {(entry.position, entry.move): entry for entry in repertoire.assessed_choices}
        return RepertoireView(
            **dict(explanations.explained(repertoire)),
            name=opening.name,
            choices=[
                _describe_choice(position, choice, assessed.get((position, choice.move)))
                for position, choice in choices.items()
            ],
        )

    return router


def _describe_choice(
    position: str, choice: Choice, assessed: AssessedChoice | None
) -> SavedChoice:
    board = chess.Board(f"{position} 0 {choice.move_number or 1}")
    return SavedChoice(
        fen=board.fen(),
        move=named_move(board, board.parse_uci(choice.move)),
        assessment=None
        if assessed is None
        else ChoiceAssessment(loss=assessed.loss, warning=assessed.warning),
    )
