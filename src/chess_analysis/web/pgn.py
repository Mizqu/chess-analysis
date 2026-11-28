"""The route that downloads the repertoire of an opening as a PGN file."""

from fastapi import APIRouter, Response

from chess_analysis.config import Opening
from chess_analysis.pgn_export import repertoire_pgn
from chess_analysis.repertoire.explanations import ExplanationStore
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.openings import built_repertoire, find_opening

# The file is UTF-8, which Polish text needs.
_PGN_TYPE = "application/x-chess-pgn; charset=utf-8"


def pgn_router(
    openings: list[Opening], store: RepertoireStore, explanations: ExplanationStore
) -> APIRouter:
    router = APIRouter(prefix="/api/openings/{opening_id}")

    @router.get("/pgn")
    def download_pgn(opening_id: str) -> Response:
        opening = find_opening(openings, opening_id)
        repertoire = explanations.explained(built_repertoire(store, opening))
        text = repertoire_pgn(repertoire, opening.name)
        return Response(
            content=text.encode("utf-8"),
            media_type=_PGN_TYPE,
            # An opening id holds only characters that are safe in a file name.
            headers={"Content-Disposition": f'attachment; filename="{opening.id}.pgn"'},
        )

    return router
