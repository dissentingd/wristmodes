"""Garmin Connect side of the watch settings (unofficial API via python-garminconnect).

Why: some settings (e.g. the controls menu, device_settings field 104) are "Connect-
managed": Connect keeps its own copy of them. Loads write the same controls order there
too, so the phone doesn't hold a different one. (On a Descent Mk3i, Connect's copy was
not seen being written into the watch's saved settings, so it doesn't make a controls
change stick on its own.)

    wristmodes connect login     # once; YOU type email/password/MFA
    wristmodes connect status    # signed in or not
    wristmodes connect dump      # save Connect's device settings JSON
    wristmodes connect logout    # delete the saved session tokens

Optional: needs `pip install wristmodes[connect]`, and is only used after you sign in.

Tokens are stored in your data folder (TOKENS below), which only your Windows account
can read, and refresh themselves; the password is never stored, and tokens are never
printed or logged.
"""
from __future__ import annotations

import datetime as dt
import getpass
import json
import sys
from pathlib import Path

from . import model, paths

TOKENS = paths.connect_tokens()


def _unit_id() -> int | None:
    d = model.current_device()
    return int(d) if d else None


def login_interactive() -> None:
    from garminconnect import Garmin
    print("Garmin Connect sign-in. Your password is sent only to Garmin and is not stored;")
    print(f"the session tokens are saved to {TOKENS}.\n")
    email = input("Garmin account email: ").strip()
    password = getpass.getpass("Password (hidden): ")
    g = Garmin(email, password, prompt_mfa=lambda: input("MFA code: ").strip())
    g.login(tokenstore=str(TOKENS))
    try:
        g.client.dump(str(TOKENS))
    except Exception:
        pass
    print(f"\nSigned in. Tokens saved to {TOKENS}. You can close this terminal.")


def logout() -> str:
    """Delete the saved session tokens. Signing in again needs `connect login`."""
    import shutil
    if not TOKENS.exists():
        return "Not signed in: nothing to delete."
    shutil.rmtree(TOKENS) if TOKENS.is_dir() else TOKENS.unlink()
    return f"Signed out: deleted {TOKENS}."


def status() -> str:
    return (f"Signed in (tokens in {TOKENS})." if TOKENS.exists()
            else "Not signed in. Run `wristmodes connect login` to use Garmin Connect.")


def client():
    from garminconnect import Garmin
    if not TOKENS.exists():
        raise RuntimeError("Not signed in to Garmin Connect yet: run "
                           "`wristmodes connect login`.")
    g = Garmin()
    g.login(tokenstore=str(TOKENS))
    return g


def device(g=None) -> dict:
    """This watch's entry in Connect (matched by unit id / serial)."""
    g = g or client()
    devices = g.get_devices()
    uid = _unit_id()
    for d in devices:
        if uid and str(uid) in {str(d.get(k)) for k in ("unitId", "deviceId", "serialNumber")}:
            return d
    # Only an exact unit id match: people often have several Garmin devices in Connect.
    raise RuntimeError("Couldn't find this watch (by unit id) in your Connect devices: "
                       + ", ".join(str(d.get("productDisplayName")) for d in devices))


def get_settings(g=None) -> tuple[dict, dict]:
    g = g or client()
    d = device(g)
    return d, g.get_device_settings(str(d["deviceId"]))


def update_settings(changes: dict, g=None) -> object:
    """Write changed keys back to Connect (PUT of the full settings object, as the app does)."""
    g = g or client()
    d, current = get_settings(g)
    new = {**current, **changes}
    return g.update_device_settings(d["deviceId"], new)


def controls_payload(names: list[str], current: list[dict]) -> list[dict]:
    """Connect's controlsMenuList for a watch controls order (names in watch order).

    Connect lists positions from 3 up (the first three watch entries have no Connect id)
    and pads with INVALID; keep its padding length."""
    from . import devices
    known = devices.controls_map(model.profile_of(model.latest_snapshot()))
    by_name = {v["name"]: v for v in known.values()}
    first = min(c["index"] for c in current)
    if any("connect" in by_name.get(n, {}) for n in names[:first]) or \
            any("connect" not in by_name.get(n, {}) for n in names[first:]):
        raise ValueError(f"Connect only manages controls from position {first + 1} on; "
                         f"the first {first} must stay where they are.")
    out = [{"id": by_name[n]["connect"], "index": first + i, "required": None}
           for i, n in enumerate(names[first:])]
    last = max(c["index"] for c in current)
    out += [{"id": "INVALID", "index": i, "required": None} for i in range(first + len(out), last + 1)]
    return out


def set_controls(names: list[str], dry_run: bool = True) -> dict:
    """Write the controls order to Connect; the phone pushes it to the watch on sync."""
    g = client()
    d, s = get_settings(g)
    new = controls_payload(names, s["controlsMenuList"])
    result = {"before": [c["id"] for c in sorted(s["controlsMenuList"], key=lambda c: c["index"])],
              "after": [c["id"] for c in new], "sent": False}
    if not dry_run and result["before"] != result["after"]:
        g.update_device_settings(d["deviceId"], {**s, "controlsMenuList": new})
        _, back = get_settings(g)
        result["read_back"] = [c["id"] for c in sorted(back["controlsMenuList"], key=lambda c: c["index"])]
        result["sent"] = True
    return result


def dump() -> Path:
    d, s = get_settings()
    folder = paths.device_dir(model.current_device()) / "connect"
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"connect-settings-{dt.datetime.now():%Y-%m-%d-%H%M%S}.json"
    out.write_text(json.dumps({"device": d, "settings": s}, indent=2, default=str), encoding="utf-8")
    return out


def find_lists(obj, path="") -> list[tuple[str, list]]:
    """Every list of small integers in the settings JSON (candidates for the controls order)."""
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            hits += find_lists(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        if obj and all(isinstance(x, int) for x in obj):
            hits.append((path, obj))
        for i, v in enumerate(obj):
            if isinstance(v, (dict, list)):
                hits += find_lists(v, f"{path}[{i}]")
    return hits


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "login":
        login_interactive()
    elif cmd == "dump":
        p = dump()
        print("saved", p)
    elif cmd == "logout":
        print(logout())
    elif cmd == "status":
        print(status())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
