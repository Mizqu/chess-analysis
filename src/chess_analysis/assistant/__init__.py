"""A conversation with Claude about chess positions, with the application's chess tools."""

from chess_analysis.assistant.answer import Answer
from chess_analysis.assistant.conversation import Assistant, ClientFactory
from chess_analysis.assistant.events import (
    AnswerCompleted,
    AnswerEvent,
    AnswerFailed,
    AnswerText,
    LineMove,
    ShownLine,
)
from chess_analysis.assistant.prompt import (
    CATALOG_DESCRIPTION_REQUEST,
    EXPLANATION_REQUEST,
    CatalogContext,
    StudyContext,
)

__all__ = [
    "CATALOG_DESCRIPTION_REQUEST",
    "EXPLANATION_REQUEST",
    "Answer",
    "AnswerCompleted",
    "AnswerEvent",
    "AnswerFailed",
    "AnswerText",
    "Assistant",
    "CatalogContext",
    "ClientFactory",
    "LineMove",
    "ShownLine",
    "StudyContext",
]
