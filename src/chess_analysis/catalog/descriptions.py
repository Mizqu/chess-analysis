"""Keep the descriptions of catalog positions in the data directory.

A description belongs to a variant and to the position that it was written about:
once a rebuild changes the catalog position, the description stays and is marked
as outdated. It holds the user's own changes, so a file that cannot be read is
never written over.
"""

import threading
from pathlib import Path
from typing import Literal

import chess
from pydantic import BaseModel, ConfigDict

from chess_analysis.data_documents import DataDocument

_DIRECTORY = "catalog"
_SCHEMA_VERSION = 1

PieceKind = Literal["strong", "weak"]
PieceColor = Literal["white", "black"]
# As Claude wrote it, changed by the user, or approved by the user.
DescriptionState = Literal["generated", "edited", "approved"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class MarkedPiece(_Record):
    """A piece that is strong or weak in the position, named by the square it stands on."""

    square: str
    kind: PieceKind
    note: str


class DescriptionContent(_Record):
    """The motifs of a position and its strong and weak pieces, of either colour."""

    motifs: tuple[str, ...]
    pieces: tuple[MarkedPiece, ...]


class RecordedPiece(MarkedPiece):
    """A marked piece as a new description names it: with the colour it is taken to have."""

    color: PieceColor


class RecordedContent(DescriptionContent):
    """A new description before it is checked against its position.

    The colours show that each square was meant for the piece standing on it. They
    are not saved: the described position tells them.
    """

    pieces: tuple[RecordedPiece, ...]


class Description(DescriptionContent):
    state: DescriptionState
    # The described position: the first four fields of its FEN.
    position: str

    @property
    def replaced_only_with_confirmation(self) -> bool:
        """It holds a decision of the user, which a new description would discard."""
        return self.state != "generated"


class DescriptionView(DescriptionContent):
    """A description as shown with the catalog position of its variant."""

    state: DescriptionState
    # The catalog position is no longer the described one, so the squares of the
    # pieces do not belong to it.
    outdated: bool


class DescriptionRejected(Exception):
    """The description cannot be saved; the message says why."""


class DescriptionChanged(DescriptionRejected):
    """The user changed the description while a new one was being written."""


def view(saved: Description, position: chess.Board) -> DescriptionView:
    """`saved` as shown while `position` is the catalog position of its variant."""
    return DescriptionView(
        motifs=saved.motifs,
        pieces=saved.pieces,
        state=saved.state,
        outdated=saved.position != position.epd(),
    )


class _DescriptionFile(BaseModel):
    schema_version: Literal[_SCHEMA_VERSION]
    # By variant id.
    variants: dict[str, Description]


class DescriptionStore:
    """Safe to share between threads.

    Each opening has a file of its own. Raises `DataFileError` when a stored file
    has an unknown schema version; the methods raise it when a file cannot be used.
    """

    def __init__(self, data_dir: Path) -> None:
        self._directory = data_dir / _DIRECTORY
        # By opening id. A file has one document, whose lock all its users share.
        self._documents: dict[str, DataDocument[_DescriptionFile]] = {}
        self._opening_documents = threading.Lock()
        for path in sorted(self._directory.glob("*.json")):
            self._document(path.stem)

    def description(self, opening_id: str, variant_id: str) -> Description | None:
        """The saved description of the variant, if any. Raises `DataFileError`."""
        return self.descriptions(opening_id).get(variant_id)

    def descriptions(self, opening_id: str) -> dict[str, Description]:
        """The saved descriptions of the opening by variant id. Raises `DataFileError`."""
        return _variants(self._document(opening_id))

    def record_generated(
        self,
        opening_id: str,
        variant_id: str,
        position: chess.Board,
        content: RecordedContent,
        *,
        replacing: Description | None,
    ) -> None:
        """Save a new description of `position`.

        `replacing` is the description that was saved when the new one was asked for;
        a change that the user has made since then is kept. Raises
        `DescriptionRejected` and `DataFileError`.
        """
        _check_pieces(position, content.pieces)
        document = self._document(opening_id)
        with document.changing():
            variants = _variants(document)
            saved = variants.get(variant_id)
            if (
                saved is not None
                and saved.replaced_only_with_confirmation
                and saved != replacing
            ):
                raise DescriptionChanged(
                    "Opis tego wariantu został zmieniony w trakcie pisania nowego, "
                    "więc zostaje bez zmian."
                )
            variants[variant_id] = Description(
                motifs=content.motifs,
                pieces=tuple(
                    MarkedPiece(square=piece.square, kind=piece.kind, note=piece.note)
                    for piece in content.pieces
                ),
                state="generated",
                position=position.epd(),
            )
            _save(document, variants)

    def change(
        self,
        opening_id: str,
        variant_id: str,
        content: DescriptionContent,
        *,
        approved: bool,
    ) -> Description | None:
        """Save the user's version of the variant's description and return it.

        None when the variant has no description. The description stays about the
        position it was written for, and its pieces must stand there. Raises
        `DescriptionRejected` and `DataFileError`.
        """
        document = self._document(opening_id)
        with document.changing():
            variants = _variants(document)
            saved = variants.get(variant_id)
            if saved is None:
                return None
            _check_pieces(chess.Board(f"{saved.position} 0 1"), content.pieces)
            unchanged = (content.motifs, content.pieces) == (saved.motifs, saved.pieces)
            if approved:
                state = "approved"
            elif unchanged and saved.state == "generated":
                state = "generated"
            else:
                state = "edited"
            changed = Description(
                motifs=content.motifs,
                pieces=content.pieces,
                state=state,
                position=saved.position,
            )
            variants[variant_id] = changed
            _save(document, variants)
        return changed

    def _document(self, opening_id: str) -> DataDocument[_DescriptionFile]:
        """The document of the opening, opened when first used. Raises `DataFileError`."""
        with self._opening_documents:
            document = self._documents.get(opening_id)
            if document is None:
                document = DataDocument(
                    self._directory / f"{opening_id}.json",
                    _DescriptionFile,
                    version=_SCHEMA_VERSION,
                )
                self._documents[opening_id] = document
        return document


def _variants(document: DataDocument[_DescriptionFile]) -> dict[str, Description]:
    """The saved descriptions by variant id. Raises `DataFileError`."""
    stored = document.read()
    return {} if stored is None else stored.variants


def _save(
    document: DataDocument[_DescriptionFile], variants: dict[str, Description]
) -> None:
    """Replace the saved descriptions. Raises `DataFileError`."""
    document.write(_DescriptionFile(schema_version=_SCHEMA_VERSION, variants=variants))


def _check_pieces(position: chess.Board, pieces: tuple[MarkedPiece, ...]) -> None:
    """Raise `DescriptionRejected` unless each piece names its own occupied square.

    A recorded piece also names the colour of the piece standing there.
    """
    problems = []
    named: set[str] = set()
    for piece in pieces:
        if piece.square not in chess.SQUARE_NAMES:
            problems.append(f"nie ma pola {piece.square!r}")
        elif piece.square in named:
            problems.append(f"pole {piece.square} jest podane więcej niż raz")
        elif (standing := position.piece_at(chess.parse_square(piece.square))) is None:
            problems.append(f"na polu {piece.square} nie stoi żadna figura")
        elif isinstance(piece, RecordedPiece):
            color = chess.COLOR_NAMES[standing.color]
            if piece.color != color:
                problems.append(
                    f"na polu {piece.square} stoi figura koloru {color}, nie {piece.color}"
                )
        named.add(piece.square)
    if problems:
        raise DescriptionRejected(
            f"Błędne figury w pozycji {position.epd()}: {'; '.join(problems)}."
        )
