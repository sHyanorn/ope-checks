"""Logs of users on which an interval or `coverage_check` needs care.

python docs/limits.py intervals LOGS [WORLD ...], from the root of the checkout, and
python docs/limits.py check LOGS [WORLD ...]

Actions, target and click rates are those of docs/users.py, and the worlds:

- visits: 200 users with 10 visits each at any time of a week, 10 rows to a visit within
  five minutes, and a factor on the click rate of each visit's own, from a gamma
  distribution with mean 1 and variance 2. A user's visits are independent.
- mixed: 1,500 users over a day, of whom 40% return at any time and the rest visit once,
  each with a factor of their own of variance 1, as in the part `mixed` of docs/users.py.
- 12/0.05, 30/0.05, 12/1 and 30/1, or other numbers: as many users as the first says, who
  return at any time of a week with 30,000 rows between them, each with a factor of their
  own of the variance that the second says.
- both: 1,500 users who return, in the log and in an on-policy log of 30,000 rows whose
  policy is the target. The known value of the ratio is 1.

`intervals` gives the share of LOGS logs whose 95% interval holds the known value, for
blocks of 10 and 60 minutes and for users (1,000 replicates). `check` gives what
`coverage_check` reads on each of LOGS logs (1,000 data sets, 500 replicates) with the
user's id as `impression`, and for visits without an id and with the visit's too; after
a slash, what it predicts. Every draw comes from a fixed seed.
"""

import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from users import KNOWN, N_ACTIONS, RATE, TARGET, WEEK, columns

import ope_checks
from ope_checks import Log, block_interval, coverage_check
from ope_checks.reading import wilson


def visits(i):
    """The columns of a log of visits, and the visit of each row."""
    rng = np.random.default_rng([20261225, i])
    visit = np.repeat(np.arange(2_000), 10)
    n, action = len(visit), rng.integers(N_ACTIONS, size=len(visit))
    rate = RATE[action] * rng.gamma(0.5, 2, 2_000)[visit]
    x = {
        "reward": rng.random(n) < np.minimum(rate, 1),
        "time": rng.uniform(0, WEEK, 2_000)[visit] + rng.uniform(0, 300, n),
        "propensity": np.full(n, 1 / N_ACTIONS),
        "target": TARGET[action],
        "action": action,
        "impression": visit // 10,
    }
    return x, visit


def few(users, variance, i):
    """The columns of a log of a few users."""
    rng = np.random.default_rng([20261227, users, round(1_000 * variance), i])
    user, action = rng.integers(users, size=30_000), rng.integers(N_ACTIONS, size=30_000)
    rate = RATE[action] * rng.gamma(1 / variance, variance, users)[user]
    return {
        "reward": rng.random(30_000) < np.minimum(rate, 1),
        "time": rng.uniform(0, WEEK, 30_000),
        "propensity": np.full(30_000, 1 / N_ACTIONS),
        "target": TARGET[action],
        "action": action,
        "impression": user,
    }


def both(i):
    """A log and an on-policy log of the same users."""
    rng = np.random.default_rng([20261226, i])
    factor, logs = rng.gamma(1, 1, 1_500), []
    for policy in (np.full(N_ACTIONS, 1 / N_ACTIONS), TARGET):
        user = rng.integers(1_500, size=30_000)
        action = rng.choice(N_ACTIONS, size=30_000, p=policy)
        x = {
            "reward": rng.random(30_000) < np.minimum(RATE[action] * factor[user], 1),
            "time": rng.uniform(0, WEEK, 30_000),
            "action": action,
            "impression": user,
        }
        if not logs:
            x |= {"propensity": policy[action], "target": TARGET[action]}
        logs.append(Log(**x))
    return logs


def draw(world, i):
    """Log i of a world, its reference or None, and the known value."""
    if world == "both":
        return *both(i), 1.0
    if world == "visits":
        x = visits(i)[0]
    elif world == "mixed":
        x = columns("M", i, 1_500, 0.4)
    else:
        users, variance = world.split("/")
        x = few(int(users), float(variance), i)
    return Log(**x), None, KNOWN


def intervals(world, n_logs):
    held = dict.fromkeys((10, 60, "impressions"), 0)
    for i in range(n_logs):
        log, reference, known = draw(world, i)
        for unit in held:
            ci = block_interval(
                log, minutes=unit, reference=reference, n_replicates=1_000, seed=[i, 1]
            )
            held[unit] += ci.low <= known <= ci.high
    print(f"{world}: of {n_logs} logs, the share whose 95% interval holds the known value")
    for unit, k in held.items():
        low, high = wilson(k, n_logs)
        print(f"  {unit}: {k / n_logs:.3f} ({low:.3f} to {high:.3f})")


def check(world, n_logs):
    for name in ("no", "the visit's", "the user's") if world == "visits" else ("the user's",):
        print(f"{world}: what coverage_check reads with {name} id")
        for i in range(n_logs):
            log, reference, _ = draw(world, i)
            units: tuple = (10, 60, "impressions")
            if name != "the user's":
                x, visit = visits(i)
                log = Log(**x | {"impression": visit if name == "the visit's" else None})
                units = units if name == "the visit's" else (10, 60)
            try:
                c = coverage_check(
                    log,
                    units=units,
                    reference=reference,
                    n_data_sets=1_000,
                    n_replicates=500,
                    seed=[7, i],
                )
                said = ", ".join(
                    f"{u} {v.coverage:.3f} {v.label} / {v.predicted:.3f}" for u, v in c.items()
                )
            except ValueError as error:
                said = f"stops: {error}"
            print(f"  log {i}: {said}", flush=True)


def main():
    part, n_logs = sys.argv[1], int(sys.argv[2])
    package = Path(ope_checks.__file__).parent
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True)
    print(f"ope_checks of commit {commit.stdout.decode().strip()}, ", end="")
    print(f"Python {platform.python_version()}, numpy {np.__version__}; ", end="")
    print(f"{os.cpu_count()} CPUs, load average at the start {os.getloadavg()[0]:.1f}")
    for world in sys.argv[3:] or ["visits", "mixed", "12/0.05", "30/0.05", "12/1", "30/1", "both"]:
        began = time.perf_counter()
        {"intervals": intervals, "check": check}[part](world, n_logs)
        print(f"{world}: {time.perf_counter() - began:.0f} seconds", flush=True)


if __name__ == "__main__":
    main()
