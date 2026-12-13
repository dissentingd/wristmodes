"""Settings restore file: the watch's whole backup, only the live Settings.fit's controls change."""
import io
import json
import zipfile

import pytest

from wristmodes import journal, model, restore_cmd, transport
from wristmodes.formats import fitedit, restore
from wristmodes.formats.changefile import fit_timestamp

MODULES = {"7/0.bin": b"seven", "2/Settings.fit": b"old copy", "5/WalkingMow.fit": b"mow",
           "8/0.bin": b"\x01widgets", "8/1.bin": b"\x01apps", "15/0.bin": b"power"}


def add_backup(watch, made: int | None = None) -> dict:
    """Give the synthetic snapshot a nightly backup like the watch's (several modules)."""
    folder = model.snapshot_path(watch) / "Backup" / "Backups"
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"manifest_version": 1, "uuid": "watch-made", "file_type": "primary",
                "creation_time": fit_timestamp() - 3600 if made is None else made,
                "creator": {"serial": 1, "device": "006-B4222-00"},
                "compatible_devices": ["006-B4222-00"], "encryption": "none",
                "contents": [{"module": m, "version": 1, "description": str(m)} for m in (7, 2, 5, 8, 15)]}
    with zipfile.ZipFile(folder / restore.RESTORE_NAME, "w") as z:
        for name, data in MODULES.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest))
    return manifest


def test_fitedit_same_values_identical(watch):
    live = (model.snapshot_path(watch) / "Settings" / "Settings.fit").read_bytes()
    ids = [c["id"] for c in model.load(watch).controls]
    assert fitedit.set_array(live, 2, 104, ids) == live


def test_full_set_only_module_2_replaced(watch):
    own = add_backup(watch)
    snap = model.snapshot_path(watch)
    live = (snap / "Settings" / "Settings.fit").read_bytes()
    data, changed = restore.build(snap, None)
    manifest, entries = restore.read(data)
    assert changed == [] and entries["2/Settings.fit"] == live
    assert {n: d for n, d in entries.items() if n != "2/Settings.fit"} == \
        {n: d for n, d in MODULES.items() if n != "2/Settings.fit"}
    assert manifest["contents"] == own["contents"] and manifest["uuid"] != own["uuid"]
    assert manifest["creator"] == own["creator"]
    ids = [c["id"] for c in model.load(watch).controls][::-1]
    data, changed = restore.build(snap, ids)
    assert changed == ["device_settings_mesgs[0].104"]


def test_no_backup_refused(watch):
    with pytest.raises(restore.RestoreCheckError, match="nothing to build"):
        restore.build(model.snapshot_path(watch), None)


def test_backup_older_than_last_load_refused(watch):
    manifest = add_backup(watch)
    made = restore.backup_time(manifest)
    snap = model.snapshot_path(watch)
    restore.build(snap, None, sent_since=made - 60)          # load before the backup: fine
    with pytest.raises(restore.RestoreCheckError, match="older than the last load"):
        restore.build(snap, None, sent_since=made + 60)


def test_unlisted_module_refused(watch):
    add_backup(watch)
    path = model.snapshot_path(watch) / "Backup" / "Backups" / restore.RESTORE_NAME
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("99/0.bin", b"?")
    with pytest.raises(restore.RestoreCheckError, match="doesn't list"):
        restore.build(model.snapshot_path(watch), None)


def test_guard_refuses_other_changes(watch):
    live = (model.snapshot_path(watch) / "Settings" / "Settings.fit").read_bytes()
    other = fitedit.set_array(live, 0, 0, [4])          # file_id.type changed
    with pytest.raises(restore.RestoreCheckError):
        restore.check_only_controls(live, other)


def test_send_noop(watch, monkeypatch):
    add_backup(watch)
    sent = []
    monkeypatch.setattr(transport, "read_watch", lambda label="restore": (watch, []))
    monkeypatch.setattr(transport, "push_file", lambda data, name, folder: sent.append((name, folder, data)))
    monkeypatch.setattr(transport, "eject", lambda unit=None: sent.append("eject"))
    r = restore_cmd.send(None)
    assert r["noop"] and [s[:2] for s in sent[:1]] == [("settings_backup.bak", "Backup\\Restore")]
    assert sent[1] == "eject"
    _, entries = restore.read(sent[0][2])
    assert "5/WalkingMow.fit" in entries
    assert (model.snapshot_path(watch) / "Restore.sent" / "settings_backup.bak").exists()


def test_send_refuses_after_a_later_load(watch, monkeypatch):
    add_backup(watch)
    journal.record(watch, {}, {"glances": ["Steps"]}, ["Apps\\IN.BIN"])   # sent "now", after the backup
    monkeypatch.setattr(transport, "read_watch", lambda label="restore": (watch, []))
    monkeypatch.setattr(transport, "push_file", lambda *a: pytest.fail("must not send"))
    with pytest.raises(restore.RestoreCheckError):
        restore_cmd.send(None)


# ---- freshness ----

def test_fresh_backup_rules():
    made = 1_800_000_000.0
    restore.check_fresh(made, taken_at=made + 600, sent_since=made - 60, edits_since=made - 60)
    with pytest.raises(restore.RestoreCheckError, match="Back Up Now"):
        restore.check_fresh(made, taken_at=made + restore.MAX_AGE + 60)
    with pytest.raises(restore.RestoreCheckError, match="changed on the watch"):
        restore.check_fresh(made, edits_since=made + 60)


# ---- --finish: Connect IQ settings put back ----

def _ciq_snapshot(home, name, set_files: dict[str, bytes], installed=("GCAAAA01", "GCBBBB02", "GCCCCC03")):
    import synthetic
    snap = synthetic.make_snapshot(home, name)
    path = model.snapshot_path(snap)
    items = b"".join(synthetic._field(3, synthetic._field(1, synthetic.entry_id(f)) + synthetic._field(2, 3)
                                      + synthetic._field(3, f.encode()) + synthetic._field(4, 0)
                                      + synthetic._field(6, f.encode()))
                     for f in installed)
    (path / "Apps" / "OUT.BIN").write_bytes(synthetic._field(1, 1) + synthetic._field(3, synthetic._field(2, items)))
    (path / "Apps" / "SETTINGS").mkdir()
    for n, d in set_files.items():
        (path / "Apps" / "SETTINGS" / n).write_bytes(d)
    return snap, path


def test_outbin_reads_program_file(home):
    _, path = _ciq_snapshot(home, "2026-01-01-000000-a", {})
    from wristmodes.formats import outbin
    assert [e.file for e in outbin.parse((path / "Apps" / "OUT.BIN").read_bytes())] == ["GCAAAA01", "GCBBBB02", "GCCCCC03"]


def test_settings_to_put_back(home):
    _, before = _ciq_snapshot(home, "2026-01-01-000000-a",
                              {"GCAAAA01.SET": b"a", "GCBBBB02.SET": b"b", "GCCCCC03.SET": b"c", "GCDDDD04.SET": b"d"})
    _, after = _ciq_snapshot(home, "2026-01-01-000100-b", {"GCAAAA01.SET": b"a", "GCBBBB02.SET": b"reset"})
    # unchanged A skipped; B rewritten; C deleted; D's app is no longer installed
    assert restore_cmd.app_settings_to_put_back(before, after) == [("GCBBBB02.SET", "changed"), ("GCCCCC03.SET", "missing")]


def test_finish_puts_back(home, monkeypatch):
    before_snap, before = _ciq_snapshot(home, "2026-01-01-000000-a", {"GCBBBB02.SET": b"b", "GCCCCC03.SET": b"c"})
    journal.record(before_snap, {}, {}, [restore_cmd.RESTORE_FILE])
    after_snap, after = _ciq_snapshot(home, "2026-01-01-000100-b", {"GCBBBB02.SET": b"reset"})
    calls = []
    monkeypatch.setattr(transport, "read_watch", lambda label="finish": (after_snap, []))
    monkeypatch.setattr(transport, "take_file", lambda rel, dest: calls.append(("take", rel)))
    monkeypatch.setattr(transport, "push_file", lambda data, name, folder: calls.append(("push", name, folder, data)))
    monkeypatch.setattr(transport, "eject", lambda unit=None: calls.append("eject"))
    r = restore_cmd.finish()
    assert calls == [("take", r"Apps\SETTINGS\GCBBBB02.SET"), ("push", "GCBBBB02.SET", r"Apps\SETTINGS", b"b"),
                     ("push", "GCCCCC03.SET", r"Apps\SETTINGS", b"c"), "eject"]
    assert r["restore_snapshot"] == before_snap and len(r["put_back"]) == 2


def test_finish_refuses_while_restore_waiting(home, monkeypatch):
    before_snap, _ = _ciq_snapshot(home, "2026-01-01-000000-a", {})
    journal.record(before_snap, {}, {}, [restore_cmd.RESTORE_FILE])
    after_snap, after = _ciq_snapshot(home, "2026-01-01-000100-b", {})
    (after / "Backup" / "Restore").mkdir(parents=True)
    (after / "Backup" / "Restore" / restore.RESTORE_NAME).write_bytes(b"x")
    monkeypatch.setattr(transport, "read_watch", lambda label="finish": (after_snap, []))
    monkeypatch.setattr(transport, "push_file", lambda *a: pytest.fail("must not send"))
    with pytest.raises(restore.RestoreCheckError, match="still waiting"):
        restore_cmd.finish()


def test_put_back_settings_dont_count_as_a_load(watch):
    journal.record(watch, {}, {}, [restore_cmd.RESTORE_FILE])
    first = restore_cmd.last_sent(model.device_of(watch))
    journal.record(watch, {}, {}, [r"Apps\SETTINGS\GCAAAA01.SET (missing)"])
    assert restore_cmd.last_sent(model.device_of(watch)) == first


def test_send_refused_on_unverified_model(unknown_watch, monkeypatch):
    add_backup(unknown_watch)
    monkeypatch.setattr(transport, "read_watch", lambda label="restore": (unknown_watch, []))
    monkeypatch.setattr(transport, "push_file", lambda *a: pytest.fail("must not send"))
    with pytest.raises(restore.RestoreCheckError, match="isn't verified"):
        restore_cmd.send(None)
