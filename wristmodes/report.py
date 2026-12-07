"""A device report: what another owner sends so their watch model can be supported.

    wristmodes report [--snapshot NAME] [--out FILE]

It describes the model and its files, and leaves out anything personal: no unit id or
serial, no unlock codes, no settings values (only which settings fields exist, plus the
controls-menu ids), no health or activity data, no file contents. The result is checked
for the unit id before it is written. Read it before you share it: it does list the
names of your glances, activities, apps and watch faces.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import devices, learn, model
from .formats import fitfiles, outbin, registry

VERSION = 1


def build(snapshot: str) -> dict:
    snap = model.snapshot_path(snapshot)
    info = devices.read_device(snap)
    profile = devices.profile_for(info)
    out = (snap / "Apps" / "OUT.BIN").read_bytes()
    entries = outbin.parse(out)
    try:
        registry.entries(out)
        reencodes = True
    except ValueError:
        reencodes = False
    kinds: dict[str, list] = {}
    for e in entries:
        kinds.setdefault(e.kind, []).append(
            {"name": e.name, "hidden": e.hidden, "id": outbin.stable_id(e.id) if e.id else None,
             "has_native_id": e.native is not None})
    settings_fields, controls = [], None
    sf = snap / "Settings" / "Settings.fit"
    if sf.exists():
        try:
            ds = (fitfiles.decode(sf).get("device_settings_mesgs") or [{}])[0]
            settings_fields = sorted(str(k) for k in ds)
            controls = ds.get(104)
        except Exception as e:  # a format this app doesn't know yet is useful to report too
            settings_fields = [f"could not decode: {type(e).__name__}"]
    sports = []
    if (snap / "Sports").is_dir():
        for p in sorted((snap / "Sports").glob("*.fit")):
            try:
                sp = fitfiles.sport_profile(p)
                sports.append({"name": sp.name, "sport": sp.sport, "sub_sport": sp.sub_sport,
                               "dive": sp.is_dive})
            except Exception as e:
                sports.append({"file": p.name, "error": type(e).__name__})
    return {
        "report_version": VERSION,
        "model": {"description": info.description, "part_number": info.part_number,
                  "firmware": info.firmware},
        "app": {"device_file": profile.key,
                "capabilities": {c: profile.status(c) for c in devices.CAPABILITIES}},
        "folders": sorted(p.name for p in snap.iterdir() if p.is_dir()),
        "out_bin": {"size": len(out), "reencodes_byte_for_byte": reencodes,
                    "kinds": {k: {"count": len(v), "entries": v} for k, v in kinds.items()}},
        "settings_fit": {"device_settings_fields": settings_fields, "field_104": controls},
        "sports": sports,
        "chnglog_present": (snap / "ChngLog" / "chnglog.fit").exists(),
        # Names the user gave settings fields ("<message>.<field>": name), to share them.
        "setting_labels": learn.labels(),
    }


def to_markdown(rep: dict) -> str:
    m = rep["model"]
    return (f"## Device report: {m['description']} ({m['part_number']}, firmware {m['firmware']})\n\n"
            "Made with `wristmodes report`. Contains no serial number or personal settings.\n\n"
            "```json\n" + json.dumps(rep, indent=1, ensure_ascii=False) + "\n```\n")


def check_private(text: str, unit_id: str) -> None:
    """Refuse to write a report that contains the unit id (decimal or as the USB serial)."""
    if not unit_id:
        return
    hexid = f"{int(unit_id):X}"
    for needle in (unit_id, hexid, hexid.lower()):
        if len(needle) >= 6 and needle in text:
            raise RuntimeError("The report contains the watch's unit id; not written. "
                               "Please report this as a bug.")


def main() -> None:
    ap = argparse.ArgumentParser(prog="wristmodes report", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snapshot", help="default: the newest")
    ap.add_argument("--out", help="default: wristmodes-report-<part number>.md here")
    a = ap.parse_args()
    snap = a.snapshot or model.latest_snapshot()
    rep = build(snap)
    text = to_markdown(rep)
    check_private(text, devices.read_device(model.snapshot_path(snap)).unit_id)
    out = Path(a.out or f"wristmodes-report-{rep['model']['part_number'] or 'unknown'}.md")
    out.write_text(text, encoding="utf-8")
    print(f"Wrote {out.resolve()}\nRead it, then attach it to a new issue.")


if __name__ == "__main__":
    main()
