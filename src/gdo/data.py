"""Load the machine-readable data files. Nothing here contains game numbers."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RESULTS = ROOT / "results"

CHARACTERS = ["sandrone", "tsaritsa", "danica", "odette", "yae", "mitya", "alyosha"]
POOL = ["Tsaritsa", "Danica", "Yae", "Odette", "Mitya", "Alyosha"]
HOLDERS = {"Sandrone", "Tsaritsa", "Danica", "Odette", "Mitya"}

# Standard elemental talent scaling. Level 13 divided by level 10.
# Checked on Tsaritsa's skill: 212.8% -> 251.2%, 72.0% -> 85.0%, both x1.1805.
LV13_OVER_LV10 = 2.125 / 1.8


def _load(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=None)
def character(name: str) -> dict:
    return _load(DATA / "characters" / f"{name.lower()}.json")


@lru_cache(maxsize=None)
def weapons() -> dict:
    return _load(DATA / "weapons" / "weapons.json")


@lru_cache(maxsize=None)
def artifacts() -> dict:
    return _load(DATA / "artifacts" / "artifacts.json")


@lru_cache(maxsize=None)
def mechanics() -> dict:
    return _load(DATA / "mechanics" / "stellar_conduct.json")


@lru_cache(maxsize=None)
def frames() -> dict:
    return _load(DATA / "mechanics" / "frames.json")


@lru_cache(maxsize=None)
def sources() -> dict:
    return _load(DATA / "sources.json")


def talent(char: dict, key: str, cons: int) -> float:
    """Talent multiplier, raised to level 13 when the constellation unlocks it."""
    value = char["talents_lv10"][key]
    group = char.get("talent_group", {}).get(key)
    c = char.get("constellations", {})
    boosted = (cons >= 3 and c.get("c3_target") == group) or (cons >= 5 and c.get("c5_target") == group)
    return value * LV13_OVER_LV10 if boosted else value


def frame(*path, default=None):
    """Read a timing value from frames.json, returning the number under 'value'."""
    node = frames()
    for key in path:
        if key not in node:
            return default
        node = node[key]
    return node["value"] if isinstance(node, dict) and "value" in node else node
