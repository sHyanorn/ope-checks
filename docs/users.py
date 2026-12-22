"""Intervals and `coverage_check` on logs in which one user has several rows.

python docs/users.py PART LOGS [SCENARIO ...], from the root of the checkout.
python docs/users.py mixed LOGS [USERS ...]

A log holds 30,000 rows of 1,500 users over a week, 20 rows a user on average, each row
one of 20 actions logged uniformly, a target that gives each action a probability of its
own, and click rates of 2% to 8% by action times a factor of each user's own, from a
gamma distribution with mean 1 and variance 1. Everything but the target and the rates
is drawn anew for each log. The scenarios:

- R: users who return. Their rows come at any time of the week.
- V: users who visit once. Their rows lie within five minutes of each other.

The known value is the target's mean reward. PART is one of

- intervals: of LOGS logs, the share whose 95% interval holds the known value, with its
  Wilson interval, when rows, blocks of 10 and 60 minutes and users are resampled (1,000
  replicates; users as docs/intervals.md does it, each a block of its own).
- check: the coverage that `coverage_check` reads on each of LOGS logs (1,000 data sets,
  500 replicates), without and with the user's id as `impression`.
- predicted: over LOGS logs, the least, the median and the largest of the coverages that
  `coverage_check` predicts from second moments, without and with the id.
- mixed: over LOGS logs of a day, 30,000 rows of USERS users (1,500 and 6,000) of whom a
  share returns at any time and the rest visit once, how far the coverage of rows that
  the check predicts with the id lies from what it predicts without sessions. Users are
  independent here, so the prediction without sessions is the one to compare with.

Every draw comes from a fixed seed, and log i is the same in every part.
"""

import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import ope_checks
from ope_checks import Log, block_interval, coverage, coverage_check
from ope_checks.reading import wilson

DAY = 86_400  # seconds
WEEK = 7 * DAY
N, USERS, N_ACTIONS = 30_000, 1_500, 20
RATE = 0.05 * np.linspace(0.4, 1.6, N_ACTIONS)
TARGET = np.random.default_rng(1).dirichlet(np.full(N_ACTIONS, 2.0))
KNOWN = float(TARGET @ RATE)


def columns(scenario, i, users=USERS, share=0.0):
    """The columns of log i of a scenario, with the user of each row as `impression`.

    In M, the mixed logs, each user returns with probability `share`."""
    rng = np.random.default_rng([20261222, ord(scenario), i])
    user = rng.integers(users, size=N)
    if scenario == "R":
        t = rng.uniform(0, WEEK, N)
    elif scenario == "V":
        t = rng.uniform(0, WEEK, USERS)[user] + rng.uniform(0, 300, N)
    elif scenario == "M":
        visit = rng.uniform(0, DAY - 300, users)[user] + rng.uniform(0, 300, N)
        t = np.where((rng.random(users) < share)[user], rng.uniform(0, DAY, N), visit)
    else:
        raise ValueError(f"a scenario is R or V, got {scenario!r}")
    action = rng.integers(N_ACTIONS, size=N)
    return {
        "reward": rng.random(N) < np.minimum(RATE[action] * rng.gamma(1, 1, users)[user], 1),
        "time": t,
        "propensity": np.full(N, 1 / N_ACTIONS),
        "target": TARGET[action],
        "action": action,
        "impression": user,
    }


def ends(x, i):
    """The two ends of the 95% interval of the columns `x` by resampling unit."""
    log, weighted = Log(**x), x["target"] / x["propensity"] * x["reward"]
    value, count = np.unique(weighted, return_counts=True)
    rows = np.random.default_rng([i, 0]).multinomial(N, count / N, 1_000) @ value / N
    held = {"rows": tuple(np.percentile(rows, [2.5, 97.5]))}
    for m in (10, 60):
        ci = block_interval(log, minutes=m, n_replicates=1_000, seed=[i, m])
        held[f"blocks of {m} minutes"] = ci.low, ci.high
    # each user a minute, so that a block of a minute holds the rows of one user
    user = np.unique(x["impression"], return_inverse=True)[1]
    ci = block_interval(Log(**x | {"time": 60 * user}), minutes=1, n_replicates=1_000, seed=[i, 1])
    return held | {"users": (ci.low, ci.high)}


def intervals(scenario, n_logs):
    held: dict[str, int] = {}
    for i in range(n_logs):
        for unit, (low, high) in ends(columns(scenario, i), i).items():
            held[unit] = held.get(unit, 0) + bool(low <= KNOWN <= high)
    print(f"{scenario}: of {n_logs} logs, the share whose 95% interval holds the known value")
    for unit, k in held.items():
        low, high = wilson(k, n_logs)
        print(f"  {unit}: {k / n_logs:.3f} ({low:.3f} to {high:.3f})")


def checked(x, with_id, **counts):
    """`coverage_check` of the columns `x`, or the message it stops with."""
    units = ("rows", 10, 60) + (("impressions",) if with_id else ())
    log = Log(**x if with_id else {name: c for name, c in x.items() if name != "impression"})
    try:
        return coverage_check(log, units=units, seed=7, **counts)
    except ValueError as error:
        return str(error)


def check(scenario, n_logs):
    for with_id in (False, True):
        print(f"{scenario}: what coverage_check reads {'with' if with_id else 'without'} the id")
        for i in range(n_logs):
            c = checked(columns(scenario, i), with_id, n_data_sets=1_000, n_replicates=500)
            if not isinstance(c, str):
                c = ", ".join(f"{u} {v.coverage:.3f} {v.label}" for u, v in c.items())
            print(f"  log {i}: {c}", flush=True)


def predicted(scenario, n_logs):
    for with_id in (False, True):
        checks = [
            checked(columns(scenario, i), with_id, n_data_sets=2, n_replicates=2)
            for i in range(n_logs)
        ]
        read = [c for c in checks if not isinstance(c, str)]
        print(
            f"{scenario}: what coverage_check predicts {'with' if with_id else 'without'} ", end=""
        )
        print(f"the id; it stops on {n_logs - len(read)} of {n_logs} logs")
        for unit in read[0] if read else ():
            p = np.array([c[unit].predicted for c in read])
            print(f"  {unit}: {p.min():.3f}, {np.median(p):.3f}, {p.max():.3f}")


def mixed(users, n_logs):
    print(
        f"{users} users: rows with the id, less rows without sessions, on {n_logs} logs: ", end=""
    )
    print("5th percentile, median, largest; logs with a session strength above 0")
    most = coverage.MOST
    for share in (0.0, 0.2, 0.4):
        gap, solved = [], 0
        for i in range(n_logs):
            x = columns("M", i, int(users), share)
            read = checked(x, True, n_data_sets=2, n_replicates=2)
            coverage.MOST = -1  # every log without sessions
            without = checked(x, True, n_data_sets=2, n_replicates=2)
            coverage.MOST = most
            gap.append(read["rows"].predicted - without["rows"].predicted)
            solved += read.calibration["sessions"][0]["e"] > 0
        low, median = np.percentile(gap, [5, 50])
        print(
            f"  {share:.0%} return: {low:.3f}, {median:.3f}, {max(gap):.3f}; {solved}", flush=True
        )


def main():
    part, n_logs = sys.argv[1], int(sys.argv[2])
    scenarios = sys.argv[3:] or (["1500", "6000"] if part == "mixed" else ["R", "V"])
    package = Path(ope_checks.__file__).parent
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True)
    print(f"ope_checks of commit {commit.stdout.decode().strip()}, ", end="")
    print(f"Python {platform.python_version()}, numpy {np.__version__}; ", end="")
    print(f"{os.cpu_count()} CPUs, load average at the start {os.getloadavg()[0]:.1f}")
    print(f"known value {KNOWN:.6f}")
    parts = {"intervals": intervals, "check": check, "predicted": predicted, "mixed": mixed}
    for scenario in scenarios:
        began = time.perf_counter()
        parts[part](scenario, n_logs)
        print(f"{scenario}: {time.perf_counter() - began:.0f} seconds", flush=True)


if __name__ == "__main__":
    main()
