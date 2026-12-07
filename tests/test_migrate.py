"""migrate copies an old checkout's data into the data folder, without touching it."""
import json
import os
import shutil

import synthetic
from wristmodes import journal, migrate, model, modes


def test_migrate_old_layout(home, tmp_path_factory):
    old = tmp_path_factory.mktemp("old")
    # Build a snapshot the new way, then lay it out the old way (snapshots/<name>).
    name = synthetic.make_snapshot(home)
    src = model.snapshot_path(name)
    shutil.copytree(src, old / "snapshots" / name)
    (old / "snapshots" / name / "snapshot.json").unlink()
    shutil.rmtree(home / "devices")
    (old / "snapshots" / "journal.jsonl").write_text(
        json.dumps({"time": 1.0, "snapshot": name, "before": {}, "after": {"glances": ["Steps"]},
                    "files": []}) + "\n", encoding="utf-8")
    (old / "profiles").mkdir()
    (old / "profiles" / "Weekend.yaml").write_text("name: Weekend\nglances: [Steps]\n", encoding="utf-8")
    before = sorted(str(p) for p in old.rglob("*"))

    done = migrate.migrate(old)
    assert any("snapshot" in d for d in done) and any("journal" in d for d in done)
    assert model.list_snapshots() == [name]
    assert model.device_of(name) == str(synthetic.UNIT_ID)
    assert model.read_meta(model.snapshot_path(name))["taken_at"] == \
        os.stat(old / "snapshots" / name).st_ctime
    assert journal.entries()[0]["after"]["glances"] == ["Steps"]
    assert modes.load("Weekend")["glances"] == ["Steps"]
    assert sorted(str(p) for p in old.rglob("*")) == before      # nothing moved or deleted
    assert migrate.migrate(old) == []                             # second run: nothing to do
