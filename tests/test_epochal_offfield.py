"""Epochal Advent (the 7.3 set) works off field by default since 2026-11-12; on_field_only stays as a switch."""
import copy

from gdu.artifacts import set_effects
from gdu.data import artifacts
from gdu.rotation import Member, simulate


def _odette_off_field_cr(on_field_only):
    sets = artifacts()["sets"]
    saved = copy.deepcopy(sets["Starspark"])
    try:
        sets["Starspark"]["piece4"]["on_field_only"] = on_field_only
        tl = simulate([Member("Sandrone", 2, True), Member("Odette", 2), Member("Yae", 1), Member("Vody", 2, True)])
        i = tl.names.index("Odette")
        a = tl.arrays
        off = (a["owner"] == i) & (a["onfield"] == 0.0)
        assert off.any()
        return set_effects(tl, i, "Odette", "Starspark")["cr"][off].max()
    finally:
        sets["Starspark"] = saved


def test_default_is_off_field():
    assert artifacts()["sets"]["Starspark"]["piece4"]["on_field_only"] is False


def test_off_field_holder_gets_crit_rate():
    assert _odette_off_field_cr(False) > 0.0


def test_on_field_only_switch_still_works():
    assert _odette_off_field_cr(True) == 0.0
