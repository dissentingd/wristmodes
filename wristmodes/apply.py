"""Load lists and the controls menu onto the watch in ONE connection.

    preview(...)  offline: what would change, compared with a snapshot (default: latest)
    sync(...)     one connection: snapshot -> check nothing is pending -> build IN.BIN and/or
                  the settings change file -> self-check -> push both -> journal -> eject

What can be loaded (any subset):
    glances               visible glance loop, in order
    activities_and_apps   START favorites, in order (dive modes can't be removed)
    controls              controls menu, in order (re-order only, for now)

    wristmodes load --mode "Dive trip" [--preview] [--experimental]
"""
from __future__ import annotations

import argparse
import re
import uuid
from dataclasses import dataclass, field

from . import devices, journal, model, modes, transport
from .formats import changefile, outbin, registry

# watch_face: a one-item list, the Connect IQ face to make active. The active Connect IQ
# face is the one watch-face entry in OUT.BIN that isn't hidden (Descent Mk3i, 2026-12-08).
KIND = {"glances": "glance", "activities_and_apps": "app", "watch_face": "watchface"}
TITLE = {"glances": "Glance loop", "activities_and_apps": "Activities & Apps",
         "controls": "Controls menu", "watch_face": "Watch face"}
KEYS = ("glances", "activities_and_apps", "controls", "watch_face")
CONTROLS_MESG, CONTROLS_FIELD = 2, 104     # device_settings.104 = controls menu


@dataclass
class Plan:
    snapshot: str = ""
    changes: dict[str, dict] = field(default_factory=dict)   # key -> {add, remove, order_changed}
    in_bin: bytes = b""
    change_file: bytes = b""
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    connect: dict = field(default_factory=dict)    # result of the Garmin Connect update
    model_name: str = ""
    experimental: dict[str, str] = field(default_factory=dict)  # key -> note: needs opt-in
    blocked: dict[str, str] = field(default_factory=dict)       # key -> note: not supported
    not_loaded: list[str] = field(default_factory=list)  # parts of a mode this app can't load yet

    def describe(self) -> list[str]:
        lines = []
        if self.connect:
            lines.append("Garmin Connect: " + ("controls order updated" if self.connect.get("sent")
                                               else self.connect.get("note", "already matched")))
        for key, c in self.changes.items():
            if key == "watch_face":
                lines.append(f"Watch face: switch to {c['add'][0]}" if c["add"] else "Watch face: no change")
                continue
            parts = []
            if c["add"]: parts.append("add " + ", ".join(c["add"]))
            if c["remove"]: parts.append("remove " + ", ".join(c["remove"]))
            if c["order_changed"]: parts.append("new order")
            lines.append(f"{TITLE[key]}: " + ("; ".join(parts) if parts else "no change"))
        lines += self.not_loaded
        for key, note in self.experimental.items():
            lines.append(f"{TITLE[key]} is experimental on the {self.model_name}"
                         + (f": {note}" if note else "") + " Loading it needs your OK.")
        for key, note in self.blocked.items():
            lines.append(f"{TITLE[key]} can't be loaded on the {self.model_name}"
                         + (f": {note}" if note else "."))
        return lines

    def to_json(self) -> dict:
        return {"snapshot": self.snapshot, "changes": self.describe(), "empty": self.empty,
                "experimental": list(self.experimental), "blocked": list(self.blocked)}

    @property
    def empty(self) -> bool:
        return not (self.in_bin or self.change_file)


def _shown(data: bytes, kind: str) -> list[str]:
    return [e.name for e in outbin.by_kind(outbin.parse(data)).get(kind, []) if not e.hidden]


def _diff(want: list[str], have: list[str]) -> dict:
    return {"add": [n for n in want if n not in have],
            "remove": [n for n in have if n not in want],
            "order_changed": [n for n in want if n in have] != [n for n in have if n in want]}


def _controls_ids(names: list[str], profile: devices.DeviceProfile) -> list[int]:
    by_name = {v["name"]: k for k, v in devices.controls_map(profile).items()}
    ids = []
    for n in names:
        # Controls the app can't name yet are shown (and saved) as "Unknown control #<id>";
        # they still carry their ID, so they can be kept and moved like any other.
        m = re.fullmatch(r"Unknown control #(\d+)", n)
        if n in by_name:
            ids.append(by_name[n])
        elif m:
            ids.append(int(m.group(1)))
        else:
            raise ValueError(f'Controls: "{n}" is not a control this app knows.')
    return ids


def _resolve(wanted: dict, setup: model.Setup) -> dict:
    """Replace names whose saved id belongs to an entry that is now called differently
    (watch language, firmware) by the current name. wanted["_ids"] = {key: {name: id}}."""
    ids = wanted.get("_ids") or {}
    out = {k: v for k, v in wanted.items() if not k.startswith("_")}
    current = {"glances": {i.id: i.name for i in setup.glances if i.id},
               "activities_and_apps": {i.id: i.name for i in setup.activities_apps if i.id},
               "controls": {c["id"]: c["name"] for c in setup.controls}}
    for key, names in out.items():
        if names is None or key not in current or key not in ids:
            continue
        have = set(current[key].values())
        out[key] = [n if n in have else current[key].get(ids[key].get(n), n) for n in names]
    return out


def build(snapshot: str, wanted: dict[str, list[str]], allow_dive_removal: bool = False) -> Plan:
    """Plan the changes against a snapshot. Pure: reads files, sends nothing.

    What the watch model supports is checked here and recorded in plan.experimental /
    plan.blocked; sync() refuses accordingly."""
    path = model.snapshot_path(snapshot)
    setup = model.load(snapshot)
    profile = model.profile_of(snapshot)
    plan = Plan(snapshot=snapshot, model_name=profile.name)
    if wanted.get("_watch_face"):
        plan.not_loaded.append(f"Watch face: not changed ({wanted['_watch_face']!r} isn't an "
                               f"installed Connect IQ face; built-in faces can't be selected "
                               f"yet, so set it on the watch).")
    wanted = _resolve(wanted, setup)
    if wanted.get("controls") is not None and profile.status("controls") == "unsupported":
        plan.blocked["controls"] = profile.note("controls")
        del wanted["controls"]
    # Dive modes are recognised from their activity profile (sport type), on any model.
    dive_items = {a.name for a in setup.activities_apps if a.dive}

    lists = {k: v for k, v in wanted.items() if k in KIND and v is not None}
    if lists:
        out = (path / "Apps" / "OUT.BIN").read_bytes()
        data = out
        # "have" = what the watch shows now: the snapshot, plus anything sent after it
        # (model overlay). The bytes are still built from the snapshot's OUT.BIN; sync
        # always takes a fresh snapshot, where there is no overlay.
        effective = {"glances": [g.name for g in setup.glances if g.shown],
                     "activities_and_apps": [a.name for a in setup.activities_apps if a.shown],
                     "watch_face": [f.name for f in setup.watch_faces if f.shown]}
        if lists.get("watch_face") is not None and len(lists["watch_face"]) != 1:
            raise ValueError("Watch face: give exactly one face.")
        for key, names in lists.items():
            have = effective[key]
            plan.changes[key] = _diff(names, have)
            if plan.changes[key] != {"add": [], "remove": [], "order_changed": False}:
                plan.before[key], plan.after[key] = have, list(names)
            protect = set() if allow_dive_removal or KIND[key] != "app" else dive_items
            data = registry.arrange(data, KIND[key], names, protect=protect)
        for key, names in lists.items():        # independent check of the bytes to send
            if _shown(data, KIND[key]) != names:
                raise RuntimeError(f"Self-check failed for {TITLE[key]}; nothing was sent")
        if data != out and any(k in plan.after for k in lists):
            plan.in_bin = data

    if wanted.get("controls") is not None:
        current = [c["id"] for c in setup.controls]          # includes journal overlay
        want_ids = _controls_ids(wanted["controls"], profile)
        if sorted(want_ids) != sorted(current):
            raise ValueError("Controls: only re-ordering the existing shortcuts is supported "
                             "so far (no adding or removing).")
        names = {c["id"]: c["name"] for c in setup.controls}
        plan.changes["controls"] = _diff(wanted["controls"], [names[i] for i in current])
        if want_ids != current:
            plan.before["controls"], plan.after["controls"] = current, want_ids
            # Write every element: the settings file can lag behind earlier changes, so
            # don't rely on it for a minimal diff. Re-writing an unchanged element is harmless.
            xml = (path / "GarminDevice.xml").read_text(encoding="utf-8", errors="replace")
            plan.change_file = changefile.build(
                [changefile.Change(CONTROLS_MESG, CONTROLS_FIELD, v, array_index=i)
                 for i, v in enumerate(want_ids)],
                unit_id=int(re.search(r"<Id>(\d+)</Id>", xml).group(1)),
                sw_version=int(re.search(r"<SoftwareVersion>(\d+)</SoftwareVersion>", xml).group(1)))
    for key in plan.after:
        status = profile.status(key)
        if status == "unsupported":
            plan.blocked[key] = profile.note(key)
        elif status == "experimental":
            plan.experimental[key] = profile.note(key)
    if plan.blocked:            # never build files for something the model doesn't support
        for key in plan.blocked:
            plan.after.pop(key, None)
        if "controls" in plan.blocked:
            plan.change_file = b""
        if not any(k in plan.after for k in KIND):
            plan.in_bin = b""
    return plan


def preview(wanted: dict[str, list[str]], snapshot: str | None = None,
            allow_dive_removal: bool = False) -> Plan:
    """Offline: compare with a snapshot (default the newest). No watch needed."""
    return build(snapshot or model.latest_snapshot(), wanted, allow_dive_removal)


class NeedsOptIn(RuntimeError):
    """Something to load is experimental on this watch model and the user hasn't opted in."""


def sync(wanted: dict[str, list[str]], eject: bool = True,
         allow_dive_removal: bool = False, experimental: bool = False) -> Plan:
    """One connection: snapshot, refuse if anything is pending, send everything, eject.

    experimental=True is the user's OK to load lists that are experimental on this model."""
    snap, warnings = transport.read_watch("sync")
    if warnings:
        raise RuntimeError("Snapshot was incomplete, nothing sent: " + "; ".join(warnings))
    setup = model.load(snap)
    if setup.pending["in_bin"] or setup.pending["newfiles"]:
        raise RuntimeError("Earlier changes are still waiting on the watch (Apps\\IN.BIN or "
                           "NewFiles). Unplug the watch to let it apply them, then sync again.")
    plan = build(snap, wanted, allow_dive_removal)
    if plan.blocked:
        raise RuntimeError("Nothing sent. " + " ".join(
            l for l in plan.describe() if "can't be loaded" in l))
    if plan.experimental and not experimental:
        raise NeedsOptIn("Nothing sent. " + " ".join(
            l for l in plan.describe() if "experimental" in l))
    unit = model.device_of(snap)
    if plan.empty:
        if eject:
            transport.eject(unit)
        return plan
    path = model.snapshot_path(snap)
    files = []
    if plan.in_bin:
        (path / "Apps" / "IN.BIN.sent").write_bytes(plan.in_bin)
        transport.push_in_bin(plan.in_bin)
        files.append("Apps\\IN.BIN")
    if plan.change_file:
        name = f"{uuid.uuid4()}.FIT".upper()
        (path / "NewFiles.sent").mkdir(exist_ok=True)
        (path / "NewFiles.sent" / name).write_bytes(plan.change_file)
        transport.push_newfile(plan.change_file, name)
        files.append("NewFiles\\" + name)
    if "controls" in plan.after:
        # The controls menu is Connect-managed: a watch-only change isn't saved and gets
        # overwritten. Write the same order to Connect so the phone keeps it on the watch.
        plan.connect = _controls_to_connect(wanted["controls"])
        if plan.connect.get("sent"):
            files.append("Garmin Connect: controlsMenuList")
    journal.record(snap, plan.before, plan.after, files)
    if eject:
        transport.eject(unit)
    return plan


def _controls_to_connect(names: list[str]) -> dict:
    from . import connect
    if not connect.TOKENS.exists():
        return {"sent": False, "note": "Not signed in to Garmin Connect (optional): the phone "
                                       "may put the old order back. See `wristmodes connect login`."}
    try:
        return connect.set_controls(names, dry_run=False)
    except Exception as e:   # never lose the watch-side send over a Connect problem
        return {"sent": False, "note": f"Garmin Connect update failed: {e}"}


def wanted_from_mode(name: str) -> dict:
    """A mode's lists, plus its saved ids under "_ids" (used to follow renamed entries).
    watch_face in a mode is a face name; it's loaded if it's an installed Connect IQ face,
    otherwise it's only shown as a reminder."""
    p = modes.load(name)
    w = {k: p[k] for k in KEYS if p.get(k) and k != "watch_face"}
    face = p.get("watch_face")
    if face:
        try:
            installed = {f.name for f in model.load(model.latest_snapshot()).watch_faces}
        except FileNotFoundError:
            installed = set()
        if face in installed:
            w["watch_face"] = [face]
            return {**w, **({"_ids": p["item_ids"]} if p.get("item_ids") else {})}
    if p.get("item_ids"):
        w["_ids"] = p["item_ids"]
    if p.get("watch_face"):
        w["_watch_face"] = str(p["watch_face"])
    return w


def dive_removal_allowed(mode: str | None) -> bool:
    """A mode may say `allow_dive_removal: true` (the user's explicit choice for modes
    with nothing dive-related). Everything else keeps the dive modes protected."""
    return bool(mode and modes.load(mode).get("allow_dive_removal"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", "--profile", dest="mode", help="a saved mode (--profile still works)")
    ap.add_argument("--glances", help="comma-separated, in order")
    ap.add_argument("--activities", help="comma-separated favorites, in order")
    ap.add_argument("--controls", help="comma-separated controls, in order")
    ap.add_argument("--preview", action="store_true", help="offline: compare with the newest snapshot")
    ap.add_argument("--no-eject", action="store_true")
    ap.add_argument("--experimental", action="store_true",
                    help="OK to load lists that are experimental on this watch model")
    a = ap.parse_args()
    wanted = wanted_from_mode(a.mode) if a.mode else {}
    for key, arg in (("glances", a.glances), ("activities_and_apps", a.activities), ("controls", a.controls)):
        if arg:
            wanted[key] = [s.strip() for s in arg.split(",") if s.strip()]
    if not wanted:
        ap.error("give --mode, --glances, --activities or --controls")
    allow = dive_removal_allowed(a.mode)
    plan = preview(wanted, allow_dive_removal=allow) if a.preview else sync(wanted, eject=not a.no_eject, allow_dive_removal=allow, experimental=a.experimental)
    print(f"Compared with snapshot: {plan.snapshot}")
    print("\n".join(plan.describe()))
    if plan.empty:
        print("Nothing to load.")
    elif a.preview:
        print("Preview only: nothing sent.")
    else:
        print("Sent" + ("" if a.no_eject else " and ejected") + ". Unplug the watch to apply.")


if __name__ == "__main__":
    main()
