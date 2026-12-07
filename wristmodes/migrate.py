"""Copy data from an old checkout-based setup into the wristmodes data folder.

Older versions kept everything inside the project folder: snapshots/ (plus
snapshots/journal.jsonl and Connect dumps), profiles/*.yaml, and Connect tokens in
~/.garmin-profiles-tokens. This COPIES them (it never moves or deletes anything) into
the layout described in paths.py. Running it again skips what is already there.

    wristmodes migrate --from <old project folder> [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from . import devices, model, paths

LEGACY_TOKENS = Path.home() / ".garmin-profiles-tokens"


def migrate(old: Path, dry_run: bool = False) -> list[str]:
    done: list[str] = []
    act = (lambda *a: None) if dry_run else (lambda f, *a: f(*a))
    snap_root = old / "snapshots"
    owner: dict[str, str] = {}          # snapshot name -> unit id

    for src in sorted(snap_root.iterdir()) if snap_root.is_dir() else []:
        if not (src / "GarminDevice.xml").exists():
            continue
        unit = devices.read_device(src).unit_id
        owner[src.name] = unit
        dest = paths.device_dir(unit) / "snapshots" / src.name
        if dest.exists():
            continue
        taken = src.stat().st_ctime    # the old code's snapshot time: folder creation (Windows)
        act(shutil.copytree, src, dest)
        if not dry_run:
            model.write_meta(dest, taken_at=taken, migrated_from=str(src))
        done.append(f"snapshot {src.name} -> devices/<unit>/snapshots/")

    journal = snap_root / "journal.jsonl"
    if journal.exists():
        by_unit: dict[str, list[str]] = {}
        for line in journal.read_text(encoding="utf-8").splitlines():
            if line.strip():
                unit = owner.get(json.loads(line).get("snapshot", ""))
                if unit:
                    by_unit.setdefault(unit, []).append(line)
        for unit, lines in by_unit.items():
            dest = paths.device_dir(unit) / "journal.jsonl"
            if dest.exists():
                continue
            act(lambda: dest.parent.mkdir(parents=True, exist_ok=True))
            act(dest.write_text, "\n".join(lines) + "\n", "utf-8")
            done.append(f"journal: {len(lines)} entries")

    units = set(owner.values())
    for src in sorted(snap_root.glob("connect-settings-*.json")) if snap_root.is_dir() else []:
        if len(units) != 1:
            done.append(f"skipped {src.name}: more than one watch, can't tell which")
            continue
        dest = paths.device_dir(next(iter(units))) / "connect" / src.name
        if not dest.exists():
            act(lambda: dest.parent.mkdir(parents=True, exist_ok=True))
            act(shutil.copy2, src, dest)
            done.append(f"Connect dump {src.name}")

    for src in sorted((old / "profiles").glob("*.yaml")):
        dest = paths.modes_dir() / src.name
        if not dest.exists():
            act(lambda: dest.parent.mkdir(parents=True, exist_ok=True))
            act(shutil.copy2, src, dest)
            done.append(f"mode {src.stem}")

    if LEGACY_TOKENS.is_dir() and not paths.connect_tokens().exists():
        act(shutil.copytree, LEGACY_TOKENS, paths.connect_tokens())
        done.append("Garmin Connect tokens")
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="old", required=True, help="the old project folder")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print(f"Data folder: {paths.home()}")
    done = migrate(Path(a.old), a.dry_run)
    print("\n".join(done) or "Nothing to copy.")
    if a.dry_run:
        print("Dry run: nothing copied.")


if __name__ == "__main__":
    main()
