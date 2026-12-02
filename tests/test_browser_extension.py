"""The Chrome extension's manifest (specification 4.1, 2.1): permissions, no background work, identifier."""

import base64
import hashlib
import json
from pathlib import Path

import pytest

_EXTENSION = Path(__file__).parent.parent / "browser_extension"

# The identifier T1 measured in Chromium 159 for this key (chrome.runtime.id of the loaded
# extension). The application's constant must be the same string.
_EXTENSION_ID = "ehgbdjmpihoglalecefjpjipgpchpdji"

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
}


@pytest.fixture(scope="module")
def manifest():
    return json.loads((_EXTENSION / "manifest.json").read_text(encoding="utf-8"))


def test_permissions_are_exactly_active_tab_and_storage(manifest):
    assert sorted(manifest["permissions"]) == ["activeTab", "storage"]
    assert sorted(manifest["host_permissions"]) == ["http://127.0.0.1/*", "http://localhost/*"]


def test_manifest_has_no_field_outside_the_allowed_set(manifest):
    assert set(manifest) <= _ALLOWED_FIELDS
    for forbidden in ("content_scripts", "background", "externally_connectable", "optional_permissions"):
        assert forbidden not in manifest


def test_identifier_computed_from_the_key_is_the_application_constant(manifest):
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    computed = "".join(chr(ord("a") + int(character, 16)) for character in digest)
    assert computed == _EXTENSION_ID


def test_every_file_the_manifest_names_exists(manifest):
    names = [manifest["action"]["default_popup"], manifest["options_ui"]["page"]]
    names += list(manifest["icons"].values()) + list(manifest["action"]["default_icon"].values())
    missing = [name for name in names if not (_EXTENSION / name).is_file()]
    assert missing == []
