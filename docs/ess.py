"""Intervals and `coverage_check` where few rows hold most of the weight.

python docs/ess.py intervals LOGS, from the root of the checkout, and
python docs/ess.py check LOGS

A log holds 10,000 independent rows at any time of a week. A row has a feature z from
the standard normal and one of 20 actions, each with a slope g from -2 to 2. The logging
policy takes an action with probability in proportion to exp(-0.7 z g), and the target
to exp(1.6 z g), so the target favours the actions that the log holds least of. Rewards
come at rates of 0.9 down to 0.63 by action. The known value is the target's mean reward
over z, by numerical integration.

`intervals` gives the share of LOGS logs whose 95% interval holds the known value, for
blocks of 10 and 60 minutes (1,000 replicates), and the median effective sample size.
`check` gives what `coverage_check` reads on each of LOGS logs (1,000 data sets, 1,000
replicates), with its effective sample size and what it notes of it. Every draw comes
from a fixed seed.
"""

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

N, WEEK = 10_000, 7 * 86_400  # rows; seconds
SLOPE = np.linspace(-2, 2, 20)
RATE = 0.9 * (1 - 0.3 * np.linspace(0, 1, 20))


def policy(z, strength):
    """The probability of each action at each z."""
    p = np.exp(strength * z[:, None] * SLOPE)
    return p / p.sum(axis=1, keepdims=True)


def known_value():
    z = np.linspace(-9, 9, 20_001)
    density = np.exp(-(z**2) / 2)
    return float(density @ (policy(z, 1.6) @ RATE) / density.sum())


def draw(i):
    rng = np.random.default_rng([20261224, i])
    z = rng.normal(size=N)
    logging, target = policy(z, -0.7), policy(z, 1.6)
    action = (rng.random(N)[:, None] > logging.cumsum(axis=1)).sum(axis=1).clip(max=19)
    rows = np.arange(N)
    return Log(
        reward=rng.random(N) < RATE[action],
        time=np.sort(rng.uniform(0, WEEK, N)),
        propensity=logging[rows, action],
        target=target[rows, action],
        action=action,
    )


def intervals(n_logs, known):
    held, ess = {10: 0, 60: 0}, []
    for i in range(n_logs):
        log = draw(i)
        for m in held:
            ci = block_interval(log, minutes=m, n_replicates=1_000, seed=[i, m])
            held[m] += ci.low <= known <= ci.high
        ess.append(ci.ess / N)
    print(f"of {n_logs} logs, the share whose 95% interval holds the known value")
    for m, k in held.items():
        low, high = wilson(k, n_logs)
        print(f"  blocks of {m} minutes: {k / n_logs:.3f} ({low:.3f} to {high:.3f})")
    print(f"  median effective sample size: {np.median(ess):.1%} of the rows")


def check(n_logs, known):
    print("what coverage_check reads")
    for i in range(n_logs):
        log = draw(i)
        c = coverage_check(log, units=(10, 60), n_data_sets=1_000, n_replicates=1_000, seed=[7, i])
        w = log.weight
        read = ", ".join(f"{u} {v.coverage:.3f} {v.label}" for u, v in c.items())
        print(f"  log {i}, ess {w.sum() ** 2 / (w**2).sum() / N:.1%}: {read}", flush=True)
        for note in c.calibration["notes"]:
            if "sample size" in note:
                print(f"    note: {note}")


def main():
    part, n_logs = sys.argv[1], int(sys.argv[2])
    package = Path(ope_checks.__file__).parent
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True)
    print(f"ope_checks of commit {commit.stdout.decode().strip()}, ", end="")
    print(f"Python {platform.python_version()}, numpy {np.__version__}; ", end="")
    print(f"{os.cpu_count()} CPUs, load average at the start {os.getloadavg()[0]:.1f}")
    known, began = known_value(), time.perf_counter()
    print(f"known value {known:.6f}")
    {"intervals": intervals, "check": check}[part](n_logs, known)
    print(f"{time.perf_counter() - began:.0f} seconds")


if __name__ == "__main__":
    main()
