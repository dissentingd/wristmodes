"""wristmodes restore: build or send a settings restore file (EXPERIMENTAL).

    wristmodes restore --noop --out FILE          build from the newest snapshot (offline)
    wristmodes restore --mode Normal --out FILE   same, with that mode's controls order
    wristmodes restore --noop --send              one connection: read, build, check,
                                                  put it in GARMIN/Backup/Restore, eject
    wristmodes restore --finish                   next connection after the restore: put back
                                                  Connect IQ settings it removed or rewrote

Before --send, make the watch's backup current: hold MENU > System > Back Up & Restore >
Back Up Now. A restore replaces everything with the backup, so it refuses a backup older
than 30 minutes, than the last load, or than a setting changed on the watch.

The file is the watch's own backup (every module), with Settings.fit replaced by the
live one, only the controls order changed. Verified on a Descent Mk3i (fw 28.04): the
order survives the nightly backups. At unplug the watch asks to restore, then asks for
language, a new PIN, time zone and the dive disclaimer again, and deletes or rewrites
Connect IQ app settings files (--finish puts them back). Only models whose device file
marks controls_restore verified are allowed. --noop changes no settings.
See formats/restore.py.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from . import apply, journal, learn, model, modes, transport
from .formats import outbin, restore

RESTORE_FILE = "Backup\\Restore\\" + restore.RESTORE_NAME


def _controls(mode: str | None, snapshot: str) -> list[int] | None:
    if not mode:
        return None
    names = modes.load(mode).get("controls")
    if not names:
        raise ValueError(f"Mode {mode!r} has no controls list.")
    return apply._controls_ids(names, model.profile_of(snapshot))


def last_sent(device: str) -> float | None:
    """Time of the newest change sent to this watch (journal), or None. Connect IQ settings
    files put back by --finish don't count: they are in no backup module."""
    times = [e["time"] for e in journal.entries(device)
             if not all(f.startswith("Apps\\SETTINGS\\") for f in e["files"])]
    return max(times) if times else None


def last_edit(snapshot: str) -> float | None:
    """Time of the newest setting changed on the watch, from the snapshot's change log."""
    log = model.snapshot_path(snapshot) / "ChngLog" / "chnglog.fit"
    if not log.exists():
        return None
    times = [dt.datetime.fromisoformat(r["time"]).timestamp() for r in learn._records(log) if r.get("time")]
    return max(times) if times else None


def _build(snap: str, ids: list[int] | None) -> tuple[bytes, list[str]]:
    return restore.build(model.snapshot_path(snap), ids, last_sent(model.device_of(snap)),
                         last_edit(snap), model.snapshot_time(snap))


def send(mode: str | None, eject: bool = True) -> dict:
    """One connection: fresh snapshot, refuse if anything is pending, build the restore
    file from that snapshot, check it, keep a copy, push it, journal, eject."""
    snap, warnings = transport.read_watch("restore")
    if warnings:
        raise RuntimeError("Snapshot was incomplete, nothing sent: " + "; ".join(warnings))
    path = model.snapshot_path(snap)
    profile = model.profile_of(snap)
    if profile.status("controls_restore") != "verified":
        raise restore.RestoreCheckError(f"A settings restore isn't verified on {profile.name}; "
                                        "nothing sent.")
    setup = model.load(snap)
    if setup.pending["in_bin"] or setup.pending["newfiles"]:
        raise RuntimeError("Earlier changes are still waiting on the watch; unplug it first.")
    waiting = path / "Backup" / "Restore"
    if waiting.is_dir() and any(waiting.iterdir()):
        raise RuntimeError("GARMIN\\Backup\\Restore already holds a file; nothing sent.")
    ids = _controls(mode, snap)
    data, changed = _build(snap, ids)
    (path / "Restore.sent").mkdir(exist_ok=True)
    (path / "Restore.sent" / restore.RESTORE_NAME).write_bytes(data)
    transport.push_file(data, restore.RESTORE_NAME, "Backup\\Restore")
    before = {"controls": [c["id"] for c in setup.controls]} if ids else {}
    after = {"controls": ids} if ids else {}
    journal.record(snap, before, after, [RESTORE_FILE + (" (no-op)" if not ids else "")])
    if eject:
        transport.eject(model.device_of(snap))
    return {"snapshot": snap, "changed": changed, "noop": ids is None}


def last_restore(device: str) -> dict | None:
    """The newest journal entry for a restore file sent to this watch."""
    sent = [e for e in journal.entries(device) if any(f.startswith(RESTORE_FILE) for f in e["files"])]
    return sent[-1] if sent else None


def app_settings_to_put_back(before: Path, after: Path) -> list[tuple[str, str]]:
    """[(file name, 'missing' | 'changed')]: Connect IQ settings files (Apps/SETTINGS/*.SET)
    the snapshot `before` had and `after` lacks or holds different, for apps still installed."""
    old, new = before / "Apps" / "SETTINGS", after / "Apps" / "SETTINGS"
    if not old.is_dir():
        return []
    installed = {e.file.upper() for e in outbin.parse((after / "Apps" / "OUT.BIN").read_bytes()) if e.file}
    out = []
    for f in sorted(old.glob("*.SET")):
        if f.stem.upper() not in installed:
            continue
        now = new / f.name
        if not now.exists():
            out.append((f.name, "missing"))
        elif now.read_bytes() != f.read_bytes():
            out.append((f.name, "changed"))
    return out


def finish(eject: bool = True) -> dict:
    """The connection after a restore: check the watch took it, then put back the Connect IQ
    settings files it removed or rewrote, from the snapshot taken just before the restore.
    A rewritten file is moved off the watch (kept in the snapshot) before the old is pushed."""
    snap, warnings = transport.read_watch("finish")
    if warnings:
        raise RuntimeError("Snapshot was incomplete, nothing sent: " + "; ".join(warnings))
    device, path = model.device_of(snap), model.snapshot_path(snap)
    sent = last_restore(device)
    if not sent:
        raise restore.RestoreCheckError("No restore was sent to this watch.")
    waiting = path / "Backup" / "Restore"
    if waiting.is_dir() and any(waiting.iterdir()):
        raise restore.RestoreCheckError("The restore file is still waiting on the watch: unplug it, "
                                        "approve the restore, then connect again.")
    before = model.snapshot_path(sent["snapshot"])
    todo = app_settings_to_put_back(before, path)
    done = []
    for name, why in todo:
        rel = "Apps\\SETTINGS\\" + name
        if why == "changed":
            transport.take_file(rel, path / "SET.replaced")
        transport.push_file((before / "Apps" / "SETTINGS" / name).read_bytes(), name, "Apps\\SETTINGS")
        done.append(f"{rel} ({why})")
    if done:
        journal.record(snap, {}, {}, done)
    if eject:
        transport.eject(device)
    return {"snapshot": snap, "restore_snapshot": sent["snapshot"], "put_back": done}


def main() -> None:
    try:
        _main()
    except restore.RestoreCheckError as e:
        raise SystemExit(f"Nothing built or sent: {e}")


def _main() -> None:
    ap = argparse.ArgumentParser(prog="wristmodes restore", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--noop", action="store_true", help="settings unchanged (test the folder)")
    what.add_argument("--mode", help="use this mode's controls order")
    what.add_argument("--finish", action="store_true",
                      help="after the restore: put back Connect IQ settings files")
    ap.add_argument("--out", help="write the file here instead of sending it")
    ap.add_argument("--snapshot", help="with --out: build from this snapshot (default newest)")
    ap.add_argument("--send", action="store_true", help="send it to the plugged-in watch")
    a = ap.parse_args()
    if a.finish:
        r = finish()
        print(f"Snapshot {r['snapshot']}; restore sent from {r['restore_snapshot']}.")
        print("Put back: " + (", ".join(r["put_back"]) or "nothing needed") + ". Ejected; unplug the watch.")
        return
    if a.send == bool(a.out):
        ap.error("give exactly one of --out FILE or --send")
    if a.out:
        snap = a.snapshot or model.latest_snapshot()
        data, changed = _build(snap, _controls(a.mode, snap))
        Path(a.out).write_bytes(data)
        print(f"Built from {snap}: {len(data)} bytes; changed fields: {changed or 'none (no-op)'}")
        return
    print("EXPERIMENTAL. A snapshot is taken first. At unplug the watch asks to restore;\n"
          "afterwards it asks for language, a new PIN, time zone and the dive disclaimer.\n"
          "Check the new PIN once (take the watch off and put it back on) before connecting it;\n"
          "if it doesn't work, reset it in the Garmin Connect app.")
    r = send(a.mode)
    print(f"Sent (snapshot first: {r['snapshot']}); changed fields: {r['changed'] or 'none (no-op)'}.\n"
          "Unplug the watch and approve the restore. Then connect it and run "
          "'wristmodes restore --finish'.")


if __name__ == "__main__":
    main()
