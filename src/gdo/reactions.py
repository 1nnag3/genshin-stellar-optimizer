"""Aura gauge model, Polestar Field tracking and the ICD helper."""
from __future__ import annotations

from .data import mechanics

_TABLE = mechanics()["polestar_table"]
HITS = _TABLE["hits"]
MULTS = _TABLE["reaction_multiplier"]
BONUS = _TABLE["cryo_electro_dmg_bonus"]
WINDOW = _TABLE["window_s"]


def reaction_multiplier(hits: int) -> float:
    return MULTS[min(max(int(hits), 0), 12)]


def polestar_bonus(hits: int) -> float:
    return BONUS[min(max(int(hits), 0), 12)]


class ICD:
    """Standard Genshin ICD. A tag applies on hit 1, then every Nth hit or after T seconds."""

    def __init__(self, hits=3, seconds=2.5):
        self.hits, self.seconds = hits, seconds
        self.count = 0
        self.last = -1e9

    def check(self, t: float) -> bool:
        if t - self.last >= self.seconds or self.count == 0:
            self.count, self.last = 1, t
            return True
        self.count += 1
        if self.count > self.hits:
            self.count, self.last = 1, t
            return True
        return False


class Aura:
    """Single target gauge model for Cryo and Electro.

    Applying onto nothing makes an aura with 80% of the applied gauge. A matching element
    refreshes to the larger gauge. An opposite element triggers Superconduct at 1:1 and
    does not itself leave an aura.
    """

    def __init__(self):
        self.element = None
        self.gauge = 0.0
        self.rate = 0.0
        self.t = 0.0

    def _decay(self, t):
        if self.element is not None:
            self.gauge -= self.rate * (t - self.t)
            if self.gauge <= 0:
                self.element, self.gauge = None, 0.0
        self.t = t

    def apply(self, element: str, units: float, t: float) -> bool:
        """Returns True if this application triggers Superconduct / Stellar-Conduct."""
        self._decay(t)
        if self.element is None:
            self.element = element
            self.gauge = 0.8 * units
            self.rate = 0.8 * units / (2.5 * units + 7.0)
            return False
        if self.element == element:
            self.gauge = max(self.gauge, 0.8 * units)
            return False
        self.gauge -= units
        if self.gauge <= 0:
            self.element, self.gauge = None, 0.0
        return True


class Polestar:
    """Records element applications in fixed windows.

    The buff during a window comes from the hits recorded in the previous one. The Field
    needs a Stellar-Conduct trigger to exist and to refresh.
    """

    def __init__(self, duration: float, lament: str = "off", instant_on_prism: bool = False):
        self.duration = duration
        self.lament = lament
        self.instant_on_prism = instant_on_prism
        self.expiry = -1e9
        self.window_start = None
        self.recording = 0
        self.current = 0
        self.has_buff = False
        self.bonus_grants = 0

    def active(self, t: float) -> bool:
        return t <= self.expiry

    def _roll(self, t):
        if self.window_start is None:
            return
        while t - self.window_start >= WINDOW:
            self.window_start += WINDOW
            hits = self.recording
            if self.lament == "plus_one":
                hits += 1
            elif self.lament == "cumulative":
                self.bonus_grants += 1
                hits += self.bonus_grants
            self.current = min(hits, 12)
            self.has_buff = True
            self.recording = 0
            if not self.active(self.window_start):
                self.window_start = None
                self.has_buff = False
                self.current = 0
                self.bonus_grants = 0
                return

    def trigger(self, t: float):
        self._roll(t)
        if self.active(t):
            self.expiry = t + self.duration
            return
        self.expiry = t + self.duration
        self.window_start = t
        self.recording = 0
        self.current = 0
        self.bonus_grants = 0
        self.has_buff = self.instant_on_prism

    def record(self, t: float):
        self._roll(t)
        if self.active(t):
            self.recording += 1

    def state(self, t: float):
        """Returns (reaction multiplier, Cryo/Electro bonus, in field)."""
        self._roll(t)
        if not self.active(t):
            return 1.0, 0.0, False
        if not self.has_buff:
            return 1.0, 0.0, True
        return reaction_multiplier(self.current), polestar_bonus(self.current), True
