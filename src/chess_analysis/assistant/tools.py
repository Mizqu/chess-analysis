"""The chess tools that Claude can call.

A tool answers with text for Claude. A request that cannot be served is answered
with an error result, so that Claude reads the reason and can correct itself.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated

import chess
from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from chess_analysis.assistant.events import ShownLine
from chess_analysis.assistant.prompt import CatalogContext, StudyContext
from chess_analysis.catalog.descriptions import (
    DescriptionRejected,
    PieceColor,
    PieceKind,
    RecordedContent,
    view,
)
from chess_analysis.config import AnalysisDepth, AnalysisLineCount, EngineConfig
from chess_analysis.engine import Engine, EngineError, Line
from chess_analysis.explorer import Explorer, ExplorerError, PositionStatistics
from chess_analysis.game_analysis.departure import Departure
from chess_analysis.game_analysis.review import GameMove, ReviewedGame
from chess_analysis.notation import (
    line_moves,
    numbered_line,
    played_moves,
    read_move,
    read_position,
)
from chess_analysis.position_search import Match, PositionSearch, SearchResult
from chess_analysis.repertoire.model import Variant
from chess_analysis.repertoire.storage import DataFileError

# Up to this length Claude Code passes the result of a tool that declares it to Claude
# as it is; it is the most that Claude Code accepts. A longer result goes into a file
# instead, which Claude cannot read, and without the declaration that happens to a game
# of some 100 moves. At under 200 characters a half-move, it holds any game.
_WHOLE_RESULT_CHARS = 500_000

# The most found games that one result holds, so that the games of a common position
# stay well below the length that Claude Code passes on by default.
_GAMES_PER_PAGE = 50

# The values of a move's category, as the descriptions of the tools explain them.
_CATEGORY_NAMES = (
    "book: książkowy, brilliant: genialny, great: wspaniały, best: najlepszy, "
    "excellent: bardzo dobry, good: dobry, inaccuracy: niedokładność, mistake: błąd, "
    "blunder: poważny błąd, miss: przeoczenie"
)

_Fen = Annotated[str, Field(description="Pozycja w notacji FEN.")]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _NoInput(_Input):
    pass


class _PageInput(_Input):
    page: Annotated[
        int,
        Field(ge=1, description="Strona wyniku: 1 to najnowsze partie, dalej starsze."),
    ] = 1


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
    *,
    offers_game_context: bool = True,
) -> list[SdkMcpTool]:
    """The tools over `engine` and `explorer`.

    `show_line` puts a legal line on the board and `study_context` tells what the
    user was looking at when asking the question that is being answered. Without
    `offers_game_context` no tool tells of a reviewed game.
    """

    async def study(_: _NoInput) -> str:
        context = study_context()
        if context is None:
            raise _Refused("Nie ma teraz pytania, którego kontekst można podać.")
        return _json(_describe_context(context))

    async def game(_: _NoInput) -> str:
        context = study_context()
        if context is None or context.game is None:
            raise _Refused("Ta rozmowa nie dotyczy partii.")
        return _json(_describe_game(context, context.game))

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

    tools = [
        _chess_tool(
            "get_study_context",
            "Co użytkownik widział, zadając pytanie: wyświetlana pozycja, debiut i wariant z "
            "jego repertuaru. variant.main_line to linia główna od pozycji start_fen, z "
            "pozycją po każdym ruchu; ostatnia z nich to pozycja docelowa. variant.mistakes "
            "to częste błędy przeciwnika: fen (pozycja, w której można zagrać błąd), move, "
            "share (udział ruchu, 0-1), loss (o ile spada oczekiwany wynik grającego, 0-1), "
            "only_move (jest tylko jedna dobra odpowiedź) i punishment (linia karząca). "
            "variant jest null, gdy pytanie nie dotyczy wariantu. Przy pytaniu z katalogu "
            "debiutów jest też catalog_description, opis katalogowy wariantu w chwili "
            "pytania: fen (pozycja, której dotyczy opis: pierwsze cztery pola FEN, bez "
            "liczników ruchów), motifs (motywy i plany), pieces (silne i słabe figury: "
            "square, pole figury, kind: strong albo weak, note, komentarz), state "
            "(generated: napisany przez Claude'a, edited: zmieniony przez użytkownika, "
            "approved: zatwierdzony przez niego) i outdated. Pola figur (square) czytaj w "
            "pozycji catalog_description.fen, a nie w wyświetlanej (position.fen): gdy "
            "te pozycje się różnią, figura z opisu może w wyświetlanej stać gdzie indziej "
            "albo już nie istnieć. outdated false: catalog_description.fen to obecna "
            "pozycja katalogowa wariantu, jedna z pozycji linii głównej. outdated true: "
            "to poprzednia pozycja katalogowa, więc opis i pola figur nie należą do "
            "obecnej. catalog_description null: wariant nie ma opisu.",
            _NoInput,
            study,
        ),
        _chess_tool(
            "get_game_context",
            "Partia, którą użytkownik przegląda, w chwili pytania. players: rankingi "
            "graczy obu kolorów (is_user wskazuje użytkownika). tempo.time_control: "
            "sekundy na partię, po plusie dodatek za ruch, a 1/N to N sekund na ruch. "
            "result.user to wynik użytkownika, a result.white i result.black to kody "
            "chess.com (win, checkmated, resigned, timeout, abandoned, agreed, "
            "repetition, stalemate i inne). opening to debiut z repertuaru użytkownika; "
            "null: partia poza repertuarem. analysis.state: ready, queued, running, "
            "failed albo skipped; category i loss ruchów są tylko przy ready. moves: "
            "wszystkie ruchy od pozycji początkowej, z numerem półruchu ply, tym, kto go "
            "zagrał (by), pozycją przed ruchem (fen_before), sekundami na zegarze po "
            f"ruchu (clock), kategorią ({_CATEGORY_NAMES}) "
            "i loss (o ile spada oczekiwany wynik grającego, 0-1). final_fen "
            "to pozycja po ostatnim ruchu. current to wyświetlana pozycja: ply i move to "
            "ruch partii, który do niej prowadzi (null w pozycji początkowej), a in_game "
            "false znaczy, że nie jest to pozycja z partii. departure to zejście z "
            "repertuaru: own_move (użytkownik zagrał inny ruch niż repertoire_move), "
            "opponent_move (przeciwnik wyszedł poza repertuar; reply to odpowiedź od "
            "pozycji reply.fen, ze źródłem punishment, czyli linią karzącą z repertuaru, "
            "albo analysis, czyli najlepszym ruchem z analizy partii) albo followed "
            "(zgodnie z repertuarem do ruchu move_number); null: partia poza repertuarem, "
            "debiut niezbudowany albo partia za krótka. Błąd, gdy rozmowa nie dotyczy "
            "partii.",
            _NoInput,
            game,
            ToolAnnotations(maxResultSizeChars=_WHOLE_RESULT_CHARS),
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
    return [
        chess_tool
        for chess_tool in tools
        if offers_game_context or chess_tool.name != "get_game_context"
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


def position_games_tool(
    search: PositionSearch,
    study_context: Callable[[], StudyContext | None],
) -> SdkMcpTool:
    """The tool that finds the user's games in which the displayed position occurred.

    `study_context` tells what the user was looking at when asking the question that
    is being answered.
    """

    async def find(request: _PageInput) -> str:
        context = study_context()
        if context is None:
            raise _Refused("Nie ma teraz pytania, którego pozycji można szukać w partiach.")
        # The colour of the board. A reviewed game is not among its own results.
        if context.game is not None:
            color, exclude = context.game.entry.color, context.game.entry.uuid
        elif context.opening is not None:
            color, exclude = context.opening.color, None
        else:
            raise _Refused(
                "Pytanie nie dotyczy debiutu ani partii, więc nie wiadomo, którym "
                "kolorem grał użytkownik w szukanych partiach."
            )
        try:
            # In a thread: the games are read from the disk.
            found = await asyncio.to_thread(
                search.find, context.board, color, exclude=exclude
            )
        except DataFileError as error:
            raise _Refused(str(error)) from error
        return _json(_describe_position_games(context.board, found, request.page))

    return _chess_tool(
        "find_position_games",
        "Partie użytkownika, w których wystąpiła wyświetlana pozycja (fen), także po "
        "innej kolejności ruchów. Tylko partie, w których grał on kolorem szachownicy: "
        "kolorem debiutu, a w rozmowie o partii tym, którym grał w niej; ta partia jest "
        "wtedy pomijana. settings to zasięg wybrany przez użytkownika: days (ile dni "
        "wstecz) i max_move (do którego ruchu partii szukać). state: searched "
        "(przeszukano), initial_position (pozycji początkowej się nie przeszukuje) albo "
        "out_of_range (pozycja jest dalej niż max_move, więc jej nie przeszukano). "
        "missing_months: miesiące zasięgu (RRRR-MM) sprzed bieżącego, których partii "
        "może jeszcze brakować. record: wygrane (wins), remisy (draws) i porażki "
        "(losses) użytkownika we wszystkich pasujących partiach, a matching_games to ich "
        "liczba. Partie są "
        f"dzielone na strony po {_GAMES_PER_PAGE}, od najnowszej: page to numer zwróconej "
        "strony, a has_next_page mówi, czy są starsze partie; daje je wywołanie z page o "
        "1 większym. Strona dalsza niż ostatnia jest pusta. "
        "games, partie tej strony, od najnowszej: date (dzień zakończenia, UTC), "
        "result (wynik użytkownika: win, draw, loss), time_class (tempo), move_number "
        "(numer ruchu partii, którym pierwszy raz doszła do tej pozycji), next_move "
        "(następny ruch tej partii w SAN, zagrany przez stronę na ruchu), "
        f"next_move_category (jego kategoria z analizy partii: {_CATEGORY_NAMES}; null: "
        "brak) i ended (partia skończyła się na tej pozycji). next_move null przy ended "
        "false: dalszego zapisu partii nie da się odczytać. Nazw przeciwników nie ma. "
        "Błąd, gdy pytanie nie dotyczy debiutu ani partii.",
        _PageInput,
        find,
    )


def _chess_tool[InputT: _Input](
    name: str,
    description: str,
    input_model: type[InputT],
    answer: Callable[[InputT], Awaitable[str]],
    annotations: ToolAnnotations | None = None,
) -> SdkMcpTool:
    async def handle(arguments: dict) -> dict:
        try:
            text = await answer(input_model.model_validate(arguments))
        except ValidationError as error:
            return _result(f"Błędne dane narzędzia: {error}", is_error=True)
        except _Refused as error:
            return _result(str(error), is_error=True)
        return _result(text)

    schema = input_model.model_json_schema()
    return tool(name, description, schema, annotations)(handle)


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
    described = {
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
    if context.catalog is not None:
        described["catalog_description"] = _describe_catalog_description(context.catalog)
    return described


def _describe_catalog_description(catalog: CatalogContext) -> dict | None:
    """The saved description, with the position that the squares of its pieces belong to."""
    saved = catalog.description
    if saved is None:
        return None
    shown = view(saved, catalog.position)
    return {"fen": saved.position} | shown.model_dump(mode="json")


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


def _describe_game(context: StudyContext, reviewed: ReviewedGame) -> dict:
    """What Claude is told of the reviewed game: specification 4.12, with no player names.

    Every field is chosen one by one: the record of a game, its address and its
    identifier name the players or lead to their names.
    """
    entry, opening, analysis = reviewed.entry, context.opening, reviewed.analysis
    players = {"white": entry.white, "black": entry.black}
    # By ply: the position before the first move, then after each move.
    positions = [chess.STARTING_FEN, *(move.fen for move in reviewed.moves)]
    names = [_numbered(fen, move) for fen, move in zip(positions, reviewed.moves)]
    return {
        "players": {
            color: {"rating": player.rating, "is_user": color == entry.color}
            for color, player in players.items()
        },
        "tempo": {
            "time_class": entry.time_class,
            "time_control": entry.time_control,
            "rated": entry.rated,
        },
        "result": {"user": entry.result}
        | {color: player.result for color, player in players.items()},
        "opening": None
        if opening is None
        else {"name": opening.name, "user_color": opening.color},
        "analysis": {
            "state": entry.analysis_state,
            "depth": None if analysis is None else analysis.depth,
            "book_unknown": analysis is not None and analysis.book_unknown,
        },
        "moves": [
            {
                "ply": ply,
                "move": name,
                "by": "user" if _side_to_move(fen) == entry.color else "opponent",
                "fen_before": fen,
                "category": move.category,
                "loss": None if move.loss is None else round(move.loss, 4),
                "clock": move.clock,
            }
            for ply, (fen, name, move) in enumerate(
                zip(positions, names, reviewed.moves), start=1
            )
        ],
        "final_fen": positions[-1],
        "current": _describe_current(context.board.fen(), positions, names),
        "departure": _describe_departure(reviewed.departure, positions, names),
    }


def _numbered(fen: str, move: GameMove) -> str:
    """A move with its number, as played in the position `fen`: `3.Nf3` or `3...a6`."""
    return numbered_line(chess.Board(fen), [chess.Move.from_uci(move.uci)])


def _side_to_move(fen: str) -> str:
    return chess.COLOR_NAMES[chess.Board(fen).turn]


def _describe_current(fen: str, positions: list[str], names: list[str]) -> dict:
    # A whole FEN, with its move counters, occurs in a game only once.
    ply = positions.index(fen) if fen in positions else None
    return {
        "fen": fen,
        "in_game": ply is not None,
        "ply": ply,
        "move": names[ply - 1] if ply else None,
    }


def _describe_departure(
    departure: Departure | None, positions: list[str], names: list[str]
) -> dict | None:
    if departure is None:
        return None
    if departure.kind == "followed":
        return {"kind": departure.kind, "move_number": departure.move_number}
    # `departure.ply` counts the moves that stay, so the departing one comes next.
    described = {
        "kind": departure.kind,
        "ply": departure.ply + 1,
        "move": names[departure.ply],
    }
    if departure.kind == "own_move":
        return described | {"repertoire_move": departure.repertoire_move.san}
    reply = None
    if departure.reply:
        reply = {
            "source": departure.reply_source,
            "fen": positions[departure.ply + 1],
            "moves": [move.san for move in departure.reply],
        }
    return described | {"reply": reply}


def _describe_position_games(board: chess.Board, found: SearchResult, page: int) -> dict:
    """What Claude is told of one page of the found games: position games
    specification 4.6.
    """
    end = page * _GAMES_PER_PAGE
    shown = found.games[end - _GAMES_PER_PAGE : end]
    return {
        "fen": board.fen(),
        "settings": {"days": found.days, "max_move": found.max_move},
        "state": found.state,
        "missing_months": list(found.missing_months),
        # Of all the matching games, whatever the page.
        "record": found.record.model_dump(),
        "matching_games": len(found.games),
        "page": page,
        "has_next_page": end < len(found.games),
        "games": [_describe_match(match) for match in shown],
    }


def _describe_match(match: Match) -> dict:
    """A found game, with no opponent.

    Every field is chosen one by one: the record of a game, its address and its
    identifier name the players or lead to their names.
    """
    game, played = match.game, match.next_move
    return {
        "date": datetime.fromtimestamp(game.end_time, UTC).date().isoformat(),
        "result": game.result,
        "time_class": game.time_class,
        "move_number": match.move_number,
        "next_move": None if played is None else played.san,
        "next_move_category": None if played is None else played.category,
        "ended": match.ended,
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
