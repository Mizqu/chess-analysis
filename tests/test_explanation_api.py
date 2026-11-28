"""Explanations of variants (specification 4.7) with a substitute for Claude."""

import io
import os
from pathlib import Path

import chess.pgn
import pytest
from claude_substitute import (
    CallTool,
    ClaudeSubstitute,
    Pause,
    StreamEnd,
    answer,
    init,
    result,
    text,
)
from fastapi.testclient import TestClient
from repertoire_fakes import CARO_KANN
from repertoire_samples import mistake, repertoire, variant
from served_app import TIMEOUT_SECONDS, events_of, serve, wait_for  # noqa: F401

from chess_analysis.config import load_config
from chess_analysis.repertoire.explanations import ExplanationStore
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
START = "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
AFTER_D4_D5 = "rnbqkbnr/pp2pppp/2p5/3p4/3PP3/8/PPP2PPP/RNBQKBNR w KQkq - 0 3"
EXPLANATION = "Struktura pionów\nŁańcuch c6-d5."
DONE = ("done", {})


def said(piece: str) -> tuple[str, dict]:
    return "text", {"text": piece}


@pytest.fixture(autouse=True)
def environment(monkeypatch) -> None:
    """A copy of the environment, so that the application's removals end with the test."""
    monkeypatch.setattr(os, "environ", dict(os.environ))


@pytest.fixture
def data_dir(config_data) -> Path:
    return Path(config_data["data_dir"])


@pytest.fixture
def store_variants(data_dir):
    """Store a Caro-Kann repertoire with the variants `advance` and `exchange`."""

    def store(advance: str = "d4 d5", **changes):
        mistakes = [mistake("e4 c6", "Qh5", "d5", share=0.04, loss=0.3, opening=CARO_KANN)]
        built = repertoire(
            variant("advance", advance, *mistakes, opening=CARO_KANN, **changes),
            variant("exchange", "d4 d5 exd5", opening=CARO_KANN),
            opening=CARO_KANN,
        )
        RepertoireStore(data_dir).save(built)
        return built

    store()
    return store


@pytest.fixture
def start(config_data, write_config, store_variants):
    """A running application over a substitute for Claude, with the stored variants."""
    running: list[TestClient] = []

    def run(claude: ClaudeSubstitute) -> TestClient:
        app = create_app(load_config(write_config(config_data)), claude_client=claude)
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        running.append(client)
        return client

    yield run
    for client in running:
        client.__exit__(None, None, None)


def url(variant_id: str = "advance", opening_id: str = "caro-kann") -> str:
    return f"/api/openings/{opening_id}/variants/{variant_id}/explanation"


def explain(client, variant_id: str = "advance", regenerate: bool = False):
    response = client.post(url(variant_id), json={"regenerate": regenerate})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return list(events_of(response.text.splitlines()))


def shown(client) -> dict[str, str | None]:
    """The explanation of every variant, as the repertoire shows it."""
    response = client.get("/api/openings/caro-kann")
    assert response.status_code == 200
    return {entry["id"]: entry["explanation"] for entry in response.json()["variants"]}


def exported(client) -> str:
    response = client.get("/api/openings/caro-kann/pgn")
    assert response.status_code == 200
    return response.content.decode("utf-8")


def test_an_explanation_is_streamed_and_saved_for_its_variant(start):
    client = start(ClaudeSubstitute(answer("Struktura pionów\n", "Łańcuch c6-d5.")))

    events = explain(client)

    assert events == [said("Struktura pionów\n"), said("Łańcuch c6-d5."), DONE]
    assert shown(client) == {"advance": EXPLANATION, "exchange": None}


def test_a_saved_explanation_is_given_again_without_asking_claude(start):
    claude = ClaudeSubstitute(answer(EXPLANATION))
    client = start(claude)
    explain(client)

    again = explain(client)

    assert again == [said(EXPLANATION), DONE]
    assert len(claude.prompts) == 1


def test_a_saved_explanation_outlives_the_application(start):
    explain(start(ClaudeSubstitute(answer(EXPLANATION))))
    claude = ClaudeSubstitute()

    restarted = start(claude)

    assert shown(restarted)["advance"] == EXPLANATION
    assert explain(restarted) == [said(EXPLANATION), DONE]
    assert claude.clients == []


def test_regenerating_replaces_the_saved_explanation(start):
    claude = ClaudeSubstitute(answer("Stare."), answer("Nowe."))
    client = start(claude)
    explain(client)

    events = explain(client, regenerate=True)

    assert events == [said("Nowe."), DONE]
    assert shown(client)["advance"] == "Nowe."


def test_each_variant_keeps_its_own_explanation(start):
    client = start(ClaudeSubstitute(answer("O pierwszym."), answer("O drugim.")))

    explain(client, "advance")
    explain(client, "exchange")

    assert shown(client) == {"advance": "O pierwszym.", "exchange": "O drugim."}


@pytest.mark.parametrize("changed", ["d4 e6", "d4", "d4 d5 e5"])
def test_an_explanation_is_not_shown_after_the_main_line_changed(
    start, store_variants, changed
):
    claude = ClaudeSubstitute(answer("Stare."), answer("Nowe."))
    client = start(claude)
    explain(client)

    store_variants(advance=changed)

    assert shown(client)["advance"] is None
    assert "Stare." not in exported(client)
    assert explain(client) == [said("Nowe."), DONE]
    assert shown(client)["advance"] == "Nowe."


def test_an_explanation_stays_when_a_rebuild_keeps_the_main_line(start, store_variants):
    client = start(ClaudeSubstitute(answer(EXPLANATION)))
    explain(client)

    store_variants(share=0.2, low_data=True)

    assert shown(client)["advance"] == EXPLANATION


def test_the_export_ends_the_variant_with_its_explanation(start):
    client = start(ClaudeSubstitute(answer(EXPLANATION)))
    explain(client)

    file = io.StringIO(exported(client))

    first, second = chess.pgn.read_game(file), chess.pgn.read_game(file)
    assert first.end().comment == f"Pozycja docelowa.\n\nWyjaśnienie Claude'a:\n{EXPLANATION}"
    assert second.end().comment == "Pozycja docelowa."


def test_claude_is_asked_about_the_target_position_of_the_variant(start):
    call = CallTool("get_study_context", {})
    claude = ClaudeSubstitute([init(), call, *answer(EXPLANATION)[1:]])

    explain(start(claude))

    [prompt] = claude.prompts
    assert f"Wyświetlana pozycja (FEN): {AFTER_D4_D5}\n" in prompt
    assert "Wariant: advance\n" in prompt
    # The sections of the specification, in its order.
    headings = [
        "Struktura pionów",
        "Rozstawienie figur",
        "Plan na dalszą grę",
        "Błędy przeciwnika",
    ]
    places = [prompt.index(f"\n{heading}\n") for heading in headings]
    assert places == sorted(places)
    [(reply, failed)] = claude.clients[0].tool_results
    assert not failed
    assert START in reply
    assert "Qh5" in reply


def test_a_line_shown_while_explaining_is_streamed_but_not_saved(start):
    call = CallTool("show_line", {"fen": START, "moves": ["d4"], "caption": "Centrum"})
    claude = ClaudeSubstitute([init(), call, *answer(EXPLANATION)[1:]])
    client = start(claude)

    events = explain(client)

    assert [name for name, _ in events] == ["board", "text", "done"]
    assert shown(client)["advance"] == EXPLANATION


def test_every_explanation_has_a_conversation_apart_from_the_chat(start):
    claude = ClaudeSubstitute(
        answer("Czat."), answer("Raz."), answer("Dwa."), answer("Dalej czat.")
    )
    client = start(claude)
    question = {"message": "Co tutaj grać?", "fen": START}
    client.post("/api/chat", json=question)

    explain(client)
    explain(client, regenerate=True)
    client.post("/api/chat", json=question)

    chat, first, second = claude.clients
    assert [len(client.prompts) for client in claude.clients] == [2, 1, 1]
    wait_for(lambda: first.disconnected and second.disconnected)
    assert not chat.disconnected


def failing_turns() -> list:
    failure = result(is_error=True, api_error_status=429)
    return [
        [init(), failure],
        [init(), text("Pół"), failure],
        [init(), text("Pół"), StreamEnd()],
        [init(), text("Pół"), RuntimeError("boom")],
    ]


@pytest.mark.parametrize(
    "turn", failing_turns(), ids=["no text", "failed", "no result", "broken"]
)
def test_an_incomplete_explanation_is_not_saved(start, turn):
    client = start(ClaudeSubstitute(turn))

    events = explain(client)

    assert events[-1][0] == "error"
    assert "done" not in [name for name, _ in events]
    assert shown(client)["advance"] is None


def test_a_failed_regeneration_keeps_the_saved_explanation(start):
    failure = [init(), text("Pół"), result(is_error=True, api_error_status=429)]
    client = start(ClaudeSubstitute(answer(EXPLANATION), failure))
    explain(client)

    explain(client, regenerate=True)

    assert shown(client)["advance"] == EXPLANATION


@pytest.mark.parametrize("turn", [answer(), answer(" \n")], ids=["nothing", "blank"])
def test_an_empty_explanation_is_an_error(start, turn):
    client = start(ClaudeSubstitute(turn))

    name, data = explain(client)[-1]

    assert (name, data["kind"]) == ("error", "failed")
    assert shown(client)["advance"] is None


def test_an_explanation_that_cannot_be_saved_ends_with_the_reason(start, monkeypatch):
    def full(*arguments):
        raise OSError("no space left")

    monkeypatch.setattr(ExplanationStore, "save", full)
    client = start(ClaudeSubstitute(answer(EXPLANATION)))

    events = explain(client)

    assert [name for name, _ in events] == ["text", "error"]
    assert events[-1][1]["kind"] == "not_saved"
    assert "no space left" in events[-1][1]["message"]


@pytest.mark.parametrize("content", ["{", '{"schema_version": 99, "variants": {}}'])
def test_an_unusable_file_counts_as_empty_and_is_replaced(start, data_dir, content):
    path = data_dir / "explanations" / "caro-kann.json"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    client = start(ClaudeSubstitute(answer(EXPLANATION)))
    assert shown(client)["advance"] is None
    assert "Wyjaśnienie" not in exported(client)

    explain(client)

    assert shown(client)["advance"] == EXPLANATION


@pytest.mark.parametrize(
    "path",
    [
        url("french"),
        url(opening_id="french"),
        # Not built.
        url(opening_id="english"),
    ],
    ids=["unknown variant", "unknown opening", "unbuilt opening"],
)
def test_there_is_nothing_to_explain(start, path):
    claude = ClaudeSubstitute()

    response = start(claude).post(path, json={"regenerate": False})

    assert response.status_code == 404
    assert claude.clients == []


@pytest.mark.parametrize("body", [{}, {"regenerate": "yes"}, {"regenerate": None}])
def test_a_request_says_whether_to_regenerate(start, body):
    claude = ClaudeSubstitute()

    response = start(claude).post(url(), json=body)

    assert response.status_code == 422
    assert claude.clients == []


def interrupted_turn(ending) -> list:
    """A turn that speaks, waits to be interrupted and then ends with `ending`."""
    return [init(), text("Niepełne"), Pause(), text(" i reszta."), ending]


@pytest.mark.parametrize(
    "ending",
    [
        result(
            subtype="error_during_execution",
            is_error=True,
            terminal_reason="aborted_streaming",
        ),
        # Claude finished just as the interrupt reached it.
        result(),
    ],
    ids=["aborted", "completed"],
)
def test_an_interrupted_stream_saves_nothing(serve, store_variants, ending):
    claude = ClaudeSubstitute(interrupted_turn(ending), answer(EXPLANATION))
    client = serve(claude)

    with client.stream("POST", url(), json={"regenerate": False}) as response:
        assert next(events_of(response.iter_lines())) == said("Niepełne")

    assert claude.interrupted.wait(TIMEOUT_SECONDS)
    # The interrupted answer is over once its client is gone.
    wait_for(lambda: claude.clients[0].disconnected)
    assert shown(client)["advance"] is None
    assert explain(client) == [said(EXPLANATION), DONE]
    assert shown(client)["advance"] == EXPLANATION


def test_a_new_conversation_leaves_an_explanation_running(serve, store_variants):
    claude = ClaudeSubstitute(
        [init(), text("Początek"), Pause(0.5), text(" i koniec."), result()]
    )
    client = serve(claude)

    with client.stream("POST", url(), json={"regenerate": False}) as response:
        events = events_of(response.iter_lines())
        assert next(events) == said("Początek")
        assert client.delete("/api/chat").status_code == 204
        rest = list(events)

    assert rest == [said(" i koniec."), DONE]
    assert shown(client)["advance"] == "Początek i koniec."
