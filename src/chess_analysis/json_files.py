"""Write the application's JSON data files."""

import json
import os
import tempfile
from pathlib import Path


def write_json(path: Path, content: object) -> None:
    """Replace the file at `path` with `content`; a reader never sees a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # The temporary file is on the same drive, so that replacing is one step.
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(content, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
