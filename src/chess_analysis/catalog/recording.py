"""Save the description that is being written for a catalog position."""

import chess

from chess_analysis.catalog.descriptions import (
    Description,
    DescriptionChanged,
    DescriptionContent,
    DescriptionStore,
)
from chess_analysis.repertoire.storage import DataFileError


class DescriptionRecording:
    """Takes the descriptions of one request to describe `position`, and tells what became.

    `replacing` is the description saved when the request was made. Each description
    recorded replaces the one recorded before it.
    """

    def __init__(
        self,
        store: DescriptionStore,
        opening_id: str,
        variant_id: str,
        position: chess.Board,
        *,
        replacing: Description | None,
    ) -> None:
        self._store = store
        self._opening_id = opening_id
        self._variant_id = variant_id
        self._position = position
        self._replacing = replacing
        self.saved = False
        # Why a description with nothing wrong in it was not saved, told to the user.
        self.failure: str | None = None

    def record(self, content: DescriptionContent) -> None:
        """Raises `DescriptionRejected` and `DataFileError`."""
        try:
            self._store.record_generated(
                self._opening_id,
                self._variant_id,
                self._position,
                content,
                replacing=self._replacing,
            )
        except (DataFileError, DescriptionChanged) as error:
            self.failure = str(error)
            raise
        self.saved = True
