"""Read Settings.fit and Sports/*.fit with Garmin's FIT SDK."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from garmin_fit_sdk import Decoder, Stream

DIVE_SUBSPORTS = {"single_gas_diving", "multi_gas_diving", "gauge_diving",
                  "apnea_diving", "apnea_hunting", "ccr_diving", "obsolete"}


def decode(path: Path) -> dict:
    messages, errors = Decoder(Stream.from_file(str(path))).read()
    if errors:
        raise ValueError(f"{path.name}: {errors}")
    return messages


@dataclass
class SportProfile:
    file: str
    name: str
    sport: str
    sub_sport: str
    is_dive: bool


def sport_profile(path: Path) -> SportProfile:
    m = decode(path)
    s = (m.get("sport_mesgs") or [{}])[0]
    sport = str(s.get("sport", "?"))
    sub = str(s.get("sub_sport", "?"))
    # By sport type, not by name (names depend on the model and the watch's language).
    is_dive = sport == "diving" or "diving" in sub or "apnea" in sport or "apnea" in sub
    return SportProfile(file=path.name, name=s.get("name") or path.stem, sport=sport,
                        sub_sport=sub, is_dive=is_dive)


def sport_profiles(sports_dir: Path) -> list[SportProfile]:
    return [sport_profile(p) for p in sorted(sports_dir.glob("*.fit"))]


def device_settings(settings_fit: Path) -> dict:
    m = decode(settings_fit)
    ds = (m.get("device_settings_mesgs") or [{}])[0]
    return {"fields": ds, "raw_104": ds.get(104)}
