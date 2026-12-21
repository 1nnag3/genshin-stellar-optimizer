"""Replay a fixed finalist at several swap delays. Reads a FightContext and gear, writes no files."""
from dataclasses import dataclass, replace
from statistics import fmean

from .favonius import Window
from .optimizer import FightContext
from .owned import search_cache


@dataclass(frozen=True)
class TimingSample:
    """One replay. A raw kill may still fail a full-fight Burst requirement."""
    delay_frames: int
    score: float
    kill: float | None
    misses: tuple[tuple[float, str], ...]
    unreliable_favonius: tuple[Window, ...]

    @property
    def reliable(self):
        return not self.misses and not self.unreliable_favonius


@dataclass(frozen=True)
class TimingReport:
    """Each distinct delay has equal weight, including the nominal timing."""
    samples: tuple[TimingSample, ...]

    @property
    def nominal(self):
        return self.samples[0]

    @property
    def mean_score(self):
        return fmean(s.score for s in self.samples)

    @property
    def worst_score(self):
        return min(s.score for s in self.samples)

    @property
    def reliable(self):
        return all(s.reliable for s in self.samples)


def _sample(ev, gear, delay):
    misses = tuple(ev.counted_misses())
    failed = ev.unreliable_favonius()
    if ev.scenario.boss:
        score, kill = ev.boss_score_and_kill(gear)
        score *= ev.burst_factor()
    else:
        score = ev.dps(gear)
        kill = None
    return TimingSample(delay, score, kill, misses, failed)


@search_cache()
def verify_timing(ctx: FightContext, gear, delays=(0, 2, 4)) -> TimingReport:
    """Replay the same rotation and gear without fitting ER or changing the opening policy.

    Delays are assumed extra frames per legal character swap at 60 fps, relative
    to the supplied scenario. The nominal replay always comes first. The
    mean weights each replay equally regardless of real-world latency.
    Scores follow the scenario's Burst policy. Permissive fights still report
    missed deadlines and unreliable Favonius windows.
    """
    nominal = ctx.ev(gear)
    samples = [_sample(nominal, gear, 0)]
    seen = {0}
    for delay in delays:
        if type(delay) is not int or delay < 0:
            raise ValueError('delays must be nonnegative integer frame counts')
        if delay in seen:
            continue
        seen.add(delay)
        scenario = replace(ctx.scenario, swap_delay_frames=ctx.scenario.swap_delay_frames + delay)
        replay = FightContext(ctx.members, ctx.plan, scenario, ctx.roll_budget,
                              opening_caps=getattr(nominal, 'er_cap', None))
        samples.append(_sample(replay.ev(gear), gear, delay))
    return TimingReport(tuple(samples))
