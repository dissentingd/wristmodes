"""Which watch a snapshot came from (GarminDevice.xml)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class DeviceInfo:
    unit_id: str          # private: the watch's serial / unit id. Never publish it.
    part_number: str      # stable per model, e.g. 006-B4222-00 (Descent Mk3i 43mm)
    description: str      # model name as the watch reports it
    firmware: str         # "28.04"
    sw_version: int       # 2804

    def to_dict(self) -> dict:
        return asdict(self)


def parse_device_xml(xml: str) -> DeviceInfo:
    model = re.search(r"<Model>(.*?)</Model>", xml, re.S)
    m = model.group(1) if model else xml
    part = re.search(r"<PartNumber>(.*?)</PartNumber>", m)
    desc = re.search(r"<Description>(.*?)</Description>", m)
    sw = re.search(r"<SoftwareVersion>(\d+)</SoftwareVersion>", m)
    uid = re.search(r"</Model>\s*<Id>(\d+)</Id>", xml) or re.search(r"<Id>(\d+)</Id>", xml)
    v = sw.group(1) if sw else ""
    return DeviceInfo(
        unit_id=uid.group(1) if uid else "",
        part_number=part.group(1) if part else "",
        description=desc.group(1) if desc else "Garmin watch",
        firmware=f"{v[:-2]}.{v[-2:]}" if len(v) > 2 else (v or "?"),
        sw_version=int(v) if v else 0)


def read_device(folder: Path) -> DeviceInfo:
    return parse_device_xml((folder / "GarminDevice.xml").read_text(encoding="utf-8", errors="replace"))


# ---- What the app knows about each model (knowledge/devices/*.yaml) ----

STATUSES = ("verified", "experimental", "unsupported")
CAPABILITIES = ("read", "glances", "activities_and_apps", "controls", "controls_restore", "watch_face")


@dataclass
class DeviceProfile:
    key: str                         # file stem, "_default" for unknown models
    name: str
    part_number: str
    known: bool                      # has its own device file
    dive_computer: bool | None       # None: decide from the activity profiles
    buttons: str | None
    capabilities: dict               # capability -> {status, firmware?, note?}
    controls: dict | None            # {hint, field, ids: {id: {name, confidence, connect?}}}

    def status(self, capability: str) -> str:
        return self.capabilities.get(capability, {}).get("status", "unsupported")

    def note(self, capability: str) -> str:
        return self.capabilities.get(capability, {}).get("note", "")

    def summary(self) -> dict:
        return {"key": self.key, "name": self.name, "part_number": self.part_number,
                "known": self.known, "dive_computer": self.dive_computer,
                "capabilities": {c: {"status": self.status(c), "note": self.note(c),
                                     "firmware": self.capabilities.get(c, {}).get("firmware")}
                                 for c in CAPABILITIES}}


def _load_yaml(f: Path) -> dict:
    import yaml
    return yaml.safe_load(f.read_text(encoding="utf-8")) or {}


def _registry() -> dict[str, tuple[str, dict]]:
    """part number -> (file stem, device data)."""
    from . import paths
    out = {}
    for f in sorted((paths.KNOWLEDGE / "devices").glob("*.yaml")):
        if f.stem.startswith("_"):
            continue
        d = _load_yaml(f)
        for pn in d.get("part_numbers") or []:
            out[pn] = (f.stem, d)
    return out


def profile_for(info: DeviceInfo) -> DeviceProfile:
    from . import paths
    hit = _registry().get(info.part_number)
    key, d = hit if hit else ("_default", _load_yaml(paths.KNOWLEDGE / "devices" / "_default.yaml"))
    caps = {c: dict(v) if isinstance(v, dict) else {"status": v}
            for c, v in (d.get("capabilities") or {}).items()}
    for c, v in caps.items():
        if v.get("status") not in STATUSES:
            raise ValueError(f"devices/{key}.yaml: {c}: status must be one of {STATUSES}")
    return DeviceProfile(key=key, name=d.get("name") or info.description,
                         part_number=info.part_number, known=bool(hit),
                         dive_computer=d.get("dive_computer"), buttons=d.get("buttons"),
                         capabilities=caps, controls=d.get("controls"))


def buttons_for(profile: DeviceProfile) -> dict:
    from . import paths
    f = paths.KNOWLEDGE / "buttons" / f"{profile.buttons or '_generic'}.yaml"
    return _load_yaml(f)


def controls_map(profile: DeviceProfile) -> dict[int, dict]:
    """Control id -> {name, confidence, connect?}; empty when the model has no map."""
    return {int(k): v for k, v in ((profile.controls or {}).get("ids") or {}).items()}
