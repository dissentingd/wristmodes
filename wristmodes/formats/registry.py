"""Build GARMIN/Apps/IN.BIN (a staged change to the app/glance registry).

Port of garminctl's "registry" layout (MIT, internal/containers/apps/registry_*.go):
IN.BIN is OUT.BIN with the entries of one kind written back into that kind's slots
in a new order, and their hidden flag (field 4) set. Every other byte is kept.
The watch applies IN.BIN after the USB session ends.

On the Descent Mk3i (fw 28.04) a favorite activity / an active glance is simply an
entry with hidden = 0, and its position is its place in the list (diff test,
2026-12-03), so one arrangement covers both order and membership.
"""
from __future__ import annotations

from dataclasses import dataclass

from .outbin import KINDS


@dataclass
class Field:
    num: int
    wire: int
    value: int | bytes     # int for varints, raw bytes otherwise


def _varint(b: bytes, i: int) -> tuple[int, int]:
    v = s = 0
    while True:
        c = b[i]; i += 1
        v |= (c & 0x7F) << s; s += 7
        if c < 0x80:
            return v, i


def _enc_varint(v: int) -> bytes:
    out = bytearray()
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80); v >>= 7
    out.append(v)
    return bytes(out)


def parse(b: bytes) -> list[Field]:
    out, i = [], 0
    while i < len(b):
        key, i = _varint(b, i)
        num, wire = key >> 3, key & 7
        if wire == 0:
            v, i = _varint(b, i)
        elif wire == 2:
            n, i = _varint(b, i); v = b[i:i + n]; i += n
        elif wire == 1:
            v = b[i:i + 8]; i += 8
        elif wire == 5:
            v = b[i:i + 4]; i += 4
        else:
            raise ValueError(f"unsupported wire type {wire} at offset {i}")
        out.append(Field(num, wire, v))
    if i != len(b):
        raise ValueError("truncated protobuf message")
    return out


def encode(fields: list[Field]) -> bytes:
    out = bytearray()
    for f in fields:
        out += _enc_varint(f.num << 3 | f.wire)
        if f.wire == 0:
            out += _enc_varint(f.value)
        elif f.wire == 2:
            out += _enc_varint(len(f.value)) + f.value
        else:
            out += f.value
    return bytes(out)


@dataclass
class RegEntry:
    kind: str
    name: str
    hidden: bool
    fields: list[Field]


def _entry(fields: list[Field]) -> RegEntry:
    kind, name, hidden = "?", "?", False
    for f in fields:
        if f.num == 2 and f.wire == 0: kind = KINDS.get(f.value, str(f.value))
        elif f.num == 3 and f.wire == 2: name = f.value.decode("utf-8", "replace")
        elif f.num == 4 and f.wire == 0: hidden = bool(f.value)
    return RegEntry(kind, name, hidden, fields)


def _rewrite(out: bytes, edit) -> bytes:
    """Re-encode OUT.BIN, passing each entry through edit(entry) -> fields."""
    root = parse(out)
    for r in root:
        if r.num != 3 or r.wire != 2:
            continue
        cfg = parse(r.value)
        for c in cfg:
            if c.num != 2 or c.wire != 2:
                continue
            lst = parse(c.value)
            for e in lst:
                if e.num == 3 and e.wire == 2:
                    e.value = encode(edit(_entry(parse(e.value))))
            c.value = encode(lst)
        r.value = encode(cfg)
    return encode(root)


def entries(out: bytes) -> list[RegEntry]:
    found: list[RegEntry] = []
    identity = _rewrite(out, lambda e: (found.append(e), e.fields)[1])
    if identity != out:
        raise ValueError("OUT.BIN does not re-encode byte for byte; refusing to build IN.BIN")
    return found


class ArrangeError(ValueError):
    pass


def arrange(out: bytes, kind: str, shown: list[str], *, protect: set[str] = frozenset()) -> bytes:
    """IN.BIN where the visible `kind` entries are exactly `shown`, in that order, and
    every other entry of that kind is hidden.

    Entries that end up hidden keep their current slot; the remaining slots are filled
    with `shown` in order. So an unchanged list re-encodes byte for byte, and a
    change touches as few slots as possible.

    `protect` names entries that must stay visible (e.g. dive modes): leaving one out
    of `shown` raises instead of hiding it.
    """
    es = entries(out)
    of = [e for e in es if e.kind == kind]
    if not of:
        raise ArrangeError(f"no {kind} entries in OUT.BIN")
    by_name: dict[str, list[RegEntry]] = {}
    for e in of:
        by_name.setdefault(e.name, []).append(e)
    first: list[RegEntry] = []
    for n in shown:
        hits = by_name.get(n, [])
        if not hits:
            raise ArrangeError(f'"{n}" is not a {kind} on this watch')
        if len(hits) > 1:
            raise ArrangeError(f'"{n}" matches {len(hits)} {kind} entries')
        if hits[0] in first:
            raise ArrangeError(f'"{n}" is listed twice')
        first.append(hits[0])
    rest = [e for e in of if e not in first]
    dropped = [e.name for e in rest if not e.hidden and e.name in protect]
    if dropped:
        raise ArrangeError("would remove protected items: " + ", ".join(dropped))
    want_shown = iter(first)
    plan = [(e, True) if e in rest else (next(want_shown), False) for e in of]

    it = iter(plan)

    def edit(e: RegEntry) -> list[Field]:
        if e.kind != kind:
            return e.fields
        src, hidden = next(it)
        fields = [Field(f.num, f.wire, f.value) for f in src.fields]
        has = False
        for f in fields:
            if f.num == 4 and f.wire == 0:
                f.value, has = int(hidden), True
        if not has:
            raise ArrangeError(f"{src.name} has no hidden flag in the registry")
        return fields

    return _rewrite(out, edit)
