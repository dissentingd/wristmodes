"""Where wristmodes keeps things.

Bundled, read-only: the package's own files (knowledge/, scripts/, web/static/).
The user's data lives outside the package, so an installed copy works the same as a
checkout:

    %LOCALAPPDATA%\\wristmodes\\           (override: WRISTMODES_HOME)
        modes\\<name>.yaml                 saved modes (shared by all watches)
        labels.yaml                       the user's own names for settings fields
        connect-tokens\\                   Garmin Connect session (opt-in extra)
        devices\\<unit id>\\                one folder per watch
            snapshots\\<date-label>\\       files copied off the watch (+ snapshot.json)
            journal.jsonl                 what was sent to this watch
            connect\\                      Connect settings dumps for this watch
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
KNOWLEDGE = PACKAGE / "knowledge"
SCRIPTS = PACKAGE / "scripts"


def home() -> Path:
    env = os.environ.get("WRISTMODES_HOME")
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "wristmodes"


def modes_dir() -> Path:
    return home() / "modes"


def labels_file() -> Path:
    return home() / "labels.yaml"


def connect_tokens() -> Path:
    return home() / "connect-tokens"


def devices_dir() -> Path:
    return home() / "devices"


def device_dir(unit_id: str) -> Path:
    if not str(unit_id).isdigit():
        raise ValueError(f"not a unit id: {unit_id!r}")
    return devices_dir() / str(unit_id)
