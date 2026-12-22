"""A hand-made hit table for tests of weapon and artifact passives. Used by test_passives.py and test_five_star_passives.py."""
from types import SimpleNamespace

import numpy as np

from gdu.constants import ATTACK_TYPE, GROUP, PYRO, TALENT


def fake_timeline(times, group='na', element=PYRO, attack='na', names=('Hu Tao',), casts=(), aura=None, active=0, **extra):
    """A minimal timeline with one hit by the first character at each time."""
    n = len(times)
    arrays = {
        't': np.array(times, dtype=float), 'owner': np.zeros(n, dtype=int), 'kind': np.full(n, TALENT),
        'group': np.full(n, GROUP[group]), 'element': np.full(n, element), 'active_owner': np.full(n, active),
        'attack_type': np.full(n, ATTACK_TYPE.get(attack, 0)), 'aura': np.zeros(n) if aura is None else np.array(aura, dtype=float),
    }
    fields = dict(names=list(names), casts=list(casts), triggers={}, mixed=False, ascendant=False, mixed_reactions=[], labels=np.array(['Hu Tao: N1'] * n), arrays=arrays,
                  on_field=[(0., 100., names[0])], particles=[], fight=100., resource_events=[])
    fields.update(extra)
    return SimpleNamespace(**fields)
