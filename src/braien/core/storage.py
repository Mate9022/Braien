"""Shared helpers for Brain's small local JSON data files."""

import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def data_directory() -> Path:
    """The per-user folder where Brain keeps its data on this operating system."""
    configured = os.environ.get("BRAIEN_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Brain"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Brain"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "brain"


def data_path(filename: str, env_var: str) -> Path:
    """Path of one data file; ``env_var`` can point a single file elsewhere."""
    configured = os.environ.get(env_var)
    if configured:
        return Path(configured).expanduser()
    return data_directory() / filename


def write_json_atomic(path: Path, data: object) -> None:
    """Write JSON through a temporary file so a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(data, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
