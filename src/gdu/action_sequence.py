"""Prototype general action sequence representation and edit search (#15).

Represents character visits as ordered actions with explicit parameters, optional actions,
waits, and bounded repeats; executes on the shared Simulator; proves replay parity with
supported Plans; validates legality; and compares general action edits against targeted edits.
Reads no files and writes no files.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from math import isfinite, inf
from time import perf_counter
from types import SimpleNamespace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .constants import ANEMO, CRYO, ELECTRO, HYDRO, TALENT
from .data import character, frame
from .energy import burst_summary
from .evaluate import TeamEval, base_stats
from .kits.sandrone import validate_sandrone_combo
from .kits.vesna import validate_vesna_combo
from .optimizer import (
    FightContext,
    Result,
    _rebalance,
    _score_build,
    energy_requirements,
    plan_key,
)
from .rotation import BASELINE, LOCKED_C1_BEAMS, Member, Plan, Simulator, Timeline, WHEN_AVAILABLE
from .rotation_search import er_delta_cost, estimate_er_prices, raw_rotation_score

MAX_REPEAT = 20
MAX_WAIT_FRAMES = 90
MAX_VISITS = 8

# Supported kits for the general action sequence prototype (covering all Generic benchmark teams
# plus Danica, Sucrose, Valeriy, Mitya, Tsaritsa, Vesna, and Sandrone).
SUPPORTED_KITS = frozenset((
    'Alyosha', 'CMC', 'Danica', 'Diona', 'Faruzan', 'Mitya', 'Mizuki',
    'Odette', 'Qiqi', 'Sandrone', 'Sucrose', 'Tsaritsa', 'Valeriy', 'Vesna', 'Vody', 'Yae',
))

KIT_VOCABULARY: Dict[str, Tuple[str, ...]] = {
    'Alyosha': ('skill', 'burst'),
    'CMC': ('skill', 'freezing_ice', 'burst'),
    'Danica': ('c2_entry', 'skill', 'entry', 'burst'),
    'Diona': ('skill', 'burst'),
    'Faruzan': ('skill_ca', 'burst'),
    'Mitya': ('skill', 'hold_skill', 'burst', 'overload_field', 'overload_resume', 'detonate', 'normal'),
    'Mizuki': ('dreamdrifter',),
    'Odette': ('summon_or_burst', 'skill', 'burst', 'coda'),
    'Qiqi': ('skill', 'burst'),
    'Sandrone': ('ca', 'skill', 'skill_cancel_burst', 'burst'),
    'Sucrose': ('skill', 'burst', 'n1', 'swirl_weave'),
    'Tsaritsa': ('triumph', 'skill', 'burst', 'hold_skill', 'honor_na', 'evernight_seal', 'honor_tail'),
    'Valeriy': ('burst', 'skill', 'mortar'),
    'Vesna': ('stance_start', 'windborne', 'normal_chain', 'burst', 'vesna_turn'),
    'Vody': ('skill', 'burst'),
    'Yae': ('skill',),
}


@dataclass(frozen=True)
class ActionStep:
    """One bounded, parameterized action inside a character visit."""
    kind: str
    params: Tuple[Tuple[str, object], ...] = ()
    optional: bool = False
    repeat: int = 1
    wait_frames: int = 0

    def param(self, key: str, default=None):
        for k, v in self.params:
            if k == key:
                return v
        return default

    def with_param(self, key: str, value) -> 'ActionStep':
        items = [(k, v) for k, v in self.params if k != key]
        items.append((key, value))
        items.sort(key=lambda pair: pair[0])
        return replace(self, params=tuple(items))

    def format_short(self) -> str:
        tag = self.kind
        if self.params:
            p = ','.join(f'{k}={v}' for k, v in self.params)
            tag = f'{tag}({p})'
        if self.optional:
            tag += '?'
        if self.repeat > 1:
            tag = f'{self.repeat}[{tag}]'
        if self.wait_frames:
            tag += f'+{self.wait_frames}f'
        return tag


@dataclass(frozen=True)
class Visit:
    """One on-field character visit consisting of ordered actions."""
    character: str
    actions: Tuple[ActionStep, ...]
    catch_wait_frames: int = 0

    def format_short(self) -> str:
        body = ' '.join(a.format_short() for a in self.actions)
        if self.catch_wait_frames:
            body = f'{body} wait({self.catch_wait_frames}f)'
        return f'{self.character}: {body}'


@dataclass(frozen=True)
class ActionSequence:
    """Ordered opening and repeating visits plus kit mode metadata."""
    loop: Tuple[Visit, ...]
    opening: Tuple[Visit, ...] = ()
    tsaritsa_mode: str = 'love'
    mitya_mode: str = 'steady'
    carry_mode: str = ''
    q_every: Tuple[Tuple[str, int], ...] = ()

    def q_every_dict(self) -> Dict[str, int]:
        return dict(self.q_every)

    def format_short(self) -> str:
        loop_str = ' -> '.join(v.format_short() for v in self.loop)
        if not self.opening:
            return loop_str
        op_str = ' -> '.join(v.format_short() for v in self.opening)
        return f'[open] {op_str} || [loop] {loop_str}'


def sequence_key(seq: ActionSequence) -> tuple:
    """Deterministic hashable cache key for an ActionSequence."""
    return (
        seq.opening,
        seq.loop,
        seq.tsaritsa_mode,
        seq.mitya_mode,
        seq.carry_mode,
        tuple(sorted(seq.q_every)),
    )


def sequence_to_dict(seq: ActionSequence) -> dict:
    """Serialize an ActionSequence to plain JSON-compatible structures."""
    def _visit(v: Visit) -> dict:
        return {
            'character': v.character,
            'catch_wait_frames': v.catch_wait_frames,
            'actions': [
                {
                    'kind': a.kind,
                    'params': [list(p) for p in a.params],
                    'optional': a.optional,
                    'repeat': a.repeat,
                    'wait_frames': a.wait_frames,
                }
                for a in v.actions
            ],
        }

    return {
        'opening': [_visit(v) for v in seq.opening],
        'loop': [_visit(v) for v in seq.loop],
        'tsaritsa_mode': seq.tsaritsa_mode,
        'mitya_mode': seq.mitya_mode,
        'carry_mode': seq.carry_mode,
        'q_every': dict(seq.q_every),
    }


def sequence_from_dict(data: dict) -> ActionSequence:
    """Deserialize an ActionSequence from a JSON-compatible dict."""
    def _visit(d: dict) -> Visit:
        return Visit(
            character=d['character'],
            catch_wait_frames=int(d.get('catch_wait_frames', 0)),
            actions=tuple(
                ActionStep(
                    kind=a['kind'],
                    params=tuple((str(k), v) for k, v in a.get('params', ())),
                    optional=bool(a.get('optional', False)),
                    repeat=int(a.get('repeat', 1)),
                    wait_frames=int(a.get('wait_frames', 0)),
                )
                for a in d['actions']
            ),
        )

    return ActionSequence(
        opening=tuple(_visit(v) for v in data.get('opening', ())),
        loop=tuple(_visit(v) for v in data['loop']),
        tsaritsa_mode=data.get('tsaritsa_mode', 'love'),
        mitya_mode=data.get('mitya_mode', 'steady'),
        carry_mode=data.get('carry_mode', ''),
        q_every=tuple(sorted((str(k), int(v)) for k, v in data.get('q_every', {}).items())),
    )


def _burst_step(cadence: int) -> Optional[ActionStep]:
    if cadence == 0:
        return None
    if cadence == WHEN_AVAILABLE:
        return ActionStep('burst', optional=True)
    if cadence == 1:
        return ActionStep('burst')
    return ActionStep('burst', params=(('every', cadence),))


def _visit_for_plan(name: str, members_by_name: Dict[str, Member], plan: Plan, *,
                    cycle_zero: bool = False, defer_burst: bool = False,
                    is_danica_second: bool = False) -> Visit:
    cadence = 0 if defer_burst else plan.q_every.get(name, 1)
    q_step = _burst_step(cadence)
    wait_frames = plan.catch_wait[1] if plan.catch_wait and plan.catch_wait[0] == name else 0
    cons = members_by_name[name].cons
    actions: List[ActionStep] = []

    if name == 'Valeriy':
        if not plan.valeriy_burst_last and q_step is not None:
            actions.append(q_step)
        actions.append(ActionStep('skill'))
        actions.append(ActionStep('mortar', optional=True))
        if plan.valeriy_burst_last and q_step is not None:
            actions.append(q_step)
    elif name == 'Odette':
        if q_step is not None:
            actions.append(ActionStep('summon_or_burst', params=q_step.params, optional=q_step.optional))
        else:
            actions.append(ActionStep('skill'))
        actions.append(ActionStep('coda'))
    elif name == 'Alyosha':
        actions.append(ActionStep('skill'))
        if q_step is not None:
            actions.append(q_step)
    elif name == 'Diona':
        actions.append(ActionStep('skill'))
        if q_step is not None:
            actions.append(q_step)
    elif name == 'Qiqi':
        actions.append(ActionStep('skill'))
        if q_step is not None:
            actions.append(q_step)
    elif name == 'Vody':
        actions.append(ActionStep('skill'))
        if q_step is not None:
            actions.append(q_step)
    elif name == 'Faruzan':
        actions.append(ActionStep('skill_ca'))
        if q_step is not None:
            actions.append(q_step)
    elif name == 'Yae':
        actions.append(ActionStep('skill', repeat=3))
    elif name == 'CMC':
        actions.append(ActionStep('skill'))
        if plan.cmc_freezing_ice:
            actions.append(ActionStep('freezing_ice', optional=True))
        if q_step is not None:
            actions.append(q_step)
    elif name == 'Sucrose':
        actions.append(ActionStep('skill'))
        if q_step is not None:
            actions.append(q_step)
        actions.append(ActionStep('swirl_weave', optional=True))
    elif name == 'Danica':
        if cycle_zero and defer_burst:
            if cons >= 2:
                actions.append(ActionStep('c2_entry'))
            actions.append(ActionStep('skill', params=(('keep_form', True),) if cons >= 2 else ()))
        elif cycle_zero and is_danica_second:
            if cons < 2:
                actions.append(ActionStep('entry'))
            if q_step is not None:
                actions.append(q_step)
        else:
            # Generic turn handling anchor_live / first_anchor / C2 opener cleanly.
            if cons >= 2:
                actions.append(ActionStep('c2_entry', optional=True))
            actions.append(ActionStep('entry', optional=True))
            actions.append(ActionStep('skill', optional=True))
            if q_step is not None:
                actions.append(q_step)
    elif name == 'Mizuki':
        params = (('cadence', cadence),)
        actions.append(ActionStep('dreamdrifter', params=params))
    elif name == 'Tsaritsa':
        if plan.tsaritsa_mode == 'honor':
            actions.append(ActionStep('hold_skill'))
            if plan.honor_pre > 0:
                actions.append(ActionStep('honor_na', repeat=plan.honor_pre))
            if q_step is not None:
                actions.append(ActionStep('evernight_seal', params=q_step.params, optional=q_step.optional))
            tail = plan.honor_tail
            if cycle_zero and plan.opening_actions.get('Tsaritsa', '').startswith('short_tail_'):
                tail = min(tail, int(plan.opening_actions['Tsaritsa'].split('_')[-1]))
            if tail > 0:
                actions.append(ActionStep('honor_tail', repeat=tail))
        else:
            actions.append(ActionStep('triumph', optional=True))
            actions.append(ActionStep('skill'))
            if q_step is not None:
                actions.append(q_step)
    elif name == 'Mitya':
        if plan.mitya_mode == 'overload':
            field_s = plan.mitya_field_s
            if cycle_zero and plan.opening_actions.get('Mitya') == 'short_field':
                field_s = min(field_s, 6.0)
            params = (('cadence', cadence), ('field_s', float(field_s)), ('min_beacons', int(plan.mitya_min_beacons)))
            actions.append(ActionStep('overload_field', params=params))
        else:
            actions.append(ActionStep('skill'))
            if q_step is not None:
                actions.append(q_step)
    elif name == 'Sandrone':
        if plan.sandrone_combo:
            ca_i = 0
            for tok in plan.sandrone_combo:
                if tok == 'ca':
                    actions.append(ActionStep('ca', params=(('beams', float(plan.ca_beams[ca_i])),)))
                    ca_i += 1
                elif tok == 'e':
                    actions.append(ActionStep('skill'))
                elif tok == 'q' and q_step is not None:
                    actions.append(q_step)
                elif tok == 'eq':
                    if q_step is not None:
                        actions.append(ActionStep('skill_cancel_burst', params=q_step.params, optional=q_step.optional))
                    else:
                        actions.append(ActionStep('skill'))
        else:
            if q_step is not None and plan.sandrone_q_mode == 'start':
                actions.append(q_step)
            for i, beams in enumerate(plan.ca_beams):
                actions.append(ActionStep('ca', params=(('beams', float(beams)),)))
                if q_step is not None and plan.sandrone_q_mode == 'ca' and i >= plan.sandrone_q_after:
                    actions.append(ActionStep('burst', params=(*q_step.params, ('if_not_done', True)), optional=q_step.optional))
                if q_step is not None and plan.sandrone_q_mode == 'skill' and i >= plan.sandrone_q_after:
                    actions.append(ActionStep('skill_cancel_burst', params=(*q_step.params, ('if_not_done', True)), optional=q_step.optional))
                else:
                    actions.append(ActionStep('skill'))
    elif name == 'Vesna':
        if plan.vesna_combo:
            actions.append(ActionStep('stance_start'))
            for tok in plan.vesna_combo:
                if tok in ('s1', 's2', 's3'):
                    actions.append(ActionStep('windborne', params=(('level', int(tok[1])),)))
                elif tok == 'n':
                    actions.append(ActionStep('normal_chain'))
                elif tok == 'q' and q_step is not None:
                    actions.append(q_step)
        else:
            params = (
                ('cadence', cadence),
                ('extra_normals', int(plan.vesna_extra_normals)),
                ('q_early', bool(plan.vesna_q_early)),
            )
            actions.append(ActionStep('vesna_turn', params=params))
    else:
        raise ValueError(f'Kit not supported by general action sequence prototype: {name}')

    return Visit(character=name, actions=tuple(actions), catch_wait_frames=wait_frames)


def plan_to_sequence(members: Sequence[Member], plan: Plan) -> ActionSequence:
    """Translate a supported Plan into an ActionSequence for exact shared-simulator execution."""
    members_by_name = {m.name: m for m in members}
    unsupported = [m.name for m in members if m.name not in SUPPORTED_KITS]
    if unsupported:
        raise ValueError(f'Unsupported kit(s) for ActionSequence prototype: {unsupported}')
    if plan.carry_mode and plan.carry_mode not in ('Mizuki',):
        raise ValueError(f'Carry mode {plan.carry_mode} is outside the prototype kit subset')

    def _build_cycle(order_list, *, cycle_zero: bool) -> Tuple[Visit, ...]:
        visits: List[Visit] = []
        counts: Dict[str, int] = {}
        for n in order_list:
            counts[n] = counts.get(n, 0) + 1
        seen: Dict[str, int] = {}
        for n in order_list:
            seen[n] = seen.get(n, 0) + 1
            has_later = seen[n] < counts[n]
            op_act = plan.opening_actions.get(n, '') if cycle_zero else ''
            defer = has_later and (op_act in ('setup_then_burst', 'defer_burst') or n == 'Danica')
            is_second = cycle_zero and n == 'Danica' and seen[n] > 1 and not has_later
            if plan.revisit and n == plan.revisit[0] and plan.mitya_mode == 'overload' and n == 'Mitya':
                _, sup, act, boundary = plan.revisit
                cadence = plan.q_every.get(n, 1)
                field_s = plan.mitya_field_s
                if cycle_zero and plan.opening_actions.get('Mitya') == 'short_field':
                    field_s = min(field_s, 6.0)
                v1 = Visit(
                    character='Mitya',
                    actions=(ActionStep('overload_field', params=(
                        ('cadence', cadence),
                        ('field_s', float(field_s)),
                        ('min_beacons', int(plan.mitya_min_beacons)),
                        ('split_after', int(boundary)),
                    )),),
                )
                sup_actions = (
                    (ActionStep('n1'),) if act == 'n1'
                    else (ActionStep('skill', optional=(act != 'skill')),) if act != 'skill_or_n1'
                    else (ActionStep('skill', optional=True), ActionStep('n1', optional=True))
                )
                v_sup = Visit(character=sup, actions=sup_actions)
                v2 = Visit(
                    character='Mitya',
                    actions=(ActionStep('overload_resume', params=(('min_beacons', int(plan.mitya_min_beacons)),)),),
                    catch_wait_frames=plan.catch_wait[1] if plan.catch_wait and plan.catch_wait[0] == n else 0,
                )
                visits.extend((v1, v_sup, v2))
            else:
                visits.append(_visit_for_plan(
                    n, members_by_name, plan,
                    cycle_zero=cycle_zero, defer_burst=defer, is_danica_second=is_second,
                ))
        return tuple(visits)

    loop_visits = _build_cycle(list(plan.order), cycle_zero=False)
    opening_visits: Tuple[Visit, ...] = ()
    if plan.opening_order or plan.opening_prime or plan.opening_actions:
        c0_order = list(plan.opening_order) if plan.opening_order else list(plan.order)
        if plan.opening_prime:
            c0_order = [plan.opening_prime] + c0_order
        opening_visits = _build_cycle(c0_order, cycle_zero=True)

    return ActionSequence(
        loop=loop_visits,
        opening=opening_visits,
        tsaritsa_mode=plan.tsaritsa_mode,
        mitya_mode=plan.mitya_mode,
        carry_mode=plan.carry_mode,
        q_every=tuple(sorted(plan.q_every.items())),
    )


def validate_sequence(members: Sequence[Member], seq: ActionSequence, scenario=BASELINE) -> None:
    """Reject invalid actions, impossible cancels, unbounded loops, and illegal swaps."""
    members_by_name = {m.name: m for m in members}
    if not seq.loop:
        raise ValueError('ActionSequence loop cannot be empty')
    if len(seq.loop) > MAX_VISITS or len(seq.opening) > MAX_VISITS:
        raise ValueError(f'ActionSequence exceeds maximum visit bound ({MAX_VISITS})')

    def _check_visits(visits: Tuple[Visit, ...], *, check_wrap: bool) -> None:
        if len(visits) > 1:
            for a, b in zip(visits, visits[1:]):
                if a.character == b.character:
                    raise ValueError(f'Illegal swap to same character: {a.character}')
            if check_wrap and visits[0].character == visits[-1].character:
                raise ValueError(f'Illegal wrap-around swap to same character: {visits[0].character}')

        for v in visits:
            if v.character not in members_by_name:
                raise ValueError(f'Unknown character in visit: {v.character}')
            if v.character not in SUPPORTED_KITS:
                raise ValueError(f'Unsupported kit in ActionSequence: {v.character}')
            if not v.actions:
                raise ValueError(f'Empty action list for {v.character}')
            if type(v.catch_wait_frames) is not int or not (0 <= v.catch_wait_frames <= MAX_WAIT_FRAMES):
                raise ValueError(f'Invalid catch_wait_frames for {v.character}: {v.catch_wait_frames}')
            vocab = KIT_VOCABULARY[v.character]
            cons = members_by_name[v.character].cons
            for step in v.actions:
                if step.kind not in vocab:
                    raise ValueError(f'Invalid action {step.kind!r} for {v.character}')
                if type(step.repeat) is not int or not (1 <= step.repeat <= MAX_REPEAT):
                    raise ValueError(f'Unbounded or invalid repeat for {v.character}.{step.kind}: {step.repeat}')
                if type(step.wait_frames) is not int or not (0 <= step.wait_frames <= MAX_WAIT_FRAMES):
                    raise ValueError(f'Invalid wait_frames for {v.character}.{step.kind}: {step.wait_frames}')
                if step.param('cancel') not in (None, 'skill_to_burst'):
                    raise ValueError(f'Impossible cancel parameter on {v.character}.{step.kind}: {step.param("cancel")}')
                if v.character == 'Danica' and step.kind == 'c2_entry' and cons < 2:
                    raise ValueError('Danica c2_entry requires C2+')
                if v.character == 'Sandrone' and step.kind == 'ca':
                    beams = float(step.param('beams', 3.0))
                    max_b = 6.0 if cons >= 1 else 3.0
                    if beams <= 0. or beams > max_b + 1e-9:
                        raise ValueError(f'Invalid Sandrone beam count {beams} for C{cons}')
                if v.character == 'Vesna' and step.kind == 'windborne':
                    lvl = step.param('level')
                    if lvl not in (1, 2, 3):
                        raise ValueError(f'Invalid Vesna windborne level: {lvl}')
            # Kit-specific intra-visit invariants.
            if v.character == 'Vesna' and any(a.kind == 'windborne' for a in v.actions):
                if v.actions[0].kind != 'stance_start':
                    raise ValueError('Vesna windborne sequence must begin with stance_start')
                tokens = []
                for a in v.actions[1:]:
                    for _ in range(a.repeat):
                        if a.kind == 'windborne':
                            tokens.append(f's{a.param("level")}')
                        elif a.kind == 'normal_chain':
                            tokens.append('n')
                        elif a.kind == 'burst':
                            tokens.append('q')
                validate_vesna_combo(tuple(tokens), cons, ts=scenario.timing_scale, require_burst=False)
            if v.character == 'Sandrone':
                beams_list = [float(a.param('beams', 3.0)) for a in v.actions if a.kind == 'ca' for _ in range(a.repeat)]
                if cons >= 1 and LOCKED_C1_BEAMS and not scenario.free_beams:
                    if tuple(beams_list) != tuple(float(b) for b in LOCKED_C1_BEAMS):
                        raise ValueError(f'Sandrone C1+ sequence violates locked beams {LOCKED_C1_BEAMS}: {beams_list}')
                toks = []
                for a in v.actions:
                    for _ in range(a.repeat):
                        if a.kind == 'ca':
                            toks.append('ca')
                        elif a.kind == 'skill':
                            toks.append('e')
                        elif a.kind == 'burst':
                            if not a.param('if_not_done', False):
                                toks.append('q')
                        elif a.kind == 'skill_cancel_burst':
                            if not a.param('if_not_done', False):
                                toks.append('eq')
                if toks and not any(a.param('if_not_done', False) for a in v.actions):
                    validate_sandrone_combo(tuple(toks), beams_list, locked_beams=False, require_burst=False)
            if v.character == 'Tsaritsa' and seq.tsaritsa_mode == 'honor':
                # Reject splitting Tsaritsa's Seal: evernight_seal encapsulates the entire non-swappable Seal+Doom block.
                if any(a.kind == 'evernight_seal' for a in v.actions) and not any(a.kind == 'hold_skill' for a in v.actions):
                    raise ValueError('Tsaritsa evernight_seal requires hold_skill in the same visit')

    _check_visits(seq.loop, check_wrap=True)
    if seq.opening:
        _check_visits(seq.opening, check_wrap=False)
        if seq.opening[-1].character == seq.loop[0].character:
            raise ValueError(f'Illegal swap across opening->loop boundary: {seq.opening[-1].character}')


def _plan_stub(seq: ActionSequence) -> Plan:
    """Minimal Plan carrying mode flags and q_every for shared Simulator initialization."""
    order = []
    for v in seq.loop:
        if v.character not in order:
            order.append(v.character)
    return Plan(
        order=order,
        ca_beams=[],
        q_every=seq.q_every_dict(),
        tsaritsa_mode=seq.tsaritsa_mode,
        mitya_mode=seq.mitya_mode,
        carry_mode=seq.carry_mode,
    )


def simulate_sequence(members: Sequence[Member], seq: ActionSequence, scenario=BASELINE,
                      energy_profile: Optional[Dict] = None, memory=None) -> Timeline:
    """Execute an ActionSequence on the shared Simulator and record a readable trace."""
    validate_sequence(members, seq, scenario)
    stub = _plan_stub(seq)
    sim = Simulator(members, stub, scenario, energy_profile, memory)
    trace: List[str] = []
    swap = frame('swap_cooldown_s')
    swap_delay = sim.sc.swap_delay_frames / 60.
    last_swap = -1e9
    t = 0.0
    cycle = 0
    mitya_split_state = None

    def _want_burst(name: str, step: ActionStep, cur_cycle: int) -> bool:
        if (cur_cycle, name) in sim._cycle_burst_attempted:
            return False
        every = step.param('every', 1)
        if every == 0:
            return False
        if every > 1 and cur_cycle % every != 0:
            return False
        return True

    def _try_optional_or_strict_burst(name: str, cur_t: float, step: ActionStep, *, max_wait: float = 2.5) -> Optional[float]:
        if step.optional:
            # Optional Burst (Q?): check affordability/CD without recording a failed strict request.
            ready = sim.cooldown_ready.get((name, 'burst'), -1e9)
            if cur_t >= sim.tl.fight or ready > cur_t + max_wait + 1e-9 or ready >= sim.tl.fight:
                trace.append(f'{cur_t:.2f}s {name} burst? [skipped: cd]')
                return None
            sim.drive(cur_t)
            if not sim.can_afford(name, slack=1e-8):
                trace.append(f'{cur_t:.2f}s {name} burst? [skipped: energy]')
                return None
        return sim.try_burst(name, cur_t, max_wait=max_wait)

    def _exec_visit(visit: Visit, start: float, cur_cycle: int) -> float:
        nonlocal mitya_split_state
        n = visit.character
        cur = start
        san_active_beams = 0.0
        san_last_dur = 0.0
        san_q_done = False
        vesna_start_t = start
        vesna_essence = 2.0
        vesna_free = sim.members[n].cons >= 1 if n == 'Vesna' else False
        vesna_lv3 = 0
        ts_blessing_end = -1e9
        ts_step = 0
        suc_did_skill = False

        for step in visit.actions:
            for _ in range(step.repeat):
                if cur >= sim.tl.fight:
                    break
                if step.wait_frames:
                    wt = step.wait_frames / 60.
                    trace.append(f'{cur:.2f}s {n} wait {wt:.2f}s')
                    cur += wt
                k = step.kind
                if n == 'Valeriy':
                    cfg = sim.cfg[n]
                    if k == 'burst':
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step, max_wait=0.0)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.val_burst, cur)
                                trace.append(f'{cur:.2f}s Valeriy Q')
                                cur += frame('valeriy', 'burst_s') * sim.ts
                    elif k == 'skill':
                        w0 = cur
                        cur = sim.wait_ready(n, 'skill', cur)
                        if cur > w0 + 1e-6:
                            trace.append(f'{w0:.2f}s Valeriy wait_cd {cur - w0:.2f}s')
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.val_skill, cur)
                        trace.append(f'{cur:.2f}s Valeriy E')
                        cur += frame('valeriy', 'skill_s') * sim.ts
                        sim.drive(cur)
                    elif k == 'mortar':
                        sim.drive(cur)
                        if sim.val_momentum >= cfg['momentum_threshold']:
                            sim.push(cur, sim.val_mortar, cur)
                            sim.cast(n, 'mortar', cur)
                            trace.append(f'{cur:.2f}s Valeriy Mortar')
                            cur += frame('valeriy', 'mortar_s') * sim.ts
                            sim.drive(cur)
                        else:
                            trace.append(f'{cur:.2f}s Valeriy Mortar? [skipped: momentum]')
                elif n == 'Odette':
                    cfg = sim.cfg[n]
                    if k == 'summon_or_burst':
                        w0 = cur
                        cur = sim.wait_ready(n, 'summon', cur)
                        if cur > w0 + 1e-6:
                            trace.append(f'{w0:.2f}s Odette wait_cd {cur - w0:.2f}s')
                        when = _try_optional_or_strict_burst(n, cur, step) if _want_burst(n, step, cur_cycle) else None
                        if when is not None:
                            cur = when
                            sim.push(cur, sim.odette_burst, cur)
                            trace.append(f'{cur:.2f}s Odette Q')
                            cur += frame('odette', 'burst_s') * sim.ts
                        else:
                            sim.cast(n, 'skill', cur)
                            sim.set_cd(n, 'summon', cur, cfg['skill_cd'])
                            sim.push(cur, sim.odette_skill, cur)
                            trace.append(f'{cur:.2f}s Odette E')
                            cur += frame('odette', 'skill_s') * sim.ts
                    elif k == 'skill':
                        cur = sim.wait_ready(n, 'summon', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'summon', cur, cfg['skill_cd'])
                        sim.push(cur, sim.odette_skill, cur)
                        trace.append(f'{cur:.2f}s Odette E')
                        cur += frame('odette', 'skill_s') * sim.ts
                    elif k == 'burst':
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.odette_burst, cur)
                                trace.append(f'{cur:.2f}s Odette Q')
                                cur += frame('odette', 'burst_s') * sim.ts
                    elif k == 'coda':
                        cur = sim.wait_ready(n, 'coda', cur)
                        sim.cast(n, 'coda', cur)
                        sim.push(cur, sim.odette_unlock_double)
                        sim.set_cd(n, 'coda', cur, cfg['coda_cd'])
                        dur = frame('odette', 'coda_s') * sim.ts
                        ticks = sim.sc.coda_dot_ticks
                        for i in range(ticks):
                            sim.push(cur + (i + 0.5) * dur / max(ticks, 1), sim.hit_simple, 'Odette', 'Coda DoT', TALENT, CRYO, 'skill', sim.mv('Odette', 'coda_dot'), 'odette_coda')
                        sim.push(cur + dur - 0.01, sim.odette_coda_end)
                        sim.push(cur, sim.odette_particles)
                        trace.append(f'{cur:.2f}s Odette Coda')
                        cur += dur
                elif n in ('Alyosha', 'Diona', 'Qiqi', 'Vody', 'Faruzan', 'Yae', 'CMC'):
                    if k == 'skill':
                        if n == 'Yae':
                            sim.push(cur, sim.yae_cast, cur)
                            sim.cast('Yae', 'skill', cur)
                            trace.append(f'{cur:.2f}s Yae E')
                            cur += frame('yae', 'skill_s') * sim.ts
                        else:
                            if n == 'Diona':
                                cd_val = sim.cfg[n]['hold_cd']
                            elif n == 'Vody':
                                cd_val = 16.
                            elif n == 'CMC':
                                cd_val = 15.
                            else:
                                cd_val = sim.cfg[n]['skill_cd']
                            if step.optional and sim.cooldown_ready.get((n, 'skill'), -1e9) > cur + 1e-9:
                                trace.append(f'{cur:.2f}s {n} E? [skipped: cd]')
                                continue
                            w0 = cur
                            cur = sim.wait_ready(n, 'skill', cur)
                            if cur > w0 + 1e-6:
                                trace.append(f'{w0:.2f}s {n} wait_cd {cur - w0:.2f}s')
                            sim.cast(n, 'skill', cur)
                            sim.set_cd(n, 'skill', cur, cd_val)
                            if n == 'Alyosha':
                                sim.push(cur, sim.aly_skill, cur)
                                cur += frame('alyosha', 'skill_s') * sim.ts
                            elif n == 'Diona':
                                sim.push(cur, sim.diona_skill)
                                cur += sim.cfg[n]['timings']['hold_s'] * sim.ts
                            elif n == 'Qiqi':
                                sim.push(cur, sim.qiqi_skill)
                                cur += sim.cfg[n]['timings']['skill_s'] * sim.ts
                            elif n == 'Vody':
                                sim.push(cur, sim.vody_skill)
                                cur += .7 * sim.ts
                            elif n == 'CMC':
                                sim.push(cur, sim.cmc_skill)
                                cur += .65 * sim.ts
                                sim.drive(cur)
                            trace.append(f'{w0:.2f}s {n} E')
                    elif k == 'skill_ca' and n == 'Faruzan':
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, 6.)
                        sim.add_hit(cur + .15, n, 'Skill', TALENT, ANEMO, 'skill', mv_atk=sim.mv(n, 'skill'), apply_tag='free')
                        sim.add_hit(cur + .9 * sim.ts, n, 'Charged arrow', TALENT, ANEMO, 'na', mv_atk=2.23, apply_tag='free')
                        sim.push(cur + 1.1 * sim.ts, sim.far_collapse, 'Collapse')
                        trace.append(f'{cur:.2f}s Faruzan E+CA')
                        cur += 1.5 * sim.ts
                    elif k == 'freezing_ice' and n == 'CMC':
                        sim.drive(cur)
                        if sim.cmc_freezing_ice_ready(cur):
                            trace.append(f'{cur:.2f}s CMC FreezingIce')
                            cur = sim.cmc_freezing_ice(cur)
                        else:
                            trace.append(f'{cur:.2f}s CMC FreezingIce? [skipped: stacks]')
                    elif k == 'burst':
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step)
                            if when is not None:
                                cur = when
                                trace.append(f'{cur:.2f}s {n} Q')
                                if n == 'Alyosha':
                                    sim.push(cur, sim.aly_burst, cur)
                                    cur += frame('alyosha', 'burst_s') * sim.ts
                                elif n == 'Diona':
                                    sim.push(cur, sim.diona_burst)
                                    cur += sim.cfg[n]['timings']['burst_s'] * sim.ts
                                elif n == 'Qiqi':
                                    sim.push(cur, sim.qiqi_burst)
                                    cur += sim.cfg[n]['timings']['burst_s'] * sim.ts
                                elif n == 'Vody':
                                    song_mult = 1. + sim.mv(n, 'burst_bonus_in_song') if cur < sim.vody_until else 1.
                                    sim.add_hit(cur + .35, n, 'Burst', TALENT, HYDRO, 'burst', mult=song_mult,
                                                extra={'mv_hp': sim.mv(n, 'burst_hp')}, apply_tag='free')
                                    cur += 1.2 * sim.ts
                                elif n == 'Faruzan':
                                    sim.push(cur, sim.far_burst)
                                    cur += .8 * sim.ts
                                elif n == 'CMC':
                                    sim.push(cur, sim.cmc_burst)
                                    cur += .95 * sim.ts
                elif n == 'Sucrose':
                    cfg = sim.cfg[n]
                    tm = cfg['timings_assumed']
                    if k == 'skill':
                        if step.optional and min(sim.suc_charges_ready) > cur + 1e-9:
                            trace.append(f'{cur:.2f}s Sucrose E? [skipped: cd]')
                            continue
                        sim.suc_swirled_this_turn = set()
                        ready = min(sim.suc_charges_ready)
                        if ready > cur + 1e-6:
                            trace.append(f'{cur:.2f}s Sucrose wait_cd {ready - cur:.2f}s')
                        cur = max(cur, ready)
                        idx = sim.suc_charges_ready.index(ready)
                        cast_t = cur
                        sim.cast(n, 'skill', cur)
                        cd = cfg['skill_cd']
                        sim.suc_charges_ready[idx] = max(cur, max(sim.suc_charges_ready)) + cd if len(sim.suc_charges_ready) > 1 else cur + cd
                        sim.set_cd(n, 'skill', cur, 0. if min(sim.suc_charges_ready) <= cur else min(sim.suc_charges_ready) - cur)
                        sim.push(cur + .3 * sim.ts, sim.suc_skill_hit)
                        trace.append(f'{cur:.2f}s Sucrose E')
                        cur += tm['skill_cast_s'] * sim.ts
                        sim.drive(cur)
                        suc_did_skill = True
                        # Preserve Sacrificial Fragments reset recast if Burst is upcoming and needed.
                        has_q_next = any(a.kind == 'burst' for a in visit.actions)
                        was_reset = sim.proc_last.get((n, 'sacrificial'), -1e9) >= cast_t - 1e-9
                        if has_q_next and was_reset and not sim.can_afford(n) and cur < sim.tl.fight:
                            sim.cast(n, 'skill', cur)
                            sim.set_cd(n, 'skill', cur, 0. if min(sim.suc_charges_ready) <= cur else min(sim.suc_charges_ready) - cur)
                            sim.push(cur + .3 * sim.ts, sim.suc_skill_hit)
                            cur += tm['skill_cast_s'] * sim.ts
                            sim.drive(cur)
                    elif k == 'burst':
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.suc_burst, cur)
                                trace.append(f'{cur:.2f}s Sucrose Q')
                                cur += tm['burst_cast_s'] * sim.ts
                                sim.drive(cur)
                    elif k == 'n1':
                        if step.optional and suc_did_skill:
                            trace.append(f'{cur:.2f}s Sucrose N1? [skipped: used E]')
                            continue
                        sim.push(cur + tm['na1_hit_s'] * sim.ts, sim.suc_n1_hit)
                        trace.append(f'{cur:.2f}s Sucrose N1')
                        cur += tm['na1_cast_s'] * sim.ts
                        sim.drive(cur)
                    elif k == 'swirl_weave':
                        from .kits.sucrose import SWIRL_ELEMENTS
                        from .reactions import SWIRLABLE
                        want_str = sim._suc_target_element()
                        want_el = SWIRL_ELEMENTS.get(want_str)
                        has_sw = any(sim.members[m].name and True for m in sim.names)
                        need = has_sw and ((want_el is not None and want_el not in sim.suc_swirled_this_turn)
                                           or (want_el is None and not sim.suc_swirled_this_turn))
                        if need and cur < sim.tl.fight:
                            deadline = min(sim.tl.fight - 1e-6, max(start + 1.0, cur + 1.5))
                            sim.aura._decay(cur)
                            got = (sim.aura.element == want_str) if want_str else sim.aura.element in SWIRLABLE
                            while not got and sim.heap and sim.heap[0][0] <= deadline:
                                ev_t = sim.heap[0][0]
                                sim.drive(ev_t + 1e-9)
                                cur = max(cur, ev_t)
                                sim.aura._decay(cur)
                                got = (sim.aura.element == want_str) if want_str else sim.aura.element in SWIRLABLE
                            if got or (sim.aura.element in SWIRLABLE and not sim.suc_swirled_this_turn):
                                sim.push(cur + tm['na1_hit_s'] * sim.ts, sim.suc_n1_hit)
                                trace.append(f'{cur:.2f}s Sucrose N1(weave)')
                                cur += tm['na1_cast_s'] * sim.ts
                                sim.drive(cur)
                        else:
                            trace.append(f'{cur:.2f}s Sucrose swirl_weave? [skipped: swirled]')
                elif n == 'Danica':
                    cfg = sim.cfg[n]
                    anchor_live = getattr(sim, 'dan_plan_anchor', -1e9) > cur
                    if k == 'c2_entry':
                        if step.optional and (anchor_live or sim.danica_c2_opener_used):
                            trace.append(f'{cur:.2f}s Danica c2_entry? [skipped]')
                            continue
                        if not sim.danica_c2_opener_used:
                            sim.danica_c2_opener_used = True
                            sim.cast(n, 'entry', cur)
                            sim.set_cd(n, 'entry', cur, cfg['entry_cd'])
                            sim.push(cur, sim.dan_entry, cur, True)
                            trace.append(f'{cur:.2f}s Danica C2_Entry')
                            cur += frame('danica', 'entry_e2_s') * sim.ts
                    elif k == 'entry':
                        if step.optional and not anchor_live:
                            trace.append(f'{cur:.2f}s Danica entry? [skipped: no anchor]')
                            continue
                        cur = sim.wait_ready(n, 'entry', cur)
                        sim.cast(n, 'entry', cur)
                        sim.set_cd(n, 'entry', cur, cfg['entry_cd'])
                        sim.push(cur, sim.dan_entry, cur)
                        sim.dan_plan_anchor = cur + cfg['anchor_duration_s']
                        trace.append(f'{cur:.2f}s Danica Entry')
                        cur += frame('danica', 'entry_e2_s') * sim.ts
                    elif k == 'skill':
                        if step.optional and anchor_live:
                            trace.append(f'{cur:.2f}s Danica E? [skipped: anchor live]')
                            continue
                        first_anchor = not hasattr(sim, 'dan_plan_anchor')
                        keep_form = bool(step.param('keep_form', sim.danica_c2_opener_used and first_anchor))
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.dan_skill, cur, keep_form)
                        sim.dan_plan_anchor = cur + cfg['anchor_duration_s']
                        trace.append(f'{cur:.2f}s Danica E')
                        cur += frame('danica', 'skill_s') * sim.ts
                    elif k == 'burst':
                        if not sim.danica_in_maid and getattr(sim, 'dan_plan_anchor', -1e9) > cur and cur_cycle == 0 and sim.members[n].cons < 2:
                            # C0/C1 first-anchor single visit cannot burst before entry.
                            trace.append(f'{cur:.2f}s Danica Q [skipped: first anchor]')
                            continue
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.dan_burst, cur)
                                trace.append(f'{cur:.2f}s Danica Q')
                                cur += frame('danica', 'burst_s') * sim.ts
                elif n == 'Mizuki':
                    sim.plan = replace(sim.plan, q_every={**sim.plan.q_every, 'Mizuki': int(step.param('cadence', 1))})
                    cur = sim.turn_mizuki(cur, cur_cycle)
                    trace.append(f'{start:.2f}s Mizuki Dreamdrifter')
                elif n == 'Tsaritsa':
                    cfg = sim.cfg[n]
                    if k == 'triumph':
                        if getattr(sim, 'ts_had_q', False):
                            sim.push(cur, sim.ts_triumph, cur)
                            sim.cast(n, 'triumph', cur)
                            trace.append(f'{cur:.2f}s Tsaritsa Triumph')
                            cur += frame('tsaritsa', 'triumph_s') * sim.ts
                            sim.ts_had_q = False
                        else:
                            trace.append(f'{cur:.2f}s Tsaritsa Triumph? [skipped]')
                    elif k == 'skill':
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.ts_skill, cur)
                        trace.append(f'{cur:.2f}s Tsaritsa E')
                        cur += frame('tsaritsa', 'skill_s') * sim.ts
                    elif k == 'burst':
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.ts_burst, cur)
                                trace.append(f'{cur:.2f}s Tsaritsa Q')
                                cur += frame('tsaritsa', 'burst_s') * sim.ts
                                sim.ts_had_q = True
                                sim.ts_seal_plan = cur + cfg['burst_duration_s'] - sim.sc.seal_reduction
                                sim.push(cur, sim.ts_seal, cur, sim.ts_seal_plan)
                    elif k == 'hold_skill':
                        honor = cfg['honor']
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.ts_hold, cur)
                        if sim.members[n].cons >= 6 and cur - sim.ts_c6h_last >= cfg['constellations']['c6_honor_cd_s'] - 1e-9:
                            sim.ts_c6h_last = cur
                            sim.ts_c6h_from = cur
                            sim.ts_c6h_until = cur + cfg['constellations']['c6_honor_duration_s']
                            sim.ts_c6h_pending = True
                        ts_blessing_end = cur + honor['blessing_duration_s']
                        ts_step = 0
                        trace.append(f'{cur:.2f}s Tsaritsa hE')
                        cur += frame('tsaritsa', 'hold_s') * sim.ts
                    elif k in ('honor_na', 'honor_tail'):
                        steps = frame('tsaritsa', 'honor_na_s')
                        if cur + steps[ts_step] * sim.ts <= ts_blessing_end:
                            sim.push(cur, sim.ts_honor_na, cur, ts_step)
                            cur += steps[ts_step] * sim.ts
                            ts_step = (ts_step + 1) % len(steps)
                    elif k == 'evernight_seal':
                        honor = cfg['honor']
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step, max_wait=0.0)
                            if when is not None:
                                cur = when
                                remaining = max(0.0, ts_blessing_end - cur)
                                sim.push(cur, sim.ts_evernight, cur)
                                seal_end = cur + honor['seal_duration_s']
                                sim.ts_honor_from = cur
                                trace.append(f'{cur:.2f}s Tsaritsa Evernight+Seal+Doom')
                                cur += frame('tsaritsa', 'evernight_s') * sim.ts
                                steps = frame('tsaritsa', 'honor_na_s')
                                ts_step = 0
                                last_na = cur
                                per_na = sim.sc.honor_seal_per_na
                                while cur < seal_end and cur < sim.tl.fight:
                                    last_na = cur
                                    red = per_na[ts_step] if isinstance(per_na, tuple) else per_na
                                    sim.push(cur, sim.ts_honor_na, cur, ts_step)
                                    cur += steps[ts_step] * sim.ts
                                    ts_step = (ts_step + 1) % len(steps)
                                    seal_end -= red
                                sim.ts_honor_until = max(seal_end, last_na)
                                for stage, duration in enumerate(frame('tsaritsa', 'doom_s')):
                                    sim.push(cur, sim.ts_doom, cur, stage)
                                    sim.cast(n, 'doom', cur)
                                    cur += duration * sim.ts
                                sim.ts_c6h_until = min(sim.ts_c6h_until, cur)
                                ts_blessing_end = cur + remaining
                                ts_step = 0
                elif n == 'Mitya':
                    cfg = sim.cfg[n]
                    if k == 'overload_field':
                        cad = int(step.param('cadence', 1))
                        sim.plan = replace(
                            sim.plan,
                            mitya_field_s=float(step.param('field_s', 12.0)),
                            mitya_min_beacons=int(step.param('min_beacons', 3)),
                            q_every={**sim.plan.q_every, 'Mitya': cad},
                        )
                        sa = step.param('split_after')
                        if sa is not None:
                            cur, mitya_split_state = sim.turn_mitya_overload(cur, cur_cycle, split_after=int(sa))
                        else:
                            cur = sim.turn_mitya_overload(cur, cur_cycle)
                        trace.append(f'{start:.2f}s Mitya OverloadField')
                    elif k == 'overload_resume':
                        if mitya_split_state is not None:
                            sim.plan = replace(sim.plan, mitya_min_beacons=int(step.param('min_beacons', 3)))
                            cur = sim.turn_mitya_overload_resume(cur, cur_cycle, mitya_split_state)
                            mitya_split_state = None
                            trace.append(f'{start:.2f}s Mitya OverloadResume')
                    elif k == 'skill':
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.mitya_skill, cur)
                        trace.append(f'{cur:.2f}s Mitya E')
                        cur += frame('mitya', 'skill_s') * sim.ts
                    elif k == 'hold_skill':
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.mitya_hold, cur)
                        trace.append(f'{cur:.2f}s Mitya hE')
                        cur += frame('mitya', 'hold_s') * sim.ts
                        sim.drive(cur)
                    elif k == 'burst':
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.mitya_burst, cur)
                                trace.append(f'{cur:.2f}s Mitya Q')
                                cur += frame('mitya', 'burst_s') * sim.ts
                    elif k == 'detonate':
                        sim.drive(cur)
                        if cur <= sim.mitya_core_until and sim.live_beacons(cur) > 0:
                            trace.append(f'{cur:.2f}s Mitya Detonate')
                            cur = sim.gradient_detonation(cur)
                        else:
                            trace.append(f'{cur:.2f}s Mitya Detonate? [skipped: no beacons]')
                    elif k == 'normal':
                        steps = frame('mitya', 'na_s')
                        sim.push(cur, sim.mitya_normal, cur, 0)
                        cur += steps[0] * sim.ts
                elif n == 'Sandrone':
                    cfg = sim.cfg[n]
                    ca_time_per_beam = frame('sandrone', 'ca_duration_s') / frame('sandrone', 'ca_beams_c0') * sim.ts
                    if k == 'ca':
                        beams = min(float(step.param('beams', 3.0)), float(sim.san_beams_max()))
                        dur = beams * ca_time_per_beam
                        sim.cast(n, 'charged', cur)
                        sim.push(cur, sim.san_ca, cur, beams, ca_time_per_beam)
                        trace.append(f'{cur:.2f}s Sandrone CA({beams:g})')
                        cur += dur
                        san_active_beams = beams
                        san_last_dur = dur
                    elif k == 'skill':
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.san_skill, cur, san_active_beams)
                        san_active_beams = 0.0
                        trace.append(f'{cur:.2f}s Sandrone E')
                        cur += frame('sandrone', 'skill_cancelled_s') * sim.ts
                    elif k == 'burst':
                        if step.param('if_not_done', False) and san_q_done:
                            continue
                        if _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur, step, max_wait=0.0)
                            if when is not None:
                                san_q_done = True
                                cur = when
                                keeps = san_active_beams > 0.0
                                sim.push(cur, sim.san_burst, cur, san_last_dur if keeps else 0.0, keeps)
                                trace.append(f'{cur:.2f}s Sandrone Q')
                                cur += frame('sandrone', 'burst_s') * sim.ts
                    elif k == 'skill_cancel_burst':
                        cur = sim.wait_ready(n, 'skill', cur)
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.san_skill, cur, san_active_beams)
                        san_active_beams = 0.0
                        if not (step.param('if_not_done', False) and san_q_done) and _want_burst(n, step, cur_cycle):
                            when = _try_optional_or_strict_burst(n, cur + sim.sc.sandrone_e_before_q * sim.ts, step, max_wait=0.0)
                            if when is not None:
                                san_q_done = True
                                cur = when
                                sim.push(cur, sim.san_burst, cur, san_last_dur, False)
                                trace.append(f'{cur:.2f}s Sandrone E->Q')
                                cur += frame('sandrone', 'burst_s') * sim.ts
                                continue
                        trace.append(f'{cur:.2f}s Sandrone E')
                        cur += frame('sandrone', 'skill_cancelled_s') * sim.ts
                elif n == 'Vesna':
                    cfg = sim.cfg[n]
                    if k == 'vesna_turn':
                        sim.plan = replace(
                            sim.plan,
                            vesna_q_early=bool(step.param('q_early', True)),
                            vesna_extra_normals=int(step.param('extra_normals', 0)),
                            q_every={**sim.plan.q_every, 'Vesna': int(step.param('cadence', 1))},
                        )
                        cur = sim.turn_vesna(cur, cur_cycle)
                        trace.append(f'{start:.2f}s Vesna Turn')
                    elif k == 'stance_start':
                        cur = sim.wait_ready(n, 'skill', cur)
                        vesna_start_t = cur
                        sim.cast(n, 'skill', cur)
                        sim.set_cd(n, 'skill', cur, cfg['skill_cd'])
                        sim.push(cur, sim.vesna_start, cur)
                        trace.append(f'{cur:.2f}s Vesna StanceE')
                        cur += .5 * sim.ts
                        vesna_essence = 2.0
                        vesna_free = sim.members[n].cons >= 1
                        vesna_lv3 = 0
                    elif k == 'normal_chain':
                        if cur + 1.9 * sim.ts - vesna_start_t <= 15. + 1e-8:
                            sim.cast(n, 'normal_chain', cur)
                            sim.push(cur, sim.vesna_normals, cur)
                            trace.append(f'{cur:.2f}s Vesna N3C')
                            cur += 1.9 * sim.ts
                            vesna_essence = min(3.0, vesna_essence + 1.0)
                    elif k == 'burst':
                        if _want_burst(n, step, cur_cycle) and cur + .9 * sim.ts - vesna_start_t <= 15. + 1e-8:
                            when = _try_optional_or_strict_burst(n, cur, step, max_wait=0.0)
                            if when is not None:
                                cur = when
                                sim.push(cur, sim.vesna_burst)
                                trace.append(f'{cur:.2f}s Vesna Q')
                                cur += .9 * sim.ts
                                vesna_essence = min(3.0, vesna_essence + 1.0)
                    elif k == 'windborne':
                        lvl = int(step.param('level'))
                        isfree = lvl == 3 and vesna_free
                        dur = (.45 if lvl == 1 else .65 if lvl == 2 else .85) * sim.ts
                        if not isfree and vesna_essence < 1.0 - 1e-8:
                            if cur + 1.9 * sim.ts + dur - vesna_start_t <= 15. + 1e-8:
                                sim.cast(n, 'normal_chain', cur)
                                sim.push(cur, sim.vesna_normals, cur)
                                cur += 1.9 * sim.ts
                                vesna_essence = min(3.0, vesna_essence + 1.0)
                            else:
                                break
                        if cur + dur - vesna_start_t > 15. + 1e-8:
                            break
                        if isfree:
                            vesna_free = False
                        else:
                            vesna_essence -= 1.0
                        sim.cast(n, 'windborne', cur)
                        sim.push(cur, sim.vesna_sword, lvl, isfree)
                        trace.append(f'{cur:.2f}s Vesna S{lvl}')
                        cur += dur
                        if lvl == 3:
                            vesna_lv3 += 1
                            maximum = cfg['constellations']['c1_max_lv3_swords' if sim.members[n].cons >= 1 else 'c0_max_lv3_swords']
                            if vesna_lv3 == maximum:
                                sim.push(cur, sim.vesna_end_stance, cur)
                            if sim.members[n].cons >= 6 and cur + .65 * sim.ts - vesna_start_t <= 15. + 1e-8:
                                sim.cast(n, 'transpose', cur)
                                sim.push(cur + .1, sim.hit_simple, n, 'C6 Transpose', TALENT, ANEMO, 'na', 1.5, 'free')
                                sim.push(cur + .25, sim.vesna_spirit, 2., 'C6 Transpose spirit', 'skill')
                                cur += .65 * sim.ts
        return cur

    while t < sim.sc.fight_seconds:
        sim._current_cycle = cycle
        sim.tl.cycle_starts.append(t)
        visits = seq.opening if cycle == 0 and seq.opening else seq.loop
        for visit in visits:
            sim._visit_burst_tried = False
            start = sim._enter_field(visit.character, t, last_swap, swap, swap_delay)
            if start is None:
                t = sim.tl.fight
                break
            if start > t + 1e-6:
                trace.append(f'{t:.2f}s wait_swap {start - t:.2f}s -> {visit.character}')
            end = _exec_visit(visit, start, cycle)
            if visit.catch_wait_frames:
                cw = visit.catch_wait_frames / 60.
                trace.append(f'{end:.2f}s {visit.character} catch_wait {cw:.2f}s')
                end += cw
            last_swap, t = sim._finish_segment(visit.character, start, end, cycle, None, 0, apply_wait=False)
        cycle += 1

    sim.tl.cycle_starts.append(t)
    sim.tl.t_end = t
    sim.drive(sim.tl.fight - 1e-8)
    sim.tl.energy_events = sim.ledger.events if sim.ledger else []
    sim.tl.when_available = {n for n, v in stub.q_every.items() if v == WHEN_AVAILABLE}
    sim.tl.er_profile = dict(sim.er)
    sim.tl.end_energy = dict(sim.energy or {})
    closing = tuple(sim.tl.casts[sim.history_casts:])
    windows = tuple((key, tuple(spans)) for key, spans in sim.tl.windows.items())
    sim.tl.finalize(sim.memory, (sim.history, closing, len(sim.tl.rows), windows))
    sim.tl.sequence_trace = tuple(trace)
    return sim.tl


def format_sequence_trace(tl: Timeline, *, max_lines: int = 40) -> str:
    """Human-readable trace of executed actions, actual waits, and skipped optional steps."""
    lines = getattr(tl, 'sequence_trace', ())
    return '\n'.join(lines[:max_lines])


class SequenceContext(FightContext):
    """FightContext adapter evaluating an ActionSequence on the shared simulator & TeamEval."""

    def __init__(self, members, seq: ActionSequence, scenario=BASELINE, roll_budget='high', *, opening_caps=None):
        super().__init__(members, _plan_stub(seq), scenario, roll_budget, opening_caps=opening_caps)
        self.sequence = seq
        self.plan_key = sequence_key(seq)

    def ev(self, gear):
        if self.scenario.require_bursts or self._opening_caps is not None:
            caps = self.er_cap(gear)
        else:
            self._refresh_account()
            caps = None
        profile = self.profile_key(gear)
        if profile not in self._ev_cache:
            geometry = replace(self.scenario, base_bonus='highest', name='geometry')
            tl = simulate_sequence(self.members, self.sequence, geometry, dict(profile))
            self._ev_cache[profile] = TeamEval(tl, self.scenario, self.roll_budget)
            if len(self._ev_cache) > 8:
                self._ev_cache.pop(next(iter(self._ev_cache)))
        if caps is not None:
            self._ev_cache[profile].er_cap = caps
        return self._ev_cache[profile]


def sequence_edits(members: Sequence[Member], seq: ActionSequence, scenario=BASELINE, *,
                   max_edits: int = 64) -> List[ActionSequence]:
    """Generate bounded single-step general edits (inspired by rotationEdits.ts) filtered by legality.

    Edits include: visit swaps/moves, action swaps/insert/delete/replace within a visit,
    optional toggles (Q <-> Q?, E <-> E?), bounded repeat changes, catch waits, and support revisits.
    """
    raw: List[ActionSequence] = []
    loop = seq.loop
    n_visits = len(loop)

    # 1. Swap adjacent visits and move visits (preserving carry last when standard, or exploring general swaps).
    for i in range(n_visits - 1):
        swapped = list(loop)
        swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
        raw.append(replace(seq, loop=tuple(swapped)))
    for i in range(n_visits):
        for j in range(n_visits):
            if abs(i - j) <= 1:
                continue
            moved = [v for k, v in enumerate(loop) if k != i]
            moved.insert(j, loop[i])
            raw.append(replace(seq, loop=tuple(moved)))

    # 2. Intra-visit action edits: swap adjacent actions, toggle optional, delete/replace, adjust repeats, waits.
    for i, v in enumerate(loop):
        acts = v.actions
        for j in range(len(acts)):
            a = acts[j]
            # Swap adjacent actions (e.g. Valeriy Q <-> E/Mortar, Sandrone Q <-> E).
            if j + 1 < len(acts):
                sw = list(acts)
                sw[j], sw[j + 1] = sw[j + 1], sw[j]
                raw.append(replace(seq, loop=loop[:i] + (replace(v, actions=tuple(sw)),) + loop[i + 1:]))
            # Toggle Burst cadence / optionality (strict <-> optional <-> skip).
            if a.kind in ('burst', 'summon_or_burst', 'evernight_seal', 'skill_cancel_burst'):
                for alt_q in (
                    replace(a, optional=not a.optional),
                    a.with_param('every', 2) if a.param('every', 1) == 1 else a.with_param('every', 1),
                ):
                    new_q_map = dict(seq.q_every)
                    new_q_map[v.character] = WHEN_AVAILABLE if alt_q.optional else int(alt_q.param('every', 1))
                    raw.append(replace(
                        seq,
                        loop=loop[:i] + (replace(v, actions=acts[:j] + (alt_q,) + acts[j + 1:]),) + loop[i + 1:],
                        q_every=tuple(sorted(new_q_map.items())),
                    ))
                if len(acts) > 1 and a.kind == 'burst':
                    new_q_map = dict(seq.q_every)
                    new_q_map[v.character] = 0
                    raw.append(replace(
                        seq,
                        loop=loop[:i] + (replace(v, actions=acts[:j] + acts[j + 1:]),) + loop[i + 1:],
                        q_every=tuple(sorted(new_q_map.items())),
                    ))
            # Delete a non-essential action (keeping >= 1 action).
            if len(acts) > 1 and a.kind in ('n1', 'normal_chain', 'skill', 'swirl_weave') and v.character in ('Sucrose', 'Sandrone', 'Vesna'):
                raw.append(replace(seq, loop=loop[:i] + (replace(v, actions=acts[:j] + acts[j + 1:]),) + loop[i + 1:]))
            # Adjust bounded repeats (e.g. Tsaritsa honor_na / honor_tail, Yae skill).
            if a.kind in ('honor_na', 'honor_tail'):
                for delta in (-2, 2):
                    nr = a.repeat + delta
                    if 1 <= nr <= MAX_REPEAT:
                        raw.append(replace(
                            seq,
                            loop=loop[:i] + (replace(v, actions=acts[:j] + (replace(a, repeat=nr),) + acts[j + 1:]),) + loop[i + 1:],
                        ))
            # Adjust parameterized field duration / min beacons on Mitya overload.
            if a.kind == 'overload_field':
                fs = float(a.param('field_s', 12.0))
                mb = int(a.param('min_beacons', 3))
                for nfs in (fs - 2.0, fs + 2.0):
                    if 6.0 <= nfs <= 20.0:
                        raw.append(replace(
                            seq,
                            loop=loop[:i] + (replace(v, actions=acts[:j] + (a.with_param('field_s', nfs),) + acts[j + 1:]),) + loop[i + 1:],
                        ))
                for nmb in (mb - 1, mb + 1):
                    if 1 <= nmb <= 5:
                        raw.append(replace(
                            seq,
                            loop=loop[:i] + (replace(v, actions=acts[:j] + (a.with_param('min_beacons', nmb),) + acts[j + 1:]),) + loop[i + 1:],
                        ))
        # Catch wait edits (0 or 20 frames).
        for wf in (0, 20):
            if wf != v.catch_wait_frames:
                raw.append(replace(seq, loop=loop[:i] + (replace(v, catch_wait_frames=wf),) + loop[i + 1:]))

    # 3. Insert/remove a support revisit visit (never adding a duplicate Burst).
    visit_counts: Dict[str, int] = {}
    for v in loop:
        visit_counts[v.character] = visit_counts.get(v.character, 0) + 1
    for i, v in enumerate(loop):
        if visit_counts[v.character] > 1:
            raw.append(replace(seq, loop=loop[:i] + loop[i + 1:]))
    if len(loop) < MAX_VISITS:
        for m in members:
            if m.name == 'Sucrose':
                revisit_v = Visit('Sucrose', (ActionStep('skill', optional=True), ActionStep('n1', optional=True)))
                for pos in range(len(loop) + 1):
                    raw.append(replace(seq, loop=loop[:pos] + (revisit_v,) + loop[pos:]))

    valid: List[ActionSequence] = []
    seen = {sequence_key(seq)}
    for cand in raw:
        key = sequence_key(cand)
        if key in seen:
            continue
        try:
            validate_sequence(members, cand, scenario)
        except ValueError:
            continue
        seen.add(key)
        valid.append(cand)
        if len(valid) >= max_edits:
            break
    return valid


def _sequence_strategy_key(seq: ActionSequence) -> tuple:
    return (tuple(v.character for v in seq.loop), seq.q_every)


@dataclass(frozen=True)
class SequenceSearchOutcome:
    best_sequence: ActionSequence
    best_dps: float
    best_gear: list
    best_tl: Timeline
    evaluations: int
    screen_evaluations: int
    elapsed_s: float


def search_action_sequences(
    alloc,
    seed_seq: ActionSequence,
    start_gear,
    scenario,
    quality: str = 'high',
    *,
    mode: str = 'diverse',
    beam_width: int = 4,
    max_rounds: int = 3,
    patience: int = 2,
    screen: str = 'full',
    shortlist: int = 8,
    max_evals: Optional[int] = 40,
    time_budget_s: Optional[float] = None,
) -> SequenceSearchOutcome:
    """Search ActionSequences with optional ER screening (#8) and diverse beam selection (#9)."""
    t0 = perf_counter()
    members = alloc.as_members()
    base_ctx = SequenceContext(members, seed_seq, scenario, quality)
    base_gear = _rebalance(base_ctx, start_gear)
    base_ev = base_ctx.ev(base_gear)
    base_dps = float(base_ev.dps(base_gear))
    prices = estimate_er_prices(base_ctx, base_gear) if (screen == 'er' and scenario.require_bursts and base_dps > 0.) else None

    best = (base_dps, seed_seq, base_gear, base_ev.tl)
    beam = [(base_dps, sequence_key(seed_seq), _sequence_strategy_key(seed_seq), seed_seq)]
    visited = {sequence_key(seed_seq)}
    expanded = set()
    evals = 0
    screen_evals = 0
    no_improve = 0
    width = 1 if mode == 'greedy' else beam_width

    def exhausted() -> bool:
        if max_evals is not None and evals >= max_evals:
            return True
        if time_budget_s is not None and (perf_counter() - t0) >= time_budget_s:
            return True
        return False

    for _ in range(max_rounds):
        if exhausted():
            break
        parents = [entry for entry in beam if entry[1] not in expanded]
        if not parents:
            break
        unseen: List[ActionSequence] = []
        rseen = set()
        for _, pkey, _, pseq in parents:
            expanded.add(pkey)
            for cand in sequence_edits(members, pseq, scenario):
                ck = sequence_key(cand)
                if ck in visited or ck in rseen:
                    continue
                rseen.add(ck)
                unseen.append(cand)
        if not unseen:
            break

        to_eval = unseen
        if screen in ('raw', 'er') and scenario.require_bursts and base_dps > 0. and len(unseen) > shortlist * len(parents):
            scored = []
            for cand in unseen:
                if exhausted():
                    break
                cctx = SequenceContext(members, cand, scenario, quality)
                cev = cctx.ev(base_gear)
                raw_s = raw_rotation_score(cev, base_gear)
                screen_evals += 1
                if screen == 'raw':
                    scored.append((True, raw_s, cand))
                else:
                    floors = energy_requirements(cctx, base_gear)
                    delta = 0.
                    ok = True
                    qmap = cand.q_every_dict()
                    for n in cctx.names:
                        cad = qmap.get(n, 1)
                        need = floors.get(n, 1.) if cad > 0 else 1.
                        d = er_delta_cost(prices[n], need, cadence=cad)
                        if not isfinite(d):
                            ok = False
                            delta = inf
                            break
                        delta += d
                    scored.append((ok, (raw_s - delta) if ok else -inf, cand))
            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            to_eval = [item[2] for item in scored[:shortlist * len(parents)]]

        round_entries = []
        improved = False
        for cand in to_eval:
            if exhausted():
                break
            ck = sequence_key(cand)
            visited.add(ck)
            cctx = SequenceContext(members, cand, scenario, quality)
            cgear = _rebalance(cctx, base_gear)
            cev = cctx.ev(cgear)
            cdps = float(cev.dps(cgear))
            evals += 1
            round_entries.append((cdps, ck, _sequence_strategy_key(cand), cand))
            if cdps > best[0] + 1e-6:
                best = (cdps, cand, cgear, cev.tl)
                improved = True

        pool = sorted(list(beam) + round_entries, key=lambda x: x[0], reverse=True)
        dedup = []
        seen_k = set()
        for item in pool:
            if item[1] not in seen_k:
                seen_k.add(item[1])
                dedup.append(item)
        if mode == 'diverse':
            chosen, passed, counts = [], [], {}
            for item in dedup:
                if len(chosen) >= width:
                    break
                if counts.get(item[2], 0) >= 1:
                    passed.append(item)
                    continue
                counts[item[2]] = 1
                chosen.append(item)
            beam = chosen + passed[:width - len(chosen)]
        else:
            beam = dedup[:width]

        if improved:
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= patience:
                break

    return SequenceSearchOutcome(
        best_sequence=best[1],
        best_dps=best[0],
        best_gear=best[2],
        best_tl=best[3],
        evaluations=evals,
        screen_evaluations=screen_evals,
        elapsed_s=perf_counter() - t0,
    )
