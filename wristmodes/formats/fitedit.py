"""Change one field's values inside an existing FIT file, keeping every other byte.

Used to build a restore file from the watch's own Settings.fit: walk the records, find
the data record of a global message (e.g. 2 = device_settings), overwrite one field in
place (same size), and recompute the file CRC. Nothing is inserted or removed, so the
result is the watch's file with only those bytes changed.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .changefile import crc16

# base type byte -> (struct code, size, invalid value)
BASE = {0x00: ("B", 1, 0xFF), 0x01: ("b", 1, 0x7F), 0x02: ("B", 1, 0xFF),
        0x83: ("h", 2, 0x7FFF), 0x84: ("H", 2, 0xFFFF), 0x85: ("i", 4, 0x7FFFFFFF),
        0x86: ("I", 4, 0xFFFFFFFF), 0x0A: ("B", 1, 0x00), 0x8B: ("H", 2, 0x0000),
        0x8C: ("I", 4, 0x00000000), 0x0D: ("B", 1, 0xFF)}


@dataclass
class FieldSpot:
    offset: int        # where the field's bytes start in the file
    size: int          # bytes
    base: int          # FIT base type byte
    big_endian: bool


class FitEditError(ValueError):
    pass


def find_field(data: bytes, global_num: int, field_num: int, occurrence: int = 0) -> FieldSpot:
    """Where field `field_num` of the `occurrence`-th data record of message `global_num` is."""
    header_size = data[0]
    data_size = struct.unpack_from("<I", data, 4)[0]
    end = header_size + data_size
    if data[8:12] != b".FIT" or end + 2 != len(data):
        raise FitEditError("not a single FIT file")
    defs: dict[int, tuple] = {}
    i, seen = header_size, 0
    while i < end:
        h = data[i]
        i += 1
        if h & 0x80:                                   # compressed-timestamp data record
            local, is_def, has_dev = (h >> 5) & 0x03, False, False
        else:
            local, is_def, has_dev = h & 0x0F, bool(h & 0x40), bool(h & 0x20)
        if is_def:
            arch = data[i + 1]
            gnum = struct.unpack_from(">H" if arch else "<H", data, i + 2)[0]
            n = data[i + 4]
            fields = [(data[i + 5 + 3 * k], data[i + 6 + 3 * k], data[i + 7 + 3 * k]) for k in range(n)]
            i += 5 + 3 * n
            dev_size = 0
            if has_dev:
                nd = data[i]
                dev_size = sum(data[i + 2 + 3 * k] for k in range(nd))
                i += 1 + 3 * nd
            defs[local] = (gnum, bool(arch), fields, dev_size)
            continue
        if local not in defs:
            raise FitEditError(f"data record for undefined local message {local} at {i - 1}")
        gnum, big, fields, dev_size = defs[local]
        start = i
        if gnum == global_num:
            if seen == occurrence:
                pos = start
                for num, size, base in fields:
                    if num == field_num:
                        return FieldSpot(pos, size, base, big)
                    pos += size
                raise FitEditError(f"message {global_num} has no field {field_num}")
            seen += 1
        i = start + sum(size for _, size, _ in fields) + dev_size
    raise FitEditError(f"no data record {occurrence} of message {global_num}")


def set_array(data: bytes, global_num: int, field_num: int, values: list[int]) -> bytes:
    """A copy of `data` with the field's elements set to `values`, padded with the type's
    invalid value. The field keeps its size; the file CRC is recomputed."""
    spot = find_field(data, global_num, field_num)
    code, width, invalid = BASE.get(spot.base, (None, None, None))
    if code is None:
        raise FitEditError(f"field {field_num} has unsupported base type {spot.base:#x}")
    count = spot.size // width
    if len(values) > count:
        raise FitEditError(f"{len(values)} values don't fit in field {field_num} ({count} slots)")
    padded = list(values) + [invalid] * (count - len(values))
    packed = struct.pack((">" if spot.big_endian else "<") + code * count, *padded)
    out = bytearray(data)
    out[spot.offset:spot.offset + spot.size] = packed
    body_end = len(out) - 2
    struct.pack_into("<H", out, body_end, crc16(bytes(out[:body_end])))
    return bytes(out)
