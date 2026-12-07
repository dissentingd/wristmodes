"""A made-up watch snapshot, built at test time: no real watch data in the repository.

Same file layout as a Descent Mk3i snapshot (GarminDevice.xml, Apps/OUT.BIN, Sports/*.fit,
Settings/Settings.fit), with a fake unit id and invented entry ids.
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from wristmodes.formats.changefile import crc16

UNIT_ID = 123456789
PART_NUMBER = "006-B4222-00"         # Descent Mk3i 43mm: a verified model

# (kind, name, hidden). Kinds: 1 app/activity, 2 glance.
ENTRIES = [
    (2, "Weather", False), (2, "Steps", False), (2, "Heart Rate", False),
    (2, "Stress", True), (2, "Calories", True), (2, "Sunrise & Sunset", True),
    (1, "Walk", False), (1, "Run", False), (1, "Single-Gas", False),
    (1, "Pool Swim", True), (1, "Map", True), (1, "Apnea", True),
    (3, "Face A", False), (3, "Face B", True),
]
# name -> (sport, sub_sport) for activities (FIT enum values)
SPORTS = {"Walk": (11, 0), "Run": (1, 0), "Single-Gas": (53, 53), "Pool Swim": (5, 17),
          "Apnea": (53, 54)}
CONTROLS = [0, 33, 4, 3, 54, 63, 15, 55, 6, 57, 73, 2, 50, 30, 11, 52]   # ids in menu order


def entry_id(name: str, flags: int = 0) -> bytes:
    b = bytearray(hashlib.sha256(name.encode()).digest()[:16])
    b[13] = flags
    return bytes(b)


# ---- protobuf (OUT.BIN) ----

def _varint(v: int) -> bytes:
    out = bytearray()
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)
    return bytes(out)


def _field(num: int, value: int | bytes) -> bytes:
    if isinstance(value, int):
        return _varint(num << 3) + _varint(value)
    return _varint(num << 3 | 2) + _varint(len(value)) + value


def out_bin(entries=ENTRIES) -> bytes:
    items = b"".join(
        _field(3, _field(1, entry_id(n, 2 if hidden else 3)) + _field(2, kind) + _field(3, n.encode())
               + _field(4, int(hidden)) + _field(8, 1000 + i))
        for i, (kind, n, hidden) in enumerate(entries))
    return _field(1, 1) + _field(3, _field(2, items))


# ---- FIT (Sports, Settings) ----

def _fit(records: bytes) -> bytes:
    header = struct.pack("<BBHI4s", 14, 0x10, 21217, len(records), b".FIT")
    header += struct.pack("<H", crc16(header))
    body = header + records
    return body + struct.pack("<H", crc16(body))


def _message(global_num: int, fields: list[tuple[int, int, bytes]]) -> bytes:
    """One definition (little-endian) + one data record. fields: (num, base type, bytes)."""
    d = bytes([0x40, 0, 0]) + struct.pack("<HB", global_num, len(fields))
    for num, base, data in fields:
        d += bytes([num, len(data), base])
    return d + b"\x00" + b"".join(data for _, _, data in fields)


def sport_fit(name: str, sport: int, sub: int) -> bytes:
    text = name.encode() + b"\x00"
    return _fit(_message(0, [(0, 0x00, bytes([2]))])        # file_id: type 2 (settings)
                + _message(12, [(0, 0x00, bytes([sport])), (1, 0x00, bytes([sub])),
                                (3, 0x07, text)]))


def settings_fit(controls=CONTROLS) -> bytes:
    return _fit(_message(0, [(0, 0x00, bytes([2]))])
                + _message(2, [(104, 0x02, bytes(controls))]))


def device_xml(unit_id=UNIT_ID, part=PART_NUMBER, sw=2804, desc="Descent Mk3i 43mm") -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?><Device><Model><PartNumber>{part}</PartNumber>'
            f'<SoftwareVersion>{sw}</SoftwareVersion><Description>{desc}</Description></Model>'
            f'<Id>{unit_id}</Id></Device>')


def make_snapshot(home: Path, name: str = "2026-01-01-000000-test", **xml) -> str:
    """Write a snapshot under <home>/devices/<unit>/snapshots/<name>; returns its name."""
    from wristmodes import model
    unit = xml.get("unit_id", UNIT_ID)
    snap = home / "devices" / str(unit) / "snapshots" / name
    (snap / "Apps").mkdir(parents=True)
    (snap / "Sports").mkdir()
    (snap / "Settings").mkdir()
    (snap / "GarminDevice.xml").write_text(device_xml(**xml), encoding="utf-8")
    (snap / "Apps" / "OUT.BIN").write_bytes(out_bin())
    for n, (sport, sub) in SPORTS.items():
        (snap / "Sports" / f"{n.replace(' ', '_')}.fit").write_bytes(sport_fit(n, sport, sub))
    (snap / "Settings" / "Settings.fit").write_bytes(settings_fit())
    model.write_meta(snap, taken_at=1_700_000_000.0)
    return name
