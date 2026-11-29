"""The chess tools that Claude can call.

A tool answers with text for Claude. A request that cannot be served is answered
with an error result, so that Claude reads the reason and can correct itself.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Annotated

import chess
from claude_agent_sdk import SdkMcpTool, tool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from chess_analysis.assistant.events import ShownLine
from chess_analysis.assistant.prompt import StudyContext
from chess_analysis.catalog.descriptions import (
    DescriptionRejected,
    PieceColor,
    PieceKind,
    RecordedContent,
)
from chess_analysis.config import AnalysisDepth, AnalysisLineCount, EngineConfig
from chess_analysis.engine import Engine, EngineError, Line
from chess_analysis.explorer import Explorer, ExplorerError, PositionStatistics
from chess_analysis.notation import line_moves, played_moves, read_move, read_position
from chess_analysis.repertoire.model import Variant
from chess_analysis.repertoire.storage import DataFileError

_Fen = Annotated[str, Field(description="Pozycja w notacji FEN.")]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _NoInput(_Input):
    pass


class _AnalysisInput(_Input):
    fen: _Fen
    depth: Annotated[AnalysisDepth, Field(description="Głębokość analizy.")]
    lines: Annotated[AnalysisLineCount, Field(description="Liczba linii, od najlepszej.")]


class _StatisticsInput(_Input):
    fen: _Fen


class _LineInput(_Input):
    fen: _Fen
    moves: Annotated[
        list[str],
        Field(
            min_length=1,
            description="Kolejne ruchy od tej pozycji, w SAN (np. Nf3) lub UCI (np. g1f3), "
            "bez numerów ruchów.",
        ),
    ]
    caption: Annotated[str, Field(min_length=1, description="Krótki podpis linii po polsku.")]


_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _MarkedPieceInput(_Input):
    square: Annotated[str, Field(description="Pole, na którym stoi figura, np. e4.")]
    color: Annotated[
        PieceColor,
        Field(description="Kolor figury stojącej na tym polu: white: biała, black: czarna."),
    ]
    kind: Annotated[PieceKind, Field(description="strong: silna, weak: słaba.")]
    note: Annotated[_Text, Field(description="Krótki komentarz po polsku.")]


class _DescriptionInput(_Input):
    motifs: Annotated[
        list[_Text],
        Field(min_length=1, description="Motywy pozycji: krótkie zdania po polsku."),
    ]
    pieces: Annotated[
        list[_MarkedPieceInput],
        Field(min_length=1, description="Silne i słabe figury obu kolorów."),
    ]


class _Refused(Exception):
    """The tool cannot do what was asked; the message is read by Claude."""


def chess_tools(
    engine: Engine,
    explorer: Explorer,
    defaults: EngineConfig,
    show_line: Callable[[ShownLine], None],
    study_context: Callable[[], StudyContext | None],
) -> list[SdkMcpTool]:
    """The tools over `engine` and `explorer`.

    `show_line` puts a legal line on the board and `study_context` tells what the
    user was looking at when asking the question that is being answered.
    """

    async def study(_: _NoInput) -> str:
        context = study_context()
        if context is None:
            raise _Refused("Nie ma teraz pytania, którego kontekst można podać.")
        return _json(_describe_context(context))

    async def analyse(request: _AnalysisInput) -> str:
        board = _position(request.fen)
        try:
            # In a thread: the engine blocks until the analysis is ready.
            analysis = await asyncio.to_thread(
                engine.analyse, board, request.depth, request.lines
            )
        except EngineError as error:
            raise _Refused(str(error)) from error
        return _json(
            {
                "fen": board.fen(),
                "depth": request.depth,
                "lines": [_describe_line(board, line) for line in analysis.lines],
            }
        )

    async def statistics(request: _StatisticsInput) -> str:
        board = _position(request.fen)
        try:
            # In a thread: the explorer waits for its turn and for the network.
            found = await asyncio.to_thread(explorer.statistics, board)
        except ExplorerError as error:
            raise _Refused(str(error)) from error
        return _json(_describe_statistics(board, found))

    async def show(request: _LineInput) -> str:
        line = _shown_line(request)
        show_line(line)
        played = [chess.Move.from_uci(move.uci) for move in line.moves]
        return f"Linia pokazana na szachownicy: {chess.Board(line.fen).variation_san(played)}"

    return [
        _chess_tool(
            "get_study_context",
            "Co użytkownik widział, zadając pytanie: wyświetlana pozycja, debiut i wariant z "
            "jego repertuaru. variant.main_line to linia główna od pozycji start_fen, z "
            "pozycją po każdym ruchu; ostatnia z nich to pozycja docelowa. variant.mistakes "
            "to częste błędy przeciwnika: fen (pozycja, w której można zagrać błąd), move, "
            "share (udział ruchu, 0-1), loss (o ile spada oczekiwany wynik grającego, 0-1), "
            "only_move (jest tylko jedna dobra odpowiedź) i punishment (linia karząca). "
            "variant jest null, gdy pytanie nie dotyczy wariantu.",
            _NoInput,
            study,
        ),
        _chess_tool(
            "analyze_position",
            "Analiza pozycji silnikiem Stockfish. Zwraca linie od najlepszej: ocenę z punktu "
            "widzenia białych (cp: setne piona, dodatnie to przewaga białych; mate: liczba "
            "ruchów do mata, ujemna, gdy matują czarne) i ruchy w SAN. Brak linii oznacza, że "
            "partia w tej pozycji jest skończona. Zwykle wystarcza "
            f"depth={defaults.analysis_depth} i lines={defaults.analysis_lines}.",
            _AnalysisInput,
            analyse,
        ),
        _chess_tool(
            "opening_statistics",
            "Co ludzie grają w tej pozycji według Lichess Opening Explorer: liczba partii, a "
            "dla każdego ruchu udział (0-1), liczba partii oraz wygrane białych, remisy i "
            "wygrane czarnych.",
            _StatisticsInput,
            statistics,
        ),
        _chess_tool(
            "show_line",
            "Pokazuje użytkownikowi linię ruchów na szachownicy, od podanej pozycji. Każdy "
            "ruch musi być legalny, inaczej nic się nie pokaże.",
            _LineInput,
            show,
        ),
    ]


def description_tool(
    recorder: Callable[[], Callable[[RecordedContent], None] | None],
) -> SdkMcpTool:
    """The tool that saves a catalog description.

    `recorder` gives what saves the description asked for by the question that is
    being answered, or None when no description is wanted.
    """

    async def record(request: _DescriptionInput) -> str:
        save = recorder()
        if save is None:
            raise _Refused("Nie ma teraz opisu do zapisania.")
        content = RecordedContent.model_validate(request.model_dump())
        try:
            # In a thread: writing waits for the disk.
            await asyncio.to_thread(save, content)
        except (DescriptionRejected, DataFileError) as error:
            raise _Refused(str(error)) from error
        return "Opis zapisany."

    return _chess_tool(
        "record_catalog_description",
        "Zapisuje opis katalogowy wyświetlanej pozycji: motywy oraz silne i słabe figury. "
        "Na każdym podanym polu musi w tej pozycji stać figura lub pionek w podanym "
        "kolorze, każde pole można podać najwyżej raz i żaden tekst nie może być pusty. "
        "Ponowne wywołanie zastępuje zapisany opis.",
        _DescriptionInput,
        record,
    )


def _chess_tool[InputT: _Input](
    name: str,
    description: str,
    input_model: type[InputT],
    answer: Callable[[InputT], Awaitable[str]],
) -> SdkMcpTool:
    async def handle(arguments: dict) -> dict:
        try:
            text = await answer(input_model.model_validate(arguments))
        except ValidationError as error:
            return _result(f"Błędne dane narzędzia: {error}", is_error=True)
        except _Refused as error:
            return _result(str(error), is_error=True)
        return _result(text)

    return tool(name, description, input_model.model_json_schema())(handle)


def _result(text: str, *, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "is_error": is_error}


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def _position(fen: str) -> chess.Board:
    try:
        return read_position(fen)
    except ValueError as error:
        raise _Refused(str(error)) from error


def _shown_line(request: _LineInput) -> ShownLine:
    board = _position(request.fen)
    start = board.copy(stack=False)
    moves = []
    for ply, text in enumerate(request.moves, start=1):
        try:
            move = read_move(board, text)
        except ValueError:
            raise _Refused(
                f"Nielegalny ruch {text!r} (półruch {ply}) w pozycji {board.fen()}. "
                "Linia nie została pokazana."
            ) from None
        board.push(move)
        moves.append(move)
    return ShownLine(fen=start.fen(), moves=line_moves(start, moves), caption=request.caption)


def _describe_context(context: StudyContext) -> dict:
    opening, variant = context.opening, context.variant
    return {
        "position": {
            "fen": context.board.fen(),
            "side_to_move": chess.COLOR_NAMES[context.board.turn],
        },
        "opening": None
        if opening is None
        else {"name": opening.name, "user_color": opening.color},
        "variant": None
        if variant is None
        else _describe_variant(opening.position().fen(), variant),
    }


def _describe_variant(start_fen: str, variant: Variant) -> dict:
    # By ply: the position before the main line's first move, then after each move.
    positions = [start_fen, *(move.fen for move in variant.moves)]
    return {
        "name": variant.name,
        "share": round(variant.share, 4),
        "low_data": variant.low_data,
        "main_line": {
            "start_fen": start_fen,
            "moves": [{"san": move.san, "fen": move.fen} for move in variant.moves],
        },
        "mistakes": [
            {
                "fen": positions[mistake.ply],
                "move": mistake.move.san,
                "share": round(mistake.share, 4),
                "loss": round(mistake.loss, 4),
                "only_move": mistake.only_move,
                "punishment": [reply.san for reply in mistake.punishment],
            }
            for mistake in variant.mistakes
        ],
    }


def _describe_line(board: chess.Board, line: Line) -> dict:
    score = line.score.white()
    evaluation = {"mate": score.mate()} if score.is_mate() else {"cp": score.score()}
    return evaluation | {"moves": [move.san for move in played_moves(board, line.moves)]}


def _describe_statistics(board: chess.Board, statistics: PositionStatistics) -> dict:
    return {
        "fen": board.fen(),
        "opening": None if statistics.opening is None else statistics.opening.name,
        "games": statistics.games,
        "moves": [
            {
                "san": move.san,
                "uci": move.uci,
                "share": round(statistics.share(move), 4),
                "games": move.games,
                "white_wins": move.white,
                "draws": move.draws,
                "black_wins": move.black,
            }
            for move in statistics.moves
        ],
    }
