"""Spring physics, ported from Motion (https://github.com/motiondivision/motion, MIT, (c) 2024 Motion B.V.).

packages/motion-dom/src/animation/generators/spring.ts: the closed-form solution of a damped spring
(underdamped / critically damped / overdamped), its defaults (stiffness 100, damping 10, mass 1), the
bounce -> damping-ratio mapping and the visualDuration form (`spring(0.3, 0.3)`), plus rest detection.

A spring is turned into an easing curve p -> value over the time it takes to come to rest, so every
animation in the app can use one, and the "feel" presets below choose which.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

DEFAULT_STIFFNESS = 100.0
DEFAULT_DAMPING = 10.0
DEFAULT_MASS = 1.0
MIN_DAMPING = 0.05
REST_SPEED = 0.01        # restSpeedGranular (values here go 0 -> 1)
REST_DELTA = 0.005       # restDeltaGranular
MAX_DURATION = 10.0      # seconds


def bounce_to_damping_ratio(bounce: float) -> float:
    return 1 / max(1 + bounce, MIN_DAMPING) if bounce < 0 else max(1 - bounce, MIN_DAMPING)


def _overdamped_freq_scale(ratio: float, critical_freq_time: float) -> float:
    if not ratio > 1:
        return 1.0
    root = math.sqrt(ratio * ratio - 1)
    slow, fast = ratio - root, ratio + root
    target = 2 * root * math.exp(-critical_freq_time) * (1 + critical_freq_time)
    x = critical_freq_time
    for _ in range(11):  # Newton, as approximateRoot
        f = fast * math.exp(-slow * x) - slow * math.exp(-fast * x) - target
        d = math.exp(-fast * x) - math.exp(-slow * x)
        if d == 0:
            break
        x -= f / d
    return x / critical_freq_time


@dataclass(frozen=True)
class Spring:
    stiffness: float = DEFAULT_STIFFNESS
    damping: float = DEFAULT_DAMPING
    mass: float = DEFAULT_MASS
    velocity: float = 0.0     # initial velocity (units/second, in 0..1 space)

    @classmethod
    def from_visual(cls, visual_duration: float = 0.3, bounce: float = 0.3) -> "Spring":
        """Motion's `spring(visualDuration, bounce)`: the time to *look* finished, and how bouncy it is."""
        ratio = bounce_to_damping_ratio(bounce)
        root = (2 * math.pi / (visual_duration * 1.2)) * _overdamped_freq_scale(ratio, 2 * math.pi / 1.2)
        stiffness = root * root
        return cls(stiffness, 2 * ratio * math.sqrt(stiffness), 1.0)

    @property
    def damping_ratio(self) -> float:
        return self.damping / (2 * math.sqrt(self.stiffness * self.mass))

    def position(self, t: float) -> float:
        """Value at time t seconds, animating 0 -> 1 (the closed forms Motion uses)."""
        k, m = self.stiffness, self.mass
        delta = 1.0                                     # target - origin
        v0 = -self.velocity
        zeta = self.damping_ratio
        w0 = math.sqrt(k / m)
        if zeta < 1:
            wd = w0 * math.sqrt(1 - zeta * zeta)
            env = math.exp(-zeta * w0 * t)
            return 1 - env * (((v0 + zeta * w0 * delta) / wd) * math.sin(wd * t) + delta * math.cos(wd * t))
        if zeta == 1:
            return 1 - math.exp(-w0 * t) * (delta + (v0 + w0 * delta) * t)
        wd = w0 * math.sqrt(zeta * zeta - 1)
        env = math.exp(-zeta * w0 * t)
        freq = min(wd * t, 300)
        return 1 - (env * ((v0 + zeta * w0 * delta) * math.sinh(freq) + wd * delta * math.cosh(freq))) / wd

    def velocity_at(self, t: float, h: float = 1e-4) -> float:
        return (self.position(t + h) - self.position(max(0.0, t - h))) / (2 * h if t >= h else h)

    def settle_time(self) -> float:
        """Seconds until it's at rest (within restDelta and below restSpeed), capped at 10s like Motion."""
        step = 1 / 120
        t = 0.0
        while t < MAX_DURATION:
            t += step
            if abs(1 - self.position(t)) <= REST_DELTA and abs(self.velocity_at(t)) <= REST_SPEED * 10:
                return t
        return MAX_DURATION

    def curve(self) -> tuple[Callable[[float], float], int]:
        """(easing p -> value, duration in ms) - the spring over its settle time."""
        dur = self.settle_time()

        def ease(p: float) -> float:
            if p >= 1:
                return 1.0
            if p <= 0:
                return 0.0
            return self.position(p * dur)

        return ease, max(1, int(dur * 1000))

    def overshoot(self) -> float:
        dur = self.settle_time()
        return max(self.position(dur * i / 200) for i in range(201)) - 1


# --------------------------------------------------------------------------- #
# feel presets
# --------------------------------------------------------------------------- #
FEELS: dict[str, tuple[str, Spring]] = {
    "snappy":   ("Snappy - quick and firm", Spring(500, 30, 1)),
    "smooth":   ("Smooth - calm, no bounce", Spring(170, 26, 1)),
    "bouncy":   ("Bouncy - Motion's spring(0.4, 0.45)", Spring.from_visual(0.4, 0.45)),
    "playful":  ("Playful - big wobble", Spring(180, 12, 1)),
    "gentle":   ("Gentle - soft and slow", Spring(120, 14, 1)),
    "default":  ("Motion default - stiffness 100, damping 10", Spring()),
    "heavy":    ("Heavy - weighty, like a big object", Spring(200, 28, 3)),
    "molasses": ("Molasses - very slow", Spring(280, 120, 1)),
    "instant":  ("Instant - no movement", Spring(10_000, 200, 1)),
    "custom":   ("Custom - your own stiffness / damping / mass", Spring(170, 26, 1)),
}


class Feel:
    """The app-wide feel: which spring buttons, toggles, indicators and pop-ins use."""

    def __init__(self):
        self.name = "smooth"
        self.spring = FEELS["smooth"][1]
        self._curve = self.spring.curve()

    def set(self, name: str, stiffness: float = 170, damping: float = 26, mass: float = 1.0) -> None:
        if name not in FEELS:
            name = "smooth"
        self.name = name
        if name == "custom":
            self.spring = Spring(max(1.0, float(stiffness)), max(0.0, float(damping)), max(0.05, float(mass)))
        else:
            self.spring = FEELS[name][1]
        self._curve = self.spring.curve()

    def curve(self, max_ms: int = 1600) -> tuple[Callable[[float], float], int]:
        ease, ms = self._curve
        return ease, min(ms, max_ms)

    @property
    def instant(self) -> bool:
        return self.name == "instant"


feel = Feel()
