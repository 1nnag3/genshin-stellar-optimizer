"""The search-pruning helpers."""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/'src'),str(Path(__file__).resolve().parents[1]/'scripts')]
from search_pruning import Plateau,frontier,upgrades,within
from gdu.characters import char_gold


def opts(name):
    if name=='Qiqi':
        return [('Qiqi',2,False)]
    if name=='Yae':
        return [(name,c,s) for c in (1,2) for s in (False,True)]
    return [(name,c,s) for c in range(7) for s in (False,True)]


def test_within_keeps_close_rows_and_each_group_best():
    rows = [(100,'a1'),(80,'a2'),(60,'b1'),(50,'b2'),(40,'c1')]
    kept = [r[1] for r in within(rows,.7,groups=lambda x:x[0])]
    assert kept==['a1','a2','b1','c1']


def test_upgrades_add_exactly_one_gold_and_never_downgrade():
    m = (('Odette',0,False),('Qiqi',2,False),('Sandrone',0,False),('Yae',1,False))
    ups = upgrades(m,opts,lambda x:char_gold(*x))
    base = sum(char_gold(*x) for x in m)
    assert ups and all(sum(char_gold(*x) for x in u)==base+1 for u in ups)
    assert (('Odette',1,False),('Qiqi',2,False),('Sandrone',0,False),('Yae',1,False)) in ups
    assert all(dict((n,c) for n,c,_ in u)['Sandrone']>=0 for u in ups)


def test_frontier_merges_upgrades_and_new_teams():
    m = (('Odette',0,False),('Qiqi',2,False),('Sandrone',0,False),('Yae',1,False))
    new = [(('Mitya',0,False),('Qiqi',2,False),('Sandrone',0,False),('Yae',1,False))]
    f = frontier([m],new,opts,lambda x:char_gold(*x))
    assert tuple(new[0]) in f and len(f)==len(set(f))


def test_plateau_stops_after_patience():
    p = Plateau(patience=3,min_gain=.01)
    p.record('k',100)
    for v in (100.5,100.2,99):
        p.record('k',v)
    assert p.done('k')
    p.record('k',102)
    assert not p.done('k')
