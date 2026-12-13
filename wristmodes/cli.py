"""wristmodes command line.

    wristmodes status                       is a watch plugged in?
    wristmodes read                         copy the watch's settings into a new snapshot
    wristmodes eject                        close the USB connection before unplugging
    wristmodes load --mode NAME [--preview] [--experimental]
                                            load a saved mode (one connection; see --help)
    wristmodes learn                        settings changes the watch logged
    wristmodes report [--out FILE]          sanitized description of your watch model
    wristmodes migrate --from FOLDER        copy data from an old checkout
    wristmodes connect login|status|dump|logout
                                            Garmin Connect (optional extra)
    wristmodes editor [--open]              the local web editor (same as wristmodes-editor)
    wristmodes mcp                          the MCP server (same as wristmodes-mcp)
    wristmodes where                        show the data folder
"""
from __future__ import annotations

import sys


RESTORE_HELP = """wristmodes restore --mode NAME --send   controls order that sticks, via a settings
                                        restore (see restore --help: needs a new PIN)
wristmodes restore --finish             after a restore: put back Connect IQ settings
"""


def _has_restore() -> bool:
    import importlib.util
    return importlib.util.find_spec("wristmodes.restore_cmd") is not None


def _run(module_main, argv: list[str]) -> None:
    sys.argv = [f"wristmodes {argv[0]}"] + argv[1:]
    module_main()


def main() -> None:
    argv = sys.argv[1:]
    cmd = argv[0] if argv else ""
    if cmd in ("", "-h", "--help", "help"):
        print(__doc__ + (RESTORE_HELP if _has_restore() else ""))
        return
    if cmd == "status":
        from . import model, transport
        print(f"watch: {transport.watch_connected()}; newest snapshot: "
              f"{(model.list_snapshots() or ['none'])[0]}")
    elif cmd == "read":
        from . import transport
        name, warnings = transport.read_watch()
        print(f"snapshot {name}" + "".join(f"\n  {w}" for w in warnings))
    elif cmd == "eject":
        from . import transport
        print(transport.eject())
    elif cmd == "load":
        from . import apply
        _run(apply.main, argv)
    elif cmd == "learn":
        from . import learn
        for r in learn.history():
            el = f"[{r['element']}]" if r["element"] is not None else ""
            print(f"{r['time'] or '-':25} {r['where']} field {r['field']}{el} = {r['value']}  {r['label']}")
    elif cmd == "report":
        from . import report
        _run(report.main, argv)
    elif cmd == "restore" and _has_restore():
        from . import restore_cmd
        _run(restore_cmd.main, argv)
    elif cmd == "migrate":
        from . import migrate
        _run(migrate.main, argv)
    elif cmd == "connect":
        from . import connect
        _run(connect.main, argv)
    elif cmd == "editor":
        from .web import app
        _run(app.main, argv)
    elif cmd == "mcp":
        from . import mcp_server
        mcp_server.main()
    elif cmd == "where":
        from . import paths
        print(paths.home())
    else:
        print(f"Unknown command {cmd!r}.\n{__doc__}")
        sys.exit(2)


if __name__ == "__main__":
    main()
