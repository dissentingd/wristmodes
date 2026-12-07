"""Named modes: the user's intended setup, saved as readable YAML.

A mode records *what* should be on the watch (glance loop, favorites...), by
name, not raw bytes, so it can be re-applied after a firmware update.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import yaml

from . import paths
from .model import Setup
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,60}$")


def _path(name: str) -> Path:
    if not _NAME.match(name):
        raise ValueError("Profile names: letters, numbers, space, _ . - (max 60)")
    return paths.modes_dir() / f"{name}.yaml"


LIST_ITEMS = {"glances": "glances", "activities_and_apps": "activities_apps"}


def item_ids(setup: Setup, lists: dict) -> dict:
    """{list key: {name: id}} for the names in `lists` that the setup knows. Saved with a
    mode so it still applies if a name changes (watch language, firmware)."""
    out = {}
    for key, names in lists.items():
        if names is None:
            continue
        if key in LIST_ITEMS:
            known = {i.name: i.id for i in getattr(setup, LIST_ITEMS[key]) if i.id}
        elif key == "controls":
            known = {c["name"]: c["id"] for c in setup.controls}
        else:
            continue
        ids = {n: known[n] for n in names if n in known}
        if ids:
            out[key] = ids
    return out


def from_setup(setup: Setup, name: str, note: str = "", lists: dict | None = None) -> dict:
    d = {
        "name": name,
        "note": note,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "device": setup.device,
        "firmware": setup.firmware,
        "source_snapshot": setup.snapshot,
        "glances": [g.name for g in setup.glances if g.shown],
        "activities_and_apps": [a.name for a in setup.activities_apps if a.shown],
        "controls": [c["name"] for c in setup.controls],
        "watch_face": next((f.name for f in setup.watch_faces if f.shown), None),
        "settings": setup.device_settings,
    }
    # Edited (unsaved-to-watch) lists from the UI replace what the snapshot shows.
    for key, names in (lists or {}).items():
        if key == "watch_face" and names:
            d["watch_face"] = names[0] if isinstance(names, list) else names
        elif key in ("glances", "activities_and_apps", "controls") and names is not None:
            d[key] = list(names)
    d["part_number"] = setup.device_profile.get("part_number", "")
    d["item_ids"] = item_ids(setup, {k: d[k] for k in ("glances", "activities_and_apps", "controls")})
    return d


def save(setup: Setup, name: str, note: str = "", overwrite: bool = False,
         lists: dict | None = None, extra: dict | None = None) -> Path:
    """extra: mode options, e.g. {"allow_dive_removal": True, "todo": [...]}"""
    p = _path(name)
    if p.exists() and not overwrite:
        raise FileExistsError(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    d = from_setup(setup, name, note, lists)
    d.update(extra or {})
    p.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return p


def update(name: str, lists: dict, note: str | None = None) -> Path:
    """Change an existing mode's lists (and note), keeping every other key
    (allow_dive_removal, watch_face, todo...)."""
    p = _path(name)
    d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    changed = {}
    for key, names in lists.items():
        if key == "watch_face" and names:
            d["watch_face"] = names[0] if isinstance(names, list) else names
        elif key in ("glances", "activities_and_apps", "controls") and names is not None:
            d[key] = changed[key] = list(names)
    if changed:
        from . import model
        try:
            ids = item_ids(model.load(model.latest_snapshot()), changed)
        except FileNotFoundError:
            ids = {}
        old = d.get("item_ids") or {}
        for key in changed:   # keep known ids of names the newest snapshot doesn't have
            merged = {n: i for n, i in (old.get(key) or {}).items() if n in changed[key]}
            merged.update(ids.get(key, {}))
            if merged:
                old[key] = merged
            else:
                old.pop(key, None)
        d["item_ids"] = old
    if note is not None:
        d["note"] = note
    d["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    p.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return p


def list_modes() -> list[dict]:
    if not paths.modes_dir().exists():
        return []
    out = []
    for p in sorted(paths.modes_dir().glob("*.yaml")):
        d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        out.append({"name": d.get("name", p.stem), "note": d.get("note", ""),
                    "created": d.get("updated") or d.get("created", ""),
                    "source_snapshot": d.get("source_snapshot"),
                    "allow_dive_removal": bool(d.get("allow_dive_removal")),
                    "todo": d.get("todo", [])})
    return out


def load(name: str) -> dict:
    return yaml.safe_load(_path(name).read_text(encoding="utf-8"))


def compare(mode: dict, setup: Setup) -> dict:
    """What would change to make the watch match the mode (lists only)."""
    def diff(want: list[str], have: list[str]) -> dict:
        return {"add": [x for x in want if x not in have],
                "remove": [x for x in have if x not in want],
                "order_differs": [x for x in want if x in have] != [x for x in have if x in want]}
    out = {
        "glances": diff(mode.get("glances", []), [g.name for g in setup.glances if g.shown]),
        "activities_and_apps": diff(mode.get("activities_and_apps", []),
                                    [a.name for a in setup.activities_apps if a.shown]),
    }
    if mode.get("controls"):
        out["controls"] = diff(mode["controls"], [c["name"] for c in setup.controls])
    return out
