import datetime as dt

from garmin_fit_sdk import Decoder, Stream

from wristmodes.formats import changefile


def decode(data: bytes) -> dict:
    chk = Decoder(Stream.from_byte_array(bytearray(data)))
    assert chk.is_fit() and chk.check_integrity()      # header + file CRC valid
    msgs, errors = Decoder(Stream.from_byte_array(bytearray(data))).read()
    assert not errors
    return msgs


def test_controls_swap_file():
    now = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.timezone.utc)
    data = changefile.build([changefile.Change(2, 104, 50, array_index=6),
                             changefile.Change(2, 104, 52, array_index=7)],
                            unit_id=123456789, sw_version=2804, now=now)
    m = decode(data)
    fid = m["file_id_mesgs"][0]
    assert fid["serial_number"] == 123456789 and fid["product"] == 65534 and fid["number"] == 1
    assert m["file_creator_mesgs"][0]["software_version"] == 2804
    ch = m["217"]
    assert [(c[0], c[1], c[2], c[3], c[4]) for c in ch] == [(2, 0, 104, 6, 50), (2, 0, 104, 7, 52)]
    assert ch[0][253] == changefile.fit_timestamp(now)


def test_crc_known_vector():
    # FIT CRC-16 of b"123456789" (ARC/IBM variant used by FIT) is 0xBB3D.
    assert changefile.crc16(b"123456789") == 0xBB3D
