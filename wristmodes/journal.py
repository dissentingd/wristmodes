"""Record of what was sent to the watch, so the app knows the real state even when the
watch's own files lag behind (Settings.fit is not rewritten after a NewFiles change).

Stored per watch as JSON lines in <data dir>/devices/<unit id>/journal.jsonl.
"""
from __future__ import annotations

import datetime as dt
import json

from . import model, paths


def path(device: str | None = None):
    device = device or model.current_device()
    return paths.device_dir(device) / "journal.jsonl" if device else None


def record(snapshot: str, before: dict, after: dict, files: list[str]) -> None:
    """before/after: {"glances": [...], "activities_and_apps": [...], "controls": [ids]} (only
    the parts that were sent)."""
    p = path(model.device_of(snapshot))
    p.parent.mkdir(parents=True, exist_ok=True)
    entry = {"time": dt.datetime.now().timestamp(), "snapshot": snapshot,
             "before": before, "after": after, "files": files}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def entries(device: str | None = None) -> list[dict]:
    p = path(device)
    if not p or not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def sent_after(snapshot_time: float, key: str, device: str | None = None) -> dict | None:
    """The newest send of `key` made after a snapshot was taken (the watch applies it at
    unplug, so the snapshot no longer shows the watch's real state), or None."""
    later = [e for e in entries(device) if key in e["after"] and e["time"] >= snapshot_time]
    return later[-1] if later else None


def controls_state(file_ids: list[int], snapshot_time: float, newfiles_pending: bool,
                   device: str | None = None) -> tuple[list[int], str]:
    """Effective controls order for a snapshot taken at `snapshot_time`.

    Returns (ids, status): "file" (the settings file is current), "confirmed" (the file
    now shows what was sent), "applied" (sent and consumed by the watch but the file
    still shows the old order), "pending" (still waiting in NewFiles).
    """
    log = entries(device)
    later = [e for e in log if "controls" in e["after"] and e["time"] >= snapshot_time]
    if later:   # sent after this snapshot was taken: show what was sent
        return later[-1]["after"]["controls"], "sent"
    sent = [e for e in log if "controls" in e["after"] and e["time"] < snapshot_time]
    if not sent:
        return file_ids, "file"
    last = sent[-1]
    if file_ids == last["after"]["controls"]:
        return file_ids, "confirmed"
    if newfiles_pending:
        return file_ids, "pending"
    if file_ids == last["before"]["controls"]:
        return last["after"]["controls"], "applied"
    return file_ids, "file"   # changed on the watch since; the file wins
