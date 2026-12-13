"""Build a settings restore file for GARMIN/Backup/Restore/ (EXPERIMENTAL).

Why: a controls order sent as a settings change file (NewFiles) is used live but never
reaches the watch's saved settings: its nightly backup writes the saved order back. A
restore replaces the saved settings file itself.

Format: the watch's own backup format (Backup/Backups/settings_backup.bak): a ZIP with
numbered module folders and a manifest.json. Module 2 ("General settings") is
Settings.fit.

A restore REPLACES every module: a module missing from the file is reset to defaults
(tested 2026-12-10 with a module-2-only file: glances, START list, face, a custom activity
profile and data screens were reset). So this builds the full set:

- every module of the watch's own nightly backup, copied byte for byte, read in the same
  connection; it refuses when a load was sent after that backup was made (the backup
  would undo it);
- module 2 is replaced by the watch's LIVE Settings.fit from the same snapshot (the
  backup's copy lacks many user-profile, zone and connectivity fields; the watch accepted
  the live file), with only device_settings field 104 (controls order) changed;
- before anything is returned, both Settings.fit files are decoded with Garmin's FIT SDK
  and compared field by field: if anything other than that one field differs, it refuses.

Known costs (2026-12-10): the watch asks to restore at unplug, then asks for language,
a new PIN, alternate time zone and the dive disclaimer again, and it deletes Connect IQ
app settings files (Apps/SETTINGS/*.SET), which are in no backup module.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import uuid
import zipfile
from pathlib import Path

from garmin_fit_sdk import Decoder, Stream

from . import fitedit
from .changefile import FIT_EPOCH, fit_timestamp

RESTORE_NAME = "settings_backup.bak"     # same name as the watch's own backup (a guess)
CONTROLS = (2, 104)


class RestoreCheckError(RuntimeError):
    pass


def _decode(data: bytes) -> dict:
    msgs, errors = Decoder(Stream.from_byte_array(bytearray(data))).read()
    if errors:
        raise RestoreCheckError(f"FIT decode errors: {errors}")
    return msgs


def differences(before: bytes, after: bytes) -> list[str]:
    """Every decoded field that differs, as 'message[index].field'."""
    a, b = _decode(before), _decode(after)
    out = []
    for key in sorted(set(a) | set(b), key=str):
        la, lb = a.get(key, []), b.get(key, [])
        if len(la) != len(lb):
            out.append(f"{key}: {len(la)} -> {len(lb)} records")
            continue
        for i, (ra, rb) in enumerate(zip(la, lb)):
            for f in sorted(set(ra) | set(rb), key=str):
                if ra.get(f) != rb.get(f):
                    out.append(f"{key}[{i}].{f}")
    return out


def check_only_controls(before: bytes, after: bytes) -> list[str]:
    """Refuse unless the only difference is device_settings field 104."""
    diff = differences(before, after)
    other = [d for d in diff if d not in ("device_settings_mesgs[0].104",)]
    if other:
        raise RestoreCheckError("Restore file refused: it would change more than the "
                                "controls order: " + ", ".join(other[:10]))
    return diff


def backup_time(manifest: dict) -> float:
    """Unix time the watch made a backup (its manifest's creation_time is in FIT seconds)."""
    return (FIT_EPOCH + dt.timedelta(seconds=int(manifest["creation_time"]))).timestamp()


def _backup(snapshot: Path) -> tuple[dict, dict[str, bytes]]:
    """(manifest, {entry name: bytes}) of the watch's own settings backup in a snapshot."""
    own = snapshot / "Backup" / "Backups" / RESTORE_NAME
    if not own.exists():
        raise RestoreCheckError(f"No {RESTORE_NAME} in this snapshot: the watch makes it "
                                "every night; nothing to build a full restore from.")
    with zipfile.ZipFile(own) as z:
        entries = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    manifest = json.loads(entries.pop("manifest.json"))
    listed = {c["module"] for c in manifest.get("contents", [])}
    if 2 not in listed or "2/Settings.fit" not in entries:
        raise RestoreCheckError("The watch's backup has no module 2 (Settings.fit).")
    present = {int(n.split("/", 1)[0]) for n in entries}
    if present - listed:
        raise RestoreCheckError(f"Backup holds modules its manifest doesn't list: {sorted(present - listed)}")
    return manifest, entries


MAX_AGE = 30 * 60        # seconds between the watch's backup and the snapshot
FRESH_HINT = ("On the watch: hold MENU > System > Back Up & Restore > Back Up Now, "
              "then connect again.")


def _when(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def check_fresh(made: float, taken_at: float | None = None, sent_since: float | None = None,
                edits_since: float | None = None) -> None:
    """Refuse a backup that may not hold the watch's current state: a restore replaces
    every module with the backup's copy, so anything newer would be undone.
    taken_at: snapshot time; sent_since: newest load sent; edits_since: newest on-watch edit."""
    if sent_since is not None and sent_since > made:
        raise RestoreCheckError(f"The watch's backup ({_when(made)}) is older than the last load "
                                f"sent to it ({_when(sent_since)}): a restore would undo it. " + FRESH_HINT)
    if edits_since is not None and edits_since > made:
        raise RestoreCheckError(f"The watch's backup ({_when(made)}) is older than a setting changed "
                                f"on the watch ({_when(edits_since)}): a restore would undo it. " + FRESH_HINT)
    if taken_at is not None and taken_at - made > MAX_AGE:
        raise RestoreCheckError(f"The watch's backup is from {_when(made)}, more than "
                                f"{MAX_AGE // 60} minutes old. " + FRESH_HINT)


def build(snapshot: Path, controls: list[int] | None, sent_since: float | None = None,
          edits_since: float | None = None, taken_at: float | None = None) -> tuple[bytes, list[str]]:
    """(restore ZIP bytes, list of changed fields). controls=None: Settings.fit unchanged.
    The freshness arguments are passed to check_fresh."""
    manifest, entries = _backup(snapshot)
    check_fresh(backup_time(manifest), taken_at, sent_since, edits_since)
    live = (snapshot / "Settings" / "Settings.fit").read_bytes()
    new = live if controls is None else fitedit.set_array(live, *CONTROLS, controls)
    changed = check_only_controls(live, new)
    entries["2/Settings.fit"] = new
    manifest = dict(manifest, uuid=str(uuid.uuid4()), creation_time=fit_timestamp())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest, separators=(",", ":")))
    return buf.getvalue(), changed


def read(data: bytes) -> tuple[dict, dict[str, bytes]]:
    """(manifest, {entry name: bytes}) of a restore ZIP."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    return json.loads(entries.pop("manifest.json")), entries
