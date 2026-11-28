"""Practising variants and keeping the progress (specification 4.8), and the routes for it."""

import json
import os
import random
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from repertoire_fakes import CARO_KANN, ENGLISH, board_after

from chess_analysis.config import Opening, load_config
from chess_analysis.notation import NamedMove, line_moves
from chess_analysis.practice.progress import ProgressStore, VariantProgress
from chess_analysis.practice.sessions import (
    IllegalMove,
    PracticeSessions,
    SessionOver,
    UnknownSession,
    UnknownVariant,
)
from chess_analysis.repertoire.model import Repertoire, Variant
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
TODAY = date(2026, 3, 14)
# Main lines from the starting positions of the openings.
ENGLISH_LINE = "e5 Nc3 Nf6 g3"
# Ends with a move of the opponent.
CARO_KANN_LINE = "d4 d5 e5"
# White captures into a promotion and castles; so does Black, with the application moving.
PROMOTION_AND_CASTLING = "d5 cxd5 c6 dxc6 Nf6 cxb7 e6 bxa8=Q Be7 g3 O-O Bg2 h6 Nf3 a6 O-O"
# The user's moves of that line up to the promotion, and from after it up to castling.
BEFORE_PROMOTION = ["c4d5", "d5c6", "c6b7"]
AFTER_PROMOTION = ["g2g3", "f1g2", "g1f3"]


def variant(
    name: str, line: str = ENGLISH_LINE, *, opening: Opening = ENGLISH, share: float = 1.0
) -> Variant:
    board = opening.position()
    moves = [board.push_san(san) for san in line.split()]
    return Variant(
        id=name,
        name=name,
        share=share,
        low_data=False,
        moves=line_moves(opening.position(), moves),
        own_positions=(),
        mistakes=(),
    )


def repertoire(*variants: Variant, opening: Opening = ENGLISH) -> Repertoire:
    start = opening.position()
    return Repertoire(
        opening_id=opening.id,
        color=opening.color,
        opening_moves=line_moves(start.root(), start.move_stack),
        start_fen=start.fen(),
        requested_variants=5,
        coverage=1.0,
        variants=variants,
    )


def sans(moves) -> list[str]:
    return [move.san for move in moves]


class Practice:
    """Practice sessions on a data directory of the test, with a date that it sets."""

    def __init__(self, data_dir, seed: int = 1) -> None:
        self.data_dir = data_dir
        self.repertoires = RepertoireStore(data_dir)
        self.progress = ProgressStore(data_dir)
        self.today = TODAY
        self.sessions = PracticeSessions(
            self.repertoires,
            self.progress,
            chance=random.Random(seed),
            today=lambda: self.today,
        )

    def start(self, *variants: Variant, opening: Opening = ENGLISH, variant_id: str | None = None):
        """Store a repertoire of the variants and practise one, by default the first."""
        built = repertoire(*(variants or (variant("a"),)), opening=opening)
        self.repertoires.save(built)
        return self.sessions.start(opening, built, variant_id or built.variants[0].id)

    def play(self, state, *moves: str):
        for move in moves:
            state = self.sessions.play(state.session_id, move)
        return state


@pytest.fixture
def practice(tmp_path) -> Practice:
    return Practice(tmp_path)


def test_a_run_without_mistakes_goes_to_the_target_position(practice):
    started = practice.start()

    assert (started.color, started.variant_id, started.variant_name) == ("white", "a", "a")
    # The application has played the opening and the opponent's reply.
    assert sans(started.moves) == ["c4", "e5"]
    assert started.fen == board_after("c4 e5").fen()
    assert {move.uci for move in started.legal_moves} == {
        move.uci() for move in board_after("c4 e5").legal_moves
    }
    assert (started.correct, started.mistakes, started.hint) == (None, 0, None)
    assert (started.finished, started.progress) == (False, None)

    answered = practice.play(started, "b1c3")

    assert sans(answered.moves) == ["c4", "e5", "Nc3", "Nf6"]
    assert answered.fen == board_after("c4 e5 Nc3 Nf6").fen()
    assert (answered.correct, answered.finished) == (True, False)

    ended = practice.play(answered, "g2g3")

    assert ended.finished
    assert ended.fen == board_after("c4 e5 Nc3 Nf6 g3").fen()
    assert (ended.mistakes, ended.legal_moves, ended.hint) == (0, (), None)
    assert ended.progress == VariantProgress(runs=1, last_mistakes=0, last_date=TODAY)
    assert ended.progress_error is None


def test_black_is_practised_with_the_application_ending_the_line(practice):
    started = practice.start(
        variant("advance", CARO_KANN_LINE, opening=CARO_KANN), opening=CARO_KANN
    )

    assert started.color == "black"
    assert sans(started.moves) == ["e4", "c6", "d4"]

    ended = practice.play(started, "d7d5")

    assert ended.finished
    assert sans(ended.moves) == ["e4", "c6", "d4", "d5", "e5"]
    assert ended.fen == board_after("e4 c6 d4 d5 e5").fen()
    assert ended.progress.runs == 1


def test_the_first_mistake_asks_again_without_showing_the_move(practice):
    started = practice.start()

    wrong = practice.play(started, "g1f3")

    assert (wrong.correct, wrong.mistakes, wrong.hint) == (False, 1, None)
    assert (wrong.fen, wrong.moves) == (started.fen, started.moves)
    assert wrong.legal_moves == started.legal_moves


def test_from_the_second_mistake_in_a_position_the_right_move_is_shown(practice):
    started = practice.start()

    second = practice.play(started, "g1f3", "e2e3")

    assert (second.correct, second.mistakes) == (False, 2)
    assert second.hint == NamedMove(uci="b1c3", san="Nc3")
    assert second.fen == started.fen
    assert practice.play(second, "d2d3").hint == second.hint


def test_mistakes_add_up_while_the_hint_starts_over_in_each_position(practice):
    solved = practice.play(practice.start(), "g1f3", "e2e3", "b1c3")

    assert (solved.correct, solved.mistakes, solved.hint) == (True, 2, None)

    next_position = practice.play(solved, "g1f3")

    assert (next_position.mistakes, next_position.hint) == (3, None)

    ended = practice.play(next_position, "g2g3")

    assert (ended.finished, ended.mistakes) == (True, 3)
    assert ended.progress.last_mistakes == 3


@pytest.mark.parametrize("move", ["b1b3", "e5e4", "0000", "Nc3", ""])
def test_a_move_that_cannot_be_played_is_refused_and_not_counted(practice, move):
    started = practice.start()

    with pytest.raises(IllegalMove):
        practice.play(started, move)

    assert practice.play(started, "b1c3").mistakes == 0


def test_only_the_piece_of_the_repertoire_is_the_right_promotion(practice):
    started = practice.start(variant("a", PROMOTION_AND_CASTLING))
    position = practice.play(started, *BEFORE_PROMOTION)

    underpromoted = practice.play(position, "b7a8n")

    assert (underpromoted.correct, underpromoted.fen) == (False, position.fen)

    promoted = practice.play(underpromoted, "b7a8q")

    assert promoted.correct
    assert sans(promoted.moves)[-2:] == ["bxa8=Q", "Be7"]


# Castling is written as the king's move, or as the king taking its rook.
@pytest.mark.parametrize("castling", ["e1g1", "e1h1"])
def test_both_sides_castle(practice, castling):
    started = practice.start(variant("a", PROMOTION_AND_CASTLING))
    position = practice.play(started, *BEFORE_PROMOTION, "b7a8q", *AFTER_PROMOTION)

    ended = practice.play(position, castling)

    assert (ended.finished, ended.correct, ended.mistakes) == (True, True, 0)
    assert sans(ended.moves) == ["c4", *PROMOTION_AND_CASTLING.split()]


def test_a_variant_can_be_chosen(practice):
    started = practice.start(
        variant("a", share=0.99), variant("b", "c5 Nc3", share=0.01), variant_id="b"
    )

    assert started.variant_id == "b"
    assert sans(started.moves) == ["c4", "c5"]


def drawn(practice: Practice, count: int) -> list[str]:
    built = repertoire(
        variant("often", share=0.6),
        variant("sometimes", "c5 Nc3", share=0.3),
        variant("rarely", "e6 Nc3", share=0.1),
    )
    return [practice.sessions.start(ENGLISH, built, None).variant_id for _ in range(count)]


def test_a_variant_left_open_is_drawn_by_its_share(tmp_path):
    draws = drawn(Practice(tmp_path, seed=2026), 4000)

    for name, share in [("often", 0.6), ("sometimes", 0.3), ("rarely", 0.1)]:
        assert draws.count(name) / len(draws) == pytest.approx(share, abs=0.035)


def test_the_same_seed_draws_the_same_variants(tmp_path):
    first = drawn(Practice(tmp_path, seed=7), 50)

    assert drawn(Practice(tmp_path, seed=7), 50) == first


def test_an_unknown_variant_is_refused(practice):
    with pytest.raises(UnknownVariant):
        practice.start(variant_id="absent")


def test_a_repertoire_without_variants_has_nothing_to_draw(practice):
    with pytest.raises(UnknownVariant):
        practice.sessions.start(ENGLISH, repertoire(), None)


def test_an_unknown_session_is_refused(practice):
    practice.start()

    with pytest.raises(UnknownSession):
        practice.sessions.play("absent", "b1c3")


def test_a_finished_session_takes_no_more_moves(practice):
    ended = practice.play(practice.start(), "b1c3", "g2g3")

    with pytest.raises(SessionOver):
        practice.play(ended, "g2g3")

    assert practice.progress.load("english")["a"].runs == 1


def test_sessions_do_not_disturb_each_other(practice):
    first = practice.start()
    second = practice.start()

    practice.play(first, "g1f3", "b1c3")
    answered = practice.play(second, "b1c3")

    assert first.session_id != second.session_id
    assert answered.mistakes == 0


def test_a_session_that_is_not_finished_saves_nothing(practice):
    practice.play(practice.start(), "g1f3", "b1c3")

    assert practice.progress.load("english") == {}


def test_progress_counts_runs_and_keeps_the_latest_mistakes_and_date(practice, tmp_path):
    practice.play(practice.start(), "g1f3", "b1c3", "g2g3")
    practice.today = date(2026, 3, 20)

    ended = practice.play(practice.start(), "b1c3", "g2g3")

    expected = VariantProgress(runs=2, last_mistakes=0, last_date=date(2026, 3, 20))
    assert ended.progress == expected
    assert ProgressStore(tmp_path).load("english") == {"a": expected}
    stored = json.loads((tmp_path / "practice" / "english.json").read_text(encoding="utf-8"))
    assert stored == {
        "schema_version": 1,
        "variants": {"a": {"runs": 2, "last_mistakes": 0, "last_date": "2026-03-20"}},
    }


def test_progress_is_kept_for_each_variant_and_opening(practice):
    variants = (variant("a"), variant("b"))
    practice.play(practice.start(*variants), "b1c3", "g2g3")
    practice.play(practice.start(*variants, variant_id="b"), "e2e3", "b1c3", "g2g3")
    caro_kann = variant("a", CARO_KANN_LINE, opening=CARO_KANN)
    practice.play(practice.start(caro_kann, opening=CARO_KANN), "d7d5")

    english = practice.progress.load("english")

    assert {name: entry.last_mistakes for name, entry in english.items()} == {"a": 0, "b": 1}
    assert [entry.runs for entry in english.values()] == [1, 1]
    assert list(practice.progress.load("caro-kann")) == ["a"]


def test_a_run_that_cannot_be_saved_ends_with_the_reason(practice, monkeypatch):
    practice.play(practice.start(), "b1c3", "g2g3")
    previous = practice.progress.load("english")
    started = practice.start()

    def refuse(source, target):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", refuse)
    ended = practice.play(started, "b1c3", "g2g3")

    assert (ended.finished, ended.progress) == (True, None)
    assert "postępu" in ended.progress_error
    assert practice.progress.load("english") == previous


@pytest.mark.parametrize("content", [b"{", b"\xff\xfe", b'{"schema_version": 2, "variants": {}}'])
def test_an_unreadable_progress_file_is_not_written_over(practice, tmp_path, content):
    path = tmp_path / "practice" / "english.json"
    path.parent.mkdir()
    path.write_bytes(content)

    ended = practice.play(practice.start(), "b1c3", "g2g3")

    assert practice.progress.load("english") == {}
    assert (ended.finished, ended.progress) == (True, None)
    assert str(path) in ended.progress_error
    assert path.read_bytes() == content


@pytest.mark.parametrize(
    "rebuilt",
    [
        pytest.param([variant("a", "e5 Nc3 Nf6 Nf3")], id="a later move differs"),
        pytest.param([variant("a", "e5 g3 Nf6 Bg2")], id="the move to play differs"),
        pytest.param([variant("b")], id="the variant is gone"),
    ],
)
def test_a_rebuild_that_changes_the_line_ends_the_session(practice, rebuilt):
    started = practice.start()
    practice.repertoires.save(repertoire(*rebuilt))

    with pytest.raises(SessionOver, match="przebudowany"):
        practice.play(started, "b1c3")

    assert practice.progress.load("english") == {}


def test_a_session_whose_repertoire_is_gone_ends(practice, tmp_path):
    started = practice.start()
    (tmp_path / "repertoires" / "english.json").unlink()

    with pytest.raises(SessionOver):
        practice.play(started, "b1c3")


def test_a_rebuild_that_keeps_the_line_keeps_the_session(practice):
    started = practice.start()
    practice.repertoires.save(
        repertoire(variant("b", "c5 Nc3", share=0.7), variant("a", share=0.3))
    )

    ended = practice.play(started, "b1c3", "g2g3")

    assert (ended.finished, ended.progress.runs) == (True, 1)


class _UnusedEngine:
    """Fails whatever is asked of it, except to close."""

    def close(self) -> None:
        pass


@pytest.fixture
def network() -> list[httpx.Request]:
    """The requests that tried to reach the explorer."""
    return []


@pytest.fixture
def stored(config_data) -> RepertoireStore:
    """The store of the application, with the English opening built."""
    store = RepertoireStore(Path(config_data["data_dir"]))
    store.save(repertoire(variant("a")))
    return store


@pytest.fixture
def client(config_data, write_config, monkeypatch, network, stored):
    """The application with no network, no engine and no Claude."""

    def offline(request: httpx.Request) -> httpx.Response:
        network.append(request)
        raise httpx.ConnectError("offline", request=request)

    def no_claude(*args, **options):
        raise AssertionError("practising does not ask Claude")

    monkeypatch.setattr("chess_analysis.web.app.Engine", lambda *args: _UnusedEngine())
    app = create_app(
        load_config(write_config(config_data)),
        explorer_transport=httpx.MockTransport(offline),
        claude_client=no_claude,
    )
    with TestClient(app, base_url=OWN_ADDRESS) as client:
        yield client


def start_over_http(client: TestClient, opening: str = "english", **body):
    return client.post("/api/practice/sessions", json={"opening_id": opening, **body})


def play_over_http(client: TestClient, session_id: str, move: str):
    return client.post(f"/api/practice/sessions/{session_id}/moves", json={"move": move})


def saved_practice(client: TestClient) -> dict[str, dict]:
    openings = client.get("/api/openings").json()["openings"]
    return {opening["id"]: opening["practice"] for opening in openings}


def test_a_session_answers_with_nothing_of_the_line_to_come(client):
    response = start_over_http(client, variant_id="a")

    assert response.status_code == 201
    state = response.json()
    assert set(state) == {
        "session_id",
        "opening_id",
        "variant_id",
        "variant_name",
        "color",
        "fen",
        "moves",
        "legal_moves",
        "correct",
        "mistakes",
        "hint",
        "finished",
        "progress",
        "progress_error",
    }
    assert [move["san"] for move in state["moves"]] == ["c4", "e5"]
    assert all(set(move) == {"uci", "san"} for move in state["legal_moves"])
    assert state["hint"] is None

    first = play_over_http(client, state["session_id"], "g1f3")
    second = play_over_http(client, state["session_id"], "g1f3")

    assert first.status_code == second.status_code == 200
    assert (first.json()["hint"], first.json()["moves"]) == (None, state["moves"])
    assert second.json()["hint"] == {"uci": "b1c3", "san": "Nc3"}


def test_both_colours_are_practised_and_listed_without_a_network(client, stored, network):
    stored.save(
        repertoire(
            variant("advance", CARO_KANN_LINE, opening=CARO_KANN), opening=CARO_KANN
        )
    )
    assert saved_practice(client) == {"english": {}, "caro-kann": {}}
    days = {date.today().isoformat()}

    # Without `variant_id` the variant is drawn.
    english = start_over_http(client).json()
    play_over_http(client, english["session_id"], "b1c3")
    ended = play_over_http(client, english["session_id"], "g2g3").json()
    caro_kann = start_over_http(client, "caro-kann", variant_id="advance").json()
    play_over_http(client, caro_kann["session_id"], "g8f6")
    play_over_http(client, caro_kann["session_id"], "d7d5")

    days.add(date.today().isoformat())
    assert ended["finished"]
    listed = saved_practice(client)
    assert listed["english"] == {"a": ended["progress"]}
    advance = listed["caro-kann"]["advance"]
    assert (advance["runs"], advance["last_mistakes"]) == (1, 1)
    assert advance["last_date"] in days
    assert client.get("/api/openings/english").status_code == 200
    assert network == []


@pytest.mark.parametrize(
    ("opening", "body"),
    [
        pytest.param("french", {}, id="unknown opening"),
        pytest.param("caro-kann", {}, id="opening not built"),
        pytest.param("english", {"variant_id": "absent"}, id="unknown variant"),
    ],
)
def test_a_session_that_cannot_start_is_not_found(client, opening, body):
    assert start_over_http(client, opening, **body).status_code == 404


def test_an_unknown_session_is_not_found(client):
    response = play_over_http(client, "absent", "b1c3")

    assert response.status_code == 404
    assert "od nowa" in response.json()["detail"]


def test_an_illegal_move_is_rejected(client):
    session = start_over_http(client).json()["session_id"]

    assert play_over_http(client, session, "b1b3").status_code == 422


def test_a_finished_session_conflicts_with_another_move(client):
    session = start_over_http(client).json()["session_id"]
    play_over_http(client, session, "b1c3")
    play_over_http(client, session, "g2g3")

    assert play_over_http(client, session, "g2g3").status_code == 409


def test_a_rebuilt_line_conflicts_with_the_session(client, stored):
    session = start_over_http(client).json()["session_id"]
    stored.save(repertoire(variant("a", "e5 g3 Nf6 Bg2")))

    response = play_over_http(client, session, "b1c3")

    assert response.status_code == 409
    assert "przebudowany" in response.json()["detail"]
