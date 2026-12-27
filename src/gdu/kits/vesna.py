"""Vesna actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


VALID_VESNA_TOKENS = frozenset(('s1', 's2', 's3', 'n', 'q'))


def validate_vesna_combo(combo, cons: int, *, ts: float = 1.0, require_burst: bool = False) -> None:
    """Validate an explicit Vesna combo sequence against Sword Essence, free casts, order, and 15 s stance.

    All timings reuse Vesna's existing labeled action durations (data/unified/vesna_assumptions.json):
    Stance E 0.5 s, Windborne 1/2/3 0.45/0.65/0.85 s, N1-N3-CA chain 1.9 s, Burst 0.9 s, C6 Transpose 0.65 s.
    """
    if not combo:
        return
    unknown = [tok for tok in combo if tok not in VALID_VESNA_TOKENS]
    if unknown:
        raise ValueError(f'Unknown Vesna combo token(s): {unknown}')
    essence = 2.0
    free = cons >= 1
    maximum = 4 if cons >= 1 else 3
    saw_s1 = False
    saw_s2 = False
    lv3 = 0
    saw_q = False
    stance_ended = False
    elapsed = 0.5 * ts
    for tok in combo:
        if stance_ended:
            raise ValueError('Illegal Vesna action after final Lv.3 Windborne Sword ended stance')
        if tok == 's1':
            if saw_s1 or saw_s2 or lv3 > 0:
                raise ValueError('Vesna Windborne Sword Lv.1 must occur once before Lv.2 and Lv.3')
            if essence < 1.0 - 1e-9:
                raise ValueError('Out of Sword Essence for Windborne Sword Lv.1')
            essence -= 1.0
            saw_s1 = True
            elapsed += 0.45 * ts
        elif tok == 's2':
            if not saw_s1 or saw_s2 or lv3 > 0:
                raise ValueError('Vesna Windborne Sword Lv.2 must occur once after Lv.1 and before Lv.3')
            if essence < 1.0 - 1e-9:
                raise ValueError('Out of Sword Essence for Windborne Sword Lv.2')
            essence -= 1.0
            saw_s2 = True
            elapsed += 0.65 * ts
        elif tok == 's3':
            if not saw_s2:
                raise ValueError('Vesna Windborne Sword Lv.3 requires Lv.1 and Lv.2 first')
            if lv3 >= maximum:
                raise ValueError(f'Vesna combo exceeds max Lv.3 Swords ({maximum}) for C{cons}')
            if free:
                free = False
            else:
                if essence < 1.0 - 1e-9:
                    raise ValueError('Out of Sword Essence for Windborne Sword Lv.3')
                essence -= 1.0
            lv3 += 1
            elapsed += 0.85 * ts
            if lv3 == maximum:
                stance_ended = True
            if cons >= 6 and elapsed + 0.65 * ts <= 15.0 + 1e-8:
                elapsed += 0.65 * ts
        elif tok == 'n':
            elapsed += 1.9 * ts
            essence = min(3.0, essence + 1.0)
        elif tok == 'q':
            if saw_q:
                raise ValueError('Duplicate Burst slot in Vesna combo')
            saw_q = True
            elapsed += 0.9 * ts
            essence = min(3.0, essence + 1.0)
        if elapsed > 15.0 + 1e-8:
            raise ValueError(f'Vesna combo exceeds 15 s stance ({elapsed:.2f} s)')
    if require_burst and not saw_q:
        raise ValueError('Vesna combo has no Burst slot while Burst is scheduled')


def vesna_default_combo(cons: int, *, q_early: bool = True, extra_normals: int = 0, use_q: bool = True) -> Tuple[str, ...]:
    """Translate the legacy Vesna parameters into an equivalent explicit token sequence."""
    essence = 2.0
    free = cons >= 1
    maximum = 4 if cons >= 1 else 3
    elapsed = 0.5
    tokens = ['s1', 's2']
    essence -= 2.0
    elapsed += 0.45 + 0.65
    q_done = False
    if use_q and q_early and elapsed + 0.9 <= 15.0 + 1e-8:
        tokens.append('q')
        elapsed += 0.9
        essence = min(3.0, essence + 1.0)
        q_done = True
    lv3 = 0
    while lv3 < maximum:
        final_sword = lv3 == maximum - 1
        if use_q and not q_early and final_sword and not q_done and elapsed + 0.9 <= 15.0 + 1e-8:
            tokens.append('q')
            elapsed += 0.9
            essence = min(3.0, essence + 1.0)
            q_done = True
        need_n = essence < 1.0 - 1e-9 and not free
        step_s = (1.9 if need_n else 0.0) + 0.85
        if elapsed + step_s > 15.0 + 1e-8:
            break
        if need_n:
            tokens.append('n')
            elapsed += 1.9
            essence = min(3.0, essence + 1.0)
        if final_sword:
            for _ in range(extra_normals):
                if elapsed + 1.9 + 0.85 > 15.0 + 1e-8:
                    break
                tokens.append('n')
                elapsed += 1.9
                essence = min(3.0, essence + 1.0)
        tokens.append('s3')
        if free:
            free = False
        else:
            essence -= 1.0
        elapsed += 0.85
        lv3 += 1
        if cons >= 6 and elapsed + 0.65 <= 15.0 + 1e-8:
            elapsed += 0.65
    return tuple(tokens)


def vesna_combo_variants(cons: int, *, use_q: bool = True, ts: float = 1.0) -> Tuple[Tuple[str, ...], ...]:
    """Generate legal Vesna combo alternatives placing Normal Attack chains and Burst between Swords."""
    maximum = 4 if cons >= 1 else 3
    candidates = []
    # Base sword skeleton: s1, s2, s3 * maximum.
    # Try placing required/optional 'n' chains in different gaps before/between swords,
    # and placing 'q' at different legal slots (after s1, after s2, after first s3, before final s3).
    base_patterns = [
        # Front-loaded N between s1 and s2 (early pinions / earlier Essence cap)
        ('s1', 'n', 's2'),
        # N immediately before s1 (pre-stack pinions and Essence)
        ('n', 's1', 's2'),
        # Standard s1 -> s2 start
        ('s1', 's2'),
    ]
    q_positions = (1, 2, 3, 4, 5) if use_q else ()
    for prefix in base_patterns:
        # Fill remaining s3 swords greedily with 'n' either right before each sword or front-loaded before s3_1.
        for front_n in (0, 1):
            for extra_slot in (None, 0, 1, maximum - 1):
                seq = list(prefix)
                essence = 2.0 - sum(1.0 for x in seq if x in ('s1', 's2'))
                for x in seq:
                    if x == 'n':
                        essence = min(3.0, essence + 1.0)
                free = cons >= 1
                if front_n:
                    seq.append('n')
                    essence = min(3.0, essence + 1.0)
                for idx in range(maximum):
                    if extra_slot == idx:
                        seq.append('n')
                        essence = min(3.0, essence + 1.0)
                    if not free and essence < 1.0 - 1e-9:
                        seq.append('n')
                        essence = min(3.0, essence + 1.0)
                    seq.append('s3')
                    if free:
                        free = False
                    else:
                        essence -= 1.0
                if not use_q:
                    candidates.append(tuple(seq))
                else:
                    for pos in q_positions:
                        if pos <= len(seq):
                            with_q = tuple(seq[:pos] + ['q'] + seq[pos:])
                            candidates.append(with_q)
                            # Also try dropping one redundant 'n' after 'q' since 'q' grants +1 Essence.
                            for j in range(pos + 1, len(with_q)):
                                if with_q[j] == 'n':
                                    trimmed = with_q[:j] + with_q[j + 1:]
                                    candidates.append(trimmed)
                                    break
    valid = []
    seen = set()
    for cand in candidates:
        if cand in seen:
            continue
        try:
            validate_vesna_combo(cand, cons, ts=ts, require_burst=use_q)
        except ValueError:
            continue
        seen.add(cand)
        valid.append(cand)
    return tuple(valid)


class VesnaActions:
    def turn_vesna(self, t, cycle):
        if self.plan.vesna_combo:
            return self._turn_vesna_combo(t, cycle)
        n = 'Vesna'
        c = self.members[n].cons
        cfg = self.cfg[n]
        t = self.wait_ready(n, 'skill', t)
        start = t
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t, self.vesna_start, t)
        t += .5 * self.ts
        essence = 2.
        free = c >= 1
        highest = 0
        def sword(level):
            nonlocal t, essence, free, highest
            isfree = level == 3 and free
            if isfree:
                free = False
            else:
                essence -= 1.
            if essence < -.0001:
                raise ValueError('Illegal planned Sword Essence')
            self.cast(n, 'windborne', t)
            self.push(t, self.vesna_sword, level, isfree)
            t += (.45 if level == 1 else .65 if level == 2 else .85) * self.ts
            if level == 3:
                highest += 1
        def normals():
            nonlocal t, essence
            self.cast(n, 'normal_chain', t)
            self.push(t, self.vesna_normals, t)
            t += 1.9 * self.ts
            # meropide.cn: each wind pinion restores 1/6 Sword Essence; N1, N2, N3 (2) and the Charged Attack (2) make 6.
            essence = min(3., essence + 1.)
        q_attempted = False
        def burst():
            nonlocal t, essence, q_attempted
            if not self.q_this_cycle(n, cycle) or q_attempted:
                return
            if t + .9 * self.ts - start > 15. + 1e-8:
                return
            q_attempted = True
            when = self.try_burst(n, t, max_wait=0.)
            if when is not None:
                t = when
                self.push(t, self.vesna_burst)
                t += .9 * self.ts
                essence = min(3., essence + 1.)
        sword(1)
        sword(2)
        if self.plan.vesna_q_early:
            burst()
        limit = 'c1_max_lv3_swords' if c >= 1 else 'c0_max_lv3_swords'
        maximum = cfg['constellations'][limit]
        while highest < maximum and t < self.tl.fight:
            final_sword = highest == maximum - 1
            if not self.plan.vesna_q_early and final_sword:
                burst()
            need_normals = essence < 1 and not free
            step_s = (1.9 if need_normals else 0.) * self.ts + .85 * self.ts
            if t + step_s - start > 15. + 1e-8:
                break
            if need_normals:
                normals()
            if final_sword:
                # The last Lv. 3 Sword ends the stance. Fit any optional attacks before that Sword.
                for _ in range(self.plan.vesna_extra_normals):
                    if t + (1.9 + .85) * self.ts - start > 15. + 1e-8:
                        break
                    normals()
            sword(3)
            if final_sword:
                self.push(t, self.vesna_end_stance, t)
            if c >= 6 and t + .65 * self.ts - start <= 15. + 1e-8:
                self.cast(n, 'transpose', t)
                self.push(t + .1, self.hit_simple, n, 'C6 Transpose', TALENT, ANEMO, 'na', 1.5, 'free')
                self.push(t + .25, self.vesna_spirit, 2., 'C6 Transpose spirit', 'skill')
                t += .65 * self.ts
        if not q_attempted and self.q_this_cycle(n, cycle):
            # At slower timings the stance can end before the late Burst slot.
            self.miss_burst_timing(n, t)
        if t - start > 15. + 1e-8:
            raise ValueError('Vesna exceeds 15s stance')
        return t

    def _turn_vesna_combo(self, t, cycle):
        """Execute a validated explicit Vesna combo sequence using the exact same action handlers."""
        n = 'Vesna'
        c = self.members[n].cons
        cfg = self.cfg[n]
        combo = self.plan.vesna_combo
        want_q = self.q_this_cycle(n, cycle)
        validate_vesna_combo(combo, c, ts=self.ts, require_burst=False)
        t = self.wait_ready(n, 'skill', t)
        start = t
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t, self.vesna_start, t)
        t += .5 * self.ts
        essence = 2.
        free = c >= 1
        highest = 0
        limit = 'c1_max_lv3_swords' if c >= 1 else 'c0_max_lv3_swords'
        maximum = cfg['constellations'][limit]
        q_attempted = False

        def do_normals():
            nonlocal t, essence
            self.cast(n, 'normal_chain', t)
            self.push(t, self.vesna_normals, t)
            t += 1.9 * self.ts
            essence = min(3., essence + 1.)

        for tok in combo:
            if t >= self.tl.fight:
                break
            if tok == 'n':
                if t + 1.9 * self.ts - start > 15. + 1e-8:
                    break
                do_normals()
            elif tok == 'q':
                if not want_q or q_attempted:
                    continue
                if t + .9 * self.ts - start > 15. + 1e-8:
                    break
                q_attempted = True
                when = self.try_burst(n, t, max_wait=0.)
                if when is not None:
                    t = when
                    self.push(t, self.vesna_burst)
                    t += .9 * self.ts
                    essence = min(3., essence + 1.)
            elif tok in ('s1', 's2', 's3'):
                level = 1 if tok == 's1' else 2 if tok == 's2' else 3
                isfree = level == 3 and free
                dur = (.45 if level == 1 else .65 if level == 2 else .85) * self.ts
                if not isfree and essence < 1. - 1e-8:
                    # On a 0-Energy opening where Burst didn't fire, recover Essence via a Normal chain if time allows.
                    if t + 1.9 * self.ts + dur - start > 15. + 1e-8:
                        break
                    do_normals()
                if t + dur - start > 15. + 1e-8:
                    break
                if isfree:
                    free = False
                else:
                    essence -= 1.
                if essence < -.0001:
                    raise ValueError('Illegal planned Sword Essence')
                self.cast(n, 'windborne', t)
                self.push(t, self.vesna_sword, level, isfree)
                t += dur
                if level == 3:
                    highest += 1
                    final_sword = highest == maximum
                    if final_sword:
                        self.push(t, self.vesna_end_stance, t)
                    if c >= 6 and t + .65 * self.ts - start <= 15. + 1e-8:
                        self.cast(n, 'transpose', t)
                        self.push(t + .1, self.hit_simple, n, 'C6 Transpose', TALENT, ANEMO, 'na', 1.5, 'free')
                        self.push(t + .25, self.vesna_spirit, 2., 'C6 Transpose spirit', 'skill')
                        t += .65 * self.ts
                    if final_sword:
                        break
        if not q_attempted and want_q:
            self.miss_burst_timing(n, t)
        if t - start > 15. + 1e-8:
            raise ValueError('Vesna exceeds 15s stance')
        return t

    def turn_vesna_split(self, t, cycle, boundary):
        """Partial Vesna turn ending early so swapping out tests stance termination."""
        n = 'Vesna'
        cfg = self.cfg[n]
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t, self.vesna_start, t)
        t += .5 * self.ts
        self.cast(n, 'windborne', t)
        self.push(t, self.vesna_sword, 1, False)
        t += .45 * self.ts
        if boundary >= 2:
            self.cast(n, 'windborne', t)
            self.push(t, self.vesna_sword, 2, False)
            t += .65 * self.ts
        return t, {'split': True}

    def vesna_start(self, t):
        self.vesna_stance_id = getattr(self, 'vesna_stance_id', 0) + 1
        sid = self.vesna_stance_id
        self.vesna_essence = 2.
        self.vesna_free = self.members['Vesna'].cons >= 1
        self.vesna_a1 = 6 if self.members['Vesna'].cons >= 2 else 0
        self.vesna_stance_until = t + 15.
        self.push(self.vesna_stance_until, self.vesna_end_stance, self.vesna_stance_until, sid)
        self.add_hit(t + .15, 'Vesna', 'Stance E', TALENT, ANEMO, 'skill', mv_atk=self.mv('Vesna', 'skill_initial'), apply_tag='free')
        self.vesna_particle(t + .15)

    def vesna_end_stance(self, t, sid=None):
        if sid is not None and sid != getattr(self, 'vesna_stance_id', None):
            return
        if t <= self.vesna_stance_until:
            self.vesna_stance_until = t
            self.vesna_essence = 0.

    def vesna_sword(self, level, isfree):
        t = self.now
        n = 'Vesna'
        c = self.members[n].cons
        if not isfree:
            self.vesna_essence -= 1.
        if self.vesna_essence < -.00001:
            raise ValueError('Sword Essence not earned')
        self.vesna_a1 = min(6, self.vesna_a1 + 1)
        self.tl.resource_events.append(dict(t=t, character=n, resource='Sword Essence', value=self.vesna_essence))
        self.add_hit(t + .12, n, f'Windborne {level}', TALENT, ANEMO, 'skill', mv_atk=self.mv(n, 'windborne_1' if level == 1 else 'windborne_2'), apply_tag='vesna_wind')
        self.vesna_particle(t + .12)
        if level == 2:
            self.push(t + .30 * self.ts, self.vesna_spirit, self.mv(n, 'spirit_2'), 'Spirit blade L2', 'skill')
        if level == 3:
            for i in range(4):
                self.push(t + (.20 + .10 * i) * self.ts, self.vesna_spirit, self.mv(n, 'spirit_3_each'), 'Spirit blade L3', 'skill')
            self.push(t + .68 * self.ts, self.vesna_spirit, self.mv(n, 'spirit_3_final'), 'Spirit blade L3 final', 'skill')

    def vesna_normals(self, t):
        n = 'Vesna'
        for dt, key, label in ((.15, 'n1', 'N1'), (.45, 'n2', 'N2'), (.80, 'n3_each', 'N3a'), (1.02, 'n3_each', 'N3b'), (1.60, 'charged', 'Charged')):
            self.add_hit(t + dt * self.ts, n, label, TALENT, ANEMO, 'na', mv_atk=self.mv(n, key), apply_tag='vesna_ca' if label == 'Charged' else 'vesna_na')
        # meropide.cn: pinions spawn on use (no hit needed): N1 1, N2 1, N3 2, Charged Attack 2.
        for dt in (.2, .5, .85, 1.07, 1.65, 1.70):
            self.push(t + dt * self.ts, self.vesna_pinion)

    def vesna_pinion(self):
        t = self.now
        if t < getattr(self, 'vesna_stance_until', -1e9):
            # meropide.cn: every pinion restores exactly 1/6 of a Sword Essence.
            self.vesna_essence = min(3., self.vesna_essence + 1. / 6.)
            self.tl.resource_events.append(dict(t=t, character='Vesna', resource='Sword Essence', value=self.vesna_essence))
        self.add_hit(t, 'Vesna', 'Wind pinion', TALENT, ANEMO, 'skill', mv_atk=self.mv('Vesna', 'pinion'), apply_tag='vesna_wind')
        self.vesna_particle(t)

    def vesna_particle(self, t):
        if self.proc_ready('Vesna', 'particle', 2.5, t):
            self.emit_particle(t, 'Vesna', ANEMO, 1.)

    def vesna_burst(self):
        self.vesna_essence = min(3., self.vesna_essence + 1.)
        self.vesna_a1 = min(6, self.vesna_a1 + 1)
        self.push(self.now + .35, self.vesna_spirit, self.mv('Vesna', 'burst_spirit'), 'Burst spirit', 'burst')

    def vesna_spirit(self, mv, label, group):
        t = self.now
        factor = 1 + .1 * self.vesna_a1
        direct = t < self.swirl_until
        self.add_hit(t, 'Vesna', label, STELLAR if direct else TALENT, ANEMO, group, mv_atk=mv * factor, extra={'a1_factor': factor}, apply_tag=None if direct else 'vesna_wind')
        self.vesna_particle(t)
