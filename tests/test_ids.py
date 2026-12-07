"""Saved ids let a mode follow entries whose display name changed."""
import pytest

from wristmodes import apply, model, modes
from wristmodes.formats import outbin


def test_stable_id_masks_flag_byte():
    a = "00112233445566778899aabbccdd0e0f"
    b = "00112233445566778899aabbccff0e0f"     # differs only in byte 13
    assert outbin.stable_id(a) == outbin.stable_id(b) != a


def test_renamed_entry_resolves_by_id(watch):
    s = model.load(watch)
    shown = [g for g in s.glances if g.shown]
    names = [g.name for g in shown]
    old = "Wetter"                                  # as if saved in another language
    wanted = {"glances": [old] + names[1:][::-1], "_ids": {"glances": {old: shown[0].id}}}
    plan = apply.build(watch, wanted)
    assert plan.after["glances"][0] == names[0]
    with pytest.raises(ValueError, match="not a glance"):   # without the id: refused
        apply.build(watch, {"glances": [old] + names[1:]})


def test_saved_mode_has_ids(watch):
    modes.save(model.load(watch), "Test mode")
    d = modes.load("Test mode")
    assert d["part_number"] == "006-B4222-00"
    assert set(d["item_ids"]["glances"]) == set(d["glances"])
    assert d["item_ids"]["controls"]["Power off"] == 0
    modes.update("Test mode", {"glances": d["glances"][:1]})
    assert list(modes.load("Test mode")["item_ids"]["glances"]) == d["glances"][:1]
