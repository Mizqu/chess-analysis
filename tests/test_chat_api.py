"""``POST`` and ``DELETE /api/chat`` with a substitute for Claude."""

import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from claude_agent_sdk import CLINotFoundError, ProcessError
from claude_substitute import (
    CallTool,
    ClaudeSubstitute,
    Pause,
    StreamEnd,
    answer,
    block_start,
    error_message,
    init,
    limit_event,
    result,
    text,
)
from fastapi.testclient import TestClient
from mcp.client import Client
from repertoire_fakes import CARO_KANN as CARO_KANN_OPENING
from repertoire_samples import repertoire, variant
from served_app import TIMEOUT_SECONDS, events_of, serve, wait_for  # noqa: F401

from chess_analysis.assistant import claude_session
from chess_analysis.config import load_config
from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import CATEGORIES_VERSION
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
CARO_KANN = "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
AFTER_D4 = "rnbqkbnr/pp1ppppp/2p5/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq - 0 2"
SHOW_D4 = CallTool("show_line", {"fen": CARO_KANN, "moves": ["d4"], "caption": "Centrum"})


@pytest.fixture(autouse=True)
def environment(monkeypatch) -> None:
    """A copy of the environment, so that the application's removals end with the test."""
    monkeypatch.setattr(os, "environ", dict(os.environ))


@pytest.fixture
def start(config_data, write_config):
    """A running application over a substitute for Claude."""
    running: list[TestClient] = []

    def run(claude: ClaudeSubstitute, **options) -> TestClient:
        options.setdefault("chess_com_transport", httpx.MockTransport(ChessComSubstitute()))
        app = create_app(
            load_config(write_config(config_data)), claude_client=claude, **options
        )
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        running.append(client)
        return client

    yield run
    for client in running:
        client.__exit__(None, None, None)


def body(**change) -> dict:
    return {
        "message": "Co tutaj grać?",
        "fen": CARO_KANN,
        "opening_id": "caro-kann",
        "variant_id": None,
    } | change


def ask(client, **change) -> list[tuple[str, dict]]:
    response = client.post("/api/chat", json=body(**change))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return list(events_of(response.text.splitlines()))


def said(piece: str) -> tuple[str, dict]:
    return "text", {"text": piece}


DONE = ("done", {})


def test_an_answer_streams_text_board_and_done(start):
    claude = ClaudeSubstitute(
        [
            init(),
            block_start(),
            text("Spraw"),
            text("dzę."),
            SHOW_D4,
            block_start(),
            text("Zagraj d4."),
            result(),
        ]
    )

    events = ask(start(claude))

    assert events == [
        said("Spraw"),
        said("dzę."),
        (
            "board",
            {
                "fen": CARO_KANN,
                "moves": [{"uci": "d2d4", "san": "d4", "fen": AFTER_D4}],
                "caption": "Centrum",
            },
        ),
        # Separate blocks of text do not run together.
        said("\n\nZagraj d4."),
        DONE,
    ]


def test_an_illegal_line_gives_claude_an_error_and_no_board_event(start):
    illegal = CallTool(
        "show_line", {"fen": CARO_KANN, "moves": ["d5"], "caption": "Źle"}
    )
    claude = ClaudeSubstitute([init(), illegal, *answer("Popraw.")[1:]])

    events = ask(start(claude))

    assert events == [said("Popraw."), DONE]
    [(message, failed)] = claude.clients[0].tool_results
    assert failed
    assert "'d5'" in message


def test_the_statistics_tool_uses_the_application_s_explorer(
    start, explorer_fixture, monkeypatch
):
    monkeypatch.setenv("LICHESS_TOKEN", "token")
    reported = explorer_fixture("caro_kann_start")["body"]
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=reported))
    call = CallTool("opening_statistics", {"fen": CARO_KANN})
    claude = ClaudeSubstitute([init(), call, *answer("d4")[1:]])

    ask(start(claude, explorer_transport=transport))

    [(reply, failed)] = claude.clients[0].tool_results
    assert not failed, reply
    assert json.loads(reply)["games"] == sum(
        reported[side] for side in ("white", "draws", "black")
    )


def test_the_analysis_tool_uses_the_application_s_engine(start, config_data):
    call = CallTool("analyze_position", {"fen": CARO_KANN, "depth": 8, "lines": 1})
    claude = ClaudeSubstitute([init(), call, *answer("Nie wiem.")[1:]])

    # The engine of the test configuration is an empty file.
    events = ask(start(claude))

    [(reply, failed)] = claude.clients[0].tool_results
    assert failed
    assert config_data["engine"]["path"] in reply
    assert events[-1] == DONE


@pytest.fixture
def advance_variant(config_data) -> None:
    """A stored Caro-Kann repertoire with the one variant `advance`."""
    built = repertoire(
        variant("advance", "d4 d5", opening=CARO_KANN_OPENING), opening=CARO_KANN_OPENING
    )
    RepertoireStore(Path(config_data["data_dir"])).save(built)


def test_a_message_carries_the_displayed_position_and_the_variant(start, advance_variant):
    claude = ClaudeSubstitute(answer("Tak."))

    ask(start(claude), message="Co tu grać?", variant_id="advance")

    [prompt] = claude.prompts
    assert prompt == (
        "<kontekst_aplikacji>\n"
        f"Wyświetlana pozycja (FEN): {CARO_KANN}\n"
        "Na ruchu: białe\n"
        "Debiut: Obrona Caro-Kann (ruchy wyjściowe: 1. e4 c6; użytkownik gra czarnymi)\n"
        "Wariant: advance\n"
        "</kontekst_aplikacji>\n"
        "\n"
        "Co tu grać?"
    )


def test_the_context_tool_tells_what_the_question_was_asked_about(start, advance_variant):
    call = CallTool("get_study_context", {})
    claude = ClaudeSubstitute(
        [init(), call, *answer("Raz.")[1:]], [init(), call, *answer("Dwa.")[1:]]
    )
    client = start(claude)

    ask(client, variant_id="advance")
    # The same conversation, from a position that is outside any variant.
    ask(client, fen=AFTER_D4, opening_id=None)

    [(first, first_failed), (second, second_failed)] = claude.clients[0].tool_results
    assert (first_failed, second_failed) == (False, False)
    first, second = json.loads(first), json.loads(second)
    assert first["position"]["fen"] == CARO_KANN
    assert first["variant"]["name"] == "advance"
    assert [move["san"] for move in first["variant"]["main_line"]["moves"]] == ["d4", "d5"]
    assert second == {
        "position": {"fen": AFTER_D4, "side_to_move": "black"},
        "opening": None,
        "variant": None,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"variant_id": "exchange"},
        {"variant_id": "advance", "opening_id": None},
        {"variant_id": "advance", "opening_id": "english"},
    ],
    ids=["unknown", "without an opening", "of another opening"],
)
def test_a_variant_that_the_repertoire_does_not_hold_is_rejected(
    start, advance_variant, change
):
    claude = ClaudeSubstitute()

    response = start(claude).post("/api/chat", json=body(**change))

    assert response.status_code == 422
    assert change["variant_id"] in response.json()["detail"]
    assert claude.clients == []


def test_a_message_without_an_opening_carries_the_position(start):
    claude = ClaudeSubstitute(answer("Tak."))
    client = start(claude)

    response = client.post(
        "/api/chat", json={"message": "/context", "fen": AFTER_D4}
    )

    assert response.status_code == 200
    assert claude.prompts == [
        "<kontekst_aplikacji>\n"
        f"Wyświetlana pozycja (FEN): {AFTER_D4}\n"
        "Na ruchu: czarne\n"
        "</kontekst_aplikacji>\n"
        "\n"
        "/context"
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"message": ""},
        {"message": "  \n"},
        {"message": None},
        {"fen": "not a position"},
        {"fen": "8/8/8/8/8/8/8/8 w - - 0 1"},
        {"opening_id": "sicilian"},
        {"variant_id": 3},
    ],
)
def test_a_bad_request_starts_no_conversation(start, change):
    claude = ClaudeSubstitute()

    response = start(claude).post("/api/chat", json=body(**change))

    assert response.status_code == 422
    assert claude.clients == []


@pytest.mark.parametrize("field", ["message", "fen"])
def test_a_missing_field_is_rejected(start, field):
    request = body()
    del request[field]

    response = start(ClaudeSubstitute()).post("/api/chat", json=request)

    assert response.status_code == 422


def test_further_messages_continue_the_conversation(start):
    claude = ClaudeSubstitute(answer("Raz."), answer("Dwa."))
    client = start(claude)

    assert ask(client) == [said("Raz."), DONE]
    assert ask(client) == [said("Dwa."), DONE]

    [only] = claude.clients
    assert len(only.prompts) == 2
    assert not only.disconnected


def test_a_new_conversation_starts_with_a_new_client(start):
    claude = ClaudeSubstitute(answer("Raz."), answer("Dwa."))
    client = start(claude)
    ask(client)

    response = client.delete("/api/chat")

    assert response.status_code == 204
    assert claude.clients[0].disconnected
    assert ask(client) == [said("Dwa."), DONE]
    assert len(claude.clients) == 2


def test_a_new_conversation_without_an_old_one(start):
    claude = ClaudeSubstitute()

    assert start(claude).delete("/api/chat").status_code == 204
    assert claude.clients == []


def test_stopping_the_application_ends_the_session(config_data, write_config):
    claude = ClaudeSubstitute(answer("Tak."))
    app = create_app(load_config(write_config(config_data)), claude_client=claude)

    with TestClient(app, base_url=OWN_ADDRESS) as client:
        ask(client)
        assert not claude.clients[0].disconnected

    assert claude.clients[0].disconnected


def failed(error: str | None, **change) -> list:
    """A turn that fails as the SDK reports it."""
    message = [] if error is None else [error_message(error)]
    return [init(), *message, result(is_error=True, **change)]


@pytest.mark.parametrize(
    ("turn", "kind", "words"),
    [
        (failed("authentication_failed", api_error_status=401), "not_logged_in", "/login"),
        (failed("authentication_failed"), "not_logged_in", "/login"),
        (failed("rate_limit", api_error_status=429), "rate_limited", "chwilowo"),
        (failed("server_error", api_error_status=529), "server_error", "529"),
        (failed("server_error"), "unreachable", "sieć"),
        (failed("model_not_found", api_error_status=404), "failed", "404"),
        (failed("unknown"), "failed", "nie powiodło się"),
        (failed(None, subtype="error_max_turns"), "too_many_steps", "kroków"),
        (failed(None, subtype="error_during_execution"), "failed", "nie powiodło się"),
    ],
    ids=[
        "expired login",
        "no login",
        "429",
        "overloaded",
        "no network",
        "unknown model",
        "unknown",
        "too many turns",
        "execution",
    ],
)
def test_a_failed_turn_becomes_one_error_event(start, turn, kind, words):
    events = ask(start(ClaudeSubstitute(turn)))

    # The text that describes the error is not part of an answer.
    [(name, data)] = events
    assert name == "error"
    assert set(data) == {"kind", "message"}
    assert data["kind"] == kind
    assert words in data["message"]


def test_a_used_up_plan_limit_names_its_reset_time(start):
    resets_at = int(datetime(2030, 5, 17, 14, 30).timestamp())
    rejected = limit_event(status="rejected", rate_limit_type="five_hour", resets_at=resets_at)
    turn = failed("rate_limit", api_error_status=429)
    # The SDK reports the limit only when it changes, so not again for the second turn.
    claude = ClaudeSubstitute([turn[0], rejected, *turn[1:]], turn, answer("Już działa."))
    client = start(claude)

    for _ in range(2):
        [(name, data)] = ask(client)
        assert (name, data["kind"]) == ("error", "rate_limited")
        assert "limit planu" in data["message"]
        assert "2030-05-17 14:30" in data["message"]

    assert ask(client) == [said("Już działa."), DONE]
    assert len(claude.clients) == 1


@pytest.mark.parametrize(
    "info",
    [{"status": "rejected"}, {"status": "allowed", "rate_limit_type": "seven_day"}],
    ids=["no limit type", "plan allows"],
)
def test_a_passing_429_is_not_called_a_used_up_plan(start, info):
    turn = failed("rate_limit", api_error_status=429)
    claude = ClaudeSubstitute([turn[0], limit_event(**info), *turn[1:]])

    [(_, data)] = ask(start(claude))

    assert "limit planu" not in data["message"]


def test_after_an_expired_login_the_next_question_gets_a_new_client(start):
    claude = ClaudeSubstitute(
        failed("authentication_failed", api_error_status=401), answer("Tak.")
    )
    client = start(claude)
    ask(client)

    assert claude.clients[0].disconnected
    assert ask(client) == [said("Tak."), DONE]
    assert len(claude.clients) == 2


def test_claude_code_that_cannot_start_is_reported_and_tried_again(start):
    claude = ClaudeSubstitute(answer("Tak."))
    claude.connect_errors = [CLINotFoundError()]
    client = start(claude)

    [(name, data)] = ask(client)

    assert (name, data["kind"]) == ("error", "unavailable")
    assert ask(client) == [said("Tak."), DONE]


def test_an_sdk_that_cannot_be_loaded_is_reported_and_tried_again(start, monkeypatch):
    claude = ClaudeSubstitute(answer("Tak."))
    client = start(claude)

    with monkeypatch.context() as broken_installation:
        # The import of the module that loads the SDK fails.
        broken_installation.setitem(
            sys.modules, "chess_analysis.assistant.claude_session", None
        )
        [(name, data)] = ask(client)

    assert (name, data["kind"]) == ("error", "unavailable")
    assert "ModuleNotFoundError" in data["message"]
    assert claude.clients == []
    assert ask(client) == [said("Tak."), DONE]


@pytest.mark.parametrize(
    "breakdown", [ProcessError("exit", exit_code=1), StreamEnd(), RuntimeError("boom")]
)
def test_a_broken_response_ends_with_an_error_and_a_new_client(start, breakdown):
    claude = ClaudeSubstitute(
        [init(), text("Zaczynam"), breakdown], answer("Od nowa.")
    )
    client = start(claude)

    events = ask(client)

    assert events[0] == said("Zaczynam")
    assert [name for name, _ in events] == ["text", "error"]
    assert events[1][1]["kind"] == "failed"
    assert claude.clients[0].disconnected
    assert ask(client) == [said("Od nowa."), DONE]


def test_a_silent_claude_is_given_up(start, monkeypatch):
    monkeypatch.setattr(claude_session, "_SILENCE_LIMIT_SECONDS", 0.05)
    claude = ClaudeSubstitute([init(), Pause()])

    events = ask(start(claude))

    assert [(name, data["kind"]) for name, data in events] == [("error", "timeout")]
    assert claude.clients[0].disconnected


def test_silence_during_a_tool_call_is_not_given_up(start, monkeypatch, explorer_fixture):
    monkeypatch.setattr(claude_session, "_SILENCE_LIMIT_SECONDS", 0.3)
    monkeypatch.setenv("LICHESS_TOKEN", "token")

    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(1.0)
        return httpx.Response(200, json=explorer_fixture("caro_kann_start")["body"])

    call = CallTool("opening_statistics", {"fen": CARO_KANN})
    claude = ClaudeSubstitute([init(), call, *answer("Gotowe.")[1:]])

    events = ask(start(claude, explorer_transport=httpx.MockTransport(slow)))

    assert events == [said("Gotowe."), DONE]
    assert [failed for _, failed in claude.clients[0].tool_results] == [False]


def interrupted_turn() -> list:
    """A turn that speaks, waits to be interrupted and then ends as the SDK ends it."""
    return [
        init(),
        text("Pierwsze."),
        Pause(),
        text("Resztka."),
        result(
            subtype="error_during_execution",
            is_error=True,
            terminal_reason="aborted_streaming",
        ),
    ]


def test_a_reader_who_leaves_interrupts_claude_and_keeps_the_conversation(serve):
    claude = ClaudeSubstitute(interrupted_turn(), answer("Druga odpowiedź."))
    client = serve(claude)

    with client.stream("POST", "/api/chat", json=body()) as response:
        assert next(events_of(response.iter_lines())) == said("Pierwsze.")

    assert claude.interrupted.wait(TIMEOUT_SECONDS)
    # Nothing of the interrupted turn opens the next answer.
    assert ask(client) == [said("Druga odpowiedź."), DONE]
    [only] = claude.clients
    assert only.interrupts == 1
    assert not only.disconnected


def test_a_reader_who_leaves_before_the_turn_begins_still_interrupts_it(serve):
    claude = ClaudeSubstitute(
        [Pause(0.5), *interrupted_turn()], answer("Druga odpowiedź.")
    )
    client = serve(claude)

    with client.stream("POST", "/api/chat", json=body()):
        wait_for(lambda: claude.prompts)

    assert claude.interrupted.wait(TIMEOUT_SECONDS)
    assert ask(client) == [said("Druga odpowiedź."), DONE]
    [only] = claude.clients
    assert not only.disconnected


def test_an_interrupt_that_does_not_end_the_turn_drops_the_client(serve, monkeypatch):
    monkeypatch.setattr(claude_session, "_INTERRUPT_LIMIT_SECONDS", 0.05)
    claude = ClaudeSubstitute(interrupted_turn(), answer("Nowy klient."))
    claude.interrupt_hangs = True
    client = serve(claude)

    with client.stream("POST", "/api/chat", json=body()) as response:
        next(events_of(response.iter_lines()))

    wait_for(lambda: claude.clients[0].disconnected)
    assert ask(client) == [said("Nowy klient."), DONE]
    assert len(claude.clients) == 2


def test_a_new_conversation_ends_the_answer_in_progress(serve):
    claude = ClaudeSubstitute(interrupted_turn(), answer("Od nowa."))
    client = serve(claude)

    with client.stream("POST", "/api/chat", json=body()) as response:
        events = events_of(response.iter_lines())
        assert next(events) == said("Pierwsze.")
        assert client.delete("/api/chat").status_code == 204
        rest = list(events)

    assert [(name, data["kind"]) for name, data in rest] == [("error", "interrupted")]
    assert claude.clients[0].interrupts == 1
    assert claude.clients[0].disconnected
    assert ask(client) == [said("Od nowa."), DONE]
    assert len(claude.clients) == 2


def test_a_second_question_waits_for_the_first_answer(serve):
    claude = ClaudeSubstitute(
        [init(), text("Pierwsza."), Pause(0.5), result()], answer("Druga.")
    )
    client = serve(claude)

    with client.stream("POST", "/api/chat", json=body(message="1")) as first:
        first_events = events_of(first.iter_lines())
        assert next(first_events) == said("Pierwsza.")
        second = ask(client, message="2")
        assert list(first_events) == [DONE]

    assert second == [said("Druga."), DONE]
    assert claude.clients[0].interrupts == 0


def test_a_question_left_while_it_waits_is_never_sent(serve):
    claude = ClaudeSubstitute(
        [init(), text("Pierwsza."), Pause(1.0), result()], answer("Trzecia.")
    )
    client = serve(claude)

    with client.stream("POST", "/api/chat", json=body(message="pierwsze")) as first:
        first_events = events_of(first.iter_lines())
        next(first_events)
        with client.stream("POST", "/api/chat", json=body(message="porzucone")):
            pass
        assert list(first_events) == [DONE]

    assert ask(client, message="trzecie") == [said("Trzecia."), DONE]
    assert [prompt.splitlines()[-1] for prompt in claude.prompts] == [
        "pierwsze",
        "trzecie",
    ]
    assert claude.clients[0].interrupts == 0


AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
GAME_CONTEXT = CallTool("get_game_context", {})


def game_id(number: int) -> str:
    return archive_game(number)["uuid"]


@pytest.fixture
def games(config_data) -> None:
    """Two games of the collection: 1.e4 e5 won as White, and 1.e4 c6 lost as Black.

    Their stored analysis keeps the application from analysing them.
    """
    first = archive_game(1) | {"pgn": "1. e4 e5 *"}
    second = archive_game(2, color="black", result="loss") | {"pgn": "1. e4 c6 *"}
    analysis = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [
            {"uci": "e2e4", "category": "book", "loss": 0.0, "clock": None},
            {"uci": "c7c6", "category": "blunder", "loss": 0.4, "clock": None},
        ],
        "positions": [{"cp": 0, "mate": None, "best": "e2e4"}] * 3,
    }
    # With the opening and the key that the application would give them.
    belongs = [{}, {"opening_id": "caro-kann", "variant_key": "a", "variant_split_move": 5}]
    selected = select_games([first, second], USERNAME).games
    GameStore(Path(config_data["data_dir"])).add(
        type(game).model_validate(game.model_dump() | {"analysis": analysis} | facts)
        for game, facts in zip(selected, belongs, strict=True)
    )


def ask_about(client, number: int, **change) -> list[tuple[str, dict]]:
    request = {"message": "Gdzie przegrałem tę partię?", "fen": AFTER_E4} | change
    response = client.post("/api/chat", json=request | {"game_id": game_id(number)})
    assert response.status_code == 200, response.text
    return list(events_of(response.text.splitlines()))


def test_a_question_about_a_game_carries_the_review_and_the_game_tool(start, games):
    show = CallTool(
        "show_line", {"fen": AFTER_E4, "moves": ["e5", "Nf3"], "caption": "Lepiej"}
    )
    claude = ClaudeSubstitute([init(), GAME_CONTEXT, show, *answer("Tu.")[1:]])

    events = ask_about(start(claude), 2)

    assert [name for name, _ in events] == ["board", "text", "done"]
    assert [move["san"] for move in events[0][1]["moves"]] == ["e5", "Nf3"]
    [prompt] = claude.prompts
    assert prompt == (
        "<kontekst_aplikacji>\n"
        f"Wyświetlana pozycja (FEN): {AFTER_E4}\n"
        "Na ruchu: czarne\n"
        "Przegląd partii, w której użytkownik grał czarnymi\n"
        "Debiut: Obrona Caro-Kann (ruchy wyjściowe: 1. e4 c6; użytkownik gra czarnymi)\n"
        "</kontekst_aplikacji>\n"
        "\n"
        "Gdzie przegrałem tę partię?"
    )
    [(told, failed), _] = claude.clients[0].tool_results
    assert not failed, told
    told = json.loads(told)
    assert [(move["move"], move["category"], move["loss"]) for move in told["moves"]] == [
        ("1.e4", "book", 0.0),
        ("1...c6", "blunder", 0.4),
    ]
    assert told["current"] == {"fen": AFTER_E4, "in_game": True, "ply": 1, "move": "1.e4"}
    assert told["result"]["user"] == "loss"
    # No repertoire is built here.
    assert told["departure"] is None


def test_a_conversation_about_a_game_has_the_instructions_for_it(start, games):
    claude = ClaudeSubstitute(answer("Tak."), answer("Tak."))
    client = start(claude)

    ask(client)
    ask_about(client, 1)

    repertoire_client, game_client = claude.clients
    game_prompt = game_client.options.system_prompt
    assert game_prompt != repertoire_client.options.system_prompt
    assert "po polsku" in game_prompt
    assert "wyłącznie z narzędzi" in game_prompt
    assert "get_game_context" in game_prompt
    assert "show_line" in game_prompt
    assert "get_game_context" not in repertoire_client.options.system_prompt
    # The same tools in both: specification 4.12.
    assert game_client.options.allowed_tools == repertoire_client.options.allowed_tools


def test_nothing_of_a_game_gets_into_the_conversation_about_the_repertoire(start, games):
    claude = ClaudeSubstitute(
        answer("Raz."),
        [init(), GAME_CONTEXT, *answer("Partia.")[1:]],
        [init(), GAME_CONTEXT, *answer("Dwa.")[1:]],
    )
    client = start(claude)

    ask(client)
    ask_about(client, 1)
    ask(client)

    repertoire_client, game_client = claude.clients
    assert [prompt.splitlines()[-1] for prompt in repertoire_client.prompts] == [
        "Co tutaj grać?",
        "Co tutaj grać?",
    ]
    assert not any("partii" in prompt for prompt in repertoire_client.prompts)
    assert len(game_client.prompts) == 1
    [(refusal, failed)] = repertoire_client.tool_results
    assert failed
    assert "nie dotyczy partii" in refusal


def test_each_game_has_a_conversation_of_its_own(start, games):
    claude = ClaudeSubstitute(answer("1"), answer("2"), answer("3"), answer("4"))
    client = start(claude)

    ask_about(client, 1)
    ask_about(client, 1, fen=CARO_KANN)
    assert len(claude.clients) == 1
    ask_about(client, 2)
    ask_about(client, 1)

    assert [len(made.prompts) for made in claude.clients] == [2, 1, 1]
    assert [made.disconnected for made in claude.clients] == [True, True, False]


@pytest.mark.parametrize("about_game", [True, False])
def test_a_new_conversation_ends_the_one_that_it_names(start, games, about_game):
    claude = ClaudeSubstitute(answer("Raz."), answer("Dwa."))
    client = start(claude)
    ask(client)
    ask_about(client, 1)

    params = {"game_id": game_id(1)} if about_game else {}
    response = client.delete("/api/chat", params=params)

    assert response.status_code == 204
    repertoire_client, game_client = claude.clients
    assert game_client.disconnected == about_game
    assert repertoire_client.disconnected != about_game


def test_stopping_the_application_ends_both_conversations(config_data, write_config, games):
    claude = ClaudeSubstitute(answer("Tak."), answer("Tak."))
    app = create_app(
        load_config(write_config(config_data)),
        claude_client=claude,
        chess_com_transport=httpx.MockTransport(ChessComSubstitute()),
    )

    with TestClient(app, base_url=OWN_ADDRESS) as client:
        ask(client)
        ask_about(client, 1)

    assert [made.disconnected for made in claude.clients] == [True, True]


@pytest.mark.parametrize(
    "change",
    [
        {"game_id": "00000000-0000-4000-8000-000000000099"},
        {"game_id": ""},
        {"game_id": 1},
        {"opening_id": "caro-kann"},
        {"variant_id": "advance"},
    ],
    ids=["unknown", "empty", "not text", "with an opening", "with a variant"],
)
def test_a_bad_question_about_a_game_starts_no_conversation(start, games, change):
    claude = ClaudeSubstitute()
    request = {"message": "?", "fen": AFTER_E4, "game_id": game_id(1)} | change

    response = start(claude).post("/api/chat", json=request)

    assert response.status_code == 422
    assert claude.clients == []


def test_choices_that_cannot_be_read_stop_a_question_about_a_game(
    start, games, config_data
):
    choices = Path(config_data["data_dir"]) / "choices" / "caro-kann.json"
    choices.parent.mkdir(parents=True)
    choices.write_text("not JSON", encoding="utf-8")
    claude = ClaudeSubstitute()

    response = start(claude).post(
        "/api/chat", json={"message": "?", "fen": AFTER_E4, "game_id": game_id(2)}
    )

    assert response.status_code == 500
    assert "caro-kann.json" in response.json()["detail"]
    assert claude.clients == []


def test_the_whole_of_a_long_game_reaches_claude(start, config_data):
    # 160 moves: the knights go out and back.
    pgn = " ".join(f"{number}. Nf3 Nf6 {number + 1}. Ng1 Ng8" for number in range(1, 161, 2))
    [game] = select_games([archive_game(3) | {"pgn": f"{pgn} *"}], USERNAME).games
    moves = [{"uci": "g1f3", "category": "inaccuracy", "loss": 0.0723, "clock": 590.5}] * 320
    analysis = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": moves,
        "positions": [{"cp": None, "mate": None, "best": None}] * 321,
    }
    GameStore(Path(config_data["data_dir"])).add(
        [type(game).model_validate(game.model_dump() | {"analysis": analysis})]
    )
    claude = ClaudeSubstitute([init(), GAME_CONTEXT, *answer("Długa.")[1:]])

    ask_about(start(claude), 3, fen=CARO_KANN)

    [(told, failed)] = claude.clients[0].tool_results
    assert not failed, told
    assert len(json.loads(told)["moves"]) == 320

    async def declared() -> dict:
        async with Client(claude.clients[0].options.mcp_servers["chess"]["instance"]) as server:
            tools = (await server.list_tools()).tools
        return next(tool for tool in tools if tool.name == "get_game_context").meta or {}

    # Above its default limit Claude Code puts a result in a file, which Claude cannot
    # read; a tool declares the size up to which its result reaches the model.
    assert asyncio.run(declared()).get("anthropic/maxResultSizeChars", 0) >= len(told)


FIND_GAMES = CallTool("find_position_games", {})


def played(number: int, pgn: str, *, ended: datetime | None = None, **facts):
    """A collected game that ended `number` hours ago unless said, analysed so that it
    is left alone.
    """
    ended = ended or datetime.now(UTC) - timedelta(hours=number)
    entry = archive_game(number, ended=ended, **facts) | {"pgn": f"{pgn} *"}
    [game] = select_games([entry], USERNAME).games
    plies = len([word for word in pgn.split() if not word.endswith(".")])
    analysis = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [{"uci": "d2d4", "category": "good", "loss": 0.0, "clock": None}] * plies,
        "positions": [{"cp": 0, "mate": None, "best": None}] * (plies + 1),
    }
    # With the opening and the key that the application would give it, as in `games`.
    belongs = {}
    if game.color == "black":
        belongs = {"opening_id": "caro-kann", "variant_key": "a", "variant_split_move": 5}
    return type(game).model_validate(game.model_dump() | {"analysis": analysis} | belongs)


@pytest.fixture
def caro_kann_games(config_data) -> None:
    """Games that reached the position after 1.e4 c6: two as Black and one as White."""
    GameStore(Path(config_data["data_dir"])).add(
        [
            played(1, "1. e4 c6 2. d4", color="white"),
            played(2, "1. e4 c6 2. Nc3", color="black", result="loss"),
            played(3, "1. e4 c6 2. d4 d5", color="black"),
        ]
    )


def found_games(client_of_claude) -> dict:
    """What `find_position_games` told Claude in its only call."""
    [result] = client_of_claude.tool_results
    return read_games(*result)


def read_games(reply: str, failed: bool) -> dict:
    """A result of `find_position_games`, with nothing of any opponent in it."""
    assert not failed, reply
    for secret in ("opponent-", USERNAME, "chess.com", "00000000-0000"):
        assert secret not in reply
    return json.loads(reply)


def test_the_repertoire_chat_finds_the_games_of_the_opening_s_colour(
    start, caro_kann_games
):
    claude = ClaudeSubstitute([init(), FIND_GAMES, *answer("Dwie.")[1:]])

    assert ask(start(claude)) == [said("Dwie."), DONE]

    result = found_games(claude.clients[0])
    assert result["fen"] == CARO_KANN
    assert result["record"] == {"wins": 1, "draws": 0, "losses": 1}
    assert [
        (game["next_move"], game["next_move_category"]) for game in result["games"]
    ] == [("Nc3", "good"), ("d4", "good")]


def test_the_game_chat_leaves_the_reviewed_game_out(start, caro_kann_games):
    claude = ClaudeSubstitute([init(), FIND_GAMES, *answer("Jedna.")[1:]])

    ask_about(start(claude), 2, fen=CARO_KANN)

    result = found_games(claude.clients[0])
    assert [game["next_move"] for game in result["games"]] == ["d4"]
    assert result["record"] == {"wins": 1, "draws": 0, "losses": 0}


def test_a_search_follows_the_position_of_each_question(start, caro_kann_games):
    turn = [init(), FIND_GAMES, *answer("Tak.")[1:]]
    claude = ClaudeSubstitute(turn, turn, turn)
    client = start(claude)

    ask(client)
    ask(client, fen=AFTER_D4)
    ask(client, opening_id=None)

    [first, second, third] = claude.clients[0].tool_results
    assert [json.loads(reply)["fen"] for reply, _ in (first, second)] == [CARO_KANN, AFTER_D4]
    assert [len(json.loads(reply)["games"]) for reply, _ in (first, second)] == [2, 1]
    # Without an opening and without a game there is no colour to search with.
    assert third[1]


def test_claude_gets_the_games_of_a_common_position_page_by_page(start, config_data):
    # At most five games end on one day, each with another next move.
    next_moves = ("d4", "Nc3", "Nf3", "c4", "d3")
    now = datetime.now(UTC)
    games, expected = [], []
    for number in range(1, 121):
        ended = now - timedelta(hours=5 * number)
        next_move = next_moves[number % len(next_moves)]
        pgn = f"1. e4 c6 2. {next_move}"
        games.append(played(number, pgn, ended=ended, color="black"))
        expected.append((ended.date().isoformat(), next_move))
    GameStore(Path(config_data["data_dir"])).add(games)
    later = [CallTool("find_position_games", {"page": page}) for page in (2, 3)]
    claude = ClaudeSubstitute([init(), FIND_GAMES, *later, *answer("Dużo.")[1:]])

    ask(start(claude))

    replies = claude.clients[0].tool_results
    pages = [read_games(*reply) for reply in replies]
    assert [len(page["games"]) for page in pages] == [50, 50, 20]
    assert [page["has_next_page"] for page in pages] == [True, True, False]
    assert [page["matching_games"] for page in pages] == [120, 120, 120]
    assert [page["record"] for page in pages] == [{"wins": 120, "draws": 0, "losses": 0}] * 3
    assert [
        (game["date"], game["next_move"]) for page in pages for game in page["games"]
    ] == expected
    # A longer result would go into a file, which Claude cannot read.
    assert max(len(reply) for reply, _ in replies) < 50_000


def test_both_chats_search_the_range_of_the_page_and_name_its_missing_months(
    start, caro_kann_games
):
    turn = [init(), FIND_GAMES, *answer("Tak.")[1:]]
    claude = ClaudeSubstitute(turn, turn)
    chess_com = ChessComSubstitute()
    # A past month of the range that chess.com does not give, so it stays missing.
    lacking = f"{datetime.now(UTC) - timedelta(days=45):%Y-%m}"
    chess_com.month_replies[lacking] = httpx.Response(500)
    client = start(claude, chess_com_transport=httpx.MockTransport(chess_com))
    chosen = {"days": 90, "max_move": 12}
    assert client.put("/api/settings/position-search", json=chosen).status_code == 200

    def page_names_missing() -> list[str]:
        params = {"fen": CARO_KANN, "color": "black"}
        return client.get("/api/position-games", params=params).json()["missing_months"]

    # The application fetches the months of the range, the newest first.
    oldest = f"{datetime.now(UTC) - timedelta(days=90):%Y-%m}"
    wait_for(lambda: oldest not in page_names_missing())

    ask(client)
    ask_about(client, 2, fen=CARO_KANN)

    missing = page_names_missing()
    assert lacking in missing
    repertoire_chat, game_chat = claude.clients
    for client_of_claude in (repertoire_chat, game_chat):
        told = found_games(client_of_claude)
        assert (told["settings"], told["missing_months"]) == (chosen, missing)
