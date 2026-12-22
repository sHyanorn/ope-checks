"""`coverage_check` against the real coverage at high click rates and moving weights.

python docs/rates.py intervals LOGS [WORLD ...], from the root of the checkout, and
python docs/rates.py check LOGS [WORLD ...]

A log holds 30,000 rows at any time of a week, each one of 20 actions logged uniformly,
with rewards at rates of 0.4 to 1.6 times a mean rate by action. The worlds:

- 0.005, 0.2, 0.5 and any other number: independent rewards at that mean rate, and a
  target that gives each action a probability of its own.
- hour: a mean rate of 0.5, and a target that moves between two policies with the hour
  of the day.
- users: a mean rate of 0.3 and 1,500 users who return at any time, each with a target
  and a factor on the click rate, from 0.1 to 1.9, of their own. The user is the
  impression.
- weeks: a mean rate of 0.5, and a target that draws a new policy every hour. The known
  value is the target's over many such weeks.

`intervals` gives the share of LOGS logs, everything drawn anew, whose 95% interval holds
the known value when rows, blocks of 10 and 60 minutes and, for users, users are
resampled (500 replicates). `check` gives the coverage that `coverage_check` reads on
each of LOGS logs (1,000 data sets, 400 in the worlds whose weights move, and 250
replicates) under dependence, the scenario its labels come from, and with independent
rewards. Every draw comes from a fixed seed.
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

HOUR = 3_600  # seconds
N, USERS, N_ACTIONS = 30_000, 1_500, 20
RATE = np.linspace(0.4, 1.6, N_ACTIONS)  # times the mean rate
POLICY = np.random.default_rng(1).dirichlet(np.full(N_ACTIONS, 2.0))
OTHER = np.random.default_rng(2).dirichlet(np.full(N_ACTIONS, 0.5))


def draw(world, i):
    """Log i of a world and its known value."""
    rng = np.random.default_rng([20261223, i, *world.encode()])
    t = np.sort(rng.uniform(0, 168 * HOUR, N))
    hour = (t // HOUR).astype(int)
    action = rng.integers(N_ACTIONS, size=N)
    rate, user = 0.5 * RATE, None
    factor: float | np.ndarray = 1.0
    known: float | np.ndarray
    if world == "hour":
        share = (1 + np.sin(2 * np.pi * hour / 24)) / 2
        target = share * POLICY[action] + (1 - share) * OTHER[action]
        known = (POLICY + OTHER) @ rate / 2
    elif world == "users":
        rate, user = 0.3 * RATE, rng.integers(USERS, size=N)
        target = rng.dirichlet(np.full(N_ACTIONS, 0.5), USERS)[user, action]
        factor = rng.uniform(0.1, 1.9, USERS)[user]
        known = rate.mean()
    elif world == "weeks":
        target = rng.dirichlet(np.full(N_ACTIONS, 0.5), 168)[hour, action]
        known = rate.mean()
    else:
        rate = float(world) * RATE
        target, known = POLICY[action], POLICY @ rate
    log = Log(
        reward=rng.random(N) < rate[action] * factor,
        time=t,
        propensity=np.full(N, 1 / N_ACTIONS),
        target=target,
        action=action,
        impression=user,
    )
    return log, float(known)


def ends(log, i):
    """The two ends of the 95% interval by resampling unit."""
    # a resample of rows holds K ~ Binomial(N, m / N) of the m rewarded ones, each as likely
    weighted = (log.weight * log.reward)[log.reward > 0]
    rng = np.random.default_rng([i, 0])
    k = rng.binomial(N, len(weighted) / N, 500)
    drawn = weighted[rng.integers(len(weighted), size=k.sum())]
    rows = np.add.reduceat(drawn, np.cumsum(k) - k) / N
    held = {"rows": tuple(np.percentile(rows, [2.5, 97.5]))}
    for m in (10, 60):
        ci = block_interval(log, minutes=m, n_replicates=500, seed=[i, m])
        held[str(m)] = ci.low, ci.high
    if log.impression is not None:
        # each user a minute, so that a block of a minute holds the rows of one user
        user = np.unique(log.impression, return_inverse=True)[1]
        x = Log(log.reward, 60 * user, log.propensity, log.target)
        ci = block_interval(x, minutes=1, n_replicates=500, seed=[i, 1])
        held["impressions"] = ci.low, ci.high
    return held


def intervals(world, n_logs):
    held: dict[str, int] = {}
    for i in range(n_logs):
        log, known = draw(world, i)
        for unit, (low, high) in ends(log, i).items():
            held[unit] = held.get(unit, 0) + bool(low <= known <= high)
    print(f"{world}: of {n_logs} logs, the share whose 95% interval holds the known value")
    for unit, k in held.items():
        low, high = wilson(k, n_logs)
        print(f"  {unit}: {k / n_logs:.3f} ({low:.3f} to {high:.3f})")


def check(world, n_logs):
    print(f"{world}: what coverage_check reads under dependence, and with independent rewards")
    n = 400 if world in ("hour", "users", "weeks") else 1_000
    for i in range(n_logs):
        log, _ = draw(world, i)
        units = ("rows", 10, 60) + (() if log.impression is None else ("impressions",))
        c = coverage_check(log, units=units, n_data_sets=n, n_replicates=250, seed=[7, i])
        for name, read in (("dependent", c.dependent), ("independent", c.independent)):
            said = ", ".join(f"{u} {v.coverage:.3f} {v.label}" for u, v in read.items())
            print(f"  log {i}, {name}: {said}", flush=True)


def main():
    part, n_logs = sys.argv[1], int(sys.argv[2])
    worlds = sys.argv[3:] or ["0.005", "0.2", "0.5", "hour", "users", "weeks"]
    package = Path(ope_checks.__file__).parent
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True)
    print(f"ope_checks of commit {commit.stdout.decode().strip()}, ", end="")
    print(f"Python {platform.python_version()}, numpy {np.__version__}; ", end="")
    print(f"{os.cpu_count()} CPUs, load average at the start {os.getloadavg()[0]:.1f}")
    for world in worlds:
        began = time.perf_counter()
        {"intervals": intervals, "check": check}[part](world, n_logs)
        print(f"{world}: {time.perf_counter() - began:.0f} seconds", flush=True)


if __name__ == "__main__":
    main()
