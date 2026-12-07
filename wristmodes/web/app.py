"""Local web editor + JSON API, on 127.0.0.1 only.

    wristmodes-editor [--open] [--port N]       (or: python -m wristmodes.web.app)

Only this machine can reach it, and only the page it serves can change anything:
- the Host header must be 127.0.0.1:<port> or localhost:<port> (blocks DNS rebinding);
- requests that change something (POST/PUT/DELETE) must come from that origin (or carry
  no Origin) and send the per-run token that is written into the page it serves.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from .. import apply, learn, model, modes, transport

app = FastAPI(title="Wristmodes", docs_url=None, redoc_url=None, openapi_url=None)
STATIC = Path(__file__).parent / "static"
HOST = "127.0.0.1"
PORT = int(os.environ.get("WRISTMODES_PORT", "8765"))
TOKEN = secrets.token_urlsafe(24)
TOKEN_HEADER = "X-Wristmodes-Token"


def _allowed_hosts() -> set[str]:
    return {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.headers.get("host", "") not in _allowed_hosts():
        return JSONResponse({"detail": "Wrong host"}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin not in {f"http://{h}" for h in _allowed_hosts()}:
            return JSONResponse({"detail": "Wrong origin"}, status_code=403)
        if not secrets.compare_digest(request.headers.get(TOKEN_HEADER, ""), TOKEN):
            return JSONResponse({"detail": "Missing or wrong token: reload the page"}, status_code=403)
    return await call_next(request)


@app.get("/")
def index() -> HTMLResponse:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("__WRISTMODES_TOKEN__", TOKEN),
                        headers={"Cache-Control": "no-store"})


@app.get("/api/ping")
def ping() -> dict:
    return {"app": "wristmodes"}


@app.get("/api/snapshots")
def snapshots() -> list[str]:
    return model.list_snapshots()


@app.get("/api/setup/{snapshot}")
def setup(snapshot: str) -> dict:
    try:
        return model.load(snapshot).to_dict()
    except FileNotFoundError:
        raise HTTPException(404, "No such snapshot")


@app.get("/api/buttons")
def buttons(snapshot: str | None = None) -> dict:
    try:
        return model.buttons(snapshot)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "No such snapshot")


@app.post("/api/read-watch")
def read_watch() -> dict:
    try:
        name, warnings = transport.read_watch()
    except Exception as e:  # watch not connected, copy failed...
        raise HTTPException(502, str(e))
    return {"snapshot": name, "warnings": warnings}


@app.post("/api/eject")
def eject() -> dict:
    try:
        return {"result": transport.eject()}
    except Exception as e:
        raise HTTPException(502, str(e))


@app.get("/api/modes")
def list_modes() -> list[dict]:
    return modes.list_modes()


class SaveReq(BaseModel):
    name: str
    snapshot: str
    note: str = ""
    overwrite: bool = False
    glances: list[str] | None = None
    activities_and_apps: list[str] | None = None
    controls: list[str] | None = None
    watch_face: list[str] | None = None
    allow_dive_removal: bool = False


@app.post("/api/modes")
def save_mode(req: SaveReq) -> dict:
    try:
        p = modes.save(model.load(req.snapshot), req.name, req.note, req.overwrite,
                          lists={"glances": req.glances,
                                 "activities_and_apps": req.activities_and_apps,
                                 "controls": req.controls, "watch_face": req.watch_face},
                          extra={"allow_dive_removal": True} if req.allow_dive_removal else None)
    except FileExistsError:
        raise HTTPException(409, "A mode with that name exists")
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400, str(e))
    return {"saved": p.name}


class UpdateReq(BaseModel):
    note: str | None = None
    glances: list[str] | None = None
    activities_and_apps: list[str] | None = None
    controls: list[str] | None = None
    watch_face: list[str] | None = None


@app.put("/api/modes/{name}")
def update_mode(name: str, req: UpdateReq) -> dict:
    """Save edited lists into an existing mode, keeping its options."""
    try:
        p = modes.update(name, {"glances": req.glances,
                                   "activities_and_apps": req.activities_and_apps,
                                   "controls": req.controls,
                                   "watch_face": req.watch_face}, req.note)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "No such mode")
    return {"saved": p.name}


@app.get("/api/modes/{name}")
def get_mode(name: str, compare_to: str | None = None) -> dict:
    try:
        prof = modes.load(name)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "No such mode")
    if compare_to:
        prof["_compare"] = modes.compare(prof, model.load(compare_to))
    return prof


class LoadReq(BaseModel):
    mode: str | None = None
    glances: list[str] | None = None
    activities_and_apps: list[str] | None = None
    controls: list[str] | None = None
    watch_face: list[str] | None = None
    snapshot: str | None = None      # preview only: compare with this one (default newest)
    experimental: bool = False       # sync: the user's OK for lists experimental on this model


def _wanted(req: LoadReq) -> dict[str, list[str]]:
    wanted: dict[str, list[str]] = {}
    if req.mode:
        try:
            wanted = apply.wanted_from_mode(req.mode)
        except (ValueError, FileNotFoundError):
            raise HTTPException(404, "No such mode")
    for k in apply.KEYS:
        if getattr(req, k) is not None:
            wanted[k] = getattr(req, k)
    if not wanted:
        raise HTTPException(400, "Nothing to load")
    return wanted


def _plan_json(plan) -> dict:
    return plan.to_json()


@app.post("/api/preview")
def preview(req: LoadReq) -> dict:
    """Offline: what would change, compared with a snapshot. No watch needed."""
    try:
        return _plan_json(apply.preview(_wanted(req), req.snapshot, apply.dive_removal_allowed(req.mode)))
    except (ValueError, RuntimeError, FileNotFoundError) as e:
        raise HTTPException(409, str(e))


@app.post("/api/sync")
def sync(req: LoadReq) -> dict:
    """One connection: snapshot, send everything, eject (one Windows admin prompt)."""
    try:
        plan = apply.sync(_wanted(req), allow_dive_removal=apply.dive_removal_allowed(req.mode),
                          experimental=req.experimental)
    except HTTPException:
        raise
    except Exception as e:  # not connected, pending change, protected item, unknown name...
        raise HTTPException(409, str(e))
    return {**_plan_json(plan), "sent": not plan.empty}


@app.get("/api/history")
def history() -> list[dict]:
    return learn.history()


class LabelReq(BaseModel):
    key: str
    name: str


@app.post("/api/labels")
def set_label(req: LabelReq) -> dict:
    try:
        learn.set_label(req.key, req.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


def _url(port: int) -> str:
    return f"http://{HOST}:{port}/"


def _in_use(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) == 0


def _ours(port: int) -> bool:
    """Is the program on this port a running wristmodes editor?"""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(_url(port) + "api/ping", timeout=1) as r:
            return json.load(r).get("app") == "wristmodes"
    except Exception:
        return False


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def main() -> None:
    """--open: open the browser too; if the editor is already running, just open it.
    --port N (or WRISTMODES_PORT): default 8765; if another program uses it, a free port
    is picked."""
    import argparse
    import threading
    import webbrowser
    global PORT
    ap = argparse.ArgumentParser(prog="wristmodes-editor", description="Local editor for watch modes.")
    ap.add_argument("--open", action="store_true", help="open it in the browser")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--check", action="store_true", help="self-test only: start nothing")
    a = ap.parse_args()
    PORT = a.port
    if a.check:
        print("editor check ok; already running:", _ours(PORT))
        return
    if _in_use(PORT):
        if _ours(PORT):
            print(f"The editor is already running: {_url(PORT)}")
            if a.open:
                webbrowser.open(_url(PORT))
            return
        PORT = _free_port()
    url = _url(PORT)
    if a.open:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Wristmodes editor: {url}\nKeep this window open while you use it; close it to stop.")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
