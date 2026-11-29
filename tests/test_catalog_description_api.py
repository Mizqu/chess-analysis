"""Catalog descriptions (specification 4.14) with a substitute for Claude."""

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import chess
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
from mcp.client import Client
from repertoire_fakes import CARO_KANN
from repertoire_samples import repertoire, variant
from served_app import TIMEOUT_SECONDS, events_of, serve, wait_for  # noqa: F401

from chess_analysis.__main__ import main
from chess_analysis.catalog.descriptions import DescriptionStore, RecordedContent
from chess_analysis.config import load_config
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
# The catalog position of `advance`: after Black's third move, 1. e4 c6 2. d4 d5 3. e5 Bf5.
TARGET = "rn1qkbnr/pp2pppp/2p5/3pPb2/3P4/8/PPP2PPP/RNBQKBNR w KQkq -"
# The tools of a description (specification 4.12).
DESCRIPTION_TOOLS = [
    "mcp__chess__get_study_context",
    "mcp__chess__get_game_context",
    "mcp__chess__analyze_position",
    "mcp__chess__opening_statistics",
    "mcp__chess__show_line",
    "mcp__chess__record_catalog_description",
]
RECORD = "record_catalog_description"
BISHOP = {"square": "f5", "kind": "strong", "note": "Goniec wyszedł przed łańcuch."}
PAWN = {"square": "e5", "kind": "weak", "note": "Można go podważyć."}
CONTENT = {"motifs": ["Łańcuch c6-d5.", "Podważenie c5."], "pieces": [BISHOP, PAWN]}
OTHER = {"motifs": ["Nowy motyw."], "pieces": [PAWN]}
# The same descriptions as Claude records them, with the colour of every piece.
BLACK_BISHOP = BISHOP | {"color": "black"}
WHITE_PAWN = PAWN | {"color": "white"}
RECORDED = CONTENT | {"pieces": [BLACK_BISHOP, WHITE_PAWN]}
RECORDED_OTHER = OTHER | {"pieces": [WHITE_PAWN]}
GENERATED = CONTENT | {"state": "generated", "position": TARGET}
DONE = ("done", {})


def recording(arguments: dict = RECORDED, say: str = "Opis zapisany.") -> list:
    """A turn that records a description and says so."""
    return [init(), CallTool(RECORD, arguments), *answer(say)[1:]]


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
    """Store a Caro-Kann repertoire with the variants `advance` and `exchange`."""

    def store(advance: str = "d4 d5 e5 Bf5 Nf3 e6") -> None:
        built = repertoire(
            variant("advance", advance, opening=CARO_KANN),
            variant("exchange", "d4 d5 exd5 cxd5", opening=CARO_KANN),
            opening=CARO_KANN,
        )
        RepertoireStore(data_dir).save(built)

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
    return f"/api/catalog/{opening_id}/variants/{variant_id}/description"


def generate(client, variant_id: str = "advance", regenerate: bool = False):
    response = client.post(url(variant_id), json={"regenerate": regenerate})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return list(events_of(response.text.splitlines()))


def change(client, content: dict = CONTENT, approved: bool = False, variant_id="advance"):
    return client.put(url(variant_id), json=content | {"approved": approved})


def changed(client, content: dict = CONTENT, approved: bool = False) -> dict:
    response = change(client, content, approved)
    assert response.status_code == 200, response.text
    return response.json()


def stored(data_dir: Path) -> dict:
    """The saved descriptions of the Caro-Kann, by variant, as the file holds them."""
    path = data_dir / "catalog" / "caro-kann.json"
    if not path.exists():
        return {}
    content = json.loads(path.read_text(encoding="utf-8"))
    assert content["schema_version"] == 1
    return content["variants"]


def test_claude_s_description_is_streamed_and_saved_with_its_position(start, data_dir):
    client = start(ClaudeSubstitute(recording()))

    events = generate(client)

    assert events == [("text", {"text": "Opis zapisany."}), DONE]
    assert stored(data_dir) == {"advance": GENERATED}


def test_claude_is_asked_about_the_catalog_position(start):
    claude = ClaudeSubstitute([init(), CallTool("get_study_context", {}), *recording()[1:]])
    client = start(claude)

    generate(client)

    [prompt] = claude.prompts
    assert f"Wyświetlana pozycja (FEN): {TARGET} " in prompt
    assert "Wariant: advance\n" in prompt
    assert RECORD in prompt
    context, recorded = claude.clients[0].tool_results
    assert TARGET in context[0] and not context[1]
    assert recorded == ("Opis zapisany.", False)


def test_a_description_is_generated_with_exactly_these_tools(start):
    claude = ClaudeSubstitute(recording())

    generate(start(claude))

    options = claude.clients[0].options

    async def served() -> list[str]:
        async with Client(options.mcp_servers["chess"]["instance"]) as server:
            return [tool.name for tool in (await server.list_tools()).tools]

    assert options.tools == []
    assert options.allowed_tools == DESCRIPTION_TOOLS
    assert [f"mcp__chess__{name}" for name in asyncio.run(served())] == DESCRIPTION_TOOLS


def test_the_recording_tool_declares_the_inputs_of_the_specification(start):
    claude = ClaudeSubstitute(recording())
    generate(start(claude))
    instance = claude.clients[0].options.mcp_servers["chess"]["instance"]

    async def schema() -> dict:
        async with Client(instance) as server:
            tools = (await server.list_tools()).tools
            return next(tool for tool in tools if tool.name == RECORD).input_schema

    declared = asyncio.run(schema())
    piece = declared["$defs"]["_MarkedPieceInput"]

    assert set(declared["properties"]) == set(declared["required"]) == {"motifs", "pieces"}
    fields = {"square", "color", "kind", "note"}
    assert set(piece["properties"]) == set(piece["required"]) == fields
    assert piece["properties"]["color"]["enum"] == ["white", "black"]
    assert piece["properties"]["kind"]["enum"] == ["strong", "weak"]
    assert declared["additionalProperties"] is False
    assert piece["additionalProperties"] is False


def test_the_tool_cannot_record_after_its_session_answered(start, data_dir):
    claude = ClaudeSubstitute(recording())
    generate(start(claude))
    instance = claude.clients[0].options.mcp_servers["chess"]["instance"]

    async def late() -> tuple[str, bool]:
        async with Client(instance) as server:
            reply = await server.call_tool(RECORD, RECORDED_OTHER)
        return reply.content[0].text, bool(reply.is_error)

    message, failed = asyncio.run(late())

    assert failed, message
    assert stored(data_dir) == {"advance": GENERATED}


@pytest.mark.parametrize(
    "path", ["/api/chat", "/api/openings/caro-kann/variants/advance/explanation"]
)
def test_other_questions_cannot_record_a_description(start, data_dir, path):
    claude = ClaudeSubstitute(recording())
    client = start(claude)
    body = {"message": "?", "fen": f"{TARGET} 0 4"} if "chat" in path else {"regenerate": False}

    client.post(path, json=body)

    assert f"mcp__chess__{RECORD}" not in claude.clients[0].options.allowed_tools
    [(_, failed)] = claude.clients[0].tool_results
    assert failed
    assert stored(data_dir) == {}


def recorded_with(**changes) -> dict:
    """What Claude records, with one change to the bishop."""
    return RECORDED | {"pieces": [WHITE_PAWN, BLACK_BISHOP | changes]}


def recorded_without(field: str) -> dict:
    """What Claude records, with the bishop lacking a field."""
    bishop = {name: value for name, value in BLACK_BISHOP.items() if name != field}
    return RECORDED | {"pieces": [WHITE_PAWN, bishop]}


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        (recorded_with(square="e4"), "na polu e4 nie stoi żadna figura"),
        # The bishop has left c8 in the catalog position.
        (recorded_with(square="c8"), "na polu c8 nie stoi żadna figura"),
        (recorded_with(square="i9"), "nie ma pola 'i9'"),
        (recorded_with(square="F5"), "nie ma pola 'F5'"),
        (recorded_with(square=""), "nie ma pola ''"),
        (recorded_with(square="e5", color="white"), "pole e5 jest podane więcej niż raz"),
        (recorded_with(color="white"), "na polu f5 stoi figura koloru black, nie white"),
        (
            RECORDED | {"pieces": [WHITE_PAWN | {"color": "black"}, BLACK_BISHOP]},
            "na polu e5 stoi figura koloru white, nie black",
        ),
        (recorded_without("color"), "color"),
        (recorded_with(color="grey"), "grey"),
        (recorded_with(color="Black"), "Black"),
        (recorded_with(color=""), "'' is not one of ['white', 'black']"),
        (recorded_with(color=None), "None is not one of ['white', 'black']"),
        (recorded_with(kind="good"), "good"),
        (recorded_with(note=""), ""),
        (recorded_with(note="  "), "note"),
        (recorded_with(colour="black"), "colour"),
        (RECORDED | {"summary": "Dobrze."}, "summary"),
        (RECORDED | {"motifs": []}, ""),
        (RECORDED | {"motifs": [""]}, ""),
        (RECORDED | {"motifs": [" \n"]}, "motifs"),
        (RECORDED | {"pieces": []}, ""),
        ({"motifs": RECORDED["motifs"]}, "pieces"),
        (recorded_without("note"), "note"),
    ],
    ids=[
        "empty square",
        "square that was left",
        "unknown square",
        "capital square",
        "no square",
        "square twice",
        "black piece named white",
        "white pawn named black",
        "missing colour",
        "unknown colour",
        "capital colour",
        "empty colour",
        "null colour",
        "unknown kind",
        "empty note",
        "blank note",
        "unknown field of a piece",
        "unknown field",
        "no motifs",
        "empty motif",
        "blank motif",
        "no pieces",
        "missing pieces",
        "missing note",
    ],
)
def test_a_refused_description_returns_to_claude_and_saves_nothing(
    start, data_dir, arguments, reason
):
    claude = ClaudeSubstitute(recording(arguments, "Nie udało się."))
    client = start(claude)

    events = generate(client)

    [(reply, failed)] = claude.clients[0].tool_results
    assert failed
    assert reason in reply
    assert stored(data_dir) == {}
    name, data = events[-1]
    assert (name, data["kind"]) == ("error", "failed")


@pytest.mark.parametrize(
    "refused",
    [recorded_with(square="e4"), recorded_with(color="white")],
    ids=["empty square", "wrong colour"],
)
def test_a_corrected_description_is_saved_after_a_refused_one(start, data_dir, refused):
    turn = [init(), CallTool(RECORD, refused), *recording()[1:]]
    claude = ClaudeSubstitute(turn)
    client = start(claude)

    assert generate(client)[-1] == DONE

    assert [failed for _, failed in claude.clients[0].tool_results] == [True, False]
    assert stored(data_dir) == {"advance": GENERATED}


def test_every_wrong_piece_is_named_at_once(start, data_dir):
    pieces = [WHITE_PAWN | {"color": "black"}, BLACK_BISHOP | {"square": "e4"}]
    claude = ClaudeSubstitute(recording(RECORDED | {"pieces": pieces}))

    generate(start(claude))

    [(reply, failed)] = claude.clients[0].tool_results
    assert failed
    assert "na polu e5 stoi figura koloru white, nie black" in reply
    assert "na polu e4 nie stoi żadna figura" in reply
    assert stored(data_dir) == {}


def test_a_later_recording_replaces_the_earlier_one(start, data_dir):
    turn = [
        init(),
        CallTool(RECORD, RECORDED),
        CallTool(RECORD, RECORDED_OTHER),
        *answer("Już.")[1:],
    ]

    generate(start(ClaudeSubstitute(turn)))

    assert stored(data_dir)["advance"] == OTHER | {"state": "generated", "position": TARGET}


def test_pieces_of_both_colours_are_accepted_and_saved_by_their_squares(start, data_dir):
    white = {"square": "d4", "kind": "strong", "note": "Podpora centrum."}
    content = RECORDED | {"pieces": [BLACK_BISHOP, white | {"color": "white"}]}

    assert generate(start(ClaudeSubstitute(recording(content))))[-1] == DONE

    # The board of the described position tells the colour, so it is not saved.
    assert stored(data_dir)["advance"]["pieces"] == [BISHOP, white]


def test_each_variant_keeps_its_own_description(start, data_dir):
    exchange = {"motifs": ["Symetria."], "pieces": [BLACK_BISHOP | {"square": "c8"}]}
    client = start(ClaudeSubstitute(recording(), recording(exchange)))

    generate(client, "advance")
    generate(client, "exchange")

    saved = stored(data_dir)
    assert saved["advance"] == GENERATED
    assert saved["exchange"]["motifs"] == ["Symetria."]


def test_an_answer_without_a_recording_is_not_parsed(start, data_dir):
    claude = ClaudeSubstitute(answer(json.dumps(CONTENT)))

    events = generate(start(claude))

    assert events[-1][0] == "error"
    assert events[-1][1]["kind"] == "failed"
    assert stored(data_dir) == {}


def test_a_saved_description_is_kept_without_asking_claude(start, data_dir):
    claude = ClaudeSubstitute(recording())
    client = start(claude)
    generate(client)

    assert generate(client) == [DONE]

    assert len(claude.prompts) == 1
    assert stored(data_dir) == {"advance": GENERATED}


def test_a_generated_description_is_regenerated_on_request(start, data_dir):
    client = start(ClaudeSubstitute(recording(), recording(RECORDED_OTHER)))
    generate(client)

    assert generate(client, regenerate=True)[-1] == DONE

    assert stored(data_dir)["advance"]["motifs"] == OTHER["motifs"]


def test_the_user_s_change_marks_the_description_as_edited(start, data_dir):
    client = start(ClaudeSubstitute(recording()))
    generate(client)
    added = {"square": "g8", "kind": "weak", "note": ""}
    content = {"motifs": ["  Mój motyw. "], "pieces": [BISHOP, added]}

    shown = changed(client, content)

    expected = {"motifs": ["Mój motyw."], "pieces": [BISHOP, added], "state": "edited"}
    assert shown == expected | {"outdated": False}
    assert stored(data_dir) == {"advance": expected | {"position": TARGET}}


@pytest.mark.parametrize(
    "content",
    [
        CONTENT | {"motifs": CONTENT["motifs"][:1]},
        CONTENT | {"pieces": [BISHOP | {"note": "Inaczej."}, PAWN]},
        CONTENT | {"pieces": [BISHOP | {"kind": "weak"}, PAWN]},
        {"motifs": [], "pieces": []},
    ],
    ids=["removed motif", "comment", "kind", "everything removed"],
)
def test_every_kind_of_change_counts(start, content):
    client = start(ClaudeSubstitute(recording()))
    generate(client)

    assert changed(client, content)["state"] == "edited"


def test_saving_without_a_change_keeps_the_description_generated(start):
    client = start(ClaudeSubstitute(recording()))
    generate(client)

    assert changed(client)["state"] == "generated"


def test_a_description_is_approved_and_stays_the_user_s_after_that(start, data_dir):
    client = start(ClaudeSubstitute(recording()))
    generate(client)

    assert changed(client, approved=True)["state"] == "approved"
    assert stored(data_dir)["advance"]["state"] == "approved"
    assert changed(client, OTHER, approved=True)["state"] == "approved"
    assert changed(client, OTHER)["state"] == "edited"
    # Taking the approval back does not make it Claude's again.
    changed(client, OTHER, approved=True)
    assert changed(client, OTHER)["state"] == "edited"


@pytest.mark.parametrize("approved", [False, True], ids=["edited", "approved"])
def test_the_user_s_description_is_replaced_only_with_confirmation(
    start, data_dir, approved
):
    claude = ClaudeSubstitute(recording(), recording(RECORDED | {"motifs": ["Od nowa."]}))
    client = start(claude)
    generate(client)
    changed(client, OTHER, approved)
    kept = stored(data_dir)

    refused = client.post(url(), json={"regenerate": False})

    assert refused.status_code == 409
    assert "potwierdzenia" in refused.json()["detail"]
    assert stored(data_dir) == kept
    assert len(claude.prompts) == 1
    assert generate(client, regenerate=True)[-1] == DONE
    assert stored(data_dir)["advance"]["motifs"] == ["Od nowa."]
    assert stored(data_dir)["advance"]["state"] == "generated"


def failing_turns() -> list:
    failure = result(is_error=True, api_error_status=429)
    return [
        [init(), failure],
        [init(), text("Pół"), StreamEnd()],
        [init(), text("Pół"), RuntimeError("boom")],
    ]


@pytest.mark.parametrize("turn", failing_turns(), ids=["failed", "no result", "broken"])
def test_a_failed_regeneration_keeps_the_saved_description(start, data_dir, turn):
    client = start(ClaudeSubstitute(recording(), turn))
    generate(client)
    changed(client, OTHER, approved=True)
    kept = stored(data_dir)

    events = generate(client, regenerate=True)

    assert events[-1][0] == "error"
    assert stored(data_dir) == kept


def test_a_description_recorded_before_a_failure_is_whole(start, data_dir):
    failure = result(is_error=True, api_error_status=429)
    client = start(ClaudeSubstitute([init(), CallTool(RECORD, RECORDED), failure]))

    events = generate(client)

    assert events[-1][0] == "error"
    assert stored(data_dir) == {"advance": GENERATED}


def test_saved_descriptions_stay_when_claude_is_not_logged_in(start, data_dir):
    claude = ClaudeSubstitute(recording())
    client = start(claude)
    generate(client)
    claude.account = {"tokenSource": "none"}

    events = generate(client, regenerate=True)

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["kind"] == "not_logged_in"
    assert stored(data_dir) == {"advance": GENERATED}


@pytest.mark.parametrize("regenerate", [False, True], ids=["first", "again"])
def test_an_interrupted_stream_saves_nothing(serve, store_variants, data_dir, regenerate):
    interrupted = [init(), text("Patrzę."), Pause(), CallTool(RECORD, RECORDED_OTHER), result()]
    claude = ClaudeSubstitute(*([recording()] if regenerate else []), interrupted)
    client = serve(claude)
    if regenerate:
        generate(client)
    kept = stored(data_dir)

    body = {"regenerate": regenerate}
    with client.stream("POST", url(), json=body) as response:
        assert next(events_of(response.iter_lines())) == ("text", {"text": "Patrzę."})

    assert claude.interrupted.wait(TIMEOUT_SECONDS)
    # The interrupted answer is over once its client is gone.
    wait_for(lambda: claude.clients[-1].disconnected)
    [(_, failed)] = claude.clients[-1].tool_results
    assert failed
    assert stored(data_dir) == kept


def test_a_change_made_while_a_new_description_is_written_is_kept(
    serve, store_variants, data_dir
):
    slow = [init(), text("Piszę."), Pause(1), CallTool(RECORD, RECORDED), result()]
    claude = ClaudeSubstitute(recording(), slow)
    client = serve(claude)
    generate(client)

    with client.stream("POST", url(), json={"regenerate": True}) as response:
        events = events_of(response.iter_lines())
        next(events)
        changed(client, OTHER)
        rest = list(events)

    assert rest[-1][0] == "error"
    assert rest[-1][1]["kind"] == "not_saved"
    assert stored(data_dir)["advance"]["motifs"] == OTHER["motifs"]
    assert claude.clients[-1].tool_results[0][1]


def test_a_description_that_cannot_be_written_ends_with_the_reason(
    start, data_dir, monkeypatch
):
    def full(*arguments):
        raise OSError("no space left")

    monkeypatch.setattr("chess_analysis.data_documents.write_json", full)
    claude = ClaudeSubstitute(recording())

    events = generate(start(claude))

    assert events[-1][1]["kind"] == "not_saved"
    assert "no space left" in events[-1][1]["message"]
    assert claude.clients[0].tool_results[0][1]


def outdated(client) -> bool:
    """The mark of the saved description, read by saving it as it is."""
    return changed(client)["outdated"]


@pytest.mark.parametrize(
    "line",
    ["d4 d5 e5 c5 Nf3 e6", "d4 d5 e5", "d4 d5 exd5 cxd5 Bd3 Nc6"],
    ids=["another move", "shorter line", "another line"],
)
def test_a_rebuild_that_changes_the_catalog_position_marks_the_description(
    start, store_variants, data_dir, line
):
    client = start(ClaudeSubstitute(recording()))
    generate(client)

    store_variants(advance=line)

    assert outdated(client) is True
    # The description stays as it was, about the position it was written for.
    assert stored(data_dir) == {"advance": GENERATED}


@pytest.mark.parametrize(
    "line",
    ["d4 d5 e5 Bf5 c3 e6", "d4 d5 e5 Bf5"],
    ids=["a later move", "cut at the catalog position"],
)
def test_a_rebuild_that_keeps_the_catalog_position_leaves_no_mark(
    start, store_variants, line
):
    client = start(ClaudeSubstitute(recording()))
    generate(client)

    store_variants(advance=line)

    assert outdated(client) is False


def test_an_outdated_description_can_be_edited_and_approved(start, store_variants, data_dir):
    client = start(ClaudeSubstitute(recording()))
    generate(client)
    store_variants(advance="d4 d5 e5 c5")

    shown = changed(client, CONTENT | {"motifs": ["Poprawka."]}, approved=True)

    assert (shown["state"], shown["outdated"]) == ("approved", True)
    assert stored(data_dir)["advance"]["position"] == TARGET


def test_a_new_description_is_about_the_new_position(start, store_variants, data_dir):
    pawn = {"motifs": ["Napięcie."], "pieces": [BISHOP | {"square": "c5"}]}
    recorded = pawn | {"pieces": [BLACK_BISHOP | {"square": "c5"}]}
    client = start(ClaudeSubstitute(recording(), recording(recorded)))
    generate(client)
    store_variants(advance="d4 d5 e5 c5")

    generate(client, regenerate=True)

    assert changed(client, pawn)["outdated"] is False
    assert stored(data_dir)["advance"]["position"] != TARGET


def a_change(content: dict = CONTENT) -> dict:
    return content | {"approved": False}


def changed_with(**changes) -> dict:
    """A change of the user, with one change to the bishop."""
    return a_change(CONTENT | {"pieces": [PAWN, BISHOP | changes]})


@pytest.mark.parametrize(
    "body",
    [
        changed_with(square="e4"),
        changed_with(square="z1"),
        changed_with(square="e5"),
        changed_with(kind="good"),
        a_change(CONTENT | {"motifs": [" "]}),
        a_change() | {"approved": "yes"},
        CONTENT,
        {"pieces": [], "approved": False},
    ],
    ids=[
        "empty square",
        "unknown square",
        "square twice",
        "unknown kind",
        "blank motif",
        "approval as text",
        "no approval",
        "no motifs",
    ],
)
def test_a_wrong_change_is_rejected_and_saves_nothing(start, data_dir, body):
    client = start(ClaudeSubstitute(recording()))
    generate(client)

    response = client.put(url(), json=body)

    assert response.status_code == 422
    assert stored(data_dir) == {"advance": GENERATED}


def test_there_is_no_change_without_a_description(start, data_dir):
    client = start(ClaudeSubstitute())

    assert change(client).status_code == 404
    assert stored(data_dir) == {}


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
def test_there_is_nothing_to_describe(start, path):
    claude = ClaudeSubstitute()
    client = start(claude)

    assert client.post(path, json={"regenerate": False}).status_code == 404
    assert client.put(path, json=CONTENT | {"approved": False}).status_code == 404
    assert claude.clients == []


@pytest.mark.parametrize("body", [{}, {"regenerate": "yes"}, {"regenerate": None}])
def test_a_request_says_whether_to_regenerate(start, body):
    claude = ClaudeSubstitute()

    response = start(claude).post(url(), json=body)

    assert response.status_code == 422
    assert claude.clients == []


def write_file(data_dir: Path, content: str) -> Path:
    path = data_dir / "catalog" / "caro-kann.json"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    return path


def assert_reported_and_left_alone(client, path: Path, content: str) -> None:
    """Every use of the descriptions names the file, and none writes over it."""
    responses = [
        client.get("/api/catalog/caro-kann"),
        client.post(url(), json={"regenerate": True}),
        change(client),
    ]

    for response in responses:
        assert response.status_code == 500
        assert str(path) in response.json()["detail"]
    assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("{", id="no JSON"),
        pytest.param("[]", id="no JSON object"),
        pytest.param(
            '{"schema_version": 1, "variants": {"advance": {}}}', id="a broken description"
        ),
    ],
)
def test_a_file_that_cannot_be_used_is_reported_and_left_alone(start, data_dir, content):
    path = write_file(data_dir, content)
    claude = ClaudeSubstitute()
    client = start(claude)

    assert_reported_and_left_alone(client, path, content)
    assert claude.clients == []


def test_an_unknown_version_that_appears_while_running_is_reported(start, data_dir):
    claude = ClaudeSubstitute()
    client = start(claude)
    content = '{"schema_version": 2, "variants": {}}'
    path = write_file(data_dir, content)

    assert_reported_and_left_alone(client, path, content)
    assert claude.clients == []


def test_descriptions_recorded_at_the_same_time_are_all_kept(data_dir):
    store = DescriptionStore(data_dir)
    position = chess.Board(f"{TARGET} 0 1")
    content = RecordedContent.model_validate(RECORDED)
    variant_ids = [f"variant-{number}" for number in range(24)]

    def record(variant_id: str) -> None:
        store.record_generated("caro-kann", variant_id, position, content, replacing=None)

    with ThreadPoolExecutor(max_workers=8) as threads:
        list(threads.map(record, variant_ids))

    assert sorted(stored(data_dir)) == sorted(variant_ids)


@pytest.mark.parametrize("content", ['{"schema_version": 2, "variants": {}}', '{"variants": {}}'])
def test_an_unknown_version_stops_the_start_and_names_the_file(
    config_data, write_config, data_dir, content
):
    path = write_file(data_dir, content)
    config = write_config(config_data)

    with pytest.raises(DataFileError, match="schema_version"):
        create_app(load_config(config))
    with pytest.raises(SystemExit) as stopped:
        main(["--config", str(config)])

    assert str(path) in str(stopped.value)
