"""The one-connection sync plan and the journal overlay (synthetic watch)."""
import pytest
from garmin_fit_sdk import Decoder, Stream

from wristmodes import apply, journal, model, transport


def test_controls_state_rules(monkeypatch):
    before, after = [1, 2, 3], [2, 1, 3]
    monkeypatch.setattr(journal, "entries", lambda *a, **k: [
        {"time": 100.0, "after": {"controls": after}, "before": {"controls": before}}])
    assert journal.controls_state(before, 50.0, False) == (after, "sent")         # taken before send
    assert journal.controls_state(before, 200.0, False) == (after, "applied")     # file lags
    assert journal.controls_state(after, 200.0, False) == (after, "confirmed")
    assert journal.controls_state(before, 200.0, True) == (before, "pending")
    assert journal.controls_state([3, 2, 1], 200.0, False) == ([3, 2, 1], "file")  # changed on watch


def test_build_all_three_lists_together(watch):
    s = model.load(watch)
    glances = [g.name for g in s.glances if g.shown]
    glances[0], glances[1] = glances[1], glances[0]
    controls = [c["name"] for c in s.controls]
    controls[0], controls[1] = controls[1], controls[0]
    plan = apply.build(watch, {"glances": glances, "controls": controls,
                               "activities_and_apps": [a.name for a in s.activities_apps if a.shown]})
    assert plan.in_bin and plan.change_file
    assert set(plan.after) == {"glances", "controls"}          # favorites unchanged
    assert list(plan.experimental) == ["controls"]             # controls: experimental on the Mk3i
    msgs, errors = Decoder(Stream.from_byte_array(bytearray(plan.change_file))).read()
    assert not errors
    recs = msgs["217"]
    assert len(recs) == len(controls)                            # every element written
    assert [r[4] for r in recs] == plan.after["controls"]


def test_no_change_plan_is_empty(watch):
    s = model.load(watch)
    plan = apply.build(watch, {"glances": [g.name for g in s.glances if g.shown],
                               "controls": [c["name"] for c in s.controls]})
    assert plan.empty


def test_controls_add_remove_refused(watch):
    s = model.load(watch)
    with pytest.raises(ValueError, match="re-ordering"):
        apply.build(watch, {"controls": [c["name"] for c in s.controls][:-1]})


def test_sync_records_journal_and_overlay(watch, monkeypatch):
    """A verified list is sent without opt-in, journaled, and shown on the snapshot."""
    sent = []
    monkeypatch.setattr(transport, "read_watch", lambda label="sync": (watch, []))
    monkeypatch.setattr(transport, "push_in_bin", lambda data: sent.append("in_bin"))
    monkeypatch.setattr(transport, "eject", lambda unit=None: sent.append(("eject", unit)))
    s = model.load(watch)
    glances = [g.name for g in s.glances if g.shown][::-1]
    apply.sync({"glances": glances})
    assert sent == ["in_bin", ("eject", "123456789")]
    assert journal.entries()[-1]["after"]["glances"] == glances
    # The journal entry is newer than the snapshot, so the snapshot now shows what was sent.
    assert [g.name for g in model.load(watch).glances if g.shown] == glances


def test_controls_need_opt_in_on_mk3i(watch, monkeypatch):
    monkeypatch.setattr(transport, "read_watch", lambda label="sync": (watch, []))
    s = model.load(watch)
    controls = [c["name"] for c in s.controls]
    controls[0], controls[1] = controls[1], controls[0]
    with pytest.raises(apply.NeedsOptIn):
        apply.sync({"controls": controls})


def test_watch_face_reported_as_not_loaded(watch):
    s = model.load(watch)
    plan = apply.build(watch, {"glances": [g.name for g in s.glances if g.shown],
                               "_watch_face": "Analog"})
    assert any(l.startswith("Watch face: not changed") for l in plan.describe())


def test_watch_face_switch(watch, monkeypatch):
    s = model.load(watch)
    assert [(f.name, f.shown) for f in s.watch_faces] == [("Face A", True), ("Face B", False)]
    plan = apply.build(watch, {"watch_face": ["Face B"]})
    assert "Watch face: switch to Face B" in plan.describe()
    assert not plan.experimental                               # verified on the Mk3i
    from wristmodes.formats import outbin
    faces = outbin.by_kind(outbin.parse(plan.in_bin))["watchface"]
    assert [f.name for f in faces if not f.hidden] == ["Face B"]
    with pytest.raises(ValueError, match="exactly one"):
        apply.build(watch, {"watch_face": ["Face A", "Face B"]})


def test_mode_watch_face(watch):
    from wristmodes import modes
    modes.save(model.load(watch), "With face")
    assert modes.load("With face")["watch_face"] == "Face A"
    assert apply.wanted_from_mode("With face")["watch_face"] == ["Face A"]
