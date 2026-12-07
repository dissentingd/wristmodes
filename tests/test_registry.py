"""IN.BIN builder on a synthetic OUT.BIN."""
import pytest

import synthetic
from wristmodes.formats import outbin, registry


def shown(data: bytes, kind: str) -> list[str]:
    return [e.name for e in outbin.by_kind(outbin.parse(data))[kind] if not e.hidden]


def test_identity_reencode():
    data = synthetic.out_bin()
    assert registry.encode(registry.parse(data)) == data
    assert len(registry.entries(data)) == len(synthetic.ENTRIES)


def test_no_change_is_identity():
    data = synthetic.out_bin()
    assert registry.arrange(data, "glance", shown(data, "glance")) == data


def test_arrange_order_and_visibility():
    data = synthetic.out_bin()
    x = registry.arrange(data, "glance", ["Stress", "Weather"])
    assert shown(x, "glance") == ["Stress", "Weather"]
    assert shown(x, "app") == shown(data, "app")              # other kind untouched
    assert len(registry.entries(x)) == len(synthetic.ENTRIES)


def test_protected_unknown_and_duplicates():
    data = synthetic.out_bin()
    with pytest.raises(registry.ArrangeError, match="protected"):
        registry.arrange(data, "app", ["Walk"], protect={"Single-Gas"})
    with pytest.raises(registry.ArrangeError, match="not a glance"):
        registry.arrange(data, "glance", ["No Such Glance"])
    with pytest.raises(registry.ArrangeError, match="twice"):
        registry.arrange(data, "glance", ["Weather", "Weather"])
