"""The queue of the analysis of games (games specification 4.9), on a substitute engine process."""

import threading
import time
from datetime import UTC, datetime

import pytest
from analysis_fakes import BothDatabases
from chess_com_substitute import USERNAME, archive_game
from engine_substitute import processes  # noqa: F401  (the fixture)
from served_app import wait_for

from chess_analysis.chess_com import Accuracies
from chess_analysis.config import load_config
from chess_analysis.engine import Engine
from chess_analysis.game_analysis.analyser import GameAnalyser
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.game_moves import read_game
from chess_analysis.game_collection.analyses import (
    AnalysedMove,
    GameAnalysis,
    PositionEvaluation,
)
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.storage import DataFileError

# Long enough for the queue to start a search if it were going to.
QUIET_SECONDS = 0.3
# Two moves: three positions to analyse.
POSITIONS = 3
# Those of them that no earlier game has: every game starts from the initial position.
NEW_POSITIONS = POSITIONS - 1
# `games.analysis_depth` of the configuration of the tests.
CONFIGURED_DEPTH = 16
# The depth of the analyses that the first rules made: more than the configured one,
# so that a recalculation, which keeps it, differs from a new analysis.
EARLIER_DEPTH = 18
SHALLOWER_DEPTH = 11
# The version of the rules of the position games specification.
CURRENT_VERSION = 3


def pgn(number: int) -> str:
    """Two moves after which no other of these games reaches the same position."""
    first = ["a3", "a4", "b3", "b4", "c3", "c4", "d3", "d4", "e3", "e4"]
    reply = ["a6", "a5", "b6", "b5", "c6", "c5", "d6", "d5", "e6", "e5"]
    return f"1. {first[number % 10]} {reply[(number // 10 + number) % 10]} *"


def collected(number: int, *, day: int | None = None, moves: str | None = None, **facts):
    """A game of November; a game of a later `day` is newer."""
    entry = archive_game(number, ended=datetime(2026, 11, day or number, tzinfo=UTC), **facts)
    entry["pgn"] = moves or pgn(number)
    [game] = select_games([entry], USERNAME).games
    return game


class Application:
    """A queue with its engine, explorer and store, as one run of the application."""

    def __init__(self, config, processes) -> None:  # noqa: F811
        self.processes = processes
        self.store = GameStore(config.data_dir)
        self.feed = GameFeed()
        self.events = self.feed.subscribe()
        self.engine = Engine(config.engine, config.data_dir)
        # The databases that the explorer was asked about, answered or not.
        self.asked: list[str] = []
        self.explorer = BothDatabases(self.asked)
        self.analyser = GameAnalyser(
            self.engine,
            self.explorer,
            config.openings,
            config.classification,
            config.repertoire,
            depth=config.games.analysis_depth,
        )
        # What the user chose for the recalculation of the history; the test changes it.
        self.recalculating_history = config.games.reanalyse_history
        self.queue = AnalysisQueue(
            self.store,
            self.feed,
            self.analyser,
            config.openings,
            lambda: self.recalculating_history,
        )
        self.published: list[dict] = []

    def add(self, *games) -> None:
        self.store.add(self.queue.prepared(game) for game in games)
        self.queue.wake()

    def answer(self, count: int = 1) -> list:
        """Answer the next `count` searches with the first legal move; return their positions."""
        searched = []
        for _ in range(count):
            search = self.processes.next_search()
            answer(search)
            searched.append(search.board.epd())
        return searched

    def state(self, number: int) -> str:
        return self.queue.listed(self.game(number)).analysis_state

    def game(self, number: int):
        return self.store.game(archive_game(number)["uuid"])

    def progress(self) -> list[dict]:
        """Every progress event published so far."""
        self.published += [
            data for name, data in self.events.take() if name == "analysis_progress"
        ]
        return self.published

    def started(self) -> list[int]:
        """The numbers of the games in the order in which their analysis began."""
        return [
            int(event["uuid"].rsplit("-", 1)[1])
            for event in self.progress()
            if event["analysis_state"] == "running" and event["analysed_positions"] == 0
        ]

    def ready(self) -> list[int]:
        """The numbers of the games in the order in which they were told to be ready."""
        return [
            int(event["uuid"].rsplit("-", 1)[1])
            for event in self.progress()
            if event["analysis_state"] == "ready"
        ]

    def recalculated(self, number: int) -> bool:
        return self.game(number).analysis.categories_version == CURRENT_VERSION

    def close(self) -> None:
        self.queue.close()
        self.engine.close()


def answer(search) -> None:
    # A move that no game of these tests plays: a move of the engine would take a
    # second search of its position.
    move = max(search.board.legal_moves, key=lambda move: move.uci())
    search.report(search.limit.depth, (move.uci(), 0))
    search.end()


@pytest.fixture
def run(config_data, write_config, processes):  # noqa: F811
    applications: list[Application] = []

    def run() -> Application:
        applications.append(Application(load_config(write_config(config_data)), processes))
        return applications[-1]

    yield run
    for application in applications:
        application.close()


@pytest.fixture
def application(run) -> Application:
    return run()


def test_the_newest_game_is_analysed_first(application):
    application.add(collected(2), collected(3), collected(1))
    application.queue.start()

    application.answer(POSITIONS + 2 * NEW_POSITIONS)

    wait_for(lambda: application.state(1) == "ready")
    assert application.started() == [3, 2, 1]


def test_a_game_that_arrives_later_is_analysed_next(application):
    application.queue.start()
    application.add(collected(1))
    application.answer()
    # While the first game is analysed, an older and a newer one arrive.
    application.add(collected(5), collected(6))

    application.answer(NEW_POSITIONS + 2 * NEW_POSITIONS)

    wait_for(lambda: application.state(5) == "ready")
    assert application.started() == [1, 6, 5]


def test_a_game_to_analyse_first_goes_before_the_newer_queued_ones_and_waits_for_the_running(
    application,
):
    application.queue.start()
    application.add(collected(1))
    application.answer()
    # The game in analysis has one more search to go; an older game is to go first.
    application.add(collected(6), collected(7), collected(3))
    application.queue.analyse_first(application.game(3).uuid)

    application.answer(NEW_POSITIONS + 3 * NEW_POSITIONS)

    wait_for(lambda: application.state(6) == "ready")
    assert application.started() == [1, 3, 7, 6]


def test_games_to_analyse_first_keep_the_order_in_which_they_were_asked_for(application):
    application.add(collected(5), collected(6), collected(2), collected(3))
    application.queue.analyse_first(application.game(2).uuid)
    application.queue.analyse_first(application.game(3).uuid)
    application.queue.start()

    application.answer(POSITIONS + NEW_POSITIONS)

    wait_for(lambda: application.state(3) == "ready")
    assert application.started()[:2] == [2, 3]


def test_a_game_to_analyse_first_that_is_not_queued_stays_as_it_is(application):
    application.add(collected(1))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    stored = application.game(1)

    application.queue.analyse_first(stored.uuid)
    application.queue.analyse_first("unknown")

    assert application.processes.searches.empty()
    assert application.game(1) == stored


def test_the_state_and_the_progress_of_the_game_in_analysis_are_published(application):
    application.add(collected(1), collected(2))
    application.queue.start()

    search = application.processes.next_search()
    assert (application.state(2), application.state(1)) == ("running", "queued")
    answer(search)
    application.answer(NEW_POSITIONS + NEW_POSITIONS)
    wait_for(lambda: application.state(1) == "ready")

    uuid = application.game(2).uuid
    assert [
        (event["analysis_state"], event["analysed_positions"], event["total_positions"])
        for event in application.progress()
        if event["uuid"] == uuid
    ] == [
        ("running", 0, 3),
        ("running", 1, 3),
        ("running", 2, 3),
        ("running", 3, 3),
        ("ready", None, None),
    ]
    assert application.progress()[-1]["error_counts"] == {
        "miss": 0,
        "mistake": 0,
        "blunder": 0,
    }


def test_every_progress_of_a_game_carries_the_accuracy_of_chess_com(application):
    accuracies = {"white": 63.44, "black": 86.16}
    reviewed = collected(1).model_copy(update={"chess_com_accuracy": Accuracies(**accuracies)})
    application.add(reviewed)
    application.queue.start()

    application.answer(POSITIONS)
    wait_for(lambda: "ready" in [event["analysis_state"] for event in application.progress()])

    assert [event["chess_com_accuracy"] for event in application.progress()] == [
        accuracies
    ] * len(application.progress())
    assert application.progress()[0]["analysis_state"] == "running"


def test_the_result_is_stored_with_the_game(application, run):
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    application.close()

    stored = run().game(1)

    assert stored.opening_id == "english"
    assert stored.variant_key == "Partia angielska 1...e5"
    assert [move.uci for move in stored.analysis.moves] == ["c2c4", "e7e5"]
    assert len(stored.analysis.positions) == POSITIONS
    assert stored.pgn == "1. c4 e5 *"


def test_a_build_holds_the_analysis_back(application):
    application.add(collected(1))
    with application.engine.holding_back_deferrable():
        application.queue.start()
        time.sleep(QUIET_SECONDS)
        assert application.processes.searches.empty()
        assert application.state(1) == "running"

    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")


def test_a_build_that_starts_during_a_game_stops_it_before_its_next_position(application):
    application.add(collected(1))
    application.queue.start()
    first = application.processes.next_search()

    with application.engine.holding_back_deferrable():
        answer(first)
        time.sleep(QUIET_SECONDS)
        assert application.processes.searches.empty()
    application.answer(POSITIONS - 1)

    wait_for(lambda: application.state(1) == "ready")


def test_during_a_build_the_explorer_is_not_asked_about_cached_positions_either(
    application, run
):
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    application.close()
    # The engine's results are on disk, so only the explorer is left to wait for.
    restarted = run()
    restarted.queue.reanalyse(restarted.game(1).uuid)

    with restarted.engine.holding_back_deferrable():
        restarted.queue.start()
        time.sleep(QUIET_SECONDS)
        assert restarted.explorer.requests == restarted.explorer.masters.requests == []

    wait_for(lambda: restarted.state(1) == "ready")
    assert restarted.explorer.requests


def test_stopping_during_a_search_leaves_the_game_queued(application, run):
    application.add(collected(1))
    application.queue.start()
    search = application.processes.next_search()

    application.queue.close()

    assert search.stopped.is_set()
    assert application.game(1).analysis is None
    application.engine.close()
    again = run()
    again.queue.start()
    again.answer(POSITIONS)
    wait_for(lambda: again.state(1) == "ready")


def test_stopping_during_the_wait_for_a_build_ends_the_queue(application):
    application.add(collected(1))
    with application.engine.holding_back_deferrable():
        application.queue.start()
        time.sleep(QUIET_SECONDS)

        started = time.monotonic()
        application.queue.close()

    assert time.monotonic() - started < 2
    assert application.game(1).analysis is None
    assert not [t for t in threading.enumerate() if t.name == "game-analysis"]


def test_a_failed_analysis_is_stored_and_the_next_game_goes_on(application):
    application.add(collected(1), collected(2))
    application.queue.start()

    application.processes.next_search().fail()
    application.answer(POSITIONS)

    wait_for(lambda: application.state(1) == "ready")
    failed = application.game(2)
    assert failed.analysis.state == "failed"
    assert "Silnik" in failed.analysis.problem
    assert application.state(2) == "failed"
    assert application.processes.searches.empty()


def test_a_failed_analysis_is_tried_again_after_a_restart(application, run):
    application.add(collected(1))
    application.queue.start()
    application.processes.next_search().fail()
    wait_for(lambda: application.state(1) == "failed")
    application.close()

    again = run()
    again.queue.start()
    again.answer(POSITIONS)

    wait_for(lambda: again.state(1) == "ready")


def test_an_unreadable_record_fails(application):
    application.add(collected(1, moves="1. e4 e5 2. Ke3 *"))
    application.queue.start()

    wait_for(lambda: application.state(1) == "failed")
    assert "zapisu partii" in application.game(1).analysis.problem


def test_an_unexpected_error_fails_the_game_without_naming_the_players(
    application, monkeypatch, caplog
):
    # Joined here, so that the lines of a traceback do not hold it.
    secret = "-".join(["somebody", "else"])

    def broken(board):
        raise RuntimeError(secret)

    monkeypatch.setattr(application.explorer, "master_statistics", broken)
    application.add(collected(1))
    application.queue.start()

    wait_for(lambda: application.state(1) == "failed")
    assert "RuntimeError" in application.game(1).analysis.problem
    assert secret not in caplog.text


def test_a_result_that_cannot_be_stored_fails_the_game_until_a_restart(
    application, monkeypatch
):
    def refuse(game, change):
        raise DataFileError("Nie można zapisać pliku.")

    application.add(collected(1), collected(2))
    monkeypatch.setattr(application.store, "change", refuse)
    application.queue.start()

    application.answer(POSITIONS + NEW_POSITIONS)

    wait_for(lambda: application.state(1) == "failed")
    assert application.state(2) == "failed"
    assert application.queue.problem(application.game(2).uuid) == "Nie można zapisać pliku."
    time.sleep(QUIET_SECONDS)
    # Neither is tried again and again.
    assert application.started() == [2, 1]


@pytest.mark.parametrize("moves", ["*", "1. c4 *"])
def test_a_game_of_at_most_one_move_is_skipped_as_it_arrives(application, moves):
    application.add(collected(1, moves=moves))

    assert application.game(1).analysis.state == "skipped"
    assert application.state(1) == "skipped"


def test_a_game_gets_its_opening_as_it_arrives(application):
    application.add(
        collected(1, moves="1. c4 e5 *"),
        collected(2, moves="1. e4 c6 *", color="black"),
        collected(3, moves="1. e4 e5 *"),
    )

    assert [application.game(number).opening_id for number in (1, 2, 3)] == [
        "english",
        "caro-kann",
        None,
    ]
    assert [application.state(number) for number in (1, 2, 3)] == ["queued"] * 3


def test_a_start_gives_stored_games_their_opening(application):
    # As stored before the games were analysed.
    application.store.add([collected(1, moves="1. c4 e5 *")])
    assert application.game(1).opening_id is None

    application.queue.start()
    application.answer(POSITIONS)

    wait_for(lambda: application.state(1) == "ready")
    assert application.game(1).opening_id == "english"


def test_a_new_opening_in_the_configuration_gets_its_games_analysed_again(
    application, run, config_data
):
    application.add(collected(1, moves="1. d4 d5 2. Bf4 *"))
    application.queue.start()
    application.answer(4)
    wait_for(lambda: application.state(1) == "ready")
    assert (application.game(1).opening_id, application.game(1).variant_key) == (None, None)
    application.close()
    config_data["openings"].append(
        {
            "id": "london",
            "name": "System londyński",
            "moves": ["d4", "d5", "Bf4"],
            "color": "white",
        }
    )

    again = run()
    again.queue.start()

    wait_for(lambda: again.game(1).variant_key is not None)
    assert again.game(1).opening_id == "london"
    assert again.state(1) == "ready"
    # Every position comes from the engine's cache.
    assert again.processes.searches.empty()


def test_an_opening_removed_from_the_configuration_leaves_the_analysis(
    application, run, config_data
):
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    application.close()
    del config_data["openings"][0]

    again = run()
    again.queue.start()

    wait_for(lambda: again.game(1).opening_id is None)
    assert again.game(1).variant_key is None
    assert again.game(1).analysis.state == "ready"


def test_a_new_analysis_repeats_the_judgement_without_the_engine(application):
    application.explorer.offline = True
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    assert application.game(1).analysis.book_unknown
    application.explorer.offline = False
    application.explorer.masters.add("", c4=100)

    listed = application.queue.reanalyse(application.game(1).uuid)

    assert listed.analysis_state in ("queued", "running", "ready")
    wait_for(
        lambda: application.state(1) == "ready" and not application.game(1).analysis.book_unknown
    )
    assert application.game(1).analysis.moves[0].category == "book"
    assert application.game(1).variant_key == "Partia angielska 1...e5"
    assert application.processes.searches.empty()


def test_a_new_analysis_without_the_explorer_keeps_the_known_variant(application):
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    application.explorer.offline = True

    application.queue.reanalyse(application.game(1).uuid)

    wait_for(
        lambda: application.state(1) == "ready" and application.game(1).analysis.book_unknown
    )
    assert application.game(1).variant_key == "Partia angielska 1...e5"


def analysed_without_the_explorer(application) -> None:
    """Game 1, analysed while the explorer did not answer; the application then stops."""
    application.explorer.offline = True
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    assert application.game(1).variant_key is None
    application.close()


def test_a_start_finds_the_variant_that_the_explorer_could_not_name(application, run):
    analysed_without_the_explorer(application)
    stored = application.game(1)

    again = run()
    again.queue.start()

    wait_for(lambda: again.game(1).variant_key == "Partia angielska 1...e5")
    assert again.game(1).analysis == stored.analysis
    assert again.processes.searches.empty()


def test_the_queued_games_go_before_a_missing_variant(application, run):
    analysed_without_the_explorer(application)
    again = run()
    again.add(collected(2))

    again.queue.start()
    search = again.processes.next_search()
    time.sleep(QUIET_SECONDS)
    assert again.game(1).variant_key is None
    answer(search)
    again.answer(NEW_POSITIONS - 1)

    wait_for(lambda: again.game(1).variant_key is not None)
    assert again.state(2) == "ready"


def test_a_variant_that_still_cannot_be_named_is_asked_for_once_a_start(application, run):
    analysed_without_the_explorer(application)
    again = run()
    again.explorer.offline = True

    again.queue.start()
    wait_for(lambda: again.asked)
    time.sleep(QUIET_SECONDS)
    again.queue.wake()
    time.sleep(QUIET_SECONDS)

    assert again.asked == ["players"]
    assert again.game(1).variant_key is None


def test_a_build_holds_the_search_for_a_missing_variant_back(application, run):
    analysed_without_the_explorer(application)
    again = run()

    with again.engine.holding_back_deferrable():
        again.queue.start()
        time.sleep(QUIET_SECONDS)
        assert again.asked == []
        started = time.monotonic()
        again.queue.close()

    assert time.monotonic() - started < 2
    assert not [t for t in threading.enumerate() if t.name == "game-analysis"]
    assert again.game(1).variant_key is None


# 1. c4 e5 2. Nc3: only the position after the second move of White names a variant.
NAMED_LATE = "1. c4 e5 2. Nc3 *"
NAMED_LATE_POSITIONS = 4
# The key of such a game by `repertoire.split_move`.
KEY_BY_SPLIT = {1: "English Opening 1...e5", 2: "English Opening: Reversed Sicilian"}


@pytest.fixture
def run_split(run, config_data):
    """A run of the application with a split move, whose explorer names those positions."""

    def run_with(split_move: int) -> Application:
        config_data["repertoire"]["split_move"] = split_move
        application = run()
        application.explorer.name("c4", "English Opening")
        application.explorer.name("c4 e5 Nc3", KEY_BY_SPLIT[2])
        application.explorer.add("c4", e5=100)
        application.explorer.add("c4 e5", Nc3=100)
        return application

    return run_with


def analysed_at(run_split, split_move: int) -> Application:
    """Game 1, analysed with `split_move`; the application then stops."""
    application = run_split(split_move)
    application.add(collected(1, moves=NAMED_LATE))
    application.queue.start()
    application.answer(NAMED_LATE_POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    assert application.game(1).variant_key == KEY_BY_SPLIT[split_move]
    application.close()
    return application


@pytest.mark.parametrize(("before", "after"), [(1, 2), (2, 1)])
def test_a_start_with_another_split_move_names_the_analysed_games_again(
    run_split, before, after
):
    stored = analysed_at(run_split, before).game(1)

    again = run_split(after)
    again.queue.start()

    wait_for(lambda: again.game(1).variant_key == KEY_BY_SPLIT[after])
    assert again.game(1).analysis == stored.analysis
    assert again.processes.searches.empty()


def test_a_start_with_the_same_split_move_names_nothing_again(run_split):
    stored = analysed_at(run_split, 2).game(1)

    again = run_split(2)
    again.queue.start()
    time.sleep(QUIET_SECONDS)

    assert again.asked == []
    assert again.game(1) == stored


def test_a_key_of_another_split_move_goes_before_the_queued_games(run_split):
    analysed_at(run_split, 1)
    again = run_split(2)
    again.add(collected(2))

    again.queue.start()
    again.processes.next_search()

    assert again.game(1).variant_key == KEY_BY_SPLIT[2]


def test_a_key_of_another_split_move_is_dropped_when_the_explorer_fails(run_split):
    analysed_at(run_split, 1)
    again = run_split(2)
    again.explorer.offline = True

    again.queue.start()
    wait_for(lambda: again.asked)
    time.sleep(QUIET_SECONDS)
    again.queue.wake()
    time.sleep(QUIET_SECONDS)

    # Asked once in this run; the old key is not counted meanwhile.
    assert again.asked == ["players"]
    assert again.game(1).variant_key is None
    assert again.game(1).analysis.state == "ready"
    again.close()
    later = run_split(2)
    later.queue.start()
    wait_for(lambda: later.game(1).variant_key == KEY_BY_SPLIT[2])


def test_a_new_analysis_that_cannot_name_a_game_leaves_no_key_of_another_split_move(
    run_split,
):
    analysed_at(run_split, 1)
    # Asked to be analysed again, and stopped before that happens.
    stopped = run_split(1)
    stopped.queue.reanalyse(stopped.game(1).uuid)
    stopped.close()

    again = run_split(2)
    again.explorer.offline = True
    again.queue.start()
    wait_for(lambda: again.state(1) == "ready")

    assert again.game(1).variant_key is None


def test_a_requested_analysis_goes_before_the_queued_games(application):
    application.add(collected(1))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    with application.engine.holding_back_deferrable():
        application.add(collected(5), collected(6))
        wait_for(lambda: application.state(6) == "running")
        listed = application.queue.reanalyse(application.game(1).uuid)
        assert listed.analysis_state == "queued"
        assert application.progress()[-1]["analysis_state"] == "queued"

    # Game 6 goes on, then the requested one, whose positions are cached, then game 5.
    application.answer(2 * NEW_POSITIONS)

    wait_for(lambda: application.state(5) == "ready")
    assert application.started() == [1, 6, 1, 5]


def test_asking_again_for_the_game_in_analysis_changes_nothing(application):
    application.add(collected(1))
    application.queue.start()
    search = application.processes.next_search()

    listed = application.queue.reanalyse(application.game(1).uuid)

    assert listed.analysis_state == "running"
    answer(search)
    application.answer(POSITIONS - 1)
    wait_for(lambda: application.state(1) == "ready")
    time.sleep(QUIET_SECONDS)
    assert application.started() == [1]


def test_a_skipped_game_stays_skipped_when_asked_again(application):
    application.add(collected(1, moves="1. c4 *"))

    assert application.queue.reanalyse(application.game(1).uuid).analysis_state == "skipped"


def test_there_is_no_new_analysis_of_an_unknown_game(application):
    assert application.queue.reanalyse("unknown") is None


def judged_earlier(
    number: int,
    *,
    moves: str | None = None,
    book_unknown: bool = False,
    depth: int = EARLIER_DEPTH,
    version: int = 1,
) -> Game:
    """A game whose analysis the first rules made: White's first move was a blunder."""
    game = collected(number, moves=moves)
    played = [move.move for move in read_game(game.pgn).moves]
    analysis = GameAnalysis(
        state="ready",
        depth=depth,
        categories_version=version,
        moves=tuple(
            AnalysedMove(
                uci=move.uci(),
                category="blunder" if ply == 0 else "good",
                loss=0.3 if ply == 0 else 0.03,
                clock=None,
            )
            for ply, move in enumerate(played)
        ),
        positions=tuple(
            PositionEvaluation(cp=0, mate=None, best="a2a3") for _ in range(len(played) + 1)
        ),
        book_unknown=book_unknown,
    )
    return game.model_copy(update={"analysis": analysis})


def categories(application: Application, number: int) -> list[str]:
    return [move.category for move in application.game(number).analysis.moves]


def errors(application: Application, number: int) -> dict:
    return application.queue.listed(application.game(number)).error_counts.model_dump()


EARLIER_ERRORS = {"miss": 0, "mistake": 0, "blunder": 1}
NO_ERRORS = {"miss": 0, "mistake": 0, "blunder": 0}


def judged_shallow(number: int, **facts) -> Game:
    """A game of the current rules, analysed less deeply than configured now."""
    return judged_earlier(number, depth=SHALLOWER_DEPTH, version=CURRENT_VERSION, **facts)


def test_new_games_go_before_earlier_rules_and_those_before_shallower_ones(application):
    # Not game 5: its 1. c4 gives it an opening, which removes a stored analysis.
    application.add(
        judged_shallow(7),
        judged_earlier(6),
        collected(4),
        judged_earlier(3, depth=SHALLOWER_DEPTH),
        collected(2),
        judged_shallow(1),
    )
    application.queue.start()

    # The first game of each depth searches the initial position; the next ones find it cached.
    application.answer(2 * POSITIONS + 4 * NEW_POSITIONS)

    wait_for(lambda: len(application.ready()) == 6)
    assert application.ready() == [4, 2, 6, 3, 7, 1]


def test_a_game_is_recalculated_as_deep_as_it_was(application):
    application.add(judged_earlier(1))
    application.queue.start()

    depths = []
    for _ in range(POSITIONS):
        search = application.processes.next_search()
        depths.append(search.limit.depth)
        answer(search)

    wait_for(lambda: application.recalculated(1))
    assert depths == [EARLIER_DEPTH] * POSITIONS
    assert application.game(1).analysis.depth == EARLIER_DEPTH
    # Neither move lost anything, by the rules as they are now.
    assert categories(application, 1) == ["excellent", "excellent"]


def test_a_recalculation_takes_the_engine_s_results_from_its_cache(application, run):
    application.add(collected(1, moves="1. c4 e5 *"))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    judged = application.game(1)
    application.store.change(
        judged,
        lambda game: game.model_copy(
            update={"analysis": game.analysis.model_copy(update={"categories_version": 1})}
        ),
    )
    application.close()

    again = run()
    again.queue.start()

    wait_for(lambda: again.recalculated(1))
    assert again.processes.searches.empty()
    # Also the key of the variant stays.
    assert again.game(1) == judged


def test_a_game_stays_ready_with_its_earlier_categories_while_recalculated(application):
    application.add(judged_earlier(1))
    earlier = application.game(1)
    application.queue.start()

    first = application.processes.next_search()
    assert application.state(1) == "ready"
    assert errors(application, 1) == EARLIER_ERRORS
    answer(first)
    application.processes.next_search()
    assert application.game(1) == earlier
    assert application.progress() == []
    assert (application.state(1), errors(application, 1)) == ("ready", EARLIER_ERRORS)


def test_the_end_of_a_recalculation_is_published_with_the_new_counts(application):
    application.add(judged_earlier(1))
    application.queue.start()

    application.answer(POSITIONS)

    wait_for(application.progress)
    time.sleep(QUIET_SECONDS)
    assert application.progress() == [
        {
            "uuid": application.game(1).uuid,
            "analysis_state": "ready",
            "error_counts": NO_ERRORS,
            "accuracy": {"white": 100, "black": 100},
            "chess_com_accuracy": None,
            "analysed_positions": None,
            "total_positions": None,
        }
    ]
    assert errors(application, 1) == NO_ERRORS


def test_a_recalculated_game_is_not_recalculated_again(application, run, config_data):
    application.add(judged_earlier(1))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.recalculated(1))
    application.queue.wake()
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()
    stored = application.game(1)
    application.close()
    # New thresholds do not make a stored analysis an earlier one.
    config_data["classification"]["excellent_max_loss"] = 0.001

    again = run()
    again.queue.start()
    time.sleep(QUIET_SECONDS)

    assert again.processes.searches.empty()
    assert again.progress() == []
    assert again.game(1).analysis == stored.analysis


def test_a_skipped_game_stored_without_a_version_stays_as_it_is(application):
    application.add(collected(1, moves="1. c4 *"))
    stored = application.game(1)

    application.queue.start()
    time.sleep(QUIET_SECONDS)

    assert application.game(1) == stored
    assert application.progress() == []


def test_without_the_theory_the_earlier_analysis_stays_until_a_restart(
    application, run, caplog
):
    application.explorer.offline = True
    application.add(judged_earlier(1))
    earlier = application.game(1)
    application.queue.start()

    wait_for(lambda: application.asked)
    time.sleep(QUIET_SECONDS)
    application.queue.wake()
    time.sleep(QUIET_SECONDS)

    # Asked once, and nothing for the engine to do.
    assert application.asked == ["masters"]
    assert application.processes.searches.empty()
    assert application.game(1) == earlier
    assert (application.state(1), errors(application, 1)) == ("ready", EARLIER_ERRORS)
    assert application.progress() == []
    assert earlier.uuid in caplog.text
    application.close()

    again = run()
    again.queue.start()
    again.answer(POSITIONS)

    wait_for(lambda: again.recalculated(1))


def test_a_game_that_lacked_theory_is_recalculated_without_it(application):
    application.explorer.offline = True
    application.add(judged_earlier(1, book_unknown=True))
    application.queue.start()

    application.answer(POSITIONS)

    wait_for(lambda: application.recalculated(1))
    assert application.game(1).analysis.book_unknown


def fail_once(monkeypatch, owner, name: str, error: Exception) -> None:
    """The next call of `owner.name` raises `error`; later ones work again."""
    working = getattr(owner, name)

    def failing(*args, **options):
        monkeypatch.setattr(owner, name, working)
        raise error

    monkeypatch.setattr(owner, name, failing)


@pytest.mark.parametrize(
    ("owner", "name", "error"),
    [
        pytest.param("engine", "analyse", RuntimeError("broken"), id="the program"),
        pytest.param("engine", "analyse", OSError("disk full"), id="the engine's cache"),
        pytest.param(
            "store", "change", DataFileError("Nie można zapisać pliku."), id="the games file"
        ),
    ],
)
def test_a_failed_recalculation_keeps_the_earlier_analysis_until_a_restart(
    application, run, monkeypatch, caplog, owner, name, error
):
    application.add(judged_earlier(1), judged_earlier(2))
    earlier = application.game(2)
    fail_once(monkeypatch, getattr(application, owner), name, error)
    application.queue.start()
    if owner == "store":
        # Game 2 is analysed to the end before its result cannot be stored; of game 1
        # the initial position is in the cache then.
        application.answer(POSITIONS)
        application.answer(NEW_POSITIONS)
    else:
        application.answer(POSITIONS)

    wait_for(lambda: application.recalculated(1))
    application.queue.wake()
    time.sleep(QUIET_SECONDS)

    assert application.processes.searches.empty()
    assert application.game(2) == earlier
    assert (application.state(2), errors(application, 2)) == ("ready", EARLIER_ERRORS)
    assert application.queue.problem(earlier.uuid) is None
    assert application.ready() == [1]
    assert [event["uuid"] for event in application.progress()] == [application.game(1).uuid]
    assert earlier.uuid in caplog.text
    application.close()

    again = run()
    again.queue.start()

    # Its initial position is in the cache.
    again.answer(NEW_POSITIONS if owner == "engine" else 0)
    wait_for(lambda: again.recalculated(2))


def test_an_engine_that_fails_a_recalculation_leaves_the_earlier_analysis(
    application, caplog
):
    application.add(judged_earlier(1), judged_earlier(2))
    earlier = application.game(2)
    application.queue.start()

    application.processes.next_search().fail()
    application.answer(POSITIONS)

    wait_for(lambda: application.recalculated(1))
    application.queue.wake()
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()
    assert application.game(2) == earlier
    assert application.state(2) == "ready"
    assert application.ready() == [1]
    assert earlier.uuid in caplog.text


def test_a_game_that_cannot_be_read_keeps_its_earlier_analysis(application, caplog):
    unreadable = judged_earlier(2).model_copy(update={"pgn": "1. e4 e5 2. Ke3 *"})
    application.add(judged_earlier(1))
    application.store.add([unreadable])
    application.queue.start()

    application.answer(POSITIONS)

    wait_for(lambda: application.recalculated(1))
    assert application.game(2) == unreadable
    assert application.state(2) == "ready"
    assert unreadable.uuid in caplog.text


def test_stopping_during_a_recalculation_leaves_the_earlier_analysis(
    application, run, caplog
):
    application.add(judged_earlier(1))
    earlier = application.game(1)
    application.queue.start()
    search = application.processes.next_search()

    application.queue.close()

    assert search.stopped.is_set()
    assert not [t for t in threading.enumerate() if t.name == "game-analysis"]
    assert application.game(1) == earlier
    assert application.progress() == []
    assert earlier.uuid not in caplog.text
    application.engine.close()
    again = run()
    again.queue.start()
    again.answer(POSITIONS)
    wait_for(lambda: again.recalculated(1))


def test_a_build_holds_a_recalculation_back(application):
    application.add(judged_earlier(1))
    with application.engine.holding_back_deferrable():
        application.queue.start()
        time.sleep(QUIET_SECONDS)
        assert application.processes.searches.empty()
        assert application.asked == []

    application.answer(POSITIONS)
    wait_for(lambda: application.recalculated(1))


def test_a_requested_analysis_goes_before_the_recalculations(application):
    application.add(judged_earlier(1))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.recalculated(1))
    with application.engine.holding_back_deferrable():
        application.add(judged_earlier(6), judged_earlier(7))
        time.sleep(QUIET_SECONDS)
        application.queue.reanalyse(application.game(1).uuid)

    # Game 7 goes on, then the requested one, then game 6.
    application.answer(NEW_POSITIONS + POSITIONS + NEW_POSITIONS)

    wait_for(lambda: len(application.ready()) == 4)
    assert application.ready() == [1, 7, 1, 6]
    assert application.game(1).analysis.depth != EARLIER_DEPTH


def test_asking_again_for_the_game_being_recalculated_analyses_it_anew(application):
    application.add(judged_earlier(1))
    application.queue.start()
    recalculating = application.processes.next_search()

    listed = application.queue.reanalyse(application.game(1).uuid)

    assert listed.analysis_state == "queued"
    assert recalculating.stopped.is_set()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()
    assert application.game(1).analysis.depth != EARLIER_DEPTH
    assert [event["analysis_state"] for event in application.progress()] == [
        "queued",
        *["running"] * (POSITIONS + 1),
        "ready",
    ]


def test_a_recalculation_that_ends_after_a_new_request_stores_nothing(
    application, monkeypatch
):
    recalculate = application.analyser.recalculate

    def asked_meanwhile(game, abandonment):
        found = recalculate(game, abandonment)
        application.queue.reanalyse(game.uuid)
        return found

    monkeypatch.setattr(application.analyser, "recalculate", asked_meanwhile)
    application.add(judged_earlier(1))
    application.queue.start()

    application.answer(POSITIONS)
    # The requested analysis, at the depth of the configuration.
    application.answer(POSITIONS)

    wait_for(lambda: application.state(1) == "ready")
    time.sleep(QUIET_SECONDS)
    assert application.game(1).analysis.depth != EARLIER_DEPTH
    assert application.ready() == [1]


def test_an_analysis_of_moves_that_the_archive_replaced_meanwhile_stores_nothing(application):
    application.add(collected(1, moves="1. a3 a6 *"))
    application.queue.start()
    first = application.processes.next_search()
    # The archive reports other moves for the game in analysis.
    entry = archive_game(1, ended=datetime(2026, 11, 1, tzinfo=UTC))
    entry["pgn"] = "1. b3 b6 *"
    [archived] = select_games([entry], USERNAME).games
    stored = application.store.add([application.queue.prepared(archived)])
    application.queue.wake()
    assert len(stored.replaced) == 1

    answer(first)
    application.answer(POSITIONS - 1)
    # The game is analysed again, by its new moves; the initial position is known.
    application.answer(NEW_POSITIONS)

    wait_for(lambda: application.state(1) == "ready")
    assert [move.uci for move in application.game(1).analysis.moves] == ["b2b3", "b7b6"]


def answered_depths(application: Application, count: int = POSITIONS) -> list[int]:
    """Answer the next `count` searches; return how deep each was asked to be."""
    depths = []
    for _ in range(count):
        search = application.processes.next_search()
        depths.append(search.limit.depth)
        answer(search)
    return depths


def test_a_shallower_analysis_is_made_again_as_deep_as_configured(application):
    application.add(judged_shallow(1))
    application.queue.start()

    depths = answered_depths(application)

    wait_for(lambda: application.game(1).analysis.depth == CONFIGURED_DEPTH)
    assert depths == [CONFIGURED_DEPTH] * POSITIONS
    assert categories(application, 1) == ["excellent", "excellent"]


@pytest.mark.parametrize("depth", [CONFIGURED_DEPTH, CONFIGURED_DEPTH + 1])
def test_an_analysis_as_deep_as_configured_or_deeper_does_not_wait(application, depth):
    application.add(judged_earlier(1, depth=depth, version=CURRENT_VERSION))
    stored = application.game(1)
    application.queue.start()

    time.sleep(QUIET_SECONDS)

    assert application.processes.searches.empty()
    assert application.asked == []
    assert application.game(1) == stored


def test_a_game_of_earlier_rules_and_shallower_is_analysed_once(application):
    application.add(judged_earlier(1, depth=SHALLOWER_DEPTH))
    application.queue.start()

    depths = answered_depths(application)

    wait_for(lambda: application.recalculated(1))
    application.queue.wake()
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()
    assert depths == [CONFIGURED_DEPTH] * POSITIONS
    assert application.game(1).analysis.depth == CONFIGURED_DEPTH
    assert application.ready() == [1]


def test_a_greater_configured_depth_analyses_the_ready_games_again_once(
    application, run, config_data
):
    application.add(collected(1))
    application.queue.start()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    application.close()
    config_data["games"]["analysis_depth"] = 20

    again = run()
    again.queue.start()
    depths = answered_depths(again)

    wait_for(lambda: again.game(1).analysis.depth == 20)
    assert depths == [20] * POSITIONS
    again.close()
    later = run()
    later.queue.start()
    time.sleep(QUIET_SECONDS)
    assert later.processes.searches.empty()
    assert later.progress() == []


def test_a_smaller_configured_depth_analyses_nothing_again(application, run, config_data):
    config_data["games"]["analysis_depth"] = 20
    deeper = run()
    deeper.add(collected(1))
    deeper.queue.start()
    deeper.answer(POSITIONS)
    wait_for(lambda: deeper.state(1) == "ready")
    stored = deeper.game(1)
    deeper.close()
    config_data["games"]["analysis_depth"] = CONFIGURED_DEPTH

    again = run()
    again.queue.start()
    time.sleep(QUIET_SECONDS)

    assert again.processes.searches.empty()
    assert again.game(1) == stored
    again.add(collected(2))
    assert answered_depths(again) == [CONFIGURED_DEPTH] * POSITIONS
    wait_for(lambda: again.state(2) == "ready")
    assert again.game(1) == stored


def test_a_game_stays_ready_with_its_shallower_analysis_until_the_new_one_is_stored(
    application,
):
    application.add(judged_shallow(1))
    shallower = application.game(1)
    application.queue.start()

    application.answer(POSITIONS - 1)
    last = application.processes.next_search()

    assert application.game(1) == shallower
    assert (application.state(1), errors(application, 1)) == ("ready", EARLIER_ERRORS)
    assert application.progress() == []
    answer(last)
    wait_for(application.progress)
    time.sleep(QUIET_SECONDS)
    [event] = application.progress()
    assert (event["analysis_state"], event["error_counts"]) == ("ready", NO_ERRORS)


def test_a_game_that_arrives_during_the_analysis_of_shallower_ones_goes_next(application):
    application.add(judged_shallow(6), judged_shallow(7))
    application.queue.start()
    first = application.processes.next_search()
    # Older than both, as an import from the game's page can be.
    application.add(collected(1))
    application.queue.analyse_first(application.game(1).uuid)

    answer(first)
    application.answer(NEW_POSITIONS + 2 * NEW_POSITIONS)

    wait_for(lambda: len(application.ready()) == 3)
    assert application.ready() == [7, 1, 6]


@pytest.mark.parametrize("failure", ["engine", "theory"])
def test_a_shallower_analysis_that_cannot_be_made_again_stays_until_a_restart(
    application, run, caplog, failure
):
    application.explorer.offline = failure == "theory"
    application.add(judged_shallow(1))
    shallower = application.game(1)
    application.queue.start()
    if failure == "engine":
        application.processes.next_search().fail()

    wait_for(lambda: shallower.uuid in caplog.text)
    application.queue.wake()
    time.sleep(QUIET_SECONDS)

    assert application.processes.searches.empty()
    assert application.game(1) == shallower
    assert (application.state(1), errors(application, 1)) == ("ready", EARLIER_ERRORS)
    assert application.progress() == []
    application.close()

    again = run()
    again.queue.start()
    again.answer(POSITIONS)

    wait_for(lambda: again.game(1).analysis.depth == CONFIGURED_DEPTH)


def test_asking_again_for_a_shallower_game_being_analysed_again_analyses_it_anew(application):
    application.add(judged_shallow(1))
    application.queue.start()
    under_way = application.processes.next_search()

    listed = application.queue.reanalyse(application.game(1).uuid)

    assert listed.analysis_state == "queued"
    assert under_way.stopped.is_set()
    application.answer(POSITIONS)
    wait_for(lambda: application.state(1) == "ready")
    assert application.game(1).analysis.depth == CONFIGURED_DEPTH
    assert application.started() == [1]

# The user pauses and resumes the recalculation of the history (game accuracy
# specification 4.3): the games of earlier rules and the shallower ones.


def depth_of(application: Application, number: int) -> int | None:
    """The depth of the stored analysis of a game; None while it has none."""
    analysis = application.game(number).analysis
    return None if analysis is None else analysis.depth


def test_a_paused_recalculation_leaves_both_groups_of_the_history_alone(application):
    application.recalculating_history = False
    application.add(judged_earlier(1), judged_shallow(2), judged_earlier(3, depth=SHALLOWER_DEPTH))
    stored = [application.game(number) for number in (1, 2, 3)]
    application.queue.start()

    time.sleep(QUIET_SECONDS)

    assert application.processes.searches.empty()
    assert application.asked == []
    assert [application.game(number) for number in (1, 2, 3)] == stored
    assert application.queue.history_waiting() == 3


def test_a_paused_recalculation_still_analyses_new_games_and_those_asked_again(application):
    application.recalculating_history = False
    application.add(judged_earlier(1), judged_shallow(2))
    application.queue.start()
    application.add(collected(3))

    application.answer(POSITIONS)

    wait_for(lambda: application.state(3) == "ready")
    # A game that the user asks to analyse again loses its old analysis and is a new one.
    application.queue.reanalyse(application.game(1).uuid)
    application.answer(NEW_POSITIONS)
    wait_for(lambda: depth_of(application, 1) == CONFIGURED_DEPTH)
    # A game sent from its page goes before the queue like any game without an analysis.
    application.add(collected(4))
    application.queue.analyse_first(application.game(4).uuid)
    application.answer(NEW_POSITIONS)
    wait_for(lambda: application.state(4) == "ready")
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()
    assert application.started() == [3, 1, 4]
    # Game 2 was never touched; the history waits for the user.
    assert application.game(2).analysis.depth == SHALLOWER_DEPTH
    assert application.queue.history_waiting() == 1


def test_a_resumed_recalculation_goes_on_without_a_restart(application):
    application.recalculating_history = False
    application.add(judged_earlier(1), judged_shallow(2))
    application.queue.start()
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()

    application.recalculating_history = True
    application.queue.wake()
    # The earlier rules go before the shallower ones; each depth has its own cache.
    application.answer(2 * POSITIONS)

    wait_for(lambda: application.recalculated(1))
    wait_for(lambda: depth_of(application, 2) == CONFIGURED_DEPTH)
    assert application.queue.history_waiting() == 0


def test_the_game_recalculated_when_the_recalculation_is_paused_is_finished(application):
    application.add(judged_shallow(6), judged_shallow(7))
    application.queue.start()
    # Game 7 is the newer one.
    first = application.processes.next_search()

    application.recalculating_history = False
    answer(first)
    application.answer(POSITIONS - 1)

    wait_for(lambda: depth_of(application, 7) == CONFIGURED_DEPTH)
    assert not first.stopped.is_set()
    time.sleep(QUIET_SECONDS)
    assert application.processes.searches.empty()
    assert depth_of(application, 6) == SHALLOWER_DEPTH
    assert application.queue.history_waiting() == 1


def test_a_recalculation_that_failed_does_not_wait_in_the_count(application, caplog):
    application.explorer.offline = True
    application.add(judged_shallow(1), judged_shallow(2))
    kept = application.game(2)
    application.queue.start()

    wait_for(lambda: kept.uuid in caplog.text)
    application.queue.wake()

    # Game 2, the newer one, failed and stays until a restart; game 1 failed too.
    wait_for(lambda: application.queue.history_waiting() == 0)
