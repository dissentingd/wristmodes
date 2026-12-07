"""Turn a snapshot folder (files copied off the watch) into a plain-language setup."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


import yaml

from . import devices, paths
from .formats import fitfiles, outbin

KNOWLEDGE = paths.KNOWLEDGE
META = "snapshot.json"


@dataclass
class ListItem:
    name: str
    shown: bool          # in the loop/list (not hidden)
    kind: str = ""       # "activity" / "app" for the Activities & Apps list
    dive: bool = False
    id: str = ""         # outbin.stable_id: survives renames


@dataclass
class Setup:
    snapshot: str
    device: str
    firmware: str
    glances: list[ListItem] = field(default_factory=list)
    activities_apps: list[ListItem] = field(default_factory=list)
    watch_faces: list[ListItem] = field(default_factory=list)   # Connect IQ faces; shown = active
    sport_profiles: list[dict] = field(default_factory=list)
    device_settings: dict = field(default_factory=dict)
    controls_raw: list | None = None
    controls: list[dict] = field(default_factory=list)   # [{id, name, confidence}] in menu order
    controls_status: str = "file"     # see journal.controls_state
    pending: dict = field(default_factory=dict)   # changes waiting on the watch at snapshot time
    sent: dict = field(default_factory=dict)      # list key -> ISO time it was sent after this snapshot
    device_profile: dict = field(default_factory=dict)   # devices.DeviceProfile.summary()
    dive_computer: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def read_meta(snap: Path) -> dict:
    """snapshot.json: taken_at (epoch s), unit_id, part_number, description, firmware."""
    f = snap / META
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {}


def write_meta(snap: Path, taken_at: float | None = None, **extra) -> dict:
    d = devices.read_device(snap)
    meta = {"taken_at": taken_at if taken_at is not None else time.time(),
            "unit_id": d.unit_id, "part_number": d.part_number,
            "description": d.description, "firmware": d.firmware, **extra}
    (snap / META).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


def _taken_at(snap: Path) -> float:
    return read_meta(snap).get("taken_at") or snap.stat().st_ctime


def known_devices() -> list[str]:
    """Unit ids that have snapshots, the one with the newest snapshot first."""
    root = paths.devices_dir()
    if not root.exists():
        return []
    found = []
    for d in root.iterdir():
        snaps = [p for p in (d / "snapshots").glob("*") if (p / "Apps" / "OUT.BIN").exists()]
        if d.name.isdigit() and snaps:
            found.append((max(_taken_at(p) for p in snaps), d.name))
    return [u for _, u in sorted(found, reverse=True)]


def current_device() -> str | None:
    """The watch the app works with: WRISTMODES_DEVICE, else the most recently read one."""
    env = os.environ.get("WRISTMODES_DEVICE")
    if env:
        return env
    devs = known_devices()
    return devs[0] if devs else None


def snapshots_dir(device: str | None = None) -> Path | None:
    device = device or current_device()
    return paths.device_dir(device) / "snapshots" if device else None


def list_snapshots(device: str | None = None) -> list[str]:
    root = snapshots_dir(device)
    if not root or not root.exists():
        return []
    snaps = [p for p in root.iterdir() if (p / "Apps" / "OUT.BIN").exists()]
    # Newest first, by when the snapshot was taken (snapshot.json). Copied files keep the
    # WATCH's own modified time, so a file's mtime says when the watch last changed it.
    snaps.sort(key=_taken_at, reverse=True)
    return [p.name for p in snaps]


def snapshot_path(name: str, device: str | None = None) -> Path:
    """A snapshot folder by name: the current watch's first, then any other watch's."""
    devs = [device] if device else ([current_device()] + known_devices())
    for dev in dict.fromkeys(d for d in devs if d):
        root = (paths.device_dir(dev) / "snapshots").resolve()
        p = (root / name).resolve()
        if p.parent == root and p.is_dir():
            return p
    raise FileNotFoundError(name)


def device_of(name: str) -> str:
    """Unit id of the watch a snapshot belongs to."""
    return snapshot_path(name).parent.parent.name


def load(name: str) -> Setup:
    snap = snapshot_path(name)
    dev = snap.parent.parent.name
    info = devices.read_device(snap)
    profile = devices.profile_for(info)
    device, fw = info.description, info.firmware
    profiles = fitfiles.sport_profiles(snap / "Sports") if (snap / "Sports").exists() else []
    activity_names = {p.name: p for p in profiles}
    # Multisport files are named like "0Triathlon.fit"; they're activities too.
    multisport = {re.sub(r"^\d+", "", p.stem) for p in (snap / "MltSport").glob("*.fit")}
    groups = outbin.by_kind(outbin.parse((snap / "Apps" / "OUT.BIN").read_bytes()))

    glances = [ListItem(e.name, not e.hidden, id=outbin.stable_id(e.id) if e.id else "")
               for e in groups.get("glance", [])]
    faces = [ListItem(e.name, not e.hidden, id=outbin.stable_id(e.id) if e.id else "")
             for e in groups.get("watchface", [])]
    acts = []
    for e in groups.get("app", []):
        prof = activity_names.get(e.name)
        acts.append(ListItem(e.name, not e.hidden,
                             "activity" if prof or e.name in multisport else "app",
                             bool(prof and prof.is_dive),
                             outbin.stable_id(e.id) if e.id else ""))
    settings = {}
    controls = None
    if (snap / "Settings" / "Settings.fit").exists():
        ds = fitfiles.device_settings(snap / "Settings" / "Settings.fit")
        settings = readable_settings(ds["fields"])
        controls = ds["raw_104"]
    pending = {"in_bin": (snap / "Apps" / "IN.BIN").exists(),
               "newfiles": sorted(p.name for p in (snap / "NewFiles").glob("*"))
               if (snap / "NewFiles").is_dir() else []}
    from . import journal   # late import: journal imports model
    import datetime as dt
    # Lists sent after this snapshot: the watch applied them at unplug, so show those.
    sent = {}
    t = snapshot_time(name)
    for key, items in (("glances", glances), ("activities_and_apps", acts), ("watch_face", faces)):
        e = journal.sent_after(t, key, dev)
        if not e:
            continue
        want = e["after"][key]
        by = {i.name: i for i in items}
        rest = [i for i in items if i.name not in want]
        new = [ListItem(n, True, by[n].kind, by[n].dive, by[n].id) for n in want if n in by] + \
              [ListItem(i.name, False, i.kind, i.dive, i.id) for i in rest]
        items[:] = new
        sent[key] = dt.datetime.fromtimestamp(e["time"]).isoformat(timespec="minutes")
    ce = journal.sent_after(t, "controls", dev)
    if ce:
        sent["controls"] = dt.datetime.fromtimestamp(ce["time"]).isoformat(timespec="minutes")
    ids, status = journal.controls_state([c for c in (controls or []) if c is not None],
                                         snapshot_time(name), bool(pending["newfiles"]), dev)
    known = devices.controls_map(profile)
    # Without a controls map for this model, field 104 may mean something else: don't show it.
    named = [{"id": c, "name": known.get(c, {}).get("name", f"Unknown control #{c}"),
              "confidence": known.get(c, {}).get("confidence", "unknown")}
             for c in ids] if profile.controls else []
    dive = profile.dive_computer if profile.dive_computer is not None         else any(p.is_dive for p in profiles)
    return Setup(snapshot=name, device=device, firmware=fw, glances=glances,
                 activities_apps=acts, watch_faces=faces,
                 sport_profiles=[asdict(p) for p in profiles],
                 device_settings=settings, controls_raw=controls, controls=named,
                 controls_status=status, pending=pending, sent=sent,
                 device_profile={**profile.summary(),
                                 "controls_hint": (profile.controls or {}).get("hint", "")},
                 dive_computer=dive)


def profile_of(name: str) -> devices.DeviceProfile:
    """The device profile (capabilities, controls map) of the watch a snapshot came from."""
    return devices.profile_for(devices.read_device(snapshot_path(name)))


def readable_settings(fields: dict) -> dict:
    """Documented device settings with plain labels and values (knowledge/settings.yaml)."""
    k = yaml.safe_load((KNOWLEDGE / "settings.yaml").read_text(encoding="utf-8"))
    words = k.get("values") or {}
    out = {}
    for key, spec in (k.get("fields") or {}).items():
        if key not in fields:
            continue
        spec = spec if isinstance(spec, dict) else {"label": spec}
        v = fields[key]
        out[spec["label"]] = ({1: "On", 0: "Off"}.get(v, str(v)) if spec.get("on_off")
                              else words.get(str(v), str(v).replace("_", " ")))
    return out


def snapshot_time(name: str) -> float:
    """When the snapshot was taken (snapshot.json; older copies: folder creation time)."""
    return _taken_at(snapshot_path(name))


def latest_snapshot() -> str:
    snaps = list_snapshots()
    if not snaps:
        raise FileNotFoundError("No snapshots yet: read the watch first")
    return snaps[0]


def buttons(snapshot: str | None = None) -> dict:
    """Button map and list descriptions for the watch of a snapshot (default: newest)."""
    try:
        profile = profile_of(snapshot or latest_snapshot())
    except FileNotFoundError:
        return devices.buttons_for(devices.profile_for(devices.DeviceInfo("", "", "", "", 0)))
    return devices.buttons_for(profile)
