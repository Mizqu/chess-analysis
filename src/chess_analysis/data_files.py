"""Write the JSON files that the application keeps in its data directory."""

import json
import os
import tempfile
from pathlib import Path


def write_json_atomically(path: Path, document: object) -> None:
    """Put `document` at `path` so that the file holds the old or the new content, never a part."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    temporary = Path(name)
    try:
        with open(handle, "w", encoding="utf-8") as file:
            json.dump(document, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
