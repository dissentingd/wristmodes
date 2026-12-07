"""Device report: describes the model, leaks no unit id."""
import json

import pytest

from wristmodes import report


def test_report_contents(watch):
    rep = report.build(watch)
    assert rep["model"]["part_number"] == "006-B4222-00"
    assert rep["app"]["device_file"] == "descent-mk3i-43mm"
    assert rep["out_bin"]["reencodes_byte_for_byte"]
    assert rep["out_bin"]["kinds"]["glance"]["count"] == 6
    assert rep["settings_fit"]["field_104"][0] == 0
    assert {s["name"] for s in rep["sports"] if s["dive"]} == {"Single-Gas", "Apnea"}
    assert rep["setting_labels"]["2.104"] == "Controls menu order"
    text = report.to_markdown(rep)
    assert "123456789" not in text and "75BCD15" not in text.upper()
    json.loads(text.split("```json\n")[1].split("\n```")[0])


def test_check_private_refuses_unit_id():
    with pytest.raises(RuntimeError):
        report.check_private("serial 123456789", "123456789")
    with pytest.raises(RuntimeError):
        report.check_private("usb 0000075bcd15", "123456789")
    report.check_private("nothing here", "123456789")
