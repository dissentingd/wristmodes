"""MCP server: lets an assistant read the watch setup, manage modes and load them.

Same code paths as the web editor. Writing to the watch (`sync`) needs confirm=True and
happens in ONE connection: snapshot, send everything, eject.

    wristmodes-mcp        (stdio; e.g. `claude mcp add wristmodes -- wristmodes-mcp`)
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import apply, learn, model, modes, transport


def _instructions() -> str:
    watch = "the user's Garmin watch"
    try:
        snap = model.latest_snapshot()
        watch = f"the user's {model.profile_of(snap).name}"
        dive = model.load(snap).dive_computer
    except Exception:          # no snapshot yet: generic text
        dive = False
    return (
        f"Tools for {watch}: read its setup (glance loop, START favorites, controls menu), "
        "save and compare named modes, and load them onto the watch over USB. Plugging the "
        "watch in takes the user some effort, so work offline from snapshots where possible, "
        "use preview before sync, and send all changes in a single sync. sync needs the watch "
        "plugged in (watch_status 'mtp') and confirm=true, and always ejects; tell the user to "
        "unplug afterwards. If preview marks a list as experimental on this model, ask the user "
        "before calling sync with experimental=true. Controls can only be re-ordered."
        + (" This is a dive computer: dive modes can't be removed from favorites unless the "
           "mode allows it, and dive settings are never written; remind the user to check "
           "their dive settings after a load." if dive else ""))


server = MCPServer(name="wristmodes", instructions=_instructions())
READ = ToolAnnotations(readOnlyHint=True)


def _setup_summary(name: str) -> dict:
    s = model.load(name)
    return {
        "snapshot": s.snapshot, "device": s.device, "firmware": s.firmware,
        "glances": [g.name for g in s.glances if g.shown],
        "glances_available": [g.name for g in s.glances if not g.shown],
        "favorites": [{"name": a.name, "kind": a.kind, "dive": a.dive} for a in s.activities_apps if a.shown],
        "other_activities_and_apps": [a.name for a in s.activities_apps if not a.shown],
        "controls": [c["name"] for c in s.controls],
        "controls_status": s.controls_status,
        "settings": s.device_settings,
        "pending_on_watch": s.pending,
    }


def _wanted(mode, glances, favorites, controls) -> dict:
    w = apply.wanted_from_mode(mode) if mode else {}
    for k, v in (("glances", glances), ("activities_and_apps", favorites), ("controls", controls)):
        if v is not None:
            w[k] = v
    if not w:
        raise ValueError("Give a mode name or at least one list.")
    return w


@server.tool(annotations=READ)
def watch_status() -> dict:
    """Is the watch plugged in and ready? ('mtp' ready, 'starting' still switching to MTP, 'several' more than one Garmin plugged in, 'none')."""
    return {"state": transport.watch_connected(), "latest_snapshot": (model.list_snapshots() or [None])[0]}


@server.tool()
def read_watch() -> dict:
    """Connect once and copy the watch's settings into a new snapshot (read-only on the watch).
    Does not eject: call eject when done, or use sync which ejects."""
    name, warnings = transport.read_watch()
    return {"snapshot": name, "warnings": warnings, "setup": _setup_summary(name)}


@server.tool(annotations=READ)
def list_snapshots() -> list[str]:
    """Snapshots taken so far, newest first."""
    return model.list_snapshots()


@server.tool(annotations=READ)
def get_setup(snapshot: str | None = None) -> dict:
    """The watch setup in plain names from a snapshot (default: newest). No watch needed."""
    return _setup_summary(snapshot or model.latest_snapshot())


@server.tool(annotations=READ)
def list_modes() -> list[dict]:
    """Saved modes."""
    return modes.list_modes()


@server.tool(annotations=READ)
def get_mode(name: str, compare_to_snapshot: str | None = None) -> dict:
    """A saved mode, and how it differs from a snapshot (default: newest)."""
    p = modes.load(name)
    p["differences"] = modes.compare(p, model.load(compare_to_snapshot or model.latest_snapshot()))
    return p


@server.tool()
def save_mode(name: str, note: str = "", snapshot: str | None = None,
                 glances: list[str] | None = None, favorites: list[str] | None = None,
                 controls: list[str] | None = None, overwrite: bool = False) -> dict:
    """Save a mode from a snapshot (default newest), optionally replacing any list."""
    p = modes.save(model.load(snapshot or model.latest_snapshot()), name, note, overwrite,
                      lists={"glances": glances, "activities_and_apps": favorites, "controls": controls})
    return {"saved": str(p)}


@server.tool(annotations=READ)
def preview(mode: str | None = None, glances: list[str] | None = None,
            favorites: list[str] | None = None, controls: list[str] | None = None) -> dict:
    """Offline: what loading this would change, compared with the newest snapshot."""
    plan = apply.preview(_wanted(mode, glances, favorites, controls), allow_dive_removal=apply.dive_removal_allowed(mode))
    return {"compared_with": plan.snapshot, "changes": plan.describe(), "nothing_to_do": plan.empty,
            "experimental_on_this_model": list(plan.experimental),
            "not_supported_on_this_model": list(plan.blocked)}


@server.tool(annotations=ToolAnnotations(destructiveHint=True))
def sync(confirm: bool, mode: str | None = None, glances: list[str] | None = None,
         favorites: list[str] | None = None, controls: list[str] | None = None,
         experimental: bool = False) -> dict:
    """Load onto the watch in one connection: snapshot, send, eject (Windows admin prompt).
    Requires the watch plugged in (watch_status 'mtp') and confirm=true after showing the
    user the preview. The user then unplugs the watch to apply. experimental=true only
    after the user agreed to load lists the preview marked experimental on their model."""
    if not confirm:
        return {"error": "Not sent. Show the user the preview and call again with confirm=true."}
    plan = apply.sync(_wanted(mode, glances, favorites, controls),
                      allow_dive_removal=apply.dive_removal_allowed(mode), experimental=experimental)
    return {"snapshot_before": plan.snapshot, "changes": plan.describe(), "sent": not plan.empty,
            "next": "Tell the user to unplug the watch; the result is checked at the next read."}


@server.tool()
def eject() -> dict:
    """End the USB connection so the watch can be unplugged (Windows admin prompt)."""
    return {"result": transport.eject()}


@server.tool(annotations=READ)
def learned_changes(limit: int = 40) -> list[dict]:
    """Settings changes the watch logged when the user changed things on it, newest first."""
    return learn.history()[:limit]


@server.tool()
def name_setting(key: str, name: str) -> dict:
    """Give a settings field (key like '2.104') a human name for the app."""
    learn.set_label(key, name)
    return {"ok": True}


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
