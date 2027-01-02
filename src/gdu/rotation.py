"""Event simulation of one fight under Stygian Onslaught style rules.

Every character starts at 0 energy and enemies drop nothing. Energy is tracked live and capped
at the Burst cost, and a Burst only happens when the energy is there. DPS is total damage in
the fight window divided by its length, so the cold start counts.

Output is a Timeline: one row per damage instance with the buffs active when it hit. Energy
Recharge and energy-giving weapons shape the Timeline. All other gear is applied afterwards,
so one Timeline can be scored against many builds.
"""
from __future__ import annotations

import heapq
import itertools
import operator
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kit_buffs, passives
from .data import character, enlightenment, enlightenment_alignments, frame, frames, has_nightsoul, is_liyue, mechanics, talent, HOLDERS, scripted_names, talent_ratio, weapons
from .reactions import Aura, ICD, Polestar, StellarVortex, ReactionEvents
from .energy import EnergyLedger
from .favonius import Opportunity
from .replay import FightMemory
from .mixed_reactions import CRYSTAL_SHIELD_S
from .constants import *
from .kits import base_ranks, bind_kits, init_kits, turn_method

# === Scenario & Plan ==========================================================

# Weapons whose passive gives energy, so they change which Bursts happen.
PINGMO_SIGNATURE = 'pingmo_sig'
ZHONGLI_SIGNATURE = 'zhongli_sig'
CRANE_ECHOING_CALL = "Crane's Echoing Call"
ENERGY_WEAPONS = {
    "Silverdawn", "Whitelake Frostfeather", "Song of the Vigil", "Frostbreath",
    "Favonius Greatsword", "Favonius Sword", "Favonius Codex", "Favonius Warbow", "Favonius Lance",
    PINGMO_SIGNATURE,
    ZHONGLI_SIGNATURE,
    CRANE_ECHOING_CALL,
}

# Cashflow Supervision is here because its ATK SPD changes Wriothesley's timeline.
ENERGY_WEAPONS |= {'Cashflow Supervision', 'Beyond the Chrysalis', 'Exaiphanes Blade', 'Amenoma Kageuchi', 'Prototype Amber', 'Sacrificial Greatsword', 'Sacrificial Sword', 'Sacrificial Fragments', 'Sacrificial Bow', 'Fleuve Cendre Ferryman'}

# Weapons and sets whose data rules change Energy or ER, so the event queue has to know about them.
ENERGY_WEAPONS |= {w['name'] for w in weapons()['alternatives'] if passives.simulated(w.get('rules', ()))}
PASSIVE_SETS = passives.simulated_sets()
# Which attack hit a passive hears about. Anything else in the Normal Attack group counts as a Normal Attack.
ATTACK_HIT = {ATTACK_TYPE['charged']: 'charged_hit', ATTACK_TYPE['plunge']: 'plunge_hit'}
# Aura column of the hit table: 0 for none, otherwise the element's code plus one.
MIXED_ONLY = ('aggravate', 'spread', 'quicken', 'bloom', 'burning', 'electro_charged', 'lunar_bloom', 'lunar_charged', 'lunar_crystallize')
ELEMENT_OF = {name.lower(): code for code, name in ELEMENT_NAMES.items()}
AURA_CODE = {None: 0., **{name.lower(): code + 1. for code, name in ELEMENT_NAMES.items()}}

WHEN_AVAILABLE = -1   # Plan.q_every: Burst whenever the Energy is there (the player's rule, 2026-11-27)


@dataclass(frozen=True)
class Scenario:
    """Uncertain mechanics and timing. Every field is exercised in sensitivity runs."""
    name: str = "baseline"
    base_bonus: str = "stack"
    lament: str = "plus_one"
    toast: str = "on_stellar_hit"
    accolade: str = "live"
    field_duration: float = 7.0  # meropide.cn measured ~7 s at 60 fps (was 6.0, Mobalytics)
    field_grace: float = 1.0  # Radiance buff lingers ~1 s after the Field (meropide.cn)
    timing_scale: float = 1.0
    odette_double_every: int = 1
    sweep_icd: Tuple[int, float] = (3, 2.5)
    crown_icd_free: bool = False
    tsaritsa_particles: int = 5
    danica_particles: int = 5
    danica_entry_particles: int = 2
    alyosha_particles: int = 5  # meropide.cn: the Skill hit gives 5 (was 3, assumed)
    # Seconds by which Stellar damage shortens Tsaritsa's Love Seal each rotation. Prydwen live 7.3 reports 0.2 s per
    # ally Stellar Glimmer hit (15-18 s effective Seal); 3.6 s (16.4 s Seal) aligns with that and GS's 19 s rotation.
    seal_reduction: float = 3.6
    danica_a4_stacks: int = 1
    coda_dot_ticks: int = 3  # meropide.cn: three 172.51% hits before the Stellar finale (was 2)
    fight_seconds: float = 120.0
    enemy_res: float = 0.10
    allow_battle_pass: bool = True
    tsaritsa_cons_scale: float = 1.0
    tsaritsa_love_scale: float = 1.0
    danica_cryo_res_scale: float = 1.0
    danica_flat_scale: float = 1.0
    elevation: str = 'additive'
    tsaritsa_swirl_a4: str = 'all_stellar'
    particle_factor: float = 1.0
    cryo_interval_factor: float = 1.0
    fav_mode: str = 'credit'
    seed: int = 0
    freezeable: bool = False
    # Swirl re-applies the swirled element to the swirled target (gauge swirl_reapply_units). Off by default: sources disagree
    # (results/unified/stygian_moe_clears). Tested against real clears as a hypothesis.
    swirl_reapply: bool = False
    # Every character starts with a full Burst (Spiral Abyss). Off by default: Stygian and dummy fights start at 0 Energy.
    start_full_energy: bool = False
    # On-field Normal and Charged Attack hits give a little flat Energy, at its average (mechanics: general.attack_energy).
    attack_energy: bool = True
    owned_talents: bool = True   # account mode: owned characters use their imported talent levels (False: all level 10)
    swirl_reapply_units: float = 1.0
    quill_reactions: bool = True
    quill_special: bool = False
    sandrone_c1: bool = True
    sandrone_prism_threshold: str = 'strict'
    weapon_phase: float = 0.
    # Seconds on the hovermech before a Burst cancels the Skill. Mobalytics gives 0.3s to fully clear Decoding Power.
    sandrone_e_before_q: float = .3
    # 'inclusive': the beam being fired counts its own C2 stack. 'after': it counts only earlier beams.
    sandrone_c2_stack: str = 'inclusive'
    # Account search: owned limited weapons are available, each weapon has one holder, and these are unavailable.
    account: bool = False
    banned_weapons: Tuple[str,...] = ()
    # True lets the search choose Sandrone's C1+ beam plan instead of using LOCKED_C1_BEAMS.
    free_beams: bool = False
    # Tsaritsa Honor. Live 7.3 (Prydwen): N1-N5 shorten teammates' Seal by 2/4/4/6/6 s. A float applies uniformly per NA.
    honor_seal_per_na: float | Tuple[float, ...] = (2.0, 4.0, 4.0, 6.0, 6.0)
    # True: the Seal's Accolade split gives all three allies' shares to Tsaritsa. False: she keeps only her own.
    honor_accolade_share: bool = True
    # 'replace' follows the talent text and the Crown's table. 'add' keeps the Cryo instance and adds the Stellar one.
    honor_na_stellar: str = 'replace'
    # True: Sealed allies' off-field attacks stop. The text only says that they cannot be switched in.
    honor_seal_stops_allies: bool = False
    # On-field Mitya and Valeriy. Both timings are unpublished, so these values are assumptions.
    gd_beacon_s: float = .35
    val_shell_s: float = 1.
    # Scales Offensive Directive's flat bonus, for testing how much the unmeasured reading matters.
    val_flat_scale: float = 1.
    # Search target from gdu.bosses.BOSSES or gdu.stygian.BOSSES. Empty selects the dummy.
    boss: str = ''
    # True: a Burst cadence (Plan.q_every) is part of the rotation. Once the rotation is fixed, its fight sets an ER threshold
    # per character (gdu.optimizer.fit_er raises gear to it); only builds meeting it count, and a rotation whose threshold
    # can't be met is unrealistic and scores 0 (gdu.evaluate.TeamEval.burst_factor). The player's rule, 2026-11-26.
    require_bursts: bool = False
    # Minimum probability per Favonius-dependent Burst on the chosen timeline.
    min_fav_probability: float = .90
    # Assumed extra input latency once a swap is legal. Timing checks use 60 frames per second.
    swap_delay_frames: int = 0

    def __post_init__(self):
        object.__setattr__(self, 'sweep_icd', tuple(self.sweep_icd))
        object.__setattr__(self, 'banned_weapons', tuple(self.banned_weapons))
        if isinstance(self.honor_seal_per_na, (list, tuple)):
            object.__setattr__(self, 'honor_seal_per_na', tuple(self.honor_seal_per_na))
        if self.boss:
            # Boss searches must pay for planned Bursts. Fixed-gear replays call the boss model directly.
            object.__setattr__(self, 'require_bursts', True)
        if not 0. <= self.min_fav_probability <= 1.:
            raise ValueError('min_fav_probability must be between 0 and 1')
        if not 0 < self.fight_seconds <= 600:
            raise ValueError('fight_seconds must be between 0 and 600 (Stygian fights are 120 s)')
        if type(self.swap_delay_frames) is not int or self.swap_delay_frames < 0:
            raise ValueError('swap_delay_frames must be a nonnegative integer')


# The player's chosen C1+ rotation. Set to None to let the search choose beam plans again.
LOCKED_C1_BEAMS = (6, 6)

BASELINE = Scenario()

# Application sequences that differ from the standard 3 hits / 2.5 s, as (hits, seconds).
# vesna_wind: pinions, Windborne swords and spirit blades share at most 1 application per 2 s (meropide.cn).
SPECIAL_ICD = {'vesna_wind': (10 ** 6, 2.0), 'xiao_skill': (7, .1)}
# Unmeasured for Stellar, so the other reading stays available as a named sensitivity.
HIGHEST_ONLY = Scenario(name="jubilee_highest", base_bonus="highest")


@dataclass
class Plan:
    """What the team does during one rotation."""
    order: Sequence[str]
    ca_beams: Sequence[int]
    # Burst cadence per character: 1 every rotation, 2 every other, 0 never, WHEN_AVAILABLE (-1) whenever the Energy is there.
    # Under Scenario.require_bursts, 1 and 2 are strict (the ER must pay for each), WHEN_AVAILABLE never fails a Burst.
    q_every: Dict[str, int] = field(default_factory=dict)
    sandrone_q_after: int = 0
    vesna_q_early: bool = True
    vesna_extra_normals: int = 0
    opening_order: Sequence[str] = ()
    opening_prime: str = ''
    # When Sandrone Bursts: 'ca' after a Charged Attack, 'skill' right after a Skill, 'start' before her first Charged Attack.
    sandrone_q_mode: str = 'ca'
    # 'honor' puts Tsaritsa on field in Blessing of Honor. honor_pre and honor_tail count Normal Attack steps before her Burst and after Doom.
    tsaritsa_mode: str = 'love'
    honor_pre: int = 0
    honor_tail: int = 0
    # 'overload' puts Mitya on field with an Overloaded core. He stays for mitya_field_s, detonating at mitya_min_beacons.
    mitya_mode: str = 'steady'
    mitya_field_s: float = 12.
    mitya_min_beacons: int = 3
    # Danica has no on-field mode: the Danica carry (Battle Maid) was removed on 2026-11-24. These three fields stay only so
    # saved plans still load; they do nothing.
    danica_mode: str = 'defense'
    danica_field_s: float = 12.
    danica_q_after_e2: bool = True
    # 'Wriothesley', 'Cyno' or 'CMC' puts that character on field for carry_field_s (kits/carries.py).
    carry_mode: str = ''
    carry_field_s: float = 12.
    cyno_wait_endseer: bool = True
    cmc_q_end: bool = True
    # 'n1ca' repeats N1 > Charged Attack (as KQM-style Traveler rotations do); 'n5' repeats the five-hit string.
    cmc_combo: str = 'n5'
    # Seconds of N1 > Charged Attack after the support Traveler's Skill and Burst, from the second rotation on (0 = none).
    cmc_support_ca_s: float = 0.
    # Extra Talent Foreign Permafrost: once per 15 s, the support Traveler spends 3 Ice-Condensed Blade stacks on Charged Attack: Freezing Ice.
    cmc_freezing_ice: bool = True
    # Optional (character, frames) to stay for particles after that character's actions at 60 fps.
    catch_wait: Tuple[str, int] | Tuple[()] = ()
    # Issue #11: Valeriy Skill -> Mortar -> Burst instead of Burst -> Skill -> Mortar.
    valeriy_burst_last: bool = False
    # Issue #12: Opener-only action overrides for cycle 0 (e.g. {'Danica': 'setup_then_burst'}, {'Tsaritsa': 'short_tail_0'}).
    opening_actions: Dict[str, str] = field(default_factory=dict)
    # Issue #13: Optional mid-rotation support revisit splitting a carry's field turn:
    # (carry, support, action, boundary), where action in ('skill', 'skill_if_ready', 'skill_or_n1', 'n1').
    revisit: Tuple[str, str, str, int] | Tuple[()] = ()
    # Issue #14: Explicit legal carry combo token sequences (empty tuple = exact legacy default combo).
    vesna_combo: Tuple[str, ...] = ()
    sandrone_combo: Tuple[str, ...] = ()

    def __post_init__(self):
        self.catch_wait = tuple(self.catch_wait)
        if self.catch_wait and (len(self.catch_wait) != 2 or not isinstance(self.catch_wait[0], str)
                                or type(self.catch_wait[1]) is not int or self.catch_wait[1] < 0):
            raise ValueError('catch_wait must specify a character and a nonnegative integer frame count')
        self.opening_actions = dict(self.opening_actions)
        for name, action in self.opening_actions.items():
            if not isinstance(name, str) or not isinstance(action, str):
                raise ValueError('opening_actions must map character names to action strings')
        self.revisit = tuple(self.revisit)
        if self.revisit:
            if (len(self.revisit) != 4 or not all(isinstance(x, str) for x in self.revisit[:3])
                    or type(self.revisit[3]) is not int or self.revisit[3] < 1):
                raise ValueError('revisit must be (carry, support, action, positive_boundary)')
            if self.revisit[0] == self.revisit[1]:
                raise ValueError('revisit carry and support must be distinct characters')
            if self.revisit[2] not in ('skill', 'skill_if_ready', 'skill_or_n1', 'n1'):
                raise ValueError(f'Unknown revisit action: {self.revisit[2]}')
        self.vesna_combo = tuple(self.vesna_combo)
        if any(not isinstance(tok, str) for tok in self.vesna_combo):
            raise ValueError('vesna_combo entries must be strings')
        self.sandrone_combo = tuple(self.sandrone_combo)
        if any(not isinstance(tok, str) for tok in self.sandrone_combo):
            raise ValueError('sandrone_combo entries must be strings')

    def has_sandrone_burst_slot(self):
        """Whether the selected Burst timing exists in Sandrone's attack sequence."""
        if self.sandrone_combo:
            return any(tok in ('q', 'eq') for tok in self.sandrone_combo)
        return self.sandrone_q_mode == 'start' or (
            self.sandrone_q_mode in ('ca', 'skill') and 0 <= self.sandrone_q_after < len(self.ca_beams)
        )


@dataclass
class Member:
    name: str
    cons: int = 0
    signature: bool = False


# === Timeline =================================================================


class Timeline:
    def __init__(self):
        self.rows: List[dict] = []
        self.casts: List[Tuple[str, str, float]] = []
        self.on_field: List[Tuple[float, float, str]] = []
        self.triggers: Dict[str, List[float]] = {}
        self.conduct_triggers: List[float] = []
        # Beacon refreshes extend Radiance without triggering another reaction.
        self.conduct_refreshes: List[float] = []
        self.conduct_triggers_by_owner: Dict[str, List[float]] = {}
        self.particles: List[Tuple[float, str, float]] = []
        self.flat_energy: List[Tuple[float, str, float, str]] = []
        self.energy_requests: List[Tuple[float, str]] = []
        self.burst_missed: List[Tuple[float, str]] = []
        self.burst_timing_misses: List[Tuple[float, str]] = []
        self.energy_by_source: Dict[Tuple[str, str], float] = {}
        self.energy_wasted: Dict[str, float] = {}
        self.fight: float = 120.0
        self.field_duration: float = 6.0
        self.cycle_starts: List[float] = []
        self.t_end: float = 0.0
        self.names: List[str] = []
        self.members: Dict[str, Member] = {}
        self.plan: Optional[Plan] = None
        self.polestar_samples: List[Tuple[float, float, bool]] = []
        self.arrays: Dict[str, np.ndarray] = {}
        self.boss_windows = {}
        self.window: Tuple[float, float] = (0.0, 0.0)
        self.labels: Optional[np.ndarray] = None
        self.notes: List[str] = []
        self.energy_events = []
        self.favonius_hits: List[Opportunity] = []
        self.end_energy = {}
        self.resource_events = []
        self.swirl_events = []
        self.actions = []
        self.freeze_times: List[float] = []
        self.other_triggers: Dict[str, List[float]] = {}
        self.hp_losses: Dict[str, List[float]] = {}
        # What gdu.replay needs to redo the Energy with other ER values.
        self.energy_capacity: Dict[str, float] = {}
        self.energy_checks: List[Tuple[int, str, float, bool]] = []
        self.er_replayable = False
        # Each character's Swirl triggers, ordinary and Stellar (Sunny Morning Sleep-In counts both).
        self.swirl_triggers: Dict[str, List[float]] = {}
        self.scroll_reactions: List[Tuple[float, str, str, str, bool]] = []
        # Reactions of gdu.mixed_reactions, as (time, character, reaction).
        self.mixed_reactions: List[Tuple[float, str, str]] = []
        self.mixed = False
        self.moonsigns = 0
        self.ascendant = False
        self.nightsoul_windows: Dict[str, List[Tuple[float, float]]] = {}
        self.nightsoul_consume: Dict[str, List[float]] = {}
        # Named states of the characters in gdu.kits.scripted, as (start, end).
        self.windows: Dict[Tuple[str, str], List[Tuple[float, float]]] = {}
        self.scripted: Tuple[str, ...] = ()

    def finalize(self, memory=None, key=None):
        """Turn the recorded rows into arrays, or share the arrays of an identical fight held in memory."""
        self.window = (0.0, self.fight)
        if memory is not None and key in memory.tables:
            self.arrays, self.labels, self.contributors = memory.tables[key]
            self.rows = []
            return
        self._build_table()
        self.rows = []
        if memory is not None:
            memory.remember_table(key, (self.arrays, self.labels, self.contributors))

    def _build_table(self):
        keys = {
            "t", "owner", "kind", "element", "group", "mv_atk", "mv_em", "mult", "toast", "onfield",
            "in_field", "react", "polestar", "stellar", "atk", "dan_ratio", "dan_cap", "em", "cr", "cd", "stellar_cd",
            "elevation", "res", "common", "sakura", "yae_enhanced", "beam",
            "s_odette", "a_odette", "s_tsaritsa", "a_tsaritsa", "s_danica", "a_danica", "s_yae", "a_yae",
            "s_alyosha", "a_alyosha", "s_sandrone", "a_sandrone",
        }
        rows = sorted((r for r in self.rows if 0 <= r['t'] < self.fight), key=lambda r: r["t"])
        keys |= {
            'applied', 'mv_hp', 'reaction', 'quill', 'swirl_radiance', 'vody_hp',
            'cmc_em', 'cmc_stellar', 'far_bonus', 'far_flat', 'cryo_aura',
            'vody_active', 'vody_heal', 'vody_horn', 'wandering', 'active_owner',
            'a1_factor', 'glimpse', 'val_ratio', 'suc_share', 'suc_c6',
            'miz_dd', 'miz_c1', 'esc_c2',
            'attack_type', 'aura', 'aura_units',
        }
        if self.scripted:
            keys.update(('mv_def', 'snap', 'amplify'))
        if self.mixed:
            keys.update(('catalyze', 'lunar', 'amplify'))
        if 'Pingmo' in self.names:
            keys.update(('pingmo_quill', 'pingmo_c6', 'pingmo_panorama', 'pingmo_def_shred'))
        if 'Xianyun' in self.names:
            keys.update(('xianyun_plunge_cr', 'xianyun_plunge_cd', 'xianyun_wave_cd', 'xianyun_quill', 'xianyun_def_shred'))
        if any(ELEMENT[n] == PYRO for n in self.names):
            keys.add('amplify')
        if 'Hu Tao' in self.names:
            keys.update(('hu_tao_add_atk', 'hu_tao_add_hp'))
        if 'Yanfei' in self.names:
            keys.update(('yanfei_c6_cr', 'yanfei_trigger_c6_cr'))
        if 'Shenhe' in self.names:
            keys.update(('shenhe_dmg', 'shenhe_quill', 'shenhe_quill_cd', 'shenhe_c4_crit', 'shenhe_burst_snapshot'))
        if 'Ganyu' in self.names:
            keys.update(('ganyu_burst_snapshot', 'ganyu_burst_ramp', 'ganyu_vulnerability'))
        if 'Chongyun' in self.names:
            keys.update(('chongyun_skill_snapshot', 'chongyun_grand_skill'))
        if 'Zhongli' in self.names:
            keys.add('zhongli_empyrean_res')
        if 'Xiangling' in self.names:
            keys.update(('xiangling_burst_snapshot', 'xiangling_guoba_snapshot'))
        if 'Mavuika' in self.names:
            keys.update(('mavuika_def_shred', 'mavuika_c2_base_atk'))
        if 'Furina' in self.names:
            keys.add('furina_c2_hp')
        if 'Ayaka' in self.names:
            keys.update(('ayaka_burst_snapshot', 'ayaka_def_shred'))
        # One pass over the rows for every scalar column (same values as one list per key).
        klist = sorted(keys)
        # Each row merged over the defaults and read with one itemgetter (C-level), flattened straight into an array.
        kdefaults = dict.fromkeys(klist, 0.0)
        kpick = operator.itemgetter(*klist)
        mat = np.fromiter(itertools.chain.from_iterable(kpick({**kdefaults, **r}) for r in rows), dtype=float,
                          count=len(rows) * len(klist)).reshape(len(rows), len(klist))
        for j, key in enumerate(klist):
            self.arrays[key] = np.ascontiguousarray(mat[:, j])
        self.labels = np.array([r["label"] for r in rows], dtype=object)
        self.contributors = [r.get('contributors', ()) for r in rows]
        # Per-character snapshot arrays, built in one pass over the rows (same values as one list per key and character).
        pkeys = (
            'stellar', 'atk', 'em', 'cr', 'cd', 'stellar_cd', 'elevation', 'res', 'common',
            'dan_ratio', 'dan_cap', 'polestar', 'react', 'in_field', 'onfield', 'quill',
            'cmc_em', 'cmc_stellar', 'far_bonus', 'vody_active', 'vody_heal', 'vody_horn',
            'wandering', 'swirl_radiance', 'cryo_aura', 'suc_share', 'suc_c6',
        )
        if any(n in self.names for n in ('Qingping', 'Keqing', 'Xiao')):
            pkeys += ('er_bonus',)
        if 'Hu Tao' in self.names:
            pkeys += ('hu_tao_atk_ratio', 'hu_tao_c6', 'hu_tao_low_hp')
        if 'Bennett' in self.names:
            pkeys += ('bennett_field',)
        if 'Zhongli' in self.names:
            pkeys += ('accord_hp',)
        n = len(self.names)
        defaults = dict.fromkeys(pkeys, 0.)
        pick = operator.itemgetter(*pkeys)
        table = np.fromiter(
            itertools.chain.from_iterable(pick({**defaults, **st}) for r in rows for st in (r.get('states') or [r] * n)),
            dtype=float, count=len(rows) * n * len(pkeys),
        ).reshape(len(rows), n, len(pkeys))
        for j, key in enumerate(pkeys):
            self.arrays['p_' + key] = np.ascontiguousarray(table[:, :, j].T)
        # Damage counts from the first hit until the fight window ends.
        self.arrays["steady"] = (self.arrays["t"] < self.fight).astype(float)
        if self.scripted or self.mixed or [ELEMENT[n] for n in self.names].count(GEO) >= 2:
            kit_buffs.apply_fixed(self)

    @property
    def duration(self) -> float:
        return self.window[1] - self.window[0]

    @property
    def avg_rotation(self) -> float:
        """Average length of the rotations that started inside the fight window."""
        starts = [s for s in self.cycle_starts if s < self.fight]
        if len(starts) < 2:
            return self.fight
        return (starts[-1] - starts[0]) / (len(starts) - 1)


# === Simulator ================================================================


_MARK_KEYS = {tag: (f's_{tag}', f'a_{tag}') for tag in ('odette', 'tsaritsa', 'danica', 'yae', 'alyosha', 'sandrone')}


class Simulator(ReactionEvents):
    def __init__(
        self,
        members: Sequence[Member],
        plan: Plan,
        scenario: Scenario = BASELINE,
        energy_profile: Optional[Dict[str, tuple]] = None,
        memory: Optional[FightMemory] = None,
    ):
        """Profiles contain ER and weapon, optionally Favonius CR, set and C6 Mizuki's EM.

        Without a profile, energy is unlimited. That is only for testing kit behaviour.
        """
        self.members = {m.name: m for m in members}
        self.names = [m.name for m in members]
        self.owner_id = {n: i for i, n in enumerate(self.names)}
        self.plan = plan
        self.sc = scenario
        self.tl = Timeline()
        self.tl.fight = scenario.fight_seconds
        self.tl.field_duration = scenario.field_duration
        self.tl.scenario = scenario
        self.tl.weapon_phase = scenario.weapon_phase
        self.tl.names = self.names
        self.energy: Optional[Dict[str, float]] = None if energy_profile is None else {n: 0.0 for n in self.names}
        self.er = {n: energy_profile[n][0] for n in self.names} if energy_profile else {}
        self.weapon = {n: energy_profile[n][1] for n in self.names} if energy_profile else {}
        self.pingmo_signature_holders = tuple(n for n, weapon in self.weapon.items() if weapon == PINGMO_SIGNATURE)
        self.crane_holders = tuple(n for n, weapon in self.weapon.items() if weapon == CRANE_ECHOING_CALL)
        self.cr_profile = {n: energy_profile[n][2] if len(energy_profile[n]) > 2 else .5 for n in self.names} if energy_profile else {}
        self.artifact_profile = {n: energy_profile[n][3] if len(energy_profile[n]) > 3 else '' for n in self.names} if energy_profile else {}
        mizuki = (energy_profile or {}).get('Mizuki', ())
        self.mizuki_base_em = mizuki[4] if len(mizuki) > 4 else 0.
        self.ledger = EnergyLedger({n: character(n)['energy_cost'] for n in self.names}, self.er, scenario.fight_seconds) if energy_profile is not None else None
        if self.ledger and scenario.start_full_energy:
            self.ledger.state.update(self.ledger.capacity)
        if self.ledger:
            self.energy = self.ledger.state
        # Seeded Favonius rolls share a random stream with kits, so those fights are always simulated in full.
        self.memory = memory if scenario.fav_mode == 'credit' else None
        self.history = 0
        self.history_casts = 0
        self.rng = {n: np.random.default_rng(scenario.seed + sum((i + 1) * ord(x) for i, x in enumerate(n))) for n in self.names}
        self.fav_credit = {n: 0. for n in self.names}
        self.fav_starspark_normals = {}
        self.weapon_stacks = {n: [] for n in self.names}
        self.passive_rules = self._simulated_passives(scenario)
        self.passive_symbols = {n: [] for n in self.names}
        self.passive_er = {}
        self.passive_last = {}
        if self.ledger:
            self.tl.energy_capacity = dict(self.ledger.capacity)
            # A passive that spends Energy pays an amount that depends on the ER.
            self.tl.er_replayable = not any(rule.get('cost') for rows in self.passive_rules.values() for rule, _, _ in rows)
        self.chrysalis_stage = 0
        self.effects = {}
        self.weapon_refinements = {}
        energy_weapons = ENERGY_WEAPONS.intersection(self.weapon.values())
        if energy_weapons:
            from .weapons import account_refined, owned_weapons, weapon_data
            refined = {}
            if scenario.account:
                self.weapon_refinements = owned_weapons()
                refined = account_refined(self.weapon_refinements)
            self.effects = {w: {**weapon_data(w).get('effect', {}), **refined.get(w, {})} for w in energy_weapons}
        self.proc_last: Dict[Tuple[str, str], float] = {}
        self.fav_hits: Dict[str, int] = {n: 0 for n in self.names}
        self.tl.members = self.members
        self.tl.plan = plan
        self.heap: List = []
        self.seq = 0
        self.has_mitya = "Mitya" in self.names
        self.has_stellar_conduct_linchpin = bool(STELLAR_CONDUCT_LINCHPINS.intersection(self.names))
        self.has_stellar_swirl_linchpin = bool(STELLAR_SWIRL_LINCHPINS.intersection(self.names))
        self.superconduct_until = -1e9
        self.superconduct_damage_times = (-1e9, -1e9)
        lament = scenario.lament if "Tsaritsa" in self.names else "off"
        instant = "Tsaritsa" in self.names and not self.has_mitya and lament != "off"
        self.pole = Polestar(scenario.field_duration, lament=lament, instant_on_prism=instant, grace=getattr(scenario, "field_grace", 0.0))
        self.aura = Aura()
        self.vortex = StellarVortex()
        self.swirl_until = -1e9
        self.wandering_until = -1e9
        self.icd: Dict[str, ICD] = {}
        self.onfield_segments: List[Tuple[float, float, str]] = []
        self.cfg = {n: character(n) for n in self.names}
        self.ts = scenario.timing_scale
        self.cooldown_ready: Dict[Tuple[str, str], float] = {}
        # Runtime state
        self.yae_sakuras: List[dict] = []
        self.yae_ready = False
        self.yae_last_enh = -1e9
        self.yae_c1_until = -1e9
        self.odette_summon = -1e9
        self.odette_double_token = 0
        self.odette_double_sc = False
        self.odette_last_coord = -1e9
        self.snow_until = -1e9
        self.odette_part_last = -1e9
        self.danica_anchor_until = -1e9
        self.danica_coord_last = -1e9
        self.danica_buff_until = -1e9
        self.danica_entry_count = 0
        self.danica_in_maid = False
        self.danica_c2_opener_used = False
        self.danica_c4_last = -1e9
        self.danica_c1_last = -1e9
        self.danica_cleanse = 0.
        self.danica_cleanse_last = -1e9
        self.toast: Dict[str, int] = {n: 0 for n in self.names}
        self.toast_consumed = 0
        self.ts_accolade_until = -1e9
        self.ts_q_until = -1e9
        self.ts_c2_until = -1e9
        self.ts_c6l_last = -1e9
        self.ts_c6l_until = -1e9
        self.ts_c6l_pending = False
        self.ts_seal_until = -1e9
        self.ts_sealed_from = 1e9
        self.ts_crown_token = 0
        self.ts_crown_q = -1e9
        self.ts_share_until = -1e9
        self.ts_honor_from = 1e9
        self.ts_c6h_last = -1e9
        self.ts_c6h_from = 1e9
        self.ts_c6h_until = -1e9
        self.ts_c6h_pending = False
        self.ts_honor_until = -1e9
        self.ts_honor_c2_until = -1e9
        self.mitya_core_until = -1e9
        self.mitya_core_token = 0
        self.beacons = 0
        self.beacon_excess = 0
        self.beacon_gen_until = -1e9
        self.beacon_next = -1e9
        self.beacon_last = -1e9
        self.beacon_consumed = 0
        self.mitya_cr_times: List[float] = []
        self.mitya_c1_last = -1e9
        self.gd_credit = 0.
        self.gd_spent_last = False
        self.val_momentum = 0.
        self.val_first_skill_done = False
        self.val_stacks = 0
        self.val_directive_until = -1e9
        self.val_directive_extra = 0.
        self.val_shell_until = -1e9
        self.val_shell_token = 0
        self.val_a1_gained = 0.
        self.val_c1_last = -1e9
        self.val_em_until = -1e9
        self.val_debuff_until = -1e9
        self.bd_until = -1e9
        self.bd_arc_last = -1e9
        self.bd_polaris_last = -1e9
        self.aly_until = -1e9
        self.aly_mark = False
        self.aly_precision = 0
        self.aly_precision_until = -1e9
        self.aly_c1_last = -1e9
        self.aly_tugarin_token = 0
        self.san_c4_last = -1e9
        self.san_tactics = 0
        self.san_decoding_until = -1e9
        self.san_part_last = -1e9
        self.res_last = -1e9
        self.has_two_electro = sum(ELEMENT[n] == ELECTRO for n in self.names) >= 2
        self.has_two_cryo = sum(ELEMENT[n] == CRYO for n in self.names) >= 2
        self.now = 0.0
        self.processed_until = 0.0
        self.target = 'Vesna' if 'Vesna' in self.names else 'Sandrone'
        self.far_until = -1e9
        self.far_shred_until = -1e9
        self.far_c6_last = -1e9
        self.far_particle_last = -1e9
        self.attack_visit = None
        self.attack_misses = [1.]
        self.attack_waiting = []
        self.cmc_star_until = -1e9
        self.cmc_frost = 0
        self.cmc_em_until = -1e9
        self.cmc_bonus_until = -1e9
        self.cmc_bonus = 0.
        self.vody_until = -1e9
        self.vody_heal_until = -1e9
        self.vody_horn_until = -1e9
        self.vody_shred_until = -1e9
        self.esc_shred_until = -1e9
        self.esc_c1_until = -1e9
        self.esc_c2_stacks = 0
        self.esc_c2_until = -1e9
        self.esc_parfait_token = 0
        self.esc_parfait_end = -1e9
        self.esc_c6_procs = 0
        self.vody_quill_until = -1e9
        self.vody_anemo_until = -1e9
        self.lead = 0
        self.chorus = 0
        self.vody_token = 0
        self.cmc_token = 0
        self.vesna_a1 = 0
        self.vesna_stance_until = -1e9
        self.vesna_essence = 0.
        self.vesna_free = False
        self.vortex_enhance_last = -1e9
        self.qiqi_until = -1e9
        self.qiqi_talisman_until = -1e9
        self.qiqi_coord_last = {}  # per character (meropide.cn)
        self.qiqi_glimpse = 0
        self.qiqi_glimpse_until = -1e9
        self.diona_treasure_until = -1e9
        self.diona_field_until = -1e9
        self._current_cycle = 0
        self._cycle_burst_attempted = set()
        self._visit_burst_tried = False
        self._defer_burst = None
        self._visit_index = 0
        self._visit_total = 1
        self._in_revisit = False
        self.enlightenment_alignments = {n: enlightenment_alignments(n) for n in self.names}
        self.enlightenment_partners = {
            name: tuple(other for other, alignment in self.enlightenment_alignments.items()
                        if name != other and sides and alignment and len(sides | alignment) == 2)
            for name, sides in self.enlightenment_alignments.items()
        }
        self.enlightenment_accord = any(self.enlightenment_partners.values())
        self.tl.enlightenment_accord = self.enlightenment_accord
        self.grand_accord_until = -float('inf')
        self.grand_accord_ready = -float('inf')
        self.enlightenment_casts = {}
        self.party_hp = {n: 1.0 for n in self.names}
        self.natlan_count = sum(has_nightsoul(n) for n in self.names)
        self.fleuve_er_until = {}
        init_kits(self)
        self.tl.scripted = tuple(self.script)
        self.mixed_init()
        self.fixed_cr_buffs = kit_buffs.fixed_cr_buffs(self.tl) if self.energy is not None else []

    # ---- helpers -------------------------------------------------------------
    def push(self, t: float, fn, *args):
        self.seq += 1
        heapq.heappush(self.heap, (t, self.seq, fn, args))

    def owner_on_field(self, name: str, t: float) -> bool:
        # Segments are appended in time order and never overlap, so the newest ones are checked first (same answer).
        for a, b, who in reversed(self.onfield_segments):
            if a <= t < b:
                return who == name
        return False

    def active_char(self, t: float) -> Optional[str]:
        for a, b, who in reversed(self.onfield_segments):
            if a <= t < b:
                return who
        return None

    def mv(self, name, key):
        cfg = self.cfg[name]
        cons = self.members[name].cons
        if name in ('Odette', 'Tsaritsa') and not self.pole.active(self.now) and self.now < self.swirl_until:
            keys = {
                'coda_sc': 'coda_stellar_swirl', 'plume_sc': 'plume_stellar_swirl', 'wing_sc': 'wing_stellar_swirl',
                'crown_sc': 'crown_swirl', 'crown_q_sc': 'support_burst_bonus_crown_swirl', 'triumph_sc': 'triumph_swirl',
                'evernight_sc': 'honor_burst_swirl', 'doom_1': 'doom_swirl_1', 'doom_2': 'doom_swirl_2', 'doom_3': 'doom_swirl_3',
                'honor_sc_1': 'honor_swirl_1', 'honor_sc_2': 'honor_swirl_2', 'honor_sc_3': 'honor_swirl_3',
                'honor_sc_4': 'honor_swirl_4', 'honor_sc_5': 'honor_swirl_5',
            }
            if key in keys:
                value = cfg['swirl_kit']['multipliers'][keys[key]]
                group = cfg.get('talent_group', {}).get(key)
                return value * talent_ratio(cfg, group, cons, self.talent_levels(name))
        return talent(cfg, key, cons, self.talent_levels(name))

    def talent_levels(self, name):
        """The account's talent levels for an owned character (account mode), else None (level 10).

        New pulls and owned characters not built yet are assumed levelled to 10 (user, 2026-11-23)."""
        if not (getattr(self.sc, 'account', False) and getattr(self.sc, 'owned_talents', True)):
            return None
        cache = self.__dict__.setdefault('_talent_levels', {})
        if name not in cache:
            from .owned import talents
            cache[name] = talents().get(name)
        return cache[name]

    def radiance(self, t):
        return self.pole.active(t) or t < self.swirl_until

    def cast(self, name, ability, t):
        if 0 <= t < self.tl.fight:
            self.tl.casts.append((name, ability, t))
            if self.ascendant:
                self.push(t, self.mixed_cast, t, name, ability)
            if self.script_triggers and ability in ('skill', 'burst'):
                self.push(t, self.script_event, f'{ability}_cast', name)
            if self.enlightenment_partners.get(name) and ability in ('skill', 'burst'):
                self.push(t, self.enlightenment_cast, name)
            if self.energy is not None and self.weapon.get(name) in ('Amenoma Kageuchi', 'Prototype Amber', ZHONGLI_SIGNATURE):
                self.push(t, self.weapon_cast_hook, name, ability)
            if self.passive_rules:
                if ability in ('skill', 'coda', 'windborne'):
                    self.push(t, self.passive_event, name, 'skill_cast')
                elif ability == 'burst':
                    self.push(t, self.passive_event, name, 'burst_cast')
                elif ability == 'heal':
                    self.push(t, self.passive_heal, name)
                elif ability == 'shield':
                    self.push(t, self.passive_event, name, 'shield')
            if self.weapon.get(name) == 'Fleuve Cendre Ferryman' and ability in ('skill', 'coda', 'windborne'):
                self.fleuve_er_until[name] = t + 5.0
            if ability == 'heal' and 'Furina' in self.members and name not in ('Bennett', 'Furina', 'Hu Tao'):
                if name in ('Xianyun', 'Escoffier', 'Qiqi') or self.cfg[name].get('script', {}).get('heals') == 'party':
                    for target in self.names:
                        self.change_party_hp(target, 0.35, t, healer=name)
                else:
                    active = self.active_char(t)
                    if active:
                        self.change_party_hp(active, 0.25, t, healer=name)

    def change_party_hp(self, target, delta, t, healer=None):
        old = self.party_hp.get(target, 1.0)
        raw_new = old + delta
        new = min(1.0, max(0.0, raw_new))
        self.party_hp[target] = new
        if healer and healer != 'Furina' and 'Furina' in self.members and target == self.active_char(t) and raw_new > 1.0 + 1e-9:
            self.furina_trigger_endless_waltz(t)
        if abs(new - old) > 1e-9:
            self.tl.hp_changes.setdefault(target, []).append(t)
            if new < old:
                self.tl.hp_losses.setdefault(target, []).append(t)
            if 'Furina' in self.members:
                self.furina_on_hp_change(new - old, t)

    def enlightenment_cast(self, name):
        t = self.now
        self.enlightenment_casts[name] = t
        if t < self.grand_accord_ready:
            return
        cfg = enlightenment()
        if any(t - self.enlightenment_casts.get(other, -float('inf')) <= cfg['grand_accord_window_s']
               for other in self.enlightenment_partners[name]):
            self.grand_accord_until = t + cfg['grand_accord_duration_s']
            self.grand_accord_ready = t + cfg['grand_accord_cd_s']
            self.tl.resource_events.append(dict(t=t, character=name, resource='Grand Accord', value=1))
            if 'Xiao' in self.members:
                self.xiao_grand_accord(t)

    def weapon_cast_hook(self, name, ability):
        t = self.now
        weapon = self.weapon.get(name)
        if weapon == 'Prototype Amber' and ability == 'burst':
            ref = self.weapon_refinements.get(weapon, 5)
            per_tick = 4. + 0.5 * (ref - 1)
            for delay in (2., 4., 6.):
                self.push(t + delay, self.add_flat, t + delay, name, per_tick, weapon)
        if weapon == ZHONGLI_SIGNATURE and ability == 'shield' and is_liyue(name):
            effect = self.effects[weapon]
            if self.proc_ready(name, weapon, effect['liyue_shield_energy_cd_s'] - 1e-9, t):
                self.add_flat(t, name, effect['liyue_shield_energy'], weapon)
        if weapon == 'Amenoma Kageuchi':
            seeds = [x for x in self.weapon_stacks[name] if t - x < 30.]
            if ability in ('skill', 'windborne', 'coda') and self.proc_ready(name, 'seed', 5., t):
                seeds = (seeds + [t])[-3:]
            if ability == 'burst':
                ref = self.weapon_refinements.get(weapon, 5)
                per_seed = 6. * (1. + 0.25 * (ref - 1))
                self.push(t + 2., self.add_flat, t + 2., name, per_seed * len(seeds), weapon)
                seeds = []
            self.weapon_stacks[name] = seeds

    def wait_ready(self, name, ability, t):
        return max(t, self.cooldown_ready.get((name, ability), -1e9))

    def set_cd(self, name, ability, t, cd):
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(name, ability, t, cd)
        self.cooldown_ready[(name, ability)] = t + cd

    # ---- splendor --------------------------------------------------------------
    def splendor_total(self):
        c = self.members["Odette"].cons
        cfg = self.cfg["Odette"]
        extra = cfg["constellations"]["c1_extra_stacks"] if c >= 1 else 0
        return cfg["passives"]["a1_stacks"] + extra

    def splendor(self, name: str, t: float) -> float:
        """Stacks held by a character at time t. Odette drains to others while off-field."""
        if "Odette" not in self.members or t > self.odette_summon + 20.0:
            return 0.0
        total = self.splendor_total()
        rate = 2.0 if self.members["Odette"].cons >= 1 else 1.0
        segs = self.onfield_segments
        memo_key = (t, self.odette_summon, len(segs), segs[-1] if segs else None)
        memo = self.__dict__.get('_splendor_memo')
        if memo is not None and memo[0] == memo_key:
            off = memo[1]
        else:
            off = 0.0
            for a, b, who in segs:
                if who == "Odette":
                    continue
                lo, hi = max(a, self.odette_summon), min(b, t)
                if hi > lo:
                    off += hi - lo
            self._splendor_memo = (memo_key, off)
        moved = min(total, rate * off)
        return total - moved if name == "Odette" else moved

    # === Buff Snapshot ========================================================
    def _snapshot_state(self, t, element):
        """State shared by every character's snapshot of the same hit."""
        ssc = self.pole.active(t)
        ssw = not ssc and t < self.swirl_until
        react, pole_bonus, _ = self.pole.state(t)
        if not ssc:
            react = 1.
            pole_bonus = 0.
        if element not in (CRYO, ELECTRO):
            pole_bonus = 0.
        return self.active_char(t), ssc, ssw, react, pole_bonus, self.aura.element == 'cryo'

    def snapshot(self, name, t, element, state=None, record_sources=True):
        if state is None:
            state = self._snapshot_state(t, element)
        active, ssc, ssw, react, pole_bonus, cryo_aura = state
        in_field = ssc or ssw
        s = dict(react=react, polestar=pole_bonus, in_field=float(in_field))
        stellar, atk, em, cr, cd, sc_cd, elev, res, common = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        if element == NEUTRAL and t < self.superconduct_until:
            res += mechanics()['polestar_table']['physical_res_shred']
        on_field = active == name
        dan_ratio, dan_cap = 0.0, 0.0
        cons = self.__dict__.get('_cons_map')
        if cons is None:
            cons = self._cons_map = {n: self.members[n].cons for n in self.names}
        sources = {}

        def mark(tag, s_before, a_before):
            ks, ka = _MARK_KEYS[tag]
            sources[ks] = stellar - s_before
            sources[ka] = atk - a_before

        s0, a0 = stellar, atk

        # Odette
        if "Odette" in self.members:
            stacks = self.splendor(name, t)
            cfg = self.cfg["Odette"]
            stellar += stacks * cfg["passives"]["a1_per_stack"]
            if cons["Odette"] >= 2:
                atk += stacks * cfg["constellations"]["c2_atk_per_stack"]
                if in_field and t <= self.odette_summon + 20.0 and element in ((CRYO, ELECTRO) if ssc else (CRYO, ANEMO)):
                    res += cfg["constellations"]["c2_res"]
            if t <= self.snow_until:
                if name == "Odette":
                    stellar += cfg["burst_self_bonus"]
                elif cons["Odette"] >= 4:
                    stellar += cfg["burst_self_bonus"] * cfg["constellations"]["c4_other_ratio"]
            if cons["Odette"] >= 6 and stacks > 0:
                elev += cfg["constellations"]["c6_elevation"]
                if name == "Odette":
                    elev += cfg["constellations"]["c6_self_elevation"]

        if record_sources:
            mark("odette", s0, a0)
        s0, a0 = stellar, atk

        # Tsaritsa
        if "Tsaritsa" in self.members:
            cfg = self.cfg["Tsaritsa"]
            c = cons["Tsaritsa"]
            sealed = self.ts_sealed_from <= t <= self.ts_seal_until
            if t <= self.ts_accolade_until:
                mult = cfg["constellations"]["c4_accolade_mult"] if c >= 4 else 1.0
                base_cd = cfg["passives"]["a1_accolade_cd"]
                base_atk = cfg["constellations"]["c1_cryo_atk"] * self.sc.tsaritsa_cons_scale if c >= 1 else 0.0
                base_em = cfg["constellations"]["c1_other_em"] * self.sc.tsaritsa_cons_scale if c >= 1 else 0.0
                honor_sealed = self.ts_honor_from <= t <= self.ts_honor_until
                honor_sharing = self.ts_honor_from <= t <= self.ts_honor_until + cfg["passives"]["a1_share_after_seal_s"]
                if self.sc.honor_accolade_share and honor_sharing:
                    # Honor: Sealed allies' Accolades go to Tsaritsa with each donor's element stat (Cryo ATK / other EM).
                    # C0 dispels the Sealed allies' own copy while Sealed; C1 lets them keep it.
                    if name == "Tsaritsa":
                        cryo_n = sum(1 for m in self.names if ELEMENT[m] == CRYO)
                        other_n = len(self.names) - cryo_n
                        cd += base_cd * mult * len(self.names)
                        atk += base_atk * mult * cryo_n
                        em += base_em * mult * other_n
                    elif not honor_sealed or c >= 1:
                        cd += base_cd * mult
                        if ELEMENT[name] == CRYO:
                            atk += base_atk * mult
                        else:
                            em += base_em * mult
                else:
                    sharing = sealed or t <= self.ts_share_until
                    mode = self.sc.accolade
                    if mode == "live":
                        if name == "Tsaritsa":
                            if not sealed or c >= 1:
                                cd += base_cd * mult
                                atk += base_atk * mult
                        else:
                            cd += base_cd * mult
                            if ELEMENT[name] == CRYO:
                                atk += base_atk * mult
                            else:
                                em += base_em * mult
                            if sharing:
                                unsealed = max(1, len(self.names) - 1)
                                share_mult = cfg["constellations"]["c1_sealed_mult"] if c >= 1 else 1.0
                                share = share_mult / unsealed
                                cd += base_cd * mult * share
                                atk += base_atk * mult * share
                    else:
                        factor = 1.0
                        if name == "Tsaritsa":
                            factor = 0.0 if (sealed and c == 0) else 1.0
                        elif sharing:
                            triple = c >= 1 and mode in ("triple_only", "share_plus_triple")
                            if triple:
                                factor = cfg["constellations"]["c1_sealed_mult"]
                            if mode in ("share_only", "share_plus_triple") or c == 0:
                                factor += 1.0 / max(1, len(self.names) - 1)
                        cd += base_cd * mult * factor
                        if ELEMENT[name] == CRYO:
                            atk += base_atk * mult * factor
                        else:
                            em += base_em * mult * factor
            if t <= self.ts_q_until:
                stellar += cfg["burst_love_stellar_bonus"] * self.sc.tsaritsa_love_scale
            if c >= 2:
                elev += cfg["constellations"]["c2_elevation"] * self.sc.tsaritsa_cons_scale
                if t <= self.ts_c2_until:
                    sc_cd += cfg["constellations"]["c2_love_stellar_cd"] * self.sc.tsaritsa_cons_scale
            if c >= 6 and t <= self.ts_c6l_until:
                elev += cfg["constellations"]["c6_elevation"]
            if c >= 6 and name == "Tsaritsa" and self.ts_c6h_from <= t <= self.ts_c6h_until:
                elev += cfg["constellations"]["c6_honor_self_elevation"]

        if record_sources:
            mark("tsaritsa", s0, a0)
        s0, a0 = stellar, atk

        # Danica
        if "Danica" in self.members and t <= self.danica_anchor_until:
            cfg = self.cfg["Danica"]
            c = cons["Danica"]
            in_maid = self.danica_in_maid
            if name == 'Danica' and in_maid and self.danica_entry_count > 0:
                atk += cfg['passives']['a4_entry_atk'] * min(self.sc.danica_a4_stacks, self.danica_entry_count)
            res_e = cfg["passives"]["a1_electro_res"]
            res_c = 0.0
            if ssc:
                res_e += cfg["passives"]["a1_rad_electro_res"]
                res_c += cfg["passives"]["a1_rad_cryo_res"] * self.sc.danica_cryo_res_scale
            if element == ELECTRO:
                res += res_e
            elif element == CRYO:
                res += res_c
            if in_maid and t <= self.danica_buff_until:
                m = (cfg["constellations"]["c1_defense_mult"] if c >= 1 else 1.0) * self.sc.danica_flat_scale
                dan_ratio = cfg["burst_atk_ratio"] * m
                dan_cap = cfg["burst_atk_cap"] * m
            if c >= 6 and (element == ELECTRO or (not ssw and element != ANEMO)):
                elev += cfg["constellations"]["c6_elevation"]

        # Mitya
        if "Mitya" in self.members and t <= self.mitya_core_until:
            cfg = self.cfg["Mitya"]
            c = cons["Mitya"]
            overloaded = self.plan.mitya_mode == "overload"
            if not overloaded:
                em += self.live_beacons(t) * cfg["passives"]["a1_em_per_beacon"]
            if c >= 1 and on_field:
                cd += cfg["constellations"]["c1_active_cd"]
            if c >= 2:
                if overloaded:
                    em += cfg["constellations"]["c2_overload_active_em"] if on_field else 0.0
                else:
                    em += cfg["constellations"]["c2_team_em"]
                if ssc and element in (CRYO, ELECTRO):
                    res += cfg["constellations"]["c2_res"]
            if name == "Mitya":
                recent = [x for x in self.mitya_cr_times if t - x <= cfg["passives"]["a4_duration_s"]]
                cr += min(len(recent), cfg["passives"]["a4_max_stacks"]) * cfg["passives"]["a4_cr_per_beacon"]
        if "Mitya" in self.members and cons["Mitya"] >= 6:
            elev += self.cfg["Mitya"]["constellations"]["c6_elevation"]

        if record_sources:
            mark("danica", s0, a0)
        s0, a0 = stellar, atk

        # Yae
        if "Yae" in self.members and cons["Yae"] >= 1 and t <= self.yae_c1_until:
            cfg = self.cfg["Yae"]
            stellar += cfg["constellations"]["c1_bonus"]
            if element == ELECTRO:
                common += cfg["constellations"]["c1_bonus"]

        if record_sources:
            mark("yae", s0, a0)
        s0, a0 = stellar, atk

        # Alyosha, on-field character only
        if "Alyosha" in self.members and on_field and t <= self.aly_precision_until and self.aly_precision > 0:
            cfg = self.cfg["Alyosha"]
            stack = self.aly_precision
            atk += stack * self.mv("Alyosha", "precision_atk")
            if in_field:
                stellar += stack * cfg["passives"]["fray_stellar_bonus"]
            if stack >= cfg["constellations"]["c6_stacks"]:
                em += cfg["constellations"]["c6_active_em"]

        if record_sources:
            mark("alyosha", s0, a0)
        s0, a0 = stellar, atk

        # Sandrone
        if "Sandrone" in self.members:
            cfg = self.cfg["Sandrone"]
            c = cons["Sandrone"]
            if c >= 1 and t <= self.san_decoding_until and self.sc.sandrone_c1:
                stellar += cfg["constellations"]["c1_stellar_bonus"]
            if c >= 6 and name == "Sandrone":
                elev += cfg["constellations"]["c6_elevation"]
        if record_sources:
            mark("sandrone", s0, a0)
            sources["dan_flat_ratio"] = dan_ratio

        # Cryo resonance against a Cryo-affected target
        if self.has_two_cryo and cryo_aura:
            cr += mechanics()["general"]["cryo_resonance_cr"]

        if 'Qiqi' in self.members and in_field:
            cfg = self.cfg['Qiqi']
            if t < self.qiqi_until:
                stellar += cfg['passives']['herald_reaction_bonus']
            if name == 'Qiqi' and cons['Qiqi'] >= 2:
                atk += cfg['constellations']['c2_atk']
        if 'Diona' in self.members and on_field and t < self.diona_field_until and cons['Diona'] >= 6:
            cfg = self.cfg['Diona']
            em += cfg['constellations']['c6_em']
            if in_field:
                stellar += cfg['constellations']['c6_reaction_bonus']

        vesna_swirl = name == 'Vesna' and t < self.swirl_until
        if name == 'Vesna':
            vc = cons['Vesna']
            if vesna_swirl:
                count = sum(ELEMENT[n] in (CRYO, ANEMO) for n in self.names)
                atk += .06 * count * (3 if vc >= 4 else 1)
                em += 25 * (4 - count) * (3 if vc >= 4 else 1)
            if vc >= 1 and t < self.vesna_stance_until:
                stellar += .20
            if vc >= 2 and self.vesna_a1 >= 6:
                atk += .40
            if vc >= 6:
                elev += .20
        if 'Beidou' in self.members and cons['Beidou'] >= 6 and t <= self.bd_until:
            bcfg = self.cfg['Beidou']['constellations']
            if element == ELECTRO:
                res += bcfg['c6_electro_res']
            if ssc:
                if element == CRYO:
                    res += bcfg['c6_rad_cryo_res']
                if on_field:
                    em += bcfg['c6_rad_active_em']
        if 'Valeriy' in self.members:
            vcfg = self.cfg['Valeriy']['constellations']
            if cons['Valeriy'] >= 2 and t <= self.val_em_until:
                em += vcfg['c2_team_em']
            if cons['Valeriy'] >= 6 and element == ELECTRO and t <= self.val_debuff_until:
                cr += vcfg['c6_electro_cr']
                sc_cd += vcfg['c6_stellar_cd']
        cmc_em = 0.
        cmc_bonus = 0.
        far_bonus = 0.
        if 'CMC' in self.members:
            if cons['CMC'] >= 2 and on_field and t < self.cmc_em_until:
                cmc_em = 120. if in_field else 60.
            if t < self.cmc_bonus_until and name != 'CMC':
                cmc_bonus = self.cmc_bonus
            em += cmc_em
            stellar += cmc_bonus
        if 'Faruzan' in self.members:
            if element == ANEMO:
                if t < self.far_shred_until:
                    res += .30
                if t < self.far_until:
                    far_cfg = self.cfg['Faruzan']
                    far_bonus = far_cfg['passives']['anemo_dmg_bonus_level10'] * talent_ratio(far_cfg, 'burst', cons['Faruzan'], self.talent_levels('Faruzan'))
        suc_share = 0.
        suc_c6 = 0.
        if 'Sucrose' in self.members and name != 'Sucrose':
            # Sucrose A1 (+50 EM to the swirled element's members), A4 (share of her EM, resolved in evaluate), C6 (absorbed element DMG).
            if t < self.suc_a1_until.get(ELEMENT[name], -1e9):
                em += self.cfg['Sucrose']['passives']['a1_em']
            if t < self.suc_share_until:
                suc_share = 1.
        if 'Sucrose' in self.members and t < self.suc_c6_until and element == self.suc_c6_elem:
            suc_c6 = self.cfg['Sucrose']['constellations']['c6_absorbed_dmg']
        miz_dd = 0.
        if 'Mizuki' in self.members:
            # Mizuki (kits/mizuki.py): A4 EM for herself, C2 RES shred in Dreamdrifter. EM-scaled buffs are resolved in evaluate.
            mcfg = self.cfg['Mizuki']
            if self.miz_dd(t):
                miz_dd = 1.
                if cons['Mizuki'] >= 2 and element in (CRYO, ELECTRO, HYDRO, ANEMO):
                    res += mcfg['constellations']['c2_res']
            if name == 'Mizuki' and t < self.miz_a4_until:
                em += mcfg['passives']['a4_em']
        if 'Escoffier' in self.members and element in (CRYO, HYDRO) and t < self.esc_shred_until:
            # Escoffier A4 (kits/escoffier.py): Hydro/Cryo RES shred by the party's Hydro and Cryo member count.
            count = sum(ELEMENT[n] in (CRYO, HYDRO) for n in self.names)
            res += self.cfg['Escoffier']['passives']['a4_shred_by_hydro_cryo_count'][min(4, count)]
        if 'Escoffier' in self.members and element == CRYO and t < self.esc_c1_until:
            cd += self.cfg['Escoffier']['constellations']['c1_cryo_cd']
        vactive = 'Vody' in self.members and t < self.vody_until
        wandering = (self.vortex.active is not None and self.vortex.active.get('wandering', False)) or t < self.wandering_until
        if 'Vody' in self.members:
            vc = cons['Vody']
            if element == ANEMO and t < self.vody_anemo_until:
                res += .35
            elif element in (CRYO, HYDRO) and t < self.vody_shred_until:
                res += .30
            if vc >= 2 and t < self.vody_horn_until and (on_field or vc >= 6):
                if wandering:
                    sc_cd += .60
                elif element in (CRYO, HYDRO):
                    cd += .50
            if vc >= 6 and vactive:
                elev += .25
                if element in (CRYO, HYDRO):
                    common += .60

        if 'Xiao' in self.members:
            xiao_atk, xiao_cd = self.xiao_buffs(t, name)
            atk += xiao_atk
            cd += xiao_cd
        if 'Shenhe' in self.members:
            shenhe_atk, shenhe_dmg, shenhe_cd, shenhe_res = self.shenhe_buffs(t, name, element, on_field)
            atk += shenhe_atk
            common += shenhe_dmg
            cd += shenhe_cd
            res += shenhe_res
        if 'Qingping' in self.members:
            foresight = self.qingping_foresight(name, t)
            cr += foresight
            common += foresight + self.qingping_c2_damage(name, t)
        if 'Xianyun' in self.members:
            xianyun_atk, xianyun_res = self.xianyun_buffs(t, name, element)
            atk += xianyun_atk
            res += xianyun_res
            if t < self.xianyun_def_until:
                s['xianyun_def_shred'] = self.cfg['Xianyun']['constellations']['c6_def_shred']
        if any(n in self.members for n in ('Qingping', 'Keqing', 'Xiao')):
            s['er_bonus'] = self.kit_er_bonus(name, t)
        if 'Keqing' in self.members:
            keqing_atk, keqing_em, keqing_cr, keqing_cd, keqing_dmg = self.keqing_buffs(name, t, element)
            atk += keqing_atk
            em += keqing_em
            cr += keqing_cr
            cd += keqing_cd
            common += keqing_dmg
        if 'Yelan' in self.members:
            yelan_em, yelan_dmg = self.yelan_buffs(t, on_field)
            em += yelan_em
            common += yelan_dmg
        if 'Ganyu' in self.members:
            ganyu_atk, ganyu_dmg, ganyu_cd, ganyu_res, ganyu_cr = self.ganyu_buffs(name, t, element, on_field)
            atk += ganyu_atk
            common += ganyu_dmg
            cd += ganyu_cd
            res += ganyu_res
            cr += ganyu_cr
        if 'Chongyun' in self.members:
            chongyun_cd, chongyun_res = self.chongyun_buffs(t, name, element)
            cd += chongyun_cd
            res += chongyun_res
        if 'Wriothesley' in self.members or 'Cyno' in self.members or self._hx:
            d = self.carry_buffs(name, t, element, on_field, ssc)
            stellar += d['stellar']
            atk += d['atk']
            em += d['em']
            cr += d['cr']
            cd += d['cd']
            common += d['common']
        if 'Hu Tao' in self.members or 'Yanfei' in self.members:
            pyro = self.pyro_liyue_buffs(name, t, element)
            common += pyro['common']
            cr += pyro['cr']
            cd += pyro['cd']
            if name == 'Hu Tao':
                for key in ('hu_tao_atk_ratio', 'hu_tao_c6', 'hu_tao_low_hp'):
                    s[key] = pyro[key]
        if 'Pingmo' in self.members:
            ping_atk, ping_cd, panorama, defense = self.pingmo_buffs(name, t)
            atk += ping_atk
            cd += ping_cd
            s.update(pingmo_panorama=float(panorama), pingmo_def_shred=defense)
        if 'Zhongli' in self.members:
            zl_dmg, zl_cd, zl_res, zl_emp_res, s['accord_hp'] = self.zhongli_buffs(t, name, on_field)
            common += zl_dmg
            cd += zl_cd
            res += zl_res
            s['zhongli_empyrean_res'] = zl_emp_res
        if 'Bennett' in self.members:
            ben_field, ben_c6 = self.bennett_buffs(name, t, element, on_field)
            s['bennett_field'] = ben_field
            common += ben_c6
        if 'Xiangling' in self.members:
            xl_atk, xl_dmg, xl_res = self.xiangling_buffs(name, t, element, on_field)
            atk += xl_atk
            common += xl_dmg
            res += xl_res
        if 'Furina' in self.members:
            fur_dmg, fur_c2_hp = self.furina_buffs(name, t)
            common += fur_dmg
            s['furina_c2_hp'] = fur_c2_hp
        if 'Mavuika' in self.members:
            mav_atk, mav_dmg, mav_def, mav_base = self.mavuika_buffs(name, t, on_field)
            atk += mav_atk
            common += mav_dmg
            s['mavuika_def_shred'] = mav_def
            s['mavuika_c2_base_atk'] = mav_base
        if 'Ayaka' in self.members:
            ay_dmg, ay_def = self.ayaka_buffs(name, t, element)
            common += ay_dmg
            s['ayaka_def_shred'] = ay_def
        s.update(
            stellar=stellar, atk=atk, em=em, cr=cr, cd=cd, stellar_cd=sc_cd,
            elevation=elev, res=res, common=common, dan_ratio=dan_ratio, dan_cap=dan_cap,
            onfield=float(on_field), cmc_em=cmc_em, cmc_stellar=cmc_bonus,
            far_bonus=far_bonus, suc_share=suc_share, suc_c6=suc_c6,
            swirl_radiance=float(ssw or vesna_swirl), vody_active=float(vactive),
            vody_heal=float(t < self.vody_heal_until), vody_horn=float(t < self.vody_horn_until),
            wandering=float(wandering), cryo_aura=float(cryo_aura),
            **sources,
        )
        if 'Mizuki' in self.members:
            s['miz_dd'] = miz_dd
        return s

    def can_afford(self, name, slack=1e-9):
        """Whether the character has the Energy for their Burst now. Kits must ask here, so that gdu.replay sees the answer."""
        if self.energy is None:
            return True
        needed = self.cfg[name]['energy_cost'] - slack
        passed = self.energy[name] >= needed
        self.tl.energy_checks.append((len(self.ledger.events), name, needed, passed))
        return passed

    def _hit_states(self, t, name, label, kind, element, multipliers, state):
        """Everyone's buffs for this hit, from memory if the fight so far has been seen before.

        Buffs recorded on the hit table depend only on earlier casts, hits and time on field. Gear-based ER passives
        are added during evaluation and excluded from kit_er_bonus, so cached hit states and tables never leak weapon ER.
        """
        if self.memory is not None:
            casts = tuple(self.tl.casts[self.history_casts:])
            self.history_casts += len(casts)
            turn = None
            if self.onfield_segments:
                a, b, who = self.onfield_segments[-1]
                turn = len(self.onfield_segments), a, min(b, t), who
            self.history = hash((self.history, t, name, label, kind, element, multipliers, casts, turn))
            states = self.memory.recall(self.history)
            if states is not None:
                return states
        states = [self.snapshot(n, t, element, state, record_sources=n == name) for n in self.names]
        if self.memory is not None:
            self.memory.remember(self.history, states)
        return states

    # === Hit Recording ========================================================
    def add_hit(self, t, name, label, kind, element, group, mv_atk=0.0, mv_em=0.0, mult=1.0, extra=None, apply_tag=None):
        """Record one damage instance and process its element application.

        Aura, Polestar and Beacon state all assume time only moves forward, so a hit dated
        in the future is queued rather than processed early.
        """
        if t >= self.tl.fight:
            return None
        if t > self.now + 1e-9:
            self.push(t, self.add_hit, t, name, label, kind, element, group, mv_atk, mv_em, mult, extra, apply_tag)
            return None
        if self.sc.honor_seal_stops_allies and name != 'Tsaritsa' and self.ts_honor_from <= t <= self.ts_honor_until:
            return None
        assert t >= self.processed_until - 1e-9, f"hit at {t} processed after {self.processed_until}"
        self.processed_until = max(self.processed_until, t)
        overridable_infusion = name == 'Keqing' and element == ELECTRO
        if kind == TALENT and group == 'na' and (element == NEUTRAL or overridable_infusion) and 'Chongyun' in self.members:
            if self.chongyun_infuses(name, t):
                element = CRYO
                apply_tag = apply_tag or f'{name}_chongyun_infusion'
        if kind == TALENT and group == 'na' and (element == NEUTRAL or overridable_infusion or element == CRYO) and 'Bennett' in self.members:
            if name not in ('Hu Tao', 'Mavuika', 'Xiao', 'Cyno', 'Ganyu', 'Wriothesley', 'Chongyun') and self.bennett_infuses(name, t):
                element = PYRO
                is_plunge = bool(extra and extra.get('attack_type') == 'plunge')
                apply_tag = apply_tag or ('free' if is_plunge else f'{name}_bennett_infusion')
        self._cur = (name, label, kind)
        aura_left = self.aura.gauge - self.aura.rate * (t - self.aura.t)
        prior = self.aura.element if self.aura.element and aura_left > 0. else None
        state = self._snapshot_state(t, element)
        states = self._hit_states(t, name, label, kind, element, (mv_atk, mv_em, mult), state)
        self._cur = None
        owner_idx = self.owner_id[name]
        if name == 'Ganyu' and getattr(self, '_ganyu_burst_snap_override', None) is not None:
            states[owner_idx] = dict(self._ganyu_burst_snap_override)
        if name == 'Xiangling' and getattr(self, '_xiangling_guoba_snap_override', None) is not None:
            states[owner_idx] = dict(self._xiangling_guoba_snap_override)
        if name == 'Ayaka' and getattr(self, '_ayaka_burst_snap_override', None) is not None:
            states[owner_idx] = dict(self._ayaka_burst_snap_override)
        snap = states[owner_idx]
        keqing_present = 'Keqing' in self.members
        if keqing_present:
            snap['common'] += self.keqing_team_talent_bonus(t, name, kind, group)
            prior_aura = self.aura.element if self.aura.gauge > self.aura.rate * (t - self.aura.t) else None
        if extra and 'crit_dmg_bonus' in extra:
            snap['cd'] += extra['crit_dmg_bonus']
        swirl_damage = state[2]
        if kind == STELLAR:
            # Direct Anemo and Electro Stellar hits have a fixed reaction type. Cryo can use either Radiance.
            swirl_damage = element == ANEMO or (element == CRYO and state[2])
            if swirl_damage:
                snap['react'] = 1.
        if extra and "common" in extra:
            extra = {**extra, "common": extra["common"] + snap["common"]}
        row = dict(
            t=t, owner=owner_idx, kind=kind, element=element, group=GROUP[group],
            label=f"{name}: {label}", mv_atk=mv_atk, mv_em=mv_em, mult=mult, toast=0.0,
            reaction=float(swirl_damage),
            active_owner=self.owner_id.get(state[0], -1),
            aura=AURA_CODE[prior],
            **snap,
        )
        row['val_ratio'] = self.val_directive(t, name, label, kind, element)
        self.val_momentum_hit(t, name, element)
        if extra:
            row.update(extra)
            states[owner_idx].update({k: v for k, v in extra.items() if k in states[owner_idx]})
        row['attack_type'] = ATTACK_TYPE[row.get('attack_type', 'normal')]
        row['states'] = states
        triggered = False
        reaction_name = None
        if kind in (TALENT, LUNAR) and apply_tag is not None:
            triggered, reaction_name = self.apply_element(t, name, element, apply_tag, row)
        if kind == STELLAR:
            self.on_stellar_damage(t, name, row)
        row['quill'] = self.consume_quill(name, t, kind, element)
        row['states'][owner_idx]['quill'] = row['quill']
        if 'Pingmo' in self.members:
            row['pingmo_quill'] = self.pingmo_quill_ratio(t, name, kind, group, state[0] == name)
        if 'Escoffier' in self.members:
            row['esc_c2'] = self.esc_c2_ratio(t, name, kind, element, group)
            self.esc_on_hit(t, name, kind, group, row)
        if 'Shenhe' in self.members:
            self.shenhe_on_hit(t, name, kind, element, group, row)
        if 'Xianyun' in self.members:
            self.xianyun_on_hit(t, name, kind, group, row)
        if 'Ganyu' in self.members:
            row['ganyu_vulnerability'] = self.ganyu_vulnerability(t)
        if 'Chongyun' in self.members:
            row['chongyun_grand_skill'] = self.chongyun_grand_accord_damage(t, name, group)
            self.chongyun_on_hit(t, name, kind, row)
        if kind == TALENT and element == ANEMO and t < self.far_until and self.proc_ready(name, 'Faruzan A4', .8, t):
            row['far_flat'] = 1.
        self.tl.rows.append(row)
        if self.mixed and kind in (TALENT, LUNAR) and apply_tag is not None:
            self.touch_cores(t, name, element)
        if self.pingmo_signature_holders and group == 'na' and kind in (TALENT, STELLAR):
            self.pingmo_signature_energy(t)
        if self.crane_holders and group == 'na' and kind == TALENT and row['attack_type'] == ATTACK_TYPE['plunge']:
            self.crane_refund(t)
        if kind == STELLAR and 'CMC' in self.members:
            self.cmc_blade_gain(t)
        self.after_hit(t, name, element, kind, group, triggered, row['attack_type'])
        if group == 'na' and kind == TALENT:
            self.attack_hit_energy(t, name, row['attack_type'])
        self.energy_hooks(t, name, kind, triggered, group, hit=row)
        if 'Qingping' in self.members:
            self.qingping_on_hit(t, name, label, kind)
        if 'Yelan' in self.members:
            self.yelan_after_hit(t, name, kind, group, label, row)
        if self.script_triggers:
            self.script_event('hit', name, group, row['attack_type'], element, label=label, normal_input=row.get('triggers_normal', False))
        if keqing_present:
            self.keqing_after_hit(t, name, kind, group, triggered, prior_aura, row.get('applied', False), reaction_name)
        if 'Pingmo' in self.members:
            self.pingmo_trigger(t, name, label, kind, group)
        if 'Zhongli' in self.members:
            self.zhongli_on_hit(t, name, label, kind)
        if 'Mavuika' in self.members:
            self.mavuika_on_hit(t, name, group, kind)
        if self.natlan_count and element != NEUTRAL:
            nb_cd = {1: 18.0, 2: 12.0}.get(self.natlan_count, 9.0)
            if self.proc_ready('party', 'Nightsoul Burst', nb_cd - 1e-9, t):
                for member_name in self.names:
                    if self.artifact_profile.get(member_name) == 'Scroll':
                        self.add_flat(t, member_name, 6.0, 'Scroll 2pc')
                if 'Mavuika' in self.members:
                    self.mavuika_on_nightsoul_burst(t)
                if self.script_triggers:
                    self.script_event('nightsoul_burst', name)
        return row

    # ---- energy ------------------------------------------------------------------
    def kit_er_bonus(self, name, t):
        """Additive kit-only ER at a given hit (excludes weapon passives evaluated in gdu.evaluate)."""
        bonus = self.qingping_foresight(name, t) if 'Qingping' in self.members else 0.
        if 'Keqing' in self.members:
            bonus += self.keqing_er_bonus(name, t)
        if name == 'Xiao':
            bonus += self.xiao_offfield_er(name, t)
        return bonus

    def er_bonus(self, name, t):
        """Additive kit and temporary weapon ER at a given particle arrival."""
        bonus = self.kit_er_bonus(name, t)
        if t < self.fleuve_er_until.get(name, -float('inf')):
            bonus += 0.32
        for value, count, until in self.passive_er.get(name, {}).values():
            if t <= until:
                bonus += value * count
        return bonus

    def _simulated_passives(self, scenario):
        """Rules from gdu.passives that change Energy or ER, as (rule, refinement, tag) per character."""
        if self.energy is None:
            return {}
        from . import passives
        from .weapons import refinement_in

        out = {}
        for n in self.names:
            weapon = self.weapon.get(n)
            rows = []
            if weapon:
                r = refinement_in(weapon, scenario)
                rows += [(rule, r, f'{weapon} {k}') for k, rule in enumerate(passives.simulated(passives.weapon_rules(weapon)))]
            aset = self.artifact_profile.get(n)
            if aset in PASSIVE_SETS:
                rows += [(rule, 1, f'{aset} {k}') for k, rule in enumerate(passives.simulated(passives.set_rules(aset)))]
            if rows:
                out[n] = rows
        return out

    def passive_heal(self, healer):
        """Tell healing passives who healed and who was healed."""
        from .passives import healing_reach

        healed = {healer}
        reach = healing_reach(healer)
        if reach == 'party':
            healed.update(self.names)
        elif reach == 'active':
            healed.add(self.active_char(self.now))
        for n in self.passive_rules:
            if n == healer:
                self.passive_event(n, 'heals')
            if n in healed:
                self.passive_event(n, 'healed')
            if n in healed or n == healer:
                self.passive_symbols[n].append(self.now)

    def passive_event(self, name, trigger):
        """Pay out one character's Energy and ER passives for this trigger."""
        from .passives import at_refinement

        t = self.now
        self.passive_last[name, trigger] = t
        for rule, r, tag in self.passive_rules.get(name, ()):
            triggers = rule['on'] if isinstance(rule['on'], list) else [rule['on']]
            if trigger not in triggers:
                continue
            icd = at_refinement(rule.get('icd', 0.), r)
            if t - self.proc_last.get((name, tag), -1e9) < icd - 1e-9:
                continue
            if 'within' in rule and t - self.passive_last.get((name, rule['within']['on']), -1e9) > rule['within']['duration']:
                continue
            if 'bond' in rule:
                self.proc_last[(name, tag)] = t
                self.script_effect(name, {'count': 'bond', 'add': rule['bond'], 'max': 2.}, t, tag)
                self.script_effect(name, {'bond': 1}, t, tag)
                continue
            if rule.get('stat') == 'er':
                _, count, until = self.passive_er.setdefault(name, {}).get(tag, (0., 0, -1e9))
                count = min(rule.get('stacks', 1), count + 1 if t <= until else 1)
                self.passive_er[name][tag] = (at_refinement(rule['value'], r), count, t + rule['duration'])
                self.proc_last[(name, tag)] = t
                continue
            amount = at_refinement(rule['energy'], r)
            if rule.get('special') == 'symbols':
                held = min(3, sum(t - x <= 30. for x in self.passive_symbols[name]))
                if not held:
                    continue
                self.passive_symbols[name] = []
                amount *= held
            if rule.get('needs') and self.energy[name] < rule['needs']:
                continue
            self.proc_last[(name, tag)] = t
            if 'log' in rule:
                self.tl.resource_events.append(dict(t=t, character=name, resource=rule['log'], value=1))
            if rule.get('cost'):
                self.add_flat(t, name, -min(rule['cost'], self.energy[name]), tag)
            targets = self.names if rule.get('to') in ('others', 'bow_catalyst') else [name]
            for target in targets:
                if rule.get('to') == 'others' and target == name:
                    continue
                if rule.get('to') == 'bow_catalyst' and character(target)['weapon_type'] not in ('bow', 'catalyst'):
                    continue
                for delay in rule.get('delays', [0.]):
                    if delay:
                        self.push(t + delay, self.add_flat, t + delay, target, amount, tag)
                    elif amount:
                        self.add_flat(t, target, amount, tag)

    def gain_energy(self, name: str, base: float, source: str, is_particle: bool):
        """Add energy, capped at the Burst cost. Flat energy ignores Energy Recharge."""
        if self.now < self.tl.fight:
            key = (name, source)
            self.tl.energy_by_source[key] = self.tl.energy_by_source.get(key, 0.0) + base
        if self.energy is None:
            return
        er_bonus = self.er_bonus(name, self.now) if is_particle else 0.
        value = base * (self.er[name] + er_bonus) if is_particle else base
        used = self.ledger.gain(self.now, name, base, source, is_particle, er_bonus=er_bonus)
        self.tl.energy_wasted[name] = self.tl.energy_wasted.get(name, 0.0) + value - used

    def add_flat(self, t, name, amount, source):
        self.tl.flat_energy.append((t, name, amount, source))
        self.gain_energy(name, amount, source, False)

    def receive_particle(self, source, count, element):
        general = mechanics()["general"]
        holder = self.active_char(self.now)
        for n in self.names:
            value = 2. if element == NEUTRAL else general["particle_energy"]["same"] if ELEMENT[n] == element else general["particle_energy"]["other"]
            factor = 1.0 if n == holder else general["off_field_particle_multiplier_4p"]
            self.gain_energy(n, count * value * factor, source, True)
        for n in self.passive_rules:
            self.passive_event(n, 'particle_gain')
        if self.script_triggers:
            self.script_event('particle', source)

    def proc_ready(self, name, tag, icd, t):
        if t - self.proc_last.get((name, tag), -1e9) >= icd:
            self.proc_last[(name, tag)] = t
            return True
        return False

    def pingmo_signature_energy(self, t):
        """Adeptal Cadence refunds its wearer flat Energy when any teammate lands an attack."""
        effect = self.effects[PINGMO_SIGNATURE]
        for wearer in self.pingmo_signature_holders:
            if self.proc_ready(wearer, PINGMO_SIGNATURE, effect['cadence_icd_s'] - 1e-9, t):
                self.add_flat(t, wearer, effect['cadence_energy'], PINGMO_SIGNATURE)

    def crane_refund(self, t):
        e = self.effects[CRANE_ECHOING_CALL]
        for wearer in self.crane_holders:
            if self.proc_ready(wearer, CRANE_ECHOING_CALL, e['plunge_energy_cd_s'] - 1e-9, t):
                self.add_flat(t, wearer, e['plunge_energy'], CRANE_ECHOING_CALL)

    def _favonius_pickup(self, name, t, chance, cooldown):
        """Record a possible drop at collection time without changing the live Energy store."""
        active = self.active_char(self.now)
        off = mechanics()['general']['off_field_particle_multiplier_4p']
        # The same three neutral particles and recipient multipliers as receive_particle.
        base = 3. * 2. * self.sc.particle_factor
        shares = {n: base * (1. if active == n else off) for n in self.names}
        extra = {n: self.er_bonus(n, self.now) for n in self.names}
        amounts = {n: share * (self.er[n] + extra[n]) for n, share in shares.items()}
        bonus = {n: share * extra[n] for n, share in shares.items()}
        self.tl.favonius_hits.append(Opportunity(name, t, chance, cooldown, len(self.ledger.events), amounts, shares, bonus))

    def _favonius_hit(self, t, name, hit):
        """Use the hit's own buff snapshot for both live particles and reliability."""
        from .artifacts import set_crit_bonus, starspark_normal

        ref = self.weapon_refinements.get(self.weapon[name], 5)
        cooldown = 12. - 1.5 * (ref - 1)
        cr = self.cr_profile[name]
        if hit is None:  # Direct hook calls outside the hit simulator.
            cr += self.snapshot(name, t, ELEMENT[name], record_sources=False)['cr']
        else:
            # Applying the hit may already have changed the aura, field and kit buffs.
            cr += hit['cr']
            aset = self.artifact_profile[name]
            if aset == 'Starspark' and starspark_normal(hit, hit['label']):
                self.fav_starspark_normals.setdefault(name, []).append(t)
            cr += set_crit_bonus(self.tl, name, aset, hit=hit, normals=self.fav_starspark_normals.get(name, ()))
            cr += kit_buffs.live_cr(self.tl, self.fixed_cr_buffs, hit)
            if hit['kind'] == TALENT:
                cr += hit.get('shenhe_c4_crit', 0.) + hit.get('xianyun_plunge_cr', 0.)
                if name == 'Yanfei' and hit['attack_type'] == ATTACK_TYPE['charged']:
                    # Blazing Eye requires a preceding CRIT. It is not another independent chance.
                    if hit['label'] == 'Yanfei: Blazing Eye':
                        return
                    cr += hit.get('yanfei_c6_cr', 0.)
                    if self.members[name].cons >= 2 and t >= self.tl.fight / 2.:
                        cr += self.cfg[name]['constellations']['c2_ca_cr']
            if 'Mizuki' in self.members and self.members['Mizuki'].cons >= 6:
                c6 = self.cfg['Mizuki']['constellations']
                if hit['miz_dd'] and hit['kind'] == STELLAR and hit['reaction'] == 1.:
                    cr += c6['c6_party_stellar_cr']
                if name == 'Mizuki':
                    # Count EM visible at hit time. Later team EM conversions are excluded.
                    over = max(0., self.mizuki_base_em + hit['em'] - 500.)
                    cr += min(c6['c6_self_cr_cap'], c6['c6_self_cr_per_em_over_500'] * over)
        chance = min(1., max(0., float(cr))) * min(1., .6 + .1 * (ref - 1))
        # Hits on cooldown matter on paths where an earlier hit missed.
        arrival = t + frame("particle_delay_s")
        if arrival < self.tl.fight:
            self.push(arrival, self._favonius_pickup, name, t, chance, cooldown)
        if t - self.proc_last.get((name, 'favonius'), -1e9) < cooldown:
            return
        if self.sc.fav_mode == 'credit':
            self.fav_credit[name] += chance
            success = self.fav_credit[name] >= 1. - 1e-9
        else:
            success = self.rng[name].random() < chance
        if success:
            self.proc_last[(name, 'favonius')] = t
            self.fav_credit[name] = 0.
            self.emit_particle(t, f'Favonius ({name})', NEUTRAL, 3.)

    def attack_hit_energy(self, t, name, attack_type):
        """Give the on-field attacker the average flat Energy of this Normal or Charged Attack hit.

        The real roll is random: each miss raises the next chance, and a success starts it over. attack_misses[k] is the
        probability of being k misses in, and attack_waiting holds the probability of still being on cooldown after a success.
        """
        if self.energy is None or not self.sc.attack_energy or attack_type not in (ATTACK_TYPE['normal'], ATTACK_TYPE['charged']):
            return
        visit = next(((a, who) for a, b, who in reversed(self.onfield_segments) if a <= t < b), None)
        if visit is None or visit[1] != name:
            return
        if visit != self.attack_visit:
            self.attack_visit = visit
            self.attack_misses = [1.]
            self.attack_waiting = []
        rule = mechanics()['general']['attack_energy']
        weapon = self.cfg[name]['weapon_type']
        first, step = rule['first_chance'][weapon], rule['chance_per_miss'][weapon]
        self.attack_misses[0] += sum(p for until, p in self.attack_waiting if until <= t + 1e-9)
        self.attack_waiting = [(until, p) for until, p in self.attack_waiting if until > t + 1e-9]
        hits = [p * min(1., first + step * k) for k, p in enumerate(self.attack_misses)]
        self.attack_misses = [0.] + [p - hit for p, hit in zip(self.attack_misses, hits)]
        success = sum(hits)
        self.attack_waiting.append((t + rule['cooldown_s'], success))
        if success:
            self.add_flat(t, name, success * rule['energy'], 'Attack hits')

    def energy_hooks(self, t, name, kind, triggered, group='na', *, hit=None):
        """At R5, Favonius generates three neutral particles on an on-field CRIT hit, with a six-second cooldown."""
        if self.energy is None:
            return
        if name in self.passive_rules:
            if group == 'skill':
                self.passive_event(name, 'skill_hit')
            elif group == 'na' and hit is not None:
                self.passive_event(name, ATTACK_HIT.get(hit.get('attack_type', 0.), 'normal_hit'))
            if self.mixed and hit is not None:
                if (self.aura.burning and hit['element'] == DENDRO) or any(r == (t, name, 'burning') for r in self.tl.mixed_reactions[-3:]):
                    self.passive_event(name, 'burning_or_dendro_on_burning')
            if kind == LUNAR:
                self.passive_event(name, 'lunar_hit')
            reactions = self.tl.scroll_reactions
            if reactions and reactions[-1][:2] == (t, name):
                pair = set(reactions[-1][2:4])
                if 'geo' in pair or pair == {'electro', 'hydro'}:
                    self.passive_event(name, 'charged_or_crystallize')
        weapon = self.weapon.get(name)
        if not weapon:
            return
        e = self.effects.get(weapon, {})
        if e.get("sacrificial") and group == 'skill' and self.owner_on_field(name, t):
            ref = self.weapon_refinements.get(weapon, 5)
            sac_cd = (30., 26., 22., 19., 16.)[min(5, max(1, ref)) - 1]
            chance = min(1., 0.3 + 0.1 * ref)
            if t - self.proc_last.get((name, 'sacrificial'), -1e9) >= sac_cd:
                if self.sc.fav_mode == 'credit':
                    self.fav_credit[(name, 'sacrificial')] = self.fav_credit.get((name, 'sacrificial'), 0.) + chance
                    reset = self.fav_credit[(name, 'sacrificial')] >= 1. - 1e-9
                else:
                    reset = self.rng[name].random() < chance
                if reset:
                    self.proc_last[(name, 'sacrificial')] = t
                    self.fav_credit[(name, 'sacrificial')] = 0.
                    self.cooldown_ready[(name, 'skill')] = t
        if e.get("favonius") and self.owner_on_field(name, t):
            # The damage model includes HP changes at this timestamp. Wriothesley,
            # for example, spends HP immediately after recording his attack.
            if hit is not None and self.artifact_profile[name] == 'MH':
                self.push(t, self._favonius_hit, t, name, hit)
            else:
                self._favonius_hit(t, name, hit)
        if weapon == 'Whitelake Frostfeather':
            hit = self.tl.rows[-1] if self.tl.rows else None
            stacks = [x for x in self.weapon_stacks[name] if t - x <= e['stack_duration_s']]
            if hit and hit['group'] == GROUP['skill'] and t - self.proc_last.get((name, 'white_stack'), -1e9) >= .1 - 1e-8:
                self.proc_last[(name, 'white_stack')] = t
                stacks.append(t)
            self.weapon_stacks[name] = stacks
            if len(stacks) >= e['stack_max'] and (kind == STELLAR or triggered) and self.proc_ready(name, weapon, e['energy_icd'], t):
                self.add_flat(t, name, e['energy'], weapon)
        if weapon == "Silverdawn" and (kind == STELLAR or triggered):
            if self.proc_ready(name, weapon, e["energy_icd"], t):
                self.add_flat(t, name, e["energy"], weapon)
        if weapon == 'Beyond the Chrysalis' and name == 'Vesna' and kind == STELLAR and self.owner_on_field(name, t):
            self.chrysalis_stage = min(2, self.chrysalis_stage + 1)
            if self.chrysalis_stage >= 2 and self.proc_ready(name, weapon, 4., t):
                self.add_flat(t, name, 5., weapon)
        if weapon == 'Exaiphanes Blade' and name == 'CMC' and self.proc_ready(name, weapon, 5., t):
            self.add_flat(t, name, 5., weapon)  # R5
        if name == 'CMC' and self.members['CMC'].cons >= 1 and kind == STELLAR and self.proc_ready(name, 'CMC C1', .5, t):
            self.add_flat(t, name, 5., 'CMC C1')
        if weapon == "Song of the Vigil" and triggered and self.proc_ready(name, weapon, e["energy_icd"], t):
            self.add_flat(t, name, e["self_reaction_energy"], weapon)
        # meropide.cn: the Energy for the others doesn't trigger while the holder is off field.
        if weapon == "Frostbreath" and triggered and self.owner_on_field(name, t) and self.proc_ready(name, weapon, e["energy_icd"], t):
            for other in self.names:
                if other != name:
                    self.add_flat(t, other, e["others_energy"], weapon)

    def miss_burst_timing(self, name, t):
        """Record an unreachable Burst time without creating an Energy deficit."""
        if t < self.tl.fight:
            self.tl.burst_timing_misses.append((t, name))
            self.tl.burst_missed.append((t, name))

    def try_burst(self, name: str, t: float, max_wait: float = 2.5) -> Optional[float]:
        """Cast time if the Burst can happen now, else None.

        A character holds the field up to max_wait for a Burst coming off cooldown. If energy
        falls short, the rotation carries on without the Burst.
        """
        if t >= self.tl.fight:
            return None
        self._visit_burst_tried = True
        ready = self.cooldown_ready.get((name, "burst"), -1e9)
        if ready > t + max_wait + 1e-9 or ready >= self.tl.fight:
            self.miss_burst_timing(name, t)
            return None
        # Energy is checked before any waiting. A character without the energy moves on at once,
        # and the rotation never has to step back to a time already simulated.
        self.drive(t)
        if ready > t and not self.can_afford(name, slack=1e-8):
            self.ledger.spend(t, name)
            self.tl.burst_missed.append((t, name))
            return None
        when = max(t, ready)
        if ready > t and self.ledger:
            check_index = len(self.ledger.events)
            # Hypothetical pickups can share a ledger index on both sides of the check.
            pickup_count = len(self.tl.favonius_hits)
        self.drive(when)
        if self.energy is not None:
            if not self.ledger.spend(when, name):
                self.tl.burst_missed.append((when, name))
                return None
            if ready > t:
                # An earlier Energy check is binding even when the cast waits for cooldown.
                self.ledger.events[-1]['check_index'] = check_index
                self.ledger.events[-1]['pickup_count'] = pickup_count
        self.cast(name, "burst", when)
        self.set_cd(name, "burst", when, self.cfg[name]["burst_cd"])
        self.tl.energy_requests.append((when, name))
        return when

    def short_burst(self, name: str, t: float, cost: float) -> bool:
        """Cast a cheaper Burst that has its own readiness rule and no cooldown, such as Flins's Thunderous Symphony.

        It costs less than the Energy the character can hold, so whatever is left over stays.
        """
        if t >= self.tl.fight:
            return False
        if self.ledger and not self.ledger.spend(t, name, cost):
            self.tl.burst_missed.append((t, name))
            return False
        self.cast(name, 'burst', t)
        self.tl.energy_requests.append((t, name))
        return True

    def apply_element(self, t, name, element, tag, row):
        if tag == "free":
            ok = True
        else:
            icd = self.icd.setdefault(tag, ICD(*SPECIAL_ICD.get(tag, self.sc.sweep_icd)))
            ok = icd.check(t)
        if not ok:
            return False, None
        was_field = self.pole.field(t)
        ename = ELEMENT_NAMES[element].lower()
        prior_aura = self.aura.element if self.aura.gauge > self.aura.rate * (t - self.aura.t) else None
        reaction, contributors = self.apply_aura(ename, row.get('aura_units', 1.), t, name)
        row['applied'] = 1.
        if self.mixed:
            prior_aura = self.aura.partner
        in_ns = name == 'Mavuika' and self.mavuika_in_nightsoul(t)
        if name in self.script:
            in_ns = self.script_true(name, 'nightsoul', t)
        if reaction and prior_aura:
            self.tl.scroll_reactions.append((t, name, ename, prior_aura, in_ns))
        if self.mixed:
            for extra in self.aura.extra:
                partner = self.aura.partners.get(extra)
                if partner:
                    self.tl.scroll_reactions.append((t, name, ename, partner, in_ns))
        triggered = self.on_cryo_electro_reaction(t, name, reaction, row)
        if name == 'Sucrose' and reaction and (reaction == 'stellar_swirl' or reaction.startswith('swirl_')):
            self.suc_on_swirl(t, reaction)
        if self.mixed:
            for extra in self.aura.extra:
                self.apply_mixed(t, name, extra, row, element)
            if self.apply_mixed(t, name, reaction, row, element):
                if was_field and element in (CRYO, ELECTRO):
                    self.pole.record(t)
                return triggered, reaction
        if reaction == 'stellar_swirl':
            triggered = True
            self.on_swirl_trigger(t, name, contributors)
        elif reaction and reaction.startswith('swirl_'):
            self.tl.other_triggers.setdefault(name, []).append(t)
            self.tl.swirl_triggers.setdefault(name, []).append(t)
            swirl_element = {'swirl_cryo': CRYO, 'swirl_hydro': HYDRO, 'swirl_electro': ELECTRO, 'swirl_pyro': PYRO}[reaction]
            self.add_reaction_hit(t, name, ORDINARY_SWIRL, swirl_element, .6, (name,))
        elif reaction == 'freeze':
            self.tl.freeze_times.append(t)
            self.tl.other_triggers.setdefault(name, []).append(t)
        elif reaction == 'electro_charged':
            self.tl.other_triggers.setdefault(name, []).append(t)
            self.electro_resonance(t)
        elif reaction == 'overloaded':
            self.tl.other_triggers.setdefault(name, []).append(t)
            self.electro_resonance(t)
            if self.proc_ready(name, 'Overloaded damage', .5, t):
                self.add_reaction_hit(t, name, OVERLOADED, PYRO, 2.75, (name,))
        elif reaction and reaction.startswith(('vaporize_', 'melt_')):
            row['amplify'] = float(reaction.split('_', 1)[1])
            self.tl.other_triggers.setdefault(name, []).append(t)
        elif reaction and reaction.startswith('crystallize_'):
            self.tl.other_triggers.setdefault(name, []).append(t)
            if self.script:
                self.team_window('shield', t, CRYSTAL_SHIELD_S)
        if 'Mizuki' in self.members and reaction and (reaction == 'stellar_swirl' or reaction.startswith('swirl_')):
            self.miz_on_swirl(t, name, reaction)
        if self.sc.swirl_reapply and reaction and (reaction == 'stellar_swirl' or reaction.startswith('swirl_')):
            back = 'cryo' if reaction == 'stellar_swirl' else reaction[len('swirl_'):]
            r2, _ = self.apply_aura(back, self.sc.swirl_reapply_units, t, name if back == 'cryo' else None)
            triggered = self.on_cryo_electro_reaction(t, name, r2, row) or triggered
        if reaction and self.script_triggers:
            self.script_event('reaction', name, element=element, reaction=reaction)
        # The hit that creates a field is not recorded, so only a field that already existed counts.
        if was_field and element in (CRYO, ELECTRO):
            self.pole.record(t)
        return triggered, reaction

    def apply_mixed(self, t, name, reaction, row, element):
        """Handle a reaction only the mixed aura makes, or a second Swirl. False when the usual code should do it."""
        if reaction is None:
            return False
        if reaction in MIXED_ONLY or reaction.startswith('crystallize_'):
            self.mixed_reaction(t, name, reaction, row, element)
            return True
        if reaction in self.aura.extra:
            if reaction.startswith('swirl_'):
                self.tl.swirl_triggers.setdefault(name, []).append(t)
                self.add_reaction_hit(t, name, ORDINARY_SWIRL, ELEMENT_OF[reaction[len('swirl_'):]], .6, (name,))
            elif reaction == 'overloaded' and self.proc_ready(name, 'Overloaded damage', .5, t):
                self.add_reaction_hit(t, name, OVERLOADED, PYRO, 2.75, (name,))
            self.react(t, name, reaction, element)
            return True
        return False

    def on_stellar_trigger(self, t, name, row):
        self.tl.triggers.setdefault(name, []).append(t)
        # Stellar-Conduct triggers only; tl.triggers also holds Stellar Swirl triggers (reactions.on_swirl_trigger).
        self.tl.conduct_triggers.append(t)
        self.tl.conduct_triggers_by_owner.setdefault(name, []).append(t)
        if 'Cyno' in self.members:
            self.cy_on_trigger(t, name)
        self.diona_treasure(t)
        self.pole.trigger(t)
        if "Yae" in self.members and t - self.yae_last_enh >= self.cfg["Yae"]["passives"]["enhance_icd"]:
            self.yae_ready = True
        if name == "Yae":
            self.yae_c1_until = t + self.cfg["Yae"]["constellations"]["c1_duration_s"]
        if self.has_mitya:
            if self.plan.mitya_mode == "overload":
                self.beacon_gen_until = t + self.cfg["Mitya"]["passives"]["a1_overload_window_s"]
                if self.beacon_next < t:
                    self.beacon_next = t
                    self.push(t, self.make_beacon)
            else:
                # Steady state (meropide.cn, Mitya research): after the first Stellar Superconduct in a while, the first Beacon
                # comes ~0.8 s later and a second 1.5 s after that (two in all). Later triggers keep the 1.5 s cadence going.
                first = frame("mitya", "steady_first_beacon_s")
                gap = frame("mitya", "beacon_interval_s")
                if self.beacon_next < t:
                    self.beacon_next = t + first
                    self.beacon_gen_until = t + first + gap
                    self.push(t + first, self.make_beacon)
                else:
                    self.beacon_gen_until = max(self.beacon_gen_until, t + first + gap)
        if "Alyosha" in self.members and self.members["Alyosha"].cons >= 1 and t - self.aly_c1_last >= self.cfg["Alyosha"]["constellations"]["c1_icd"]:
            self.aly_c1_last = t
            self.add_flat(t, "Alyosha", self.cfg["Alyosha"]["constellations"]["c1_energy"], "Alyosha C1")
        self.electro_resonance(t)
        if self.members.get("Danica") and self.members["Danica"].cons >= 2 and self.sc.toast == "on_trigger" and self.toast.get(name, 0) > 0 and t <= self.danica_anchor_until:
            self.consume_toast(name, row)

    def electro_resonance(self, t):
        if self.has_two_electro and t - self.res_last >= mechanics()["general"]["electro_resonance_period_s"]:
            self.res_last = t
            self.emit_particle(t, "electro_resonance", ELECTRO)

    def consume_toast(self, name, row):
        c = self.cfg["Danica"]["constellations"]
        self.toast[name] -= 1
        self.toast_consumed += 1
        row["toast"] = c["c2_toast_ratio"]
        if c.get("c2_consumed_per_bonus") and self.toast_consumed >= c["c2_consumed_per_bonus"]:
            self.toast_consumed = 0
            active = self.active_char(row["t"])
            if active:
                self.toast[active] += 1

    def on_stellar_damage(self, t, name, row):
        self.qiqi_glimpse_hit(t, name, row)
        if name == "Yae":
            self.yae_c1_until = t + self.cfg["Yae"]["constellations"]["c1_duration_s"]
        if (
            self.members.get("Danica")
            and self.members["Danica"].cons >= 2
            and self.sc.toast == "on_stellar_hit"
            and row["reaction"] == 0.0
            and self.toast.get(name, 0) > 0
            and t <= self.danica_anchor_until
        ):
            self.consume_toast(name, row)
        if (
            self.members.get("Danica")
            and self.members["Danica"].cons >= 4
            and self.danica_in_maid
            and row["reaction"] == 0.0
            and self.owner_on_field(name, t)
            and t <= self.danica_anchor_until
        ):
            if t - self.danica_c4_last >= self.cfg["Danica"]["constellations"]["c4_icd"]:
                self.danica_c4_last = t
                for n in self.names:
                    if n != name:
                        self.add_flat(t, n, self.cfg["Danica"]["constellations"]["c4_energy"], "Danica C4")
        if "Odette" in self.members and self.members["Odette"].cons >= 4:
            if t - self.odette_last_coord >= self.cfg["Odette"]["constellations"]["c4_icd"]:
                self.odette_last_coord = t
                mv = self.cfg["Odette"]["constellations"]["c4_coord_mv"] * (1.5 if not self.pole.active(t) and t < self.swirl_until else 1.0)
                self.push(t + 0.05, self.hit_simple, "Odette", "C4 coordinated attack", STELLAR, CRYO, "skill", mv)
        if name == "Sandrone" and self.members["Sandrone"].cons >= 4:
            if t - self.san_c4_last >= self.cfg["Sandrone"]["constellations"]["c4_icd"]:
                self.san_c4_last = t
                self.push(t + 0.05, self.hit_simple, "Sandrone", "C4 coordinated attack", STELLAR, CRYO, "na", self.cfg["Sandrone"]["constellations"]["c4_coord_mv" if self.pole.active(t) else "c4_coord_mv_sw"])

    def after_hit(self, t, name, element, kind, group, triggered, attack_type=ATTACK_TYPE['normal']):
        self.bd_arc(t, name, group, attack_type)
        if 'Mizuki' in self.members:
            self.miz_other_hit(t, name, element)
        self.qiqi_active_hit(t, name, kind)
        if 'Faruzan' in self.members and self.members['Faruzan'].cons >= 6 and t < self.far_until and self.owner_on_field(name, t) and t - self.far_c6_last >= 3. - 1e-8:
            self.far_c6_last = t
            self.push(t + .03, self.far_collapse, 'C6 Collapse')
        if (
            "Danica" in self.members
            and t <= self.danica_anchor_until
            and element in (ELECTRO, CRYO)
            and self.owner_on_field(name, t)
            and name != "Danica"
        ):
            self.dan_gain_cleanse(t)
            if t - self.danica_coord_last >= frame("danica", "coord_icd_s"):
                self.danica_coord_last = t
                self.push(t + 0.1, self.hit_simple, "Danica", "Anchor coordinated attack", TALENT, ELECTRO, "skill", self.mv("Danica", "coord"), "danica_coord")

    def hit_simple(self, name, label, kind, element, group, mv_atk, tag=None, mv_em=0.0, mult=1.0):
        t = self.now
        self.add_hit(t, name, label, kind, element, group, mv_atk=mv_atk, mv_em=mv_em, mult=mult, apply_tag=tag)

    def emit_particle(self, t, source, element, count=1.0):
        arrival = t + frame("particle_delay_s")
        if arrival < self.tl.fight:
            count *= self.sc.particle_factor
            self.tl.particles.append((arrival, source, count, element))
            self.push(arrival, self.receive_particle, source, count, element)

    def _enter_field(self, name, t, last_swap, swap, swap_delay):
        """Advance to the legal swap-in time, check Tsaritsa's Seal, end swapped-off stances, and open segment."""
        start = max(t, last_swap + swap)
        if name == "Tsaritsa":
            start = max(start, self.ts_seal_plan if hasattr(self, "ts_seal_plan") else start)
        if swap_delay and self.onfield_segments and self.onfield_segments[-1][2] != name:
            start += swap_delay
        if start > t and self.onfield_segments:
            # The outgoing member still catches particles if the fight ends during the wait.
            a, _, who = self.onfield_segments[-1]
            self.onfield_segments[-1] = (a, min(start, self.tl.fight), who)
            self.tl.on_field[-1] = self.onfield_segments[-1]
        if start >= self.tl.fight:
            return None
        self.drive(start - 1e-9)
        if name != "Tsaritsa" and self.ts_honor_from <= start < self.ts_honor_until - 1e-9:
            raise ValueError('Cannot swap out during Tsaritsa Honor Seal')
        self.onfield_segments.append((start, float("inf"), name))
        self.tl.on_field.append((start, float("inf"), name))
        if name != "Tsaritsa" and self.ts_c6l_pending and start <= self.ts_c6l_until:
            self.ts_c6l_pending = False
            self.push(start, self.ts_c6_triumph, start)
        if name != 'Vesna':
            if start < self.vesna_stance_until:
                self.vesna_end_stance(start)
            self.chrysalis_stage = 0
            self.vesna_a1 = 0
        if name != 'Sandrone' and start < self.san_decoding_until:
            self.san_decoding_until = start
        return start

    def _finish_segment(self, name, start, end, cycle, wait_for, wait_frames, *, apply_wait=True):
        if apply_wait and name == wait_for:
            end += wait_frames / 60.
        self.tl.actions.append(dict(character=name, start=start, end=min(end, self.tl.fight), cycle=cycle))
        self.onfield_segments[-1] = (start, end, name)
        self.tl.on_field[-1] = (start, end, name)
        if self._visit_burst_tried:
            self._cycle_burst_attempted.add((cycle, name))
        return start, end

    def _run_revisit_turn(self, carry, support, action, boundary, start, cycle, swap, swap_delay, wait_for, wait_frames):
        """Split a carry visit at a legal action boundary, run a support revisit, then return to carry."""
        if carry == 'Tsaritsa' and self.plan.tsaritsa_mode == 'honor':
            # Check Tsaritsa's Seal: attempting to split while Seal is active is illegal.
            return self.turn_tsaritsa_honor_split(start, cycle, support, action, boundary, swap, swap_delay)
        if carry == 'Mitya' and self.plan.mitya_mode == 'overload':
            mid_end, state = self.turn_mitya_overload(start, cycle, split_after=boundary)
            last_swap, t = self._finish_segment(carry, start, mid_end, cycle, wait_for, wait_frames,
                                                apply_wait=(state is None))
            if state is None or t >= self.tl.fight:
                return last_swap, t
            s_start = self._enter_field(support, t, last_swap, swap, swap_delay)
            if s_start is None:
                return last_swap, self.tl.fight
            self._visit_burst_tried = False
            self._in_revisit = True
            try:
                s_end = self.plan_revisit_action(support, s_start, cycle, action)
                last_swap, t = self._finish_segment(support, s_start, s_end, cycle, wait_for, wait_frames)
                if t >= self.tl.fight:
                    return last_swap, t
                r_start = self._enter_field(carry, t, last_swap, swap, swap_delay)
                if r_start is None:
                    return last_swap, self.tl.fight
                self._visit_burst_tried = False
                r_end = self.turn_mitya_overload_resume(r_start, cycle, state)
                return self._finish_segment(carry, r_start, r_end, cycle, wait_for, wait_frames)
            finally:
                self._in_revisit = False
        if carry == 'Vesna':
            mid_end, state = self.turn_vesna_split(start, cycle, boundary)
            last_swap, t = self._finish_segment(carry, start, mid_end, cycle, wait_for, wait_frames,
                                                apply_wait=(state is None))
            if state is None or t >= self.tl.fight:
                return last_swap, t
            s_start = self._enter_field(support, t, last_swap, swap, swap_delay)
            if s_start is None:
                return last_swap, self.tl.fight
            self._visit_burst_tried = False
            s_end = self.plan_revisit_action(support, s_start, cycle, action)
            last_swap, t = self._finish_segment(support, s_start, s_end, cycle, wait_for, wait_frames)
            if t >= self.tl.fight:
                return last_swap, t
            r_start = self._enter_field(carry, t, last_swap, swap, swap_delay)
            if r_start is None:
                return last_swap, self.tl.fight
            self._visit_burst_tried = False
            # Swapping off Vesna ended her stance; on return she cannot continue Windborne Swords.
            return self._finish_segment(carry, r_start, r_start, cycle, wait_for, wait_frames)
        end = self.plan_turn(carry, start, cycle)
        return self._finish_segment(carry, start, end, cycle, wait_for, wait_frames)

    def plan_revisit_action(self, name, t, cycle, action):
        """Execute a bounded support revisit action without duplicating a Burst already requested this cycle."""
        if name == 'Sucrose':
            return self.suc_revisit_action(t, cycle, action)
        if action == 'n1':
            return t
        if action in ('skill', 'skill_if_ready', 'skill_or_n1'):
            ready = self.cooldown_ready.get((name, 'skill'), -1e9)
            if ready > t + 1e-9 and action in ('skill_if_ready', 'skill_or_n1'):
                return t
            prev_defer = self._defer_burst
            self._defer_burst = name
            try:
                return self.plan_turn(name, t, cycle)
            finally:
                self._defer_burst = prev_defer
        raise ValueError(f'Unknown revisit action: {action}')

    # ---- rotation --------------------------------------------------------------
    def run(self) -> Timeline:
        order = list(self.plan.order)
        t = 0.0
        swap = frame("swap_cooldown_s")
        swap_delay = self.sc.swap_delay_frames / 60.
        wait_for, wait_frames = self.plan.catch_wait or (None, 0)
        revisit = self.plan.revisit or ()
        last_swap = -1e9
        cycle = 0
        while t < self.sc.fight_seconds:
            self._current_cycle = cycle
            self.tl.cycle_starts.append(t)
            cycle_order = list(self.plan.opening_order) if cycle == 0 and self.plan.opening_order else order
            if cycle == 0 and self.plan.opening_prime:
                cycle_order = [self.plan.opening_prime] + cycle_order
            visit_counts = {}
            for member_name in cycle_order:
                visit_counts[member_name] = visit_counts.get(member_name, 0) + 1
            seen_visits = {}
            for pos, name in enumerate(cycle_order):
                seen_visits[name] = seen_visits.get(name, 0) + 1
                self._visit_index = seen_visits[name] - 1
                self._visit_total = visit_counts[name]
                has_later_visit = seen_visits[name] < visit_counts[name]
                op_act = self.plan.opening_actions.get(name, '') if cycle == 0 else ''
                defer = has_later_visit and (op_act in ('setup_then_burst', 'defer_burst') or name == 'Danica')
                self._defer_burst = name if defer else None
                self._visit_burst_tried = False
                start = self._enter_field(name, t, last_swap, swap, swap_delay)
                if start is None:
                    t = self.tl.fight
                    break
                if revisit and name == revisit[0] and revisit[1] in self.members:
                    last_swap, t = self._run_revisit_turn(
                        revisit[0], revisit[1], revisit[2], revisit[3],
                        start, cycle, swap, swap_delay, wait_for, wait_frames,
                    )
                else:
                    end = self.plan_turn(name, start, cycle)
                    last_swap, t = self._finish_segment(name, start, end, cycle, wait_for, wait_frames)
                self._defer_burst = None
            if cycle == 0 and (self.plan.opening_order or self.plan.opening_actions):
                # Reject/penalize any opener that silently omitted a character with a required cycle-0 Burst.
                visited_opening = set(cycle_order)
                for member_name in self.names:
                    every = self.plan.q_every.get(member_name, 1)
                    if every > 0 and member_name not in visited_opening:
                        self.miss_burst_timing(member_name, t)
            cycle += 1
        self.tl.cycle_starts.append(t)
        self.tl.t_end = t
        self.drive(self.tl.fight - 1e-8)
        self.tl.energy_events = self.ledger.events if self.ledger else []
        # Characters who Burst whenever the Energy is there: a Burst they can't afford isn't a failed plan.
        self.tl.when_available = {n for n, v in self.plan.q_every.items() if v == WHEN_AVAILABLE}
        self.tl.er_profile = dict(self.er)   # each character's ER in this fight (gdu.evaluate.TeamEval.counted_misses)
        self.tl.end_energy = dict(self.energy or {})
        # The same history and closing casts always give the same hit table.
        closing = tuple(self.tl.casts[self.history_casts:])
        windows = tuple((key, tuple(spans)) for key, spans in self.tl.windows.items())
        self.tl.finalize(self.memory, (self.history, closing, len(self.tl.rows), windows))
        return self.tl

    def drive(self, until):
        until = min(until, self.tl.fight - 1e-9)
        while self.heap and self.heap[0][0] <= until:
            t, _, fn, args = heapq.heappop(self.heap)
            self.now = t
            fn(*args)

    def q_this_cycle(self, name, cycle) -> bool:
        every = self.plan.q_every.get(name, 1)
        if every == 0:
            return False
        scheduled = True if every in (1, WHEN_AVAILABLE) else (cycle % every == 0)
        if not scheduled:
            return False
        # Only split visits share one Burst attempt per rotation. Older openers that visit twice may try again.
        split_visit = self._in_revisit or (self._visit_index > 0 and bool(self.plan.opening_actions))
        if split_visit and (cycle, name) in self._cycle_burst_attempted:
            return False
        if self._defer_burst == name:
            return False
        return True

    def plan_turn(self, name, t, cycle):
        if name in self.script:
            return self.scripted_turn(name, t, cycle)
        return getattr(self, turn_method(name, self.plan))(t, cycle)


bind_kits(Simulator)

_BASE_RANK = base_ranks()


def default_order(names: Sequence[str]) -> List[str]:
    """Rotation order. Odette precedes the flex slots so Splendor drains early. Mitya feeds Sandrone last."""
    return sorted(names, key=lambda n: _BASE_RANK.get(n, 5))


def scripted_carry(names, role, low=0, high=99) -> Optional[str]:
    """The data-driven character who takes the field: the highest "priority" (default 5) among those with this role."""
    scripts = {n: character(n)['script'] for n in names if n in scripted_names()}
    found = [n for n, script in scripts.items() if script['role'] == role and low <= script.get('priority', 5) <= high]
    return max(found, key=lambda n: scripts[n].get('priority', 5), default=None)


def default_plan(members: Sequence[Member]) -> Plan:
    names = [m.name for m in members]
    if 'Vesna' in names:
        return Plan(order=default_order(names), ca_beams=[],
                    q_every={n: (0 if n in ('Vody', 'Yae') else 2 if n == 'Odette' else 1) for n in names})
    san = next((m for m in members if m.name == 'Sandrone'), None)
    if san is None:
        for name in LIYUE_CARRIES:
            if name in names:
                return carry_plan(members, name)
        if 'Ayaka' in names:
            return carry_plan(members, 'Ayaka')
        if any(m.name == 'Pingmo' and m.cons >= 6 for m in members):
            return carry_plan(members, 'Pingmo')
        carry = scripted_carry(names, 'carry') or scripted_carry(names, 'driver')
        if carry:
            return carry_plan(members, carry)
        return Plan(order=default_order(names), ca_beams=[])
    beams = (list(LOCKED_C1_BEAMS) if LOCKED_C1_BEAMS else [4, 4]) if san.cons >= 1 else [3, 3, 3]
    q_every = {"Sandrone": 1, "Tsaritsa": 1, "Danica": 1, "Mitya": 1, "Alyosha": 1, "Yae": 0, "Qiqi": 1, "Diona": 1, "Vody": 0, "Beidou": 1, "Sucrose": 1}
    odette = next((m for m in members if m.name == "Odette"), None)
    q_every["Odette"] = 1 if odette and odette.cons >= 4 else 0
    return Plan(order=default_order(names), ca_beams=beams, q_every={n: q_every.get(n, 1) for n in names})


def burst_when_ready(plan: Plan) -> Plan:
    """The same rotation with every scheduled Burst cast as soon as it is ready. Skipped Bursts stay skipped.

    This includes characters whose kit normally asks for a paid Burst every rotation (character data 'burst_cadence'):
    a gear search on this plan buys their ER only when the extra Bursts are worth it.
    """
    cadence = {n: plan.q_every.get(n, 1) for n in (*plan.order, *plan.q_every)}
    return replace(plan, q_every={n: WHEN_AVAILABLE if every else 0 for n, every in cadence.items()})


def honor_plan(members: Sequence[Member]) -> Plan:
    """Supports set up, then Tsaritsa holds the field in Blessing of Honor. Odette Bursts every second rotation at first."""
    names = [m.name for m in members]
    rank = {**_BASE_RANK, "Tsaritsa": 9}
    q_every = {n: 0 if n == "Yae" else 2 if n == "Odette" else 1 for n in names}
    return Plan(order=sorted(names, key=lambda n: rank.get(n, 5)), ca_beams=[], q_every=q_every, tsaritsa_mode="honor", honor_pre=2, honor_tail=10)


def mitya_plan(members: Sequence[Member]) -> Plan:
    """Supports set up, then Mitya holds the field with an Overloaded core."""
    names = [m.name for m in members]
    rank = {**_BASE_RANK, "Mitya": 9}
    q_every = {n: 0 if n == "Yae" else 2 if n == "Odette" else 1 for n in names}
    return Plan(order=sorted(names, key=lambda n: rank.get(n, 5)), ca_beams=[], q_every=q_every, mitya_mode="overload", mitya_field_s=12., mitya_min_beacons=3)


CARRY_PLAN_NAMES = ('Wriothesley', 'Cyno', 'CMC', 'Mavuika', 'Ayaka')
LIYUE_CARRIES = ('Hu Tao', 'Xiao', 'Keqing', 'Yanfei', 'Ganyu', 'Chongyun')


def carry_plan(members: Sequence[Member], carry: str) -> Plan:
    """Supports set up, then Wriothesley, Cyno or the Cryo Traveler holds the field for carry_field_s."""
    names = [m.name for m in members]
    q_every = {n: 0 if n in ("Yae", "Vody") else 2 if n == "Odette" else 1 for n in names}
    if carry == 'Mizuki' and 'Odette' in q_every:
        # Beside Mizuki, Odette starts out Bursting every rotation, as her Burst is the team's main Cryo (assumed starting
        # point; the rotation search also tries 0 and 2).
        q_every['Odette'] = 1
    order = sorted([n for n in names if n != carry], key=lambda n: _BASE_RANK.get(n, 5)) + [carry]
    field_s = 15. if carry == 'Xiao' else 13.5 if carry == 'Ayaka' else 12.
    if carry in scripted_names():
        field_s = character(carry)['script'].get('field_s', field_s)
    return Plan(order=order, ca_beams=[], q_every=q_every, carry_mode=carry, carry_field_s=field_s)


def mizuki_plan(members: Sequence[Member]) -> Plan:
    """Supports set up, then Mizuki floats in Dreamdrifter (Skill, Burst inside it) until it ends (kits/mizuki.py)."""
    return carry_plan(members, 'Mizuki')


def standard_plan(members: Sequence[Member]) -> Plan:
    """One simple rotation per team: the default turn order and combos, with each Burst cast when it is ready.

    Use it to compare gear, teams and pulls without tuning a rotation to each of them. optimizer.standard_rotation also
    picks Danica's first rotation, which needs a team's gear to compare.
    """
    names = sorted(m.name for m in members)
    dedicated = ('Wriothesley', 'Cyno', 'Ayaka', *LIYUE_CARRIES)
    if set(names) & {'Sandrone', 'Vesna'}:
        plan = default_plan(members)
    elif 'Mizuki' in names:
        plan = mizuki_plan(members)
    elif any(n in names for n in dedicated):
        plan = carry_plan(members, next(n for n in dedicated if n in names))
    elif scripted_carry(names, 'carry', low=5):
        plan = carry_plan(members, scripted_carry(names, 'carry', low=5))
    elif 'Mitya' in names:
        plan = mitya_plan(members)
    elif 'Tsaritsa' in names:
        plan = honor_plan(members)
    else:
        hybrids = ('Mavuika', 'CMC', 'Yelan')
        carry = next((n for n in hybrids if n in names), None) or scripted_carry(names, 'carry') or scripted_carry(names, 'driver')
        plan = carry_plan(members, carry) if carry else default_plan(members)
    return burst_when_ready(plan)


def simulate(members: Sequence[Member], plan: Optional[Plan] = None, scenario: Scenario = BASELINE, energy_profile: Optional[Dict] = None,
             memory: Optional[FightMemory] = None) -> Timeline:
    plan = plan or default_plan(members)
    return Simulator(members, plan, scenario, energy_profile, memory).run()
