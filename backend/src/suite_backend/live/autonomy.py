"""Shared autonomy: the brain picks the goal, the controller drives the arm there.

Why: with direct control every decoded left/right moves the arm one step, so a decoder that is right 60% of the
time drags the arm back and forth on its way anywhere. Here each decoded command is treated as evidence about
which goal the person wants. The arm does not move while the evidence builds. Once one goal is clearly ahead
(a sequential probability ratio test), the controller plans a straight path to it in small steps, and every step
still goes through the Rust safety gate like any other command.

Goals are laid out left to right. With more than two goals the choice is made as a short binary search: first
"left half or right half", then within that half, so a two-class decoder can still pick among four or eight.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Goal:
    name: str
    joints: tuple[float, ...]   # target joint angles in degrees, same order as the arm's joints


@dataclass
class GoalSelector:
    """Accumulates left/right evidence until one side of the current goal range is chosen.

    `accuracy` is the person's calibrated decoder accuracy (from the calibration run, never assumed).
    `error_rate` is the chance of committing to the wrong side that the test allows. Below about 55%
    accuracy the evidence per command is so weak that the selector refuses to start: it reports
    `usable: False` instead of moving on noise.
    """

    goals: list[Goal]
    accuracy: float
    error_rate: float = 0.05
    max_commands: int = 40
    lo: int = 0
    hi: int = field(init=False)
    llr: float = field(default=0.0, init=False)
    used: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        if len(self.goals) < 2:
            raise ValueError("need at least two goals")
        self.hi = len(self.goals)
        self.accuracy = float(min(max(self.accuracy, 0.5), 0.99))
        self.bound = math.log((1 - self.error_rate) / self.error_rate)
        self.step = math.log(self.accuracy / (1 - self.accuracy))

    @property
    def usable(self) -> bool:
        return self.accuracy >= 0.55

    def reset(self) -> None:
        self.lo, self.hi, self.llr, self.used = 0, len(self.goals), 0.0, 0

    def update(self, label: str) -> dict:
        """Feed one decoded command ('left' or 'right'). Returns the state; `chosen` is set once one goal is left."""
        if not self.usable:
            return {"usable": False, "chosen": None, "range": (self.lo, self.hi), "llr": 0.0}
        if label not in ("left", "right"):
            return self._state()
        self.used += 1
        self.llr += self.step if label == "right" else -self.step
        if abs(self.llr) >= self.bound:
            mid = (self.lo + self.hi) // 2
            if self.llr > 0:
                self.lo = mid
            else:
                self.hi = mid
            self.llr = 0.0
        elif self.used >= self.max_commands:
            return {**self._state(), "timeout": True}
        return self._state()

    def _state(self) -> dict:
        chosen = self.goals[self.lo] if self.hi - self.lo == 1 else None
        return {"usable": True, "chosen": chosen, "range": (self.lo, self.hi), "llr": self.llr, "used": self.used}


def plan_path(start: tuple[float, ...], goal: tuple[float, ...], max_step_deg: float = 5.0) -> list[tuple[float, ...]]:
    """Straight-line joint path in steps no larger than `max_step_deg` on any joint. Each waypoint is sent as a
    normal move command, so the safety gate checks it exactly as it checks direct control."""
    a, b = np.asarray(start, float), np.asarray(goal, float)
    n = max(1, math.ceil(float(np.max(np.abs(b - a))) / max_step_deg))
    return [tuple(float(v) for v in a + (b - a) * (i / n)) for i in range(1, n + 1)]


def simulate(accuracy: float, n_goals: int = 4, trials: int = 400, max_commands: int = 40,
             error_rate: float = 0.05, seed: int = 0) -> dict:
    """Compare direct control with goal selection for one decoder accuracy (a simulation, not a user study).

    Direct control: the arm starts between the middle positions of `n_goals` targets one step apart, and every
    decoded command moves it one step (half a step from the start). We are generous to direct control: the
    person stops the instant the arm reaches the target. Reported: unintended moves (steps away from the
    target) and commands used. Goal selection: the arm does not move until GoalSelector commits, then drives
    straight to the chosen goal. Reported: how often the chosen goal is the intended one, commands used, and
    unintended moves (the whole path, when the goal is wrong).
    """
    rng = np.random.default_rng(seed)
    goals = [Goal(f"g{i}", (float(i),)) for i in range(n_goals)]
    flip = {"left": "right", "right": "left"}
    d_bad = d_cmd = d_ok = s_ok = s_cmd = s_bad = 0.0
    for _ in range(trials):
        target = int(rng.integers(n_goals))
        pos, t = (n_goals - 1) / 2, 0
        while t < max_commands and abs(pos - target) > 1e-9:
            want = "right" if target > pos else "left"
            got = want if rng.random() < accuracy else flip[want]
            step = 0.5 if abs(pos - round(pos)) > 1e-9 else 1.0
            new = min(max(pos + step * (1 if got == "right" else -1), 0), n_goals - 1)
            d_bad += float(abs(new - target) > abs(pos - target))
            pos, t = new, t + 1
        d_ok += float(abs(pos - target) < 1e-9)
        d_cmd += t
        sel = GoalSelector(goals, accuracy=accuracy, error_rate=error_rate, max_commands=max_commands)
        st: dict = {"chosen": None}
        while st.get("chosen") is None and not st.get("timeout"):
            want = "right" if target >= (sel.lo + sel.hi) // 2 else "left"
            st = sel.update(want if rng.random() < accuracy else flip[want])
            if not st.get("usable", True):
                break
        chosen = st.get("chosen")
        s_ok += float(chosen is not None and chosen.name == f"g{target}")
        s_bad += float(abs(float(chosen.name[1:]) - (n_goals - 1) / 2)) if chosen is not None and chosen.name != f"g{target}" else 0.0
        s_cmd += sel.used
    n = float(trials)
    return {"accuracy": accuracy, "direct_reached": d_ok / n, "direct_commands": d_cmd / n,
            "direct_unintended_moves": d_bad / n, "select_correct": s_ok / n, "select_commands": s_cmd / n,
            "select_unintended_moves": s_bad / n}
