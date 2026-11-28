import json

import pytest

from chess_analysis.data_files import write_json_atomically


def test_document_is_written_with_its_directories(tmp_path):
    path = tmp_path / "data" / "choices" / "entry.json"

    write_json_atomically(path, {"schema_version": 1, "name": "zażółć"})
    write_json_atomically(path, {"schema_version": 1, "name": "gęślą"})

    assert json.loads(path.read_text(encoding="utf-8")) == {"schema_version": 1, "name": "gęślą"}
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("failing", ["serialisation", "replacement"])
def test_failed_write_keeps_the_old_content(failing, tmp_path, monkeypatch):
    path = tmp_path / "entry.json"
    write_json_atomically(path, {"kept": True})
    document: object = {"kept": False}
    if failing == "serialisation":
        document = {"kept": False, "unwritable": object()}
    else:

        def refuse(source, target):
            raise OSError("disk full")

        monkeypatch.setattr("os.replace", refuse)

    with pytest.raises((TypeError, OSError)):
        write_json_atomically(path, document)

    assert json.loads(path.read_text(encoding="utf-8")) == {"kept": True}
    assert list(tmp_path.iterdir()) == [path]
