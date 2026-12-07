"""Device registry and capability gating: a verified model vs an unknown one."""
import pytest

from wristmodes import apply, devices, model, paths, transport


def test_parse_device_xml():
    xml = ("<Device><Model><PartNumber>006-B1234-00</PartNumber><SoftwareVersion>1205"
           "</SoftwareVersion><Description>Some Watch</Description></Model><Id>42</Id></Device>")
    d = devices.parse_device_xml(xml)
    assert (d.unit_id, d.part_number, d.description, d.firmware, d.sw_version) == \
        ("42", "006-B1234-00", "Some Watch", "12.05", 1205)


def test_unknown_part_number_uses_default():
    p = devices.profile_for(devices.DeviceInfo("1", "006-X0000-00", "Mystery 9", "1.00", 100))
    assert not p.known and p.name == "Mystery 9"
    assert p.status("glances") == "experimental" and p.status("controls") == "unsupported"
    assert devices.controls_map(p) == {}


def test_every_device_file_is_valid():
    for f in (paths.KNOWLEDGE / "devices").glob("*.yaml"):
        d = devices._load_yaml(f)
        for cap, v in (d.get("capabilities") or {}).items():
            assert cap in devices.CAPABILITIES and v["status"] in devices.STATUSES, f.name


def test_verified_model(watch):
    s = model.load(watch)
    assert s.device_profile["key"] == "descent-mk3i-43mm" and s.device_profile["known"]
    assert s.controls[0]["name"] == "Power off"


def test_unknown_model_setup(unknown_watch):
    s = model.load(unknown_watch)
    assert s.device_profile["key"] == "_default" and not s.device_profile["known"]
    assert s.device_profile["name"] == "Mystery 9"
    assert s.controls == []                         # no controls map: not shown
    assert s.dive_computer                          # detected from the activity profiles
    assert {a.name for a in s.activities_apps if a.dive} == {"Single-Gas", "Apnea"}


def test_unknown_model_gating(unknown_watch, monkeypatch):
    s = model.load(unknown_watch)
    glances = [g.name for g in s.glances if g.shown][::-1]
    plan = apply.preview({"glances": glances, "controls": ["Power off"]}, unknown_watch)
    assert list(plan.experimental) == ["glances"] and list(plan.blocked) == ["controls"]
    assert plan.in_bin and not plan.change_file

    sent = []
    monkeypatch.setattr(transport, "read_watch", lambda label="sync": (unknown_watch, []))
    monkeypatch.setattr(transport, "push_in_bin", lambda data: sent.append("in_bin"))
    monkeypatch.setattr(transport, "push_newfile", lambda data, name: sent.append("newfile"))
    monkeypatch.setattr(transport, "eject", lambda unit=None: sent.append("eject"))
    with pytest.raises(apply.NeedsOptIn):
        apply.sync({"glances": glances})
    assert sent == []                               # nothing sent without the opt-in
    apply.sync({"glances": glances}, experimental=True)
    assert sent == ["in_bin", "eject"]


def test_dive_items_protected(unknown_watch):
    s = model.load(unknown_watch)
    favs = [a.name for a in s.activities_apps if a.shown and not a.dive]
    with pytest.raises(ValueError, match="protected"):
        apply.preview({"activities_and_apps": favs}, unknown_watch)
    assert apply.preview({"activities_and_apps": favs}, unknown_watch, allow_dive_removal=True).in_bin


def test_two_watches_kept_apart(home):
    import synthetic
    a = synthetic.make_snapshot(home, "2026-01-01-000000-a")
    b = synthetic.make_snapshot(home, "2026-01-02-000000-b", unit_id=2)
    assert model.device_of(a) == "123456789" and model.device_of(b) == "2"
    assert model.current_device() in {"123456789", "2"}
    assert model.list_snapshots("2") == [b] and model.list_snapshots("123456789") == [a]
