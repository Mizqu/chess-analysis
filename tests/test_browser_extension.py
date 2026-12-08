"""The Chrome extension's manifest: permissions, scripts, identifier (finished game import
specification 4.1, game preparation specification 4.1 point 5 and 5.2).
"""

import base64
import hashlib
import json
from pathlib import Path

import pytest

from chess_analysis.web.local_only import EXTENSION_ORIGIN

_EXTENSION = Path(__file__).parent.parent / "browser_extension"

# Every top-level manifest field. A field outside this set is a new capability that needs a
# decision against the Fair Play rule, so adding one fails the test.
_ALLOWED_FIELDS = {
    "manifest_version",
    "name",
    "description",
    "version",
    "key",
    "permissions",
    "host_permissions",
    "action",
    "options_ui",
    "icons",
    "content_scripts",
    "background",
}


@pytest.fixture(scope="module")
def manifest():
    return json.loads((_EXTENSION / "manifest.json").read_text(encoding="utf-8"))


def test_permissions_are_exactly_active_tab_and_storage(manifest):
    assert sorted(manifest["permissions"]) == ["activeTab", "storage"]
    assert sorted(manifest["host_permissions"]) == ["http://127.0.0.1/*", "http://localhost/*"]


def test_manifest_has_exactly_the_allowed_fields(manifest):
    assert set(manifest) == _ALLOWED_FIELDS


def test_the_content_script_runs_only_on_the_pages_of_live_games(manifest):
    assert manifest["content_scripts"] == [
        {
            "matches": ["https://www.chess.com/play/online*", "https://www.chess.com/game/*"],
            "js": ["addresses.js", "move_list_reader.js"],
        }
    ]


def test_the_background_is_one_service_worker(manifest):
    assert manifest["background"] == {"service_worker": "service_worker.js"}


def test_identifier_computed_from_the_key_is_the_one_in_the_application_origin(manifest):
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    computed = "".join(chr(ord("a") + int(character, 16)) for character in digest)
    assert EXTENSION_ORIGIN == f"chrome-extension://{computed}"


def test_every_file_the_manifest_names_exists(manifest):
    names = [manifest["action"]["default_popup"], manifest["options_ui"]["page"]]
    names += list(manifest["icons"].values()) + list(manifest["action"]["default_icon"].values())
    names += [manifest["background"]["service_worker"], *manifest["content_scripts"][0]["js"]]
    missing = [name for name in names if not (_EXTENSION / name).is_file()]
    assert missing == []
