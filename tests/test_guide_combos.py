"""Combos of the data-driven on-field characters, checked against the guides named in their files."""
import pytest

from gdu.data import character, scripted_names
from gdu.rotation import Member, carry_plan, simulate


ON_FIELD = [n for n in scripted_names() if character(n)['script'].get('role') in ('carry', 'driver')]


def visits(name, *mates, cons=0):
    """The casts of each visit of the carry, as lists of (ability, seconds since the visit began)."""
    members = sorted([Member(name, cons)] + [Member(m, 6 if character(m)['rarity'] == 4 else 0) for m in mates], key=lambda m: m.name)
    tl = simulate(members, carry_plan(members, name))
    turns = [(start, end) for start, end, who in tl.on_field if who == name and end < tl.fight - 1.]
    return [[(ability, t - start) for who, ability, t in tl.casts if who == name and start - 1e-6 <= t < end] for start, end in turns]


@pytest.mark.parametrize('name', ON_FIELD)
def test_every_on_field_combo_names_its_source(name):
    source = character(name)['combo_source']
    assert source.startswith('https://') and '(read ' in source


@pytest.mark.parametrize('name, mates, order', [
    ('Chasca', ('Bennett', 'Furina', 'Ororon'), ['skill', 'burst']),
    ('Itto', ('Gorou', 'Bennett', 'Zhongli'), ['burst', 'skill']),
    ('Kinich', ('Emilie', 'Bennett', 'Xiangling'), ['skill', 'burst']),
    ('Navia', ('Bennett', 'Xiangling', 'Zhongli'), ['burst', 'skill', 'skill']),
    ('Razor', ('Bennett', 'Xingqiu', 'Fischl'), ['skill', 'burst', 'skill']),
    ('Lyney', ('Bennett', 'Xiangling', 'Zhongli'), ['burst', 'skill']),
    ('Kaveh', ('Nahida', 'Xingqiu', 'Kokomi'), ['skill', 'burst', 'skill']),
])
def test_order_of_casts_follows_the_guide(name, mates, order):
    turns = [[ability for ability, _ in turn] for turn in visits(name, *mates)]
    assert any(turn[:len(order)] == order for turn in turns), turns


def test_lyney_and_chasca_keep_their_burst_for_the_end():
    for name, mates in (('Lyney', ('Bennett', 'Xiangling', 'Zhongli')), ('Chasca', ('Bennett', 'Furina', 'Ororon'))):
        bursts = [t for turn in visits(name, *mates) for ability, t in turn if ability == 'burst']
        assert bursts and min(bursts) > 7.


def test_varka_never_bursts():
    assert not any(ability == 'burst' for turn in visits('Varka', 'Bennett', 'Durin', 'Nicole') for ability, _ in turn)


@pytest.mark.parametrize('cons, full', [(0, False), (4, True)])
def test_varesa_uses_her_full_burst_only_from_c4(cons, full):
    members = sorted([Member('Varesa', cons), Member('Iansan', 6), Member('Chevreuse', 6), Member('Mavuika', 0)], key=lambda m: m.name)
    tl = simulate(members, carry_plan(members, 'Varesa'))
    assert 'Varesa: Burst: volcano kablam' in tl.labels
    assert ('Varesa: Burst: flying kick' in tl.labels) == full
