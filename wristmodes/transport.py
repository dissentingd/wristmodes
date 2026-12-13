"""USB access to the watch, via wristmodes/scripts/garmin-mtp.ps1 (built-in Windows MTP only)."""
from __future__ import annotations

import datetime as dt
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import model, paths

SCRIPT = paths.SCRIPTS / "garmin-mtp.ps1"


def _ps(*args: str, timeout: int = 900) -> str:
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args],
        capture_output=True, text=True, timeout=timeout)
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        # PowerShell appends "At ...ps1:NN char:NN" and a code excerpt; keep the message.
        first = (r.stderr.strip() or out).split(" At ")[0].splitlines()[0] if out else ""
        if "No Garmin MTP device" in first:
            first = "The watch isn't connected (or not in MTP mode). Plug it in and wait for the connected screen."
        raise RuntimeError(first or f"garmin-mtp.ps1 exited {r.returncode}")
    return out


def watch_connected() -> str:
    """'mtp' (ready), 'starting' (plugged in, not in MTP mode yet), 'several' (more than
    one Garmin in MTP mode) or 'none'. MTP mode = a present Garmin (USB vendor 091E)
    device of class WPD; the product id differs by model."""
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "Get-PnpDevice -PresentOnly | Where-Object InstanceId -match '^USB\\\\VID_091E&' "
                        "| ForEach-Object { $_.Class + ' ' + $_.InstanceId }"],
                       capture_output=True, text=True, timeout=60)
    lines = [l for l in r.stdout.splitlines() if "VID_091E" in l]
    mtp = [l for l in lines if l.startswith("WPD ")]
    return "several" if len(mtp) > 1 else "mtp" if mtp else "starting" if lines else "none"


def read_watch(label: str = "read") -> tuple[str, list[str]]:
    """Copy the settings files off the watch into a new snapshot. Read-only."""
    name = f"{dt.datetime.now():%Y-%m-%d-%H%M%S}-{label}"
    taken = dt.datetime.now().timestamp()
    incoming = paths.devices_dir() / "_incoming" / name
    out = _ps("copy", "-Dest", str(incoming))
    if not (incoming / "GarminDevice.xml").exists():
        raise RuntimeError("Could not read GarminDevice.xml from the watch:\n" + out)
    # File the snapshot under the watch it came from.
    meta = model.write_meta(incoming, taken_at=taken)
    dest = paths.device_dir(meta["unit_id"]) / "snapshots" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(incoming), str(dest))
    optional = ("missing: Apps\\IN.BIN", "missing: Apps\\SETTINGS", "missing: ChngLog",
                "missing: NewFiles", "missing: Express\\OUT.BIN")
    warnings = [l for l in out.splitlines()
                if l.startswith(("WARNING", "missing")) and not l.startswith(optional)]
    return name, warnings


def read_registry() -> tuple[bytes, bool]:
    """Current Apps/OUT.BIN from the watch, and whether an IN.BIN is already pending."""
    with tempfile.TemporaryDirectory() as d:
        out = _ps("copy", "-Dest", d, "-Paths", "Apps\\OUT.BIN,Apps\\IN.BIN")
        p = Path(d) / "Apps"
        if not (p / "OUT.BIN").exists():
            raise RuntimeError("Could not read Apps\\OUT.BIN from the watch:\n" + out)
        return (p / "OUT.BIN").read_bytes(), (p / "IN.BIN").exists()


def push_in_bin(data: bytes) -> str:
    """Put a staged Apps/IN.BIN on the watch. Refuses if one is already pending."""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "IN.BIN"
        f.write_bytes(data)
        return _ps("push", "-Src", str(f), "-To", "Apps", timeout=180)


def pending_newfiles() -> list[str]:
    """Names of files waiting in GARMIN/NewFiles (applied by the watch on unplug)."""
    out = _ps("list", "-Depth", "1")
    lines = out.splitlines()
    try:
        i = next(k for k, l in enumerate(lines) if l.strip() == "NewFiles\\")
    except StopIteration:
        return []
    pending = []
    for l in lines[i + 1:]:
        if not l.startswith("  "):
            break
        pending.append(l.strip().split("  (")[0])
    return pending


def push_file(data: bytes, name: str, folder: str) -> str:
    """Put a new file into a folder under GARMIN (e.g. Backup/Restore). Never overwrites."""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / name
        f.write_bytes(data)
        return _ps("push", "-Src", str(f), "-To", folder, timeout=180)


def take_file(rel: str, dest: Path) -> str:
    r"""Move one file off the watch (e.g. Apps\SETTINGS\X.SET) into dest, which keeps it.
    Used to replace a file: take the old one, then push_file the new one."""
    return _ps("take", "-From", rel, "-Dest", str(dest), timeout=180)


def push_newfile(data: bytes, name: str) -> str:
    """Put a settings-change FIT file into GARMIN/NewFiles."""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / name
        f.write_bytes(data)
        return _ps("push", "-Src", str(f), "-To", "NewFiles", timeout=180)


def eject(unit_id: str | None = None) -> str:
    """Close the USB connection before unplugging (one Windows admin prompt). With a unit
    id, only that watch is removed."""
    return _ps("eject", *(["-Unit", str(unit_id)] if unit_id else []), timeout=180)
