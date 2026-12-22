"""Load the machine-readable data files. Nothing here contains game numbers."""
from __future__ import annotations

import json
import os
import tempfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "unified"
RESULTS = ROOT / "results" / "unified"

CHARACTERS = sorted(path.stem for path in (DATA / "characters").glob("*.json"))
POOL = ["Tsaritsa", "Danica", "Yae", "Odette", "Mitya", "Alyosha"]
HOLDERS = {"Sandrone", "Vesna", "Tsaritsa", "Danica", "Odette", "Mitya", "CMC"}

# Standard elemental talent scaling. Level 13 divided by level 10.
# Checked on Tsaritsa's skill: 212.8% -> 251.2%, 72.0% -> 85.0%, both x1.1805.
LV13_OVER_LV10 = 2.125 / 1.8
# Standard talent damage scaling by level (index = level). Data multipliers are level-10 values; another level scales them
# by TALENT_SCALE[level] / TALENT_SCALE[10]. Talent-scaled buffs and heals stay at level 10 (assumption).
TALENT_SCALE = (None, 1.0, 1.075, 1.15, 1.25, 1.325, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0, 2.125, 2.25, 2.375)


def talent_ratio(char: dict, group, cons: int, levels=None) -> float:
    """Multiplier versus level 10 for a talent group ('na', 'skill', 'burst'), with C3/C5's +3 levels.

    levels: the account's base talent levels {'na', 'skill', 'burst'}; None means level 10 (generic mode)."""
    c = char.get("constellations", {})
    base = int((levels or {}).get(group, 10)) if group in ("na", "skill", "burst") else 10
    boosted = (cons >= 3 and c.get("c3_target") == group) or (cons >= 5 and c.get("c5_target") == group)
    level = min(15, max(1, base + (3 if boosted else 0)))
    return TALENT_SCALE[level] / TALENT_SCALE[10]


def _load(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def write_text_atomic(path: Path | str, text: str) -> None:
    """Write UTF-8 text via a same-directory temporary file and os.replace so interruptions never leave partial files."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_json_atomic(path: Path | str, payload, **dump_kw) -> None:
    """Serialize payload as JSON and atomically replace path."""
    write_text_atomic(path, json.dumps(payload, **dump_kw))


@lru_cache(maxsize=None)
def character(name: str) -> dict:
    key = name.lower().replace(" ", "_")
    return _load(DATA / "characters" / f"{key}.json")


@lru_cache(maxsize=None)
def has_nightsoul(name: str) -> bool:
    """Whether the character can enter Nightsoul's Blessing, which also lets the party trigger Nightsoul Bursts."""
    return name == "Mavuika" or bool(character(name).get("script", {}).get("nightsoul"))


@lru_cache(maxsize=None)
def scripted_names() -> tuple[str, ...]:
    """Characters played by gdu.kits.scripted: everyone whose file has a "script" block."""
    files = [_load(DATA / "characters" / f"{stem}.json") for stem in CHARACTERS]
    return tuple(c["name"] for c in files if "script" in c)


def scales_with(name: str) -> str:
    """The stat a character's kit wants besides CRIT: atk, hp, def or em. Decides which main stats and rolls a search tries."""
    if name in ("Vody", "Hu Tao", "Yelan", "Zhongli", "Furina"):
        return "hp"
    return character(name).get("gear", {}).get("scales", "atk")


def free_constellation(name: str):
    """The constellation a scripted character comes with at no cost in Generic mode, or None for a limited five-star."""
    return character(name)["script"].get("free_cons") if name in scripted_names() else None


@lru_cache(maxsize=None)
def weapons() -> dict:
    data = _load(DATA / "weapons" / "weapons.json")
    for extra in ("five_stars.json", "four_stars.json", "low_stars.json"):
        data["alternatives"] += _load(DATA / "weapons" / extra)["alternatives"]
    return data


@lru_cache(maxsize=None)
def artifacts() -> dict:
    return _load(DATA / "artifacts" / "artifacts.json")


@lru_cache(maxsize=None)
def mechanics() -> dict:
    return _load(DATA / "mechanics" / "stellar_conduct.json")


@lru_cache(maxsize=None)
def enlightenment() -> dict:
    return _load(DATA / "mechanics" / "enlightenment.json")


@lru_cache(maxsize=None)
def enlightenment_alignments(name: str) -> frozenset[str]:
    """The character's beta Enlightenment alignments after their quest is complete."""
    return frozenset(enlightenment()["alignments"].get(name, ()))


@lru_cache(maxsize=None)
def is_liyue(name: str) -> bool:
    """Whether the named character qualifies for Liyue regional effects."""
    data = enlightenment()
    return name in data["alignments"] or name in data["other_liyue_characters"]


@lru_cache(maxsize=None)
def frames() -> dict:
    return _load(DATA / "mechanics" / "frames.json")


@lru_cache(maxsize=None)
def sources() -> dict:
    return _load(DATA / "sandrone_sources.json")


def talent(char: dict, key: str, cons: int, levels=None) -> float:
    """Talent multiplier at the account's talent level (level 10 when levels is None), plus C3/C5's +3 levels."""
    value = char["talents_lv10"][key]
    group = char.get("talent_group", {}).get(key)
    return value * talent_ratio(char, group, cons, levels)


def frame(*path, default=None):
    """Read a timing value from frames.json, returning the number under 'value'."""
    node = frames()
    for key in path:
        if key not in node:
            return default
        node = node[key]
    return node["value"] if isinstance(node, dict) and "value" in node else node
