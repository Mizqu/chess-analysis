"""The extension's scripts for the game in progress (game preparation specification 4.1, 5.2).

They run in Chromium, over the page samples of tests/data, with `chrome` and `fetch` put in
their place by the test. Needs Playwright (see TESTING.md); without it the module is skipped.
"""

import json
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

_EXTENSION = Path(__file__).parent.parent / "browser_extension"
_SAMPLES = Path(__file__).parent / "data" / "chess_com_page_move_list"
_EXPECTED = json.loads((_SAMPLES / "expected.json").read_text(encoding="utf-8"))

_NUMBER = "900000000018"
_ADDRESS = f"https://www.chess.com/game/{_NUMBER}"
_MOVES = _EXPECTED["live_game_finished"]["moves"]

_CHROME_OF_THE_PAGE = """
window.sent = [];
window.chrome = { runtime: { sendMessage: (message) => { window.sent.push(message); return Promise.resolve(); } } };
"""


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def context(browser):
    context = browser.new_context()
    yield context
    context.close()


def _sample(name):
    return (_SAMPLES / f"{name}.html").read_text(encoding="utf-8")


def _played(name="live_game_finished"):
    """A live game that the user is playing: a finished sample without its close button."""
    html = _sample(name)
    start = html.index('<button class="tabs-close"')
    end = html.index("</button>", start) + len("</button>")
    return html[:start] + html[end:]


@pytest.fixture
def read(context):
    """The page at an address, with the content script running in it."""

    def open_page(html, address=_ADDRESS):
        page = context.new_page()
        # Every request is answered here: the tests reach no network.
        page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
        page.goto(address)
        page.evaluate(_CHROME_OF_THE_PAGE)
        for script in ("addresses.js", "move_list_reader.js"):
            page.add_script_tag(path=_EXTENSION / script)
        return page

    return open_page


def _sent(page):
    # The observer of the script runs before a timer set after the change of the page.
    page.evaluate("() => new Promise((resolve) => setTimeout(resolve, 0))")
    return page.evaluate("window.sent")


@pytest.mark.parametrize("name", ["live_game_finished", "live_game_promotion", "watched_game_finished"])
def test_the_moves_of_a_game_being_played_are_sent_whole(read, name):
    number = _EXPECTED[name]["address"].rsplit("/", 1)[1]

    page = read(_played(name), _EXPECTED[name]["address"])

    assert _sent(page) == [{"number": number, "moves": _EXPECTED[name]["moves"]}]


@pytest.mark.parametrize("name", sorted(_EXPECTED))
def test_a_sample_as_it_was_captured_sends_nothing(read, name):
    # Finished, watched and Chess960 games, and a game against a computer.
    page = read(_sample(name), _EXPECTED[name]["address"])

    assert _sent(page) == []


def test_a_variant_being_played_sends_nothing(read):
    page = read(_played("chess960_game_finished"))

    assert _sent(page) == []


@pytest.mark.parametrize("kind", ["hyper", "bullet", "blitz", "rapid", "classic"])
def test_every_kind_of_live_standard_chess_is_read(read, kind):
    page = read(_played().replace("game-time-blitz", f"game-time-{kind}"))

    assert _sent(page) == [{"number": _NUMBER, "moves": _MOVES}]


@pytest.mark.parametrize("glyph", ["game-time-daily", "square-hollow-blank", "game-type-bughouse", "board"])
def test_another_icon_of_the_game_tab_sends_nothing(read, glyph):
    page = read(_played().replace("game-time-blitz", glyph))

    assert _sent(page) == []


@pytest.mark.parametrize(
    "address",
    [
        _ADDRESS,
        _ADDRESS + "/",
        f"https://www.chess.com/game/live/{_NUMBER}",
        f"https://www.chess.com/game/{_NUMBER}?move=0",
    ],
)
def test_the_number_is_the_one_of_the_address(read, address):
    page = read(_played(), address)

    assert [message["number"] for message in _sent(page)] == [_NUMBER]


@pytest.mark.parametrize(
    "path",
    [
        "/play/online",
        "/play/computer/Test-BOT",
        f"/game/daily/{_NUMBER}",
        f"/game/computer/{_NUMBER}",
        f"/analysis/game/live/{_NUMBER}",
        f"/live/game/{_NUMBER}",
        f"/game/{_NUMBER}/review",
        "/game/0123",
        "/game/" + "1" * 21,
    ],
)
def test_a_page_without_the_number_of_a_live_game_sends_nothing(read, path):
    page = read(_played(), f"https://www.chess.com{path}")

    assert _sent(page) == []


# Each is one change of a page that is otherwise read.
_UNREADABLE = {
    "another tab is selected": "document.querySelector('[data-tab=game]').classList.remove('tabs-active')",
    "two game tabs": "const tab = document.querySelector('[data-tab=game]'); tab.after(tab.cloneNode(true))",
    "no move list": "document.querySelector('wc-simple-move-list').remove()",
    "two move lists": "const list = document.querySelector('wc-simple-move-list'); list.after(list.cloneNode(true))",
    "no sidebar": "document.getElementById('board-layout-sidebar').removeAttribute('id')",
    "a ply is missing": "document.querySelector('[data-node=\"0-3\"]').remove()",
    "a ply without its text": "document.querySelector('[data-node=\"0-3\"] .node-highlight-content').remove()",
    "a move that is none": "document.querySelector('[data-node=\"0-3\"] .node-highlight-content').textContent = 'd5?!'",
    "an empty ply": "document.querySelector('[data-node=\"0-3\"] .node-highlight-content').textContent = ''",
}


@pytest.mark.parametrize("change", list(_UNREADABLE.values()), ids=list(_UNREADABLE))
def test_a_page_that_cannot_be_read_whole_sends_nothing(read, change):
    # The change is made before the script comes, so the page is never read as it was.
    page = read(_played().replace("</body>", f"<script>{change}</script></body>"))

    assert _sent(page) == []


@pytest.mark.parametrize(
    ("shown", "san"),
    [("d1=H", "d1=Q"), ("d1=W+", "d1=R+"), ("exd8=G#", "exd8=B#"), ("a8=S", "a8=N"), ("a8=Q", "a8=Q"), ("a8=N", "a8=N")],
)
def test_the_piece_of_a_promotion_is_given_in_english(read, shown, san):
    page = read(_played().replace(">c4 </span>", f">{shown} </span>", 1))

    assert _sent(page)[0]["moves"][0] == san


def test_a_new_move_sends_the_whole_list_once(read):
    page = read(_played())
    plies = len(_MOVES)

    page.evaluate(
        """(index) => document.querySelector('wc-simple-move-list').insertAdjacentHTML('beforeend',
          `<div class="main-line-ply" data-node="0-${index}"><span class="node-highlight-content">h6 </span></div>`)""",
        plies,
    )

    assert [message["moves"] for message in _sent(page)] == [_MOVES, [*_MOVES, "h6"]]


def test_a_move_taken_back_sends_the_shorter_list(read):
    page = read(_played())

    page.evaluate("(last) => document.querySelector(`[data-node=\"0-${last}\"]`).remove()", len(_MOVES) - 1)

    assert [message["moves"] for message in _sent(page)] == [_MOVES, _MOVES[:-1]]


def test_a_change_of_the_page_that_leaves_the_moves_sends_nothing_more(read):
    page = read(_played())

    page.evaluate(
        """() => {
          document.body.insertAdjacentHTML('beforeend', '<div>0:59</div>');
          document.querySelector('.node-highlight-content').classList.add('selected');
        }"""
    )

    assert len(_sent(page)) == 1


def test_a_list_that_comes_back_unchanged_is_not_sent_again(read):
    # The list is gone while another tab of the sidebar is selected.
    page = read(_played())
    page.evaluate("document.querySelector('[data-tab=game]').classList.remove('tabs-active')")
    _sent(page)

    page.evaluate("document.querySelector('[data-tab=game]').classList.add('tabs-active')")

    assert len(_sent(page)) == 1


def test_a_list_that_appears_after_the_script_is_read(read):
    page = read(_played().replace("<body>", "<body><template>").replace("</body>", "</template></body>"))
    assert _sent(page) == []

    page.evaluate("document.body.append(document.querySelector('template').content)")

    assert _sent(page) == [{"number": _NUMBER, "moves": _MOVES}]


def test_a_list_without_a_move_is_not_sent(read):
    page = read(
        _played().replace(
            "</body>",
            "<script>document.querySelector('wc-simple-move-list').replaceChildren()</script></body>",
        )
    )

    assert _sent(page) == []


def test_nothing_is_sent_after_the_end_of_the_game(read):
    page = read(_played())
    _sent(page)

    # chess.com gives the tab its close button, and a viewer may then step through the game.
    page.evaluate(
        """(last) => {
          document.querySelector('[data-tab=game]').insertAdjacentHTML('beforeend', '<button class="tabs-close"></button>');
          document.querySelector(`[data-node="0-${last}"]`).remove();
        }""",
        len(_MOVES) - 1,
    )

    assert len(_sent(page)) == 1


def test_the_script_changes_nothing_in_the_page(context, read):
    untouched = context.new_page()
    untouched.set_content(_played())

    page = read(_played())
    _sent(page)
    page.evaluate("document.querySelectorAll('script').forEach((script) => script.remove())")

    assert page.evaluate("document.body.innerHTML.trim()") == untouched.evaluate("document.body.innerHTML.trim()")


# The service worker.

_APP = "http://127.0.0.1:8765"
_CHROME_OF_THE_WORKER = """
window.requests = [];
window.listeners = [];
window.importScripts = () => {};
window.fetch = (url, options) => {
  window.requests.push({ url, ...options });
  return window.appIsDown ? Promise.reject(new TypeError('Failed to fetch')) : Promise.resolve({ status: 204 });
};
window.chrome = {
  runtime: { onMessage: { addListener: (listener) => window.listeners.push(listener) } },
  storage: { local: { get: async (key) => (window.saved === undefined ? {} : { [key]: window.saved }) } },
};
window.unhandled = [];
window.addEventListener('unhandledrejection', (event) => window.unhandled.push(String(event.reason)));
"""
_REPORT = {"number": _NUMBER, "moves": ["e4", "e5"]}


@pytest.fixture
def worker(context):
    """The service worker's script over a `chrome` and a `fetch` of the test."""

    def start(saved_address=_APP, app_is_down=False):
        page = context.new_page()
        page.evaluate(_CHROME_OF_THE_WORKER)
        page.evaluate("([saved, down]) => { window.saved = saved ?? undefined; window.appIsDown = down; }", [saved_address, app_is_down])
        for script in ("addresses.js", "service_worker.js"):
            page.add_script_tag(path=_EXTENSION / script)
        return page

    return start


def _report(page, message=_REPORT):
    page.evaluate(
        """async (message) => {
          window.listeners.forEach((listener) => listener(message, {}, () => {}));
          await new Promise((resolve) => setTimeout(resolve, 10));
        }""",
        message,
    )
    return page.evaluate("window.requests")


def test_a_report_is_one_request_to_the_application(worker):
    [request] = _report(worker())

    assert request["url"] == f"{_APP}/api/games/in-progress"
    assert request["method"] == "POST"
    assert request["headers"] == {"Content-Type": "application/json"}
    assert json.loads(request["body"]) == _REPORT


@pytest.mark.parametrize("saved", [None, "", "http://evil.example:80", "http://127.0.0.1:8765/"])
def test_without_the_address_of_the_application_nothing_is_requested(worker, saved):
    assert _report(worker(saved_address=saved)) == []


def test_a_failed_request_is_neither_repeated_nor_kept(worker):
    page = worker(app_is_down=True)

    _report(page)
    page.evaluate("window.appIsDown = false")
    later = {"number": _NUMBER, "moves": ["e4", "e5", "Nf3"]}
    requests = _report(page, later)

    assert [json.loads(request["body"]) for request in requests] == [_REPORT, later]
    assert page.evaluate("window.unhandled") == []
