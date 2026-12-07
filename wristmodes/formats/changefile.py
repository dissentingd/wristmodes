"""Build a settings-change FIT file for GARMIN/NewFiles/<uuid>.FIT.

Port of garminctl's BuildChangeFile (MIT, internal/containers/settings/fit.go and
internal/ship/fit/builder.go): big-endian records, profile 21.217,
  file_id (0):      type 41, manufacturer 1, product 65534, time_created, serial, number 1
  file_creator (49): hardware_version 0, software_version
  one message 217 per change: 0 mesg_num, 1 message_index, 2 field_num,
                               3 array index, 4 value (uint32), 253 timestamp
The watch applies the file after the USB session ends and removes it from NewFiles.
"""
from __future__ import annotations

import datetime as dt
import struct
from dataclasses import dataclass

FIT_EPOCH = dt.datetime(1989, 12, 31, tzinfo=dt.timezone.utc)
FILE_TYPE_SETTINGS_CHANGE = 41
MESG_SETTINGS_CHANGE = 217

# FIT base types: (type byte, struct code, invalid value)
ENUM, UINT8, UINT16, UINT32, UINT32Z = (0x00, "B", 0xFF), (0x02, "B", 0xFF), \
    (0x84, "H", 0xFFFF), (0x86, "I", 0xFFFFFFFF), (0x8C, "I", 0)

_CRC_TABLE = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
              0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400]


def crc16(data: bytes, crc: int = 0) -> int:
    for byte in data:
        tmp = _CRC_TABLE[crc & 0xF]; crc = (crc >> 4) & 0x0FFF; crc ^= tmp ^ _CRC_TABLE[byte & 0xF]
        tmp = _CRC_TABLE[crc & 0xF]; crc = (crc >> 4) & 0x0FFF; crc ^= tmp ^ _CRC_TABLE[(byte >> 4) & 0xF]
    return crc


def fit_timestamp(now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    return max(0, min(int((now - FIT_EPOCH).total_seconds()), 0xFFFFFFFF))


@dataclass(frozen=True)
class Change:
    mesg_num: int          # e.g. 2 = device_settings
    field_num: int         # e.g. 104 = controls menu
    value: int             # raw (unscaled) value
    array_index: int | None = None
    message_index: int = 0


class _Builder:
    """Local message slot 0, big-endian; a new definition whenever the layout changes."""

    def __init__(self) -> None:
        self.records = bytearray()
        self._sig = None

    def write(self, global_num: int, fields: list[tuple[int, tuple]], values: dict[int, int]) -> None:
        sig = (global_num, tuple((n, t[0]) for n, t in fields))
        if sig != self._sig:
            self.records += bytes([0x40, 0, 1]) + struct.pack(">HB", global_num, len(fields))
            for num, (tbyte, code, _) in fields:
                self.records += bytes([num, struct.calcsize(code), tbyte])
            self._sig = sig
        self.records += b"\x00"
        for num, (_, code, invalid) in fields:
            v = values.get(num, invalid)
            self.records += struct.pack(">" + code, v)

    def bytes(self, profile: int = 21217) -> bytes:
        header = struct.pack("<BBHI4s", 14, 0x10, profile, len(self.records), b".FIT")
        header += struct.pack("<H", crc16(header))
        body = header + bytes(self.records)
        return body + struct.pack("<H", crc16(body))


def build(changes: list[Change], unit_id: int, sw_version: int,
          now: dt.datetime | None = None) -> bytes:
    if not changes:
        raise ValueError("no changes")
    ts = fit_timestamp(now)
    b = _Builder()
    b.write(0, [(0, ENUM), (1, UINT16), (2, UINT16), (4, UINT32), (3, UINT32Z), (5, UINT16)],
            {0: FILE_TYPE_SETTINGS_CHANGE, 1: 1, 2: 65534, 4: ts, 3: unit_id & 0xFFFFFFFF, 5: 1})
    b.write(49, [(1, UINT8), (0, UINT16)], {1: 0, 0: sw_version})
    simple = [(253, UINT32), (4, UINT32), (0, UINT16), (2, UINT8)]
    indexed = [(253, UINT32), (4, UINT32), (0, UINT16), (1, UINT16), (2, UINT8), (3, UINT8)]
    for c in changes:
        if not (-2**31 <= c.value <= 0xFFFFFFFF):
            raise ValueError(f"value {c.value} does not fit")
        if c.array_index is not None and not 0 <= c.array_index <= 0xFE:
            raise ValueError("array index out of range")
        vals = {253: ts, 4: c.value & 0xFFFFFFFF, 0: c.mesg_num, 2: c.field_num}
        if c.array_index is not None or c.message_index > 0:
            vals[1] = c.message_index
            vals[3] = c.array_index or 0
            b.write(MESG_SETTINGS_CHANGE, indexed, vals)
        else:
            b.write(MESG_SETTINGS_CHANGE, simple, vals)
    return b.bytes()
