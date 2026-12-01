"""The conversation of the opening catalog (position games specification 4.7), with a
substitute for Claude."""

import asyncio
import json
import os
from pathlib import Path

import chess
import pytest
from chess_com_substitute import USERNAME, archive_game
from claude_substitute import CallTool, ClaudeSubstitute, answer, init
from fastapi.testclient import TestClient
from mcp.client import Client
from repertoire_fakes import CARO_KANN, ENGLISH
from repertoire_samples import repertoire, variant
from served_app import events_of

from chess_analysis.catalog.descriptions import (
    DescriptionContent,
    DescriptionStore,
    RecordedContent,
)
from chess_analysis.config import load_config
from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
# Positions of the main line of `advance`: after 1. e4 c6, and its catalog position,
# after 3. e5 Bf5.
START = "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
TARGET = "rn1qkbnr/pp2pppp/2p5/3pPb2/3P4/8/PPP2PPP/RNBQKBNR w KQkq - 1 4"
# The tools of the catalog's conversation: exactly these (specification 4.7).
CATALOG_TOOLS = [
    "mcp__chess__get_study_context",
    "mcp__chess__analyze_position",
    "mcp__chess__opening_statistics",
    "mcp__chess__show_line",
    "mcp__chess__find_position_games",
]
BISHOP = {"square": "f5", "kind": "strong", "note": "Goniec wyszedł przed łańcuch."}
PAWN = {"square": "e5", "kind": "weak", "note": "Można go podważyć."}
MOTIFS = ["Łańcuch c6-d5.", "Podważenie c5."]
RECORDED = RecordedContent.model_validate(
    {
        "motifs": MOTIFS,
        "pieces": [BISHOP | {"color": "black"}, PAWN | {"color": "white"}],
    }
)
SAVED = DescriptionContent.model_validate({"motifs": MOTIFS, "pieces": [BISHOP, PAWN]})
# The position of that description: the first four FEN fields of TARGET.
DESCRIBED = "rn1qkbnr/pp2pppp/2p5/3pPb2/3P4/8/PPP2PPP/RNBQKBNR w KQkq -"
# What Claude is told of that description while it is about the catalog position.
GENERATED = {
    "fen": DESCRIBED,
    "motifs": MOTIFS,
    "pieces": [BISHOP, PAWN],
    "state": "generated",
    "outdated": False,
}
STUDY_CONTEXT = CallTool("get_study_context", {})
DONE = ("done", {})


@pytest.fixture(autouse=True)
def environment(monkeypatch) -> None:
    """A copy of the environment, so that the application's removals end with the test."""
    monkeypatch.setattr(os, "environ", dict(os.environ))


@pytest.fixture
def data_dir(config_data) -> Path:
    # Main lines of a few moves: the catalog position follows the user's third.
    config_data["repertoire"] |= {"min_move": 1, "target_move": 4}
    config_data["catalog"]["position_move"] = 3
    return Path(config_data["data_dir"])


@pytest.fixture
def store_variants(data_dir):
    """Store the repertoires: `advance` and `exchange` of the Caro-Kann, `botvinnik`
    of the English."""

    def store(advance: str = "d4 d5 e5 Bf5 Nf3 e6") -> None:
        repertoires = RepertoireStore(data_dir)
        repertoires.save(
            repertoire(
                variant("advance", advance, opening=CARO_KANN),
                variant("exchange", "d4 d5 exd5 cxd5", opening=CARO_KANN),
                opening=CARO_KANN,
            )
        )
        repertoires.save(repertoire(variant("botvinnik", "e5 Nc3 Nc6", opening=ENGLISH)))

    store()
    return store


def describe(data_dir: Path) -> None:
    """Save Claude's description of the catalog position of `advance`."""
    DescriptionStore(data_dir).record_generated(
        "caro-kann", "advance", chess.Board(TARGET), RECORDED, replacing=None
    )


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


def body(**change) -> dict:
    return {
        "message": "Jaki jest tu plan?",
        "fen": TARGET,
        "opening_id": "caro-kann",
        "variant_id": "advance",
        "catalog": True,
    } | change


def post(client, request: dict) -> list[tuple[str, dict]]:
    response = client.post("/api/chat", json=request)
    assert response.status_code == 200, response.text
    return list(events_of(response.text.splitlines()))


def ask(client, **change) -> list[tuple[str, dict]]:
    """A question of the catalog."""
    return post(client, body(**change))


def ask_about_the_repertoire(client) -> list[tuple[str, dict]]:
    return post(client, {"message": "Repertuar?", "fen": START, "opening_id": "caro-kann"})


def ask_about_the_game(client) -> list[tuple[str, dict]]:
    return post(
        client, {"message": "Partia?", "fen": START, "game_id": archive_game(1)["uuid"]}
    )


@pytest.fixture
def games(data_dir) -> None:
    """Two games that reached the position after 1. e4 c6: as Black and as White."""
    entries = [
        archive_game(1, color="black", result="loss") | {"pgn": "1. e4 c6 2. d4 *"},
        archive_game(2, color="white") | {"pgn": "1. e4 c6 2. Nc3 *"},
    ]
    GameStore(data_dir).add(select_games(entries, USERNAME).games)


def test_a_question_carries_the_opening_the_variant_and_the_position(start):
    claude = ClaudeSubstitute(answer("Atakuj."))

    events = ask(start(claude))

    assert events == [("text", {"text": "Atakuj."}), DONE]
    assert claude.prompts == [
        "<kontekst_aplikacji>\n"
        f"Wyświetlana pozycja (FEN): {TARGET}\n"
        "Na ruchu: białe\n"
        "Debiut: Obrona Caro-Kann (ruchy wyjściowe: 1. e4 c6; użytkownik gra czarnymi)\n"
        "Wariant: advance\n"
        "</kontekst_aplikacji>\n"
        "\n"
        "Jaki jest tu plan?"
    ]


def test_claude_is_remembered_across_variants_and_openings(start):
    claude = ClaudeSubstitute(answer("1"), answer("2"), answer("3"))
    client = start(claude)

    ask(client, message="pierwsze")
    ask(client, message="drugie", variant_id="exchange", fen=START)
    ask(
        client,
        message="trzecie",
        opening_id="english",
        variant_id="botvinnik",
        fen=ENGLISH.position().fen(),
    )

    [conversation] = claude.clients
    assert not conversation.disconnected
    assert [prompt.splitlines()[-1] for prompt in conversation.prompts] == [
        "pierwsze",
        "drugie",
        "trzecie",
    ]
    assert "Debiut: Partia angielska" in conversation.prompts[2]
    assert "Wariant: botvinnik" in conversation.prompts[2]


def test_each_of_the_three_conversations_hears_only_its_own_questions(start, games):
    claude = ClaudeSubstitute(*(answer(str(number)) for number in range(6)))
    client = start(claude)

    for _ in range(2):
        ask(client)
        ask_about_the_repertoire(client)
        ask_about_the_game(client)

    assert [
        [prompt.splitlines()[-1] for prompt in made.prompts] for made in claude.clients
    ] == [
        ["Jaki jest tu plan?"] * 2,
        ["Repertuar?"] * 2,
        ["Partia?"] * 2,
    ]


@pytest.mark.parametrize(
    ("params", "ended"),
    [
        ({"catalog": "true"}, [True, False, False]),
        ({}, [False, True, False]),
        ({"catalog": "false"}, [False, True, False]),
        ({"game_id": archive_game(1)["uuid"]}, [False, False, True]),
    ],
    ids=["catalog", "repertoire", "repertoire, said not the catalog", "game"],
)
def test_a_new_conversation_ends_only_the_one_that_it_names(start, games, params, ended):
    claude = ClaudeSubstitute(*(answer("Tak.") for _ in range(4)))
    client = start(claude)
    ask(client)
    ask_about_the_repertoire(client)
    ask_about_the_game(client)

    response = client.delete("/api/chat", params=params)

    assert response.status_code == 204
    # In the order of the questions: catalog, repertoire, game.
    assert [made.disconnected for made in claude.clients] == ended


def test_after_a_new_conversation_the_catalog_starts_with_a_new_client(start):
    claude = ClaudeSubstitute(answer("Raz."), answer("Dwa."))
    client = start(claude)
    ask(client)

    assert client.delete("/api/chat", params={"catalog": True}).status_code == 204
    ask(client)

    assert [len(made.prompts) for made in claude.clients] == [1, 1]


def test_a_new_conversation_cannot_name_both_the_catalog_and_a_game(start, games):
    claude = ClaudeSubstitute(answer("Tak."), answer("Tak."))
    client = start(claude)
    ask(client)
    ask_about_the_game(client)

    response = client.delete(
        "/api/chat", params={"catalog": True, "game_id": archive_game(1)["uuid"]}
    )

    assert response.status_code == 422
    assert [made.disconnected for made in claude.clients] == [False, False]


def test_stopping_the_application_ends_the_conversation(
    config_data, write_config, store_variants
):
    claude = ClaudeSubstitute(answer("Tak."))
    app = create_app(load_config(write_config(config_data)), claude_client=claude)

    with TestClient(app, base_url=OWN_ADDRESS) as client:
        ask(client)

    assert claude.clients[0].disconnected


@pytest.mark.parametrize(
    "change",
    [
        {"opening_id": None},
        {"variant_id": None},
        {"opening_id": None, "variant_id": None},
        {"game_id": archive_game(1)["uuid"]},
        {"opening_id": None, "variant_id": None, "game_id": archive_game(1)["uuid"]},
        {"opening_id": "sicilian"},
        {"variant_id": "panov"},
        {"opening_id": "english"},
        {"fen": "not a position"},
        {"catalog": "yes"},
        {"catalog": None},
    ],
    ids=[
        "without an opening",
        "without a variant",
        "without both",
        "with a game",
        "a game alone",
        "unknown opening",
        "unknown variant",
        "variant of another opening",
        "bad position",
        "not a boolean",
        "null",
    ],
)
def test_a_bad_question_starts_no_conversation(start, games, change):
    claude = ClaudeSubstitute()

    response = start(claude).post("/api/chat", json=body(**change))

    assert response.status_code == 422, response.text
    assert claude.clients == []


def test_a_question_about_an_opening_that_is_not_built_is_rejected(
    start, data_dir, store_variants
):
    claude = ClaudeSubstitute()
    client = start(claude)
    (data_dir / "repertoires" / "caro-kann.json").unlink()

    response = client.post("/api/chat", json=body())

    assert response.status_code == 422
    assert claude.clients == []


def told(claude: ClaudeSubstitute) -> list[dict]:
    """What the tools of the one conversation told Claude."""
    [conversation] = claude.clients
    for reply, failed in conversation.tool_results:
        assert not failed, reply
    return [json.loads(reply) for reply, _ in conversation.tool_results]


def context_turn() -> list:
    return [init(), STUDY_CONTEXT, *answer("Tak.")[1:]]


def test_the_context_tool_tells_the_variant_and_that_it_has_no_description(start):
    claude = ClaudeSubstitute(context_turn())

    ask(start(claude))

    [context] = told(claude)
    assert set(context) == {"position", "opening", "variant", "catalog_description"}
    assert context["position"] == {"fen": TARGET, "side_to_move": "white"}
    assert context["opening"] == {"name": "Obrona Caro-Kann", "user_color": "black"}
    assert context["variant"]["name"] == "advance"
    assert context["catalog_description"] is None


def test_the_context_tool_tells_the_description_of_the_asked_variant(start, data_dir):
    describe(data_dir)
    claude = ClaudeSubstitute(context_turn(), context_turn())
    client = start(claude)

    # The description belongs to the variant, whatever position of it is displayed.
    ask(client, fen=START)
    ask(client, variant_id="exchange", fen=START)

    first, second = told(claude)
    assert first["catalog_description"] == GENERATED
    assert second["catalog_description"] is None


@pytest.mark.parametrize(("approved", "state"), [(False, "edited"), (True, "approved")])
def test_a_question_tells_the_description_as_the_user_has_changed_it(
    start, data_dir, approved, state
):
    describe(data_dir)
    claude = ClaudeSubstitute(context_turn(), context_turn())
    client = start(claude)
    ask(client)
    change = {"motifs": ["Mój motyw."], "pieces": [PAWN], "approved": approved}

    response = client.put(
        "/api/catalog/caro-kann/variants/advance/description", json=change
    )
    assert response.status_code == 200, response.text
    ask(client)

    first, second = told(claude)
    assert first["catalog_description"] == GENERATED
    assert second["catalog_description"] == {
        "fen": DESCRIBED,
        "motifs": ["Mój motyw."],
        "pieces": [PAWN],
        "state": state,
        "outdated": False,
    }


def test_a_description_of_an_earlier_catalog_position_is_told_as_outdated(
    start, data_dir, store_variants
):
    describe(data_dir)
    claude = ClaudeSubstitute(context_turn())
    client = start(claude)
    # A rebuild that changes the catalog position of `advance`.
    store_variants(advance="d4 d5 Nc3 dxe4 Nxe4 Bf5")

    ask(client, fen=START)

    [context] = told(claude)
    # The squares still belong to the earlier catalog position, which is named.
    assert context["catalog_description"] == GENERATED | {"outdated": True}


@pytest.mark.parametrize("ask_elsewhere", ["repertoire", "game"])
def test_the_other_chats_are_not_told_of_a_description(
    start, data_dir, games, ask_elsewhere
):
    describe(data_dir)
    claude = ClaudeSubstitute(context_turn())
    question = {"message": "?", "fen": TARGET}
    if ask_elsewhere == "repertoire":
        question |= {"opening_id": "caro-kann", "variant_id": "advance"}
    else:
        question |= {"game_id": archive_game(1)["uuid"]}

    post(start(claude), question)

    [context] = told(claude)
    assert set(context) == {"position", "opening", "variant"}


class ChangingWhileAnswering(ClaudeSubstitute):
    """Makes `change` after a question is asked and before Claude calls a tool."""

    def __init__(self, *turns: list, change) -> None:
        super().__init__(*turns)
        self._change = change

    def __call__(self, options):
        client = super().__call__(options)
        send = client.query

        async def query(prompt: str) -> None:
            self._change()
            await send(prompt)

        client.query = query
        return client


def test_the_description_is_the_one_saved_when_the_question_was_asked(start, data_dir):
    describe(data_dir)

    def approve() -> None:
        DescriptionStore(data_dir).change(
            "caro-kann", "advance", SAVED, approved=True
        )

    claude = ChangingWhileAnswering(context_turn(), change=approve)

    ask(start(claude))

    [context] = told(claude)
    assert context["catalog_description"] == GENERATED
    saved = DescriptionStore(data_dir).description("caro-kann", "advance")
    assert saved.state == "approved"


def test_a_description_that_cannot_be_read_stops_the_question(start, data_dir):
    claude = ClaudeSubstitute()
    client = start(claude)
    path = data_dir / "catalog" / "caro-kann.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not JSON", encoding="utf-8")

    response = client.post("/api/chat", json=body())

    assert response.status_code == 500
    assert "caro-kann.json" in response.json()["detail"]
    assert claude.clients == []
    assert path.read_text(encoding="utf-8") == "not JSON"


def served(options) -> list[str]:
    async def listed() -> list[str]:
        async with Client(options.mcp_servers["chess"]["instance"]) as server:
            return [tool.name for tool in (await server.list_tools()).tools]

    return [f"mcp__chess__{name}" for name in asyncio.run(listed())]


def test_the_conversation_has_exactly_the_tools_of_the_catalog(start):
    claude = ClaudeSubstitute(answer("Tak."))

    ask(start(claude))

    options = claude.clients[0].options
    assert options.allowed_tools == CATALOG_TOOLS
    assert served(options) == CATALOG_TOOLS
    assert "catalog_description" in options.system_prompt
    assert "find_position_games" in options.system_prompt
    assert "get_game_context" not in options.system_prompt


def test_claude_cannot_change_a_description_from_the_conversation(start, data_dir):
    describe(data_dir)
    path = data_dir / "catalog" / "caro-kann.json"
    before = path.read_bytes()
    record = CallTool(
        "record_catalog_description",
        RECORDED.model_dump(mode="json") | {"motifs": ["Inny motyw."]},
    )
    claude = ClaudeSubstitute([init(), record, *answer("Nie mogę.")[1:]])

    assert ask(start(claude))[-1] == DONE

    [(reply, failed)] = claude.clients[0].tool_results
    assert failed, reply
    assert path.read_bytes() == before


def test_a_line_that_claude_shows_reaches_the_reader(start):
    show = CallTool("show_line", {"fen": TARGET, "moves": ["Nf3"], "caption": "Rozwój"})
    claude = ClaudeSubstitute([init(), show, *answer("Tak.")[1:]])

    events = ask(start(claude))

    assert [name for name, _ in events] == ["board", "text", "done"]
    assert [move["san"] for move in events[0][1]["moves"]] == ["Nf3"]


def test_claude_finds_the_games_of_the_opening_s_colour(start, games):
    find = CallTool("find_position_games", {})
    claude = ClaudeSubstitute([init(), find, *answer("Jedna.")[1:]])

    ask(start(claude), fen=START)

    [(reply, failed)] = claude.clients[0].tool_results
    assert not failed, reply
    assert "opponent-" not in reply
    result = json.loads(reply)
    assert result["record"] == {"wins": 0, "draws": 0, "losses": 1}
    assert [game["next_move"] for game in result["games"]] == ["d4"]
