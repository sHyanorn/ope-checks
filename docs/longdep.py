"""Block intervals and `coverage_check` on logs with dependence longer than its sessions.

python docs/longdep.py DATA_SETS LOGS [SCENARIO ...], from the root of the checkout.

The rows of a week: 100,000 impressions of three rows at times that follow a daily
cycle, each row one of 80 actions logged uniformly, a target that gives each action a
probability of its own, and click rates of 0.5% to 3% by action. Within an impression
two rows are both clicked with probability q_i q_j (1 + 1), as in the model of
`coverage_check`. The scenarios multiply the click rate by a factor with mean one:

- C: no factor, so the dependence lies within impressions alone.
- L: a factor whose logarithm moves every 10 minutes as an autoregression with
  correlation 0.9 an hour and standard deviation 0.10, so it lasts hours.
- D: a drift of each day's own, exp(a sin(2 pi t / day + phase)) over its mean, with a
  from U(0, 0.4) and the phase from U(0, 2 pi).

The known value is the target's mean reward with the factor at its mean. For each
scenario DATA_SETS logs give the share of 95% intervals of `block_interval` (blocks of
10, 60 and 180 minutes, 1,000 replicates) that hold it, with its Wilson interval, and
LOGS of them the coverage that `coverage_check` reads (units rows, 10, 60 and 180,
308 data sets). Every draw comes from a fixed seed.
"""

import math
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import ope_checks
from ope_checks import Log, block_interval, coverage_check
from ope_checks.reading import wilson

DAY, T0 = 86_400, 1_700_000_000  # seconds
N_IMPRESSIONS, PER_IMPRESSION, N_ACTIONS = 100_000, 3, 80
EXCESS = 1.0  # within an impression
BLOCKS = (10, 60, 180)
UNITS = ("rows", 10, 60, 180)


def structure(seed):
    """The rows of the week, without rewards."""
    rng = np.random.default_rng(seed)
    t = rng.uniform(0, 7 * DAY, 3 * N_IMPRESSIONS)
    kept = rng.random(len(t)) < (1 + 0.5 * np.sin(2 * np.pi * t / DAY)) / 1.5
    t = np.sort(t[kept][:N_IMPRESSIONS])
    impression = np.repeat(np.arange(N_IMPRESSIONS), PER_IMPRESSION)
    action = rng.integers(N_ACTIONS, size=len(impression))
    target = rng.dirichlet(np.ones(N_ACTIONS))
    return {
        "time": t[impression],
        "impression": impression,
        "action": action,
        "target": target[action],
        "q": rng.uniform(0.005, 0.03, N_ACTIONS)[action],
    }


def factor(scenario, t, rng):
    """The factor of the click rate at times `t`, in seconds from the start; mean one."""
    if scenario == "C":
        return np.ones(len(t))
    if scenario == "L":
        n = 7 * DAY // 600 + 1
        rho, sd = 0.9 ** (1 / 6), 0.10
        x = np.empty(n)
        x[0] = rng.normal(0, sd)
        step = rng.normal(0, sd * math.sqrt(1 - rho**2), n)
        for i in range(1, n):
            x[i] = rho * x[i - 1] + step[i]
        return np.exp(x - sd**2 / 2)[(t // 600).astype(int)]
    if scenario == "D":
        a, phase = rng.uniform(0, 0.4, 7), rng.uniform(0, 2 * np.pi, 7)
        day = (t // DAY).astype(int)
        return np.exp(a[day] * np.sin(2 * np.pi * t / DAY + phase[day])) / np.i0(a[day])
    raise ValueError(f"a scenario is C, L or D, got {scenario!r}")


def log(rows, scenario, rng):
    """A log of the rows with clicks drawn under `scenario`."""
    on = rng.random(N_IMPRESSIONS) < 1 / (1 + EXCESS)
    p = rows["q"] * (1 + EXCESS) * on[rows["impression"]] * factor(scenario, rows["time"], rng)
    return Log(
        reward=rng.random(len(p)) < p,
        time=T0 + rows["time"],
        propensity=np.full(len(p), 1 / N_ACTIONS),
        target=rows["target"],
        action=rows["action"],
        impression=rows["impression"],
    )


def main():
    n_data_sets, n_logs = int(sys.argv[1]), int(sys.argv[2])
    scenarios = sys.argv[3:] or ["C", "L", "D"]
    package = Path(ope_checks.__file__).parent
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True)
    print(f"ope_checks of commit {commit.stdout.decode().strip()}, ", end="")
    print(f"Python {platform.python_version()}, numpy {np.__version__}; ", end="")
    print(f"{os.cpu_count()} CPUs, load average at the start {os.getloadavg()[0]:.1f}")
    rows = structure(2026)
    known = float(np.mean(rows["target"] * N_ACTIONS * rows["q"]))
    print(f"{len(rows['time']):,} rows in {N_IMPRESSIONS:,} impressions over 7 days; ", end="")
    print(f"known value {known:.6f}")
    for scenario in scenarios:
        began = time.perf_counter()
        rng = np.random.default_rng([7, ord(scenario)])
        held = dict.fromkeys(BLOCKS, 0)
        for i in range(n_data_sets):
            x = log(rows, scenario, rng)
            for m in BLOCKS:
                ci = block_interval(x, minutes=m, n_replicates=1_000, seed=[i, m])
                held[m] += ci.low <= known <= ci.high
        print(f"{scenario}: of {n_data_sets} logs, the share whose 95% interval holds it")
        for m in BLOCKS:
            low, high = wilson(held[m], n_data_sets)
            print(f"  blocks of {m} minutes: {held[m] / n_data_sets:.3f} ({low:.3f} to {high:.3f})")
        print(f"{scenario}: what coverage_check reads, with seed 7 and 308 data sets")
        for k in range(n_logs):
            x = log(rows, scenario, np.random.default_rng([99, ord(scenario), k]))
            check = coverage_check(x, units=UNITS, n_data_sets=308, seed=7)
            read = ", ".join(f"{u} {c.coverage:.3f} {c.label}" for u, c in check.items())
            print(f"  log {k}, {int(x.reward.sum()):,} clicks: {read}")
            for note in check.calibration["notes"]:
                print(f"    note: {note}")
        print(f"{scenario}: {time.perf_counter() - began:.0f} seconds; ", end="")
        print(f"load average at the end {os.getloadavg()[0]:.1f}", flush=True)


if __name__ == "__main__":
    main()
