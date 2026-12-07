"""Learn settings from the watch's own change log, instead of running diff tests.

Every settings change made on the watch is logged in GARMIN/ChngLog/chnglog.fit as a
message 217 record: which message, field and element changed, and the new value (the
same format we use to write changes). Each snapshot carries a copy, so reading all of
them gives a history of on-watch edits. To identify settings in bulk: change several
things on the watch in one go, note what you changed, connect once, then name them here.

Names live in labels.yaml as "<mesg>.<field>": "Human name": the bundled
knowledge/labels.yaml, overlaid by the user's own <data dir>/labels.yaml.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml
from garmin_fit_sdk import Decoder, Stream

from . import model, paths

BUNDLED = paths.KNOWLEDGE / "labels.yaml"
FIT_EPOCH = dt.datetime(1989, 12, 31, tzinfo=dt.timezone.utc)
MESG_NAMES = {0: "file_id", 2: "device settings", 3: "user profile", 7: "zones",
              12: "sport", 258: "dive settings"}


def _read(f: Path) -> dict[str, str]:
    if not f.exists():
        return {}
    return {str(k): v for k, v in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).items()}


def labels() -> dict[str, str]:
    return {**_read(BUNDLED), **_read(paths.labels_file())}


def set_label(key: str, name: str) -> None:
    if not key.replace(".", "").isdigit() or key.count(".") != 1:
        raise ValueError("key must look like '2.104'")
    f = paths.labels_file()
    d = _read(f)
    if name.strip():
        d[key] = name.strip()
    else:
        d.pop(key, None)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# Names for settings fields, \"<message>.<field>\". Edited from the app's\n"
                      "# Settings tab or by hand.\n" +
                      yaml.safe_dump(dict(sorted(d.items())), sort_keys=False, allow_unicode=True),
                      encoding="utf-8")


def _records(chnglog: Path) -> list[dict]:
    msgs, _ = Decoder(Stream.from_file(str(chnglog))).read()
    out = []
    for r in msgs.get("217", []):
        ts = r.get(253)
        out.append({
            "time": (FIT_EPOCH + dt.timedelta(seconds=ts)).astimezone().isoformat(timespec="seconds")
            if isinstance(ts, int) else None,
            "mesg": r.get(0), "field": r.get(2), "element": r.get(3), "value": r.get(4)})
    for s in msgs.get("sport_mesgs", []):
        out.append({"time": None, "mesg": 12, "field": None, "element": None,
                    "value": s.get("name"), "note": "activity profile changed"})
    return out


def history() -> list[dict]:
    """All on-watch changes seen in any snapshot's change log, de-duplicated, newest first."""
    seen, out = set(), []
    names = labels()
    for snap in model.list_snapshots():
        f = model.snapshot_path(snap) / "ChngLog" / "chnglog.fit"
        if not f.exists():
            continue
        try:
            recs = _records(f)
        except Exception:
            continue
        for r in recs:
            k = (r["time"], r["mesg"], r["field"], r["element"], r["value"])
            if k in seen:
                continue
            seen.add(k)
            key = f"{r['mesg']}.{r['field']}" if r["field"] is not None else None
            r["key"] = key
            r["label"] = names.get(key, "") if key else r.get("note", "")
            r["where"] = MESG_NAMES.get(r["mesg"], f"message {r['mesg']}")
            r["snapshot"] = snap
            out.append(r)
    out.sort(key=lambda r: r["time"] or "", reverse=True)
    return out


if __name__ == "__main__":
    for r in history():
        el = f"[{r['element']}]" if r["element"] is not None else ""
        print(f"{r['time'] or '-':25} {r['where']} field {r['field']}{el} = {r['value']}  {r['label']}")
