"""Decode GARMIN/Apps/OUT.BIN (the app / glance / activity registry).

Layout per garminctl docs/formats.md: protobuf root.3 -> config.2 -> list.3 (repeated
entries). Entry fields: 1 id(bytes) 2 type 3 name 4 hidden 5 version 6 file 7 size
8 native id 9 unknown. Entry order within a kind is the order on the watch
(confirmed 2026-12-03 by a diff test on a Descent Mk3i, fw 28.04).

    python -m wristmodes.formats.outbin <OUT.BIN> [<OUT.BIN> to compare]
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

KINDS = {1: "app", 2: "glance", 3: "watchface", 4: "datafield", 5: "widget",
         6: "audio", 7: "music", 8: "activity"}


@dataclass
class Entry:
    pos: int            # position within its kind
    kind: str
    name: str
    hidden: bool
    id: str = ""
    native: int | None = None
    file: str = ""      # Connect IQ program name (e.g. GC4A4153): Apps/<file>.PRG, Apps/SETTINGS/<file>.SET


def _varint(b: bytes, i: int) -> tuple[int, int]:
    v = s = 0
    while True:
        c = b[i]; i += 1
        v |= (c & 0x7F) << s; s += 7
        if c < 0x80:
            return v, i


def _fields(b: bytes):
    """Yield (field_no, wire_type, value) for one protobuf message."""
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        f, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 2:
            n, i = _varint(b, i); v = b[i:i + n]; i += n
        elif wt == 1:
            v = b[i:i + 8]; i += 8
        elif wt == 5:
            v = b[i:i + 4]; i += 4
        else:
            raise ValueError(f"unsupported wire type {wt} at offset {i}")
        yield f, wt, v


def _sub(b: bytes, n: int) -> list[bytes]:
    return [v for f, wt, v in _fields(b) if f == n and wt == 2]


def parse(data: bytes) -> list[Entry]:
    out: list[Entry] = []
    counts: dict[str, int] = {}
    for root3 in _sub(data, 3):
        for cfg2 in _sub(root3, 2):
            for e in _sub(cfg2, 3):
                d: dict = {}
                for f, wt, v in _fields(e):
                    if f == 1: d["id"] = v.hex()
                    elif f == 2: d["kind"] = KINDS.get(v, str(v))
                    elif f == 3: d["name"] = v.decode("utf-8", "replace")
                    elif f == 4: d["hidden"] = bool(v)
                    elif f == 6 and wt == 2: d["file"] = v.decode("ascii", "replace")
                    elif f == 8: d["native"] = v
                kind = d.get("kind", "?")
                out.append(Entry(pos=counts.get(kind, 0), kind=kind, name=d.get("name", "?"),
                                 hidden=d.get("hidden", False), id=d.get("id", ""),
                                 native=d.get("native"), file=d.get("file", "")))
                counts[kind] = counts.get(kind, 0) + 1
    return out


def stable_id(hex_id: str) -> str:
    """An entry's 16-byte id with byte 13 zeroed. Byte 13 holds flags the watch changes
    itself (favorite/used); the rest stayed the same for all 194 entries across a
    firmware update (Descent Mk3i, fw 25.20 -> 28.04), so this identifies an entry even
    if its display name changes (watch language, firmware)."""
    b = bytearray(bytes.fromhex(hex_id))
    if len(b) > 13:
        b[13] = 0
    return b.hex()


def by_kind(entries: list[Entry]) -> dict[str, list[Entry]]:
    g: dict[str, list[Entry]] = {}
    for e in entries:
        g.setdefault(e.kind, []).append(e)
    return g


def _label(e: Entry) -> str:
    return f"{e.name}{' (hidden)' if e.hidden else ''}"


def main(argv: list[str]) -> None:
    a = by_kind(parse(Path(argv[0]).read_bytes()))
    if len(argv) == 1:
        for k, es in a.items():
            print(f"== {k} ({len(es)})")
            for e in es:
                print(f"  {e.pos + 1:3}. {_label(e)}")
        return
    b = by_kind(parse(Path(argv[1]).read_bytes()))
    for k in sorted(set(a) | set(b)):
        la, lb = [_label(e) for e in a.get(k, [])], [_label(e) for e in b.get(k, [])]
        if la == lb:
            print(f"== {k}: unchanged ({len(la)})"); continue
        print(f"== {k}: CHANGED")
        for n in range(max(len(la), len(lb))):
            x = la[n] if n < len(la) else "-"; y = lb[n] if n < len(lb) else "-"
            print(f"  {n + 1:3}. {x:32} {'->' if x != y else '  '} {y}")


if __name__ == "__main__":
    main(sys.argv[1:])
