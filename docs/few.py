"""Whether `coverage_check` says rightly how much more log it takes where the rewards are too few
for every unit (D025).

python docs/few.py NOTED, from the root of the checkout

It draws logs of each world of `WORLDS` until NOTED of them get the note, reads each with the
defaults of the check but 1,000 replicates, and then draws two more logs of the same world, half and
twice as long as the number of the note says, at the same rows a day. The number is right if the
best unit of the shorter one covers less than 0.935 with independent rewards and that of the longer
one 0.935 or more, by blocks of 10 and 60 minutes, 4,000 data sets and 1,000 replicates. A line a
world gives the logs drawn, the median of the number, and how often it was right, too small (the
longer log falls short) and too large (the shorter one is enough). Every draw comes from a fixed
seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import platform
import re
import subprocess
import sys
import time
from multiprocessing import Pool

import numpy as np

import ope_checks
from ope_checks import Log, coverage_check
from ope_checks.coverage import ENOUGH

SEED = int(os.environ.get("FEW_SEED", 20270107))  # another one for a trial
WORLDS = ("uniform, 10,000 rows", "softmax, 2,000 rows", "best action, 5,000 rows")


def drawn(world, i, times, part):
    """Log i of a world, `times` as long: its policies and rates do not change with `part`."""
    of, rng = (np.random.default_rng([SEED, world, i, x]) for x in (0, 1 + part))
    rows, days, rate, few, many = (
        (10_000, 7, (0.003, 0.006), 34, 80),
        (2_000, 1, (0.01, 0.03), 5, 20),
        (5_000, 3, (0.005, 0.01), 5, 20),
    )[world]
    n_actions = int(of.integers(few, many + 1))
    rates = np.minimum(of.uniform(*rate) * np.exp(0.5 * of.normal(size=n_actions)), 1)
    sender = np.full(n_actions, 1 / n_actions)
    if world == 1:
        sender = np.exp(of.normal(size=n_actions))
        sender /= sender.sum()
    target = of.dirichlet(np.full(n_actions, 0.1 if world == 0 else 0.5))
    if world == 2:
        target = 0.2 / n_actions + 0.8 * np.eye(n_actions)[rates.argmax()]
    n = round(rows * times)
    a = rng.choice(n_actions, n, p=sender)
    return Log(
        reward=(rng.random(n) < rates[a]).astype(float),
        time=np.sort(rng.random(n)) * days * times * 86_400,
        propensity=sender[a],
        target=target[a],
        action=a,
    )


def best(log, i):
    """The highest coverage of a unit with independent rewards."""
    check = coverage_check(log, units=(10, 60), n_data_sets=4_000, n_replicates=1_000, seed=i)
    return max(c.coverage for c in check.independent.values())


def read(task):
    """The number of the note on log i of a world and whether it is right, or None without one."""
    world, i = task
    try:
        check = coverage_check(drawn(world, i, 1, 0), n_replicates=1_000, seed=i)
    except ValueError:  # no reward that counts
        return task, None, None
    said = re.findall(r"about ([\d.]+) times as much log", " ".join(check.calibration["notes"]))
    if not said:
        return task, None, None
    times = float(said[0])
    if best(drawn(world, i, times / 2, 1), i) >= ENOUGH:
        return task, times, "too large"
    return task, times, "right" if best(drawn(world, i, 2 * times, 2), i) >= ENOUGH else "too small"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    commit = subprocess.run(
        ["git", "-C", os.path.dirname(ope_checks.__file__), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    print(
        f"ope_checks of commit {commit}, Python {platform.python_version()}, numpy "
        f"{np.__version__}; {os.cpu_count()} CPUs"
    )
    wanted, began, total = int(sys.argv[1]), time.perf_counter(), 0
    with Pool() as pool:
        for world, name in enumerate(WORLDS):
            found, first = [], 0
            # in turns of 40 logs, so that the logs counted are the first ones
            while len(found) < wanted:
                turn = pool.map(read, [(world, i) for i in range(first, first + 40)], chunksize=1)
                found += [x for x in turn if x[1] is not None]
                first += 40
            found = found[:wanted]
            count = {k: sum(x[2] == k for x in found) for k in ("right", "too small", "too large")}
            total += count["right"]
            print(
                f"{name}: {wanted} of the first {found[-1][0][1] + 1} logs with the note, which "
                f"says {np.median([x[1] for x in found]):.1f} times in the median; {count}",
                flush=True,
            )
    share = total / (wanted * len(WORLDS))
    print(f"right on {share:.1%}; {time.perf_counter() - began:,.0f} seconds")
