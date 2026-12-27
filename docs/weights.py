"""How often `coverage_check` and `block_interval` say that the mean weight looks wrong, on logs
with right probabilities and on logs with a fault.

python docs/weights.py clean LOGS, from the root of the checkout,
python docs/weights.py faults LOGS,
python docs/weights.py labels LOGS, and
python docs/weights.py intervals LOGS KEPT

Each log draws a world of its own: 2 to 20 actions, a feature vector of each user and of
each row, a logging policy and a target that score the actions by the features. A policy
is uniform, takes its best action but for a share of random ones (`best 0.01`) or takes
each action by the softmax of its scores times a number (`softmax 2`).

`clean` draws logs whose probabilities are right, LOGS in each cell, and counts those whose
mean weight lies outside the range that `mean_weight` gives. A cell has 12 to 6,000 users
with 1, 5 or 20 rows each, equal or geometric numbers of them; an action drawn afresh for
each row or once for each user; and a mild logging policy (uniform, best 0.2, softmax 0.5)
or a sharp one (best 0.01 and 0.05, softmax 1, 2 and 4), which makes heavy weights. In the
cells `account` one user has a tenth to ten times the rows of all the others together, and in the
cells `hours` the log has no id and is cut into 24 or 336 hours. Features count fully, by
0.3 or not at all, so that some policies are the same for every user.

`faults` draws LOGS logs with a target that follows the reward rates and as many with one
that goes against them: 6,000 users with 20 rows each at any time of 336 hours, the action
drawn afresh for each row. It plants each fault in each log and gives the share of logs whose
95% interval over users misses the target's mean reward (1,000 replicates), the share for
which `coverage_check` says that the mean weight looks wrong, in a note or in the error it
stops with, that share among the logs that miss, the share on which it stops, and the median
of the estimate over the target's mean reward.

`labels` gives, for some of the faults, what `coverage_check` reads for the unit
`"impressions"` on LOGS such logs (1,000 data sets, 500 replicates).

`intervals` draws LOGS logs of their own in each cell of `clean` and counts those whose mean
weight `block_interval` notes (D019), by impressions and by blocks of 10 and 60 minutes. Every
reward is 1, since the note does not read them. Then it draws KEPT logs of 1,000 users with 20
rows each over 336 hours whose action is drawn once and kept, for a user, an hour or a day, and
gives by way of resampling the share noted and the share whose 95% interval (1,000 replicates)
holds the target's mean reward.

Every draw comes from a fixed seed.
"""

import itertools
import os
import platform
import subprocess
import sys
import time
import warnings
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import ope_checks
from ope_checks import Log, block_interval, coverage_check
from ope_checks.intervals import ASTRAY, COPIED, mean_weight

warnings.filterwarnings("ignore", f"{ASTRAY}|.*{COPIED}")  # they are counted, or planted
HOUR = 3_600  # seconds
MILD = ("uniform", "best 0.2", "softmax 0.5")
SHARP = ("best 0.01", "best 0.05", "softmax 1", "softmax 2", "softmax 4")
TARGETS = ("best 0", "best 0.1", "softmax 0.5", "softmax 1", "softmax 2", "softmax 4")
CELLS = [
    *itertools.product((12, 30, 100, 300, 1_000, 6_000), ("fresh", "kept"), ("mild", "sharp")),
    *(("account", *x) for x in itertools.product(("fresh", "kept"), ("mild", "sharp"))),
    *(("hours", hours, x) for x in ("mild", "sharp") for hours in (24, 336)),
]
KEPT = ("a user", "an hour", "a day")
FAULTED = ("softmax 0.5", "softmax 1", "softmax 2", "best 0.1", "best 0.3", "softmax 1 or any")


def policy(name, score):
    """The probability of each action in each row."""
    n_actions = score.shape[1]
    if name == "uniform":
        return np.full_like(score, 1 / n_actions)
    kind, number, *mixed = name.split()
    if kind == "best":
        p = np.full_like(score, float(number) / n_actions)
        p[np.arange(len(p)), score.argmax(axis=1)] += 1 - float(number)
        return p
    p = np.exp(float(number) * (score - score.max(axis=1, keepdims=True)))
    p /= p.sum(axis=1, keepdims=True)
    return 0.8 * p + 0.2 / n_actions if mixed else p


def taken(rng, p, user=None):
    """The action of each row, or with `user` one draw for all rows of a user."""
    u = rng.random(len(p)) if user is None else rng.random(user.max() + 1)[user]
    return (u[:, None] > p.cumsum(axis=1)).sum(axis=1).clip(max=p.shape[1] - 1)


def sound(rng, cell):
    """A log of one cell with right probabilities: the propensity, the target and the user of each
    row, and the names of the two policies."""
    kept, sharp = cell[1] == "kept", cell[2] == "sharp"
    users = {"account": 300, "hours": 1_000}.get(cell[0], cell[0])
    each = int(rng.choice([1, 5, 20] if users < 1_000 else [1, 5]))
    rows = rng.geometric(1 / each, users) if rng.random() < 0.5 else np.full(users, each)
    if cell[0] == "account":
        rows[0] = max(1, round(rng.choice([0.1, 1, 10]) * users * each))
    user = np.repeat(np.arange(users), rows)
    n, n_actions = len(user), int(rng.integers(2, 21))
    x = rng.normal(size=(users, 3))[user]
    if not kept:
        x = 0.7 * x + 0.7 * rng.normal(size=(n, 3))
    counts = rng.choice([0, 0.3, 1])
    logging, other = counts * rng.normal(size=(2, 3, n_actions))
    near = rng.uniform(-1, 1)  # how near the target's scores are to those of the logging policy
    names = str(rng.choice(SHARP if sharp else MILD)), str(rng.choice(TARGETS))
    b = policy(names[0], x @ logging + 0.5 * rng.normal(size=n_actions))
    score = x @ (near * logging + (1 - near**2) ** 0.5 * other)
    target = policy(names[1], score + 0.5 * rng.normal(size=n_actions))
    action = taken(rng, b, user if kept else None)
    return b[np.arange(n), action], target[np.arange(n), action], user, names


def clean(cell, i):
    """Whether right probabilities give a mean weight outside its range, or None where the
    target gives weight to no row, which both functions refuse; the signs of the world."""
    rng = np.random.default_rng([20261228, 1, CELLS.index(cell), i])
    b, target, user, names = sound(rng, cell)
    if not target.any():
        return None, names
    hour = rng.integers(cell[1] if cell[0] == "hours" else 168, size=len(b))
    mean, (low, high) = mean_weight(target / b, b, None if cell[0] == "hours" else user, hour)
    return ("low" if mean < low else "high" if mean > high else "in"), names


def noted(log, minutes, n_replicates=1):
    """The interval, and whether `block_interval` notes the mean weight; None where it refuses the
    log."""
    try:
        ci = block_interval(log, minutes=minutes, n_replicates=n_replicates, seed=0)
    except ValueError:
        return None
    return ci, any(ASTRAY in text for text in ci.notes)


def called(job):
    """Of one log of a cell: whether the mean weight is noted, by way of resampling."""
    cell, i = job
    rng = np.random.default_rng([20261231, 1, CELLS.index(cell), i])
    b, target, user, _ = sound(rng, cell)
    hours, ids = (cell[1], None) if cell[0] == "hours" else (168, user)
    time = rng.uniform(0, hours * HOUR, len(b))
    log = Log(np.ones(len(b)), time, b, target, impression=ids)
    read = {m: noted(log, m) for m in (10, 60) + (("impressions",) if ids is not None else ())}
    return cell, {m: x[1] for m, x in read.items() if x}


def kept(job):
    """Of one log whose action is kept: whether the mean weight is noted and whether the interval
    holds the target's mean reward, by way of resampling."""
    span, i = job
    rng = np.random.default_rng([20261231, 2, KEPT.index(span), i])
    user, n_actions = np.repeat(np.arange(1_000), 20), int(rng.integers(2, 11))
    time = rng.uniform(0, 336 * HOUR, len(user))
    b, target = (
        policy(str(rng.choice(names)), rng.normal(size=(1, n_actions)))[0]
        for names in (MILD, ("softmax 0.5", "softmax 1", "best 0.1"))
    )
    together = {"a user": user, "an hour": time // HOUR, "a day": time // (24 * HOUR)}[span]
    action = taken(rng, np.tile(b, (len(user), 1)), together.astype(int))
    rate = rng.uniform(0.02, 0.1, n_actions)
    reward = rng.random(len(user)) < rate[action]
    log, apart = (Log(reward, time, b[action], target[action], action, x) for x in (user, None))
    read = {m: noted(log, m, 1_000) for m in ("impressions", 10, 60, 1_440)}
    if span == "a user":
        read["60 without the id"] = noted(apart, 60, 1_000)
    return span, {
        way: (said, ci.low <= target @ rate <= ci.high) for way, (ci, said) in read.items()
    }


def faulted(better, i):
    """The log with each fault, by name, and the target's mean reward."""
    rng = np.random.default_rng([20261228, 2, better, i])
    users, n, n_actions = 6_000, 120_000, int(rng.integers(3, 21))
    user, rows = np.repeat(np.arange(users), 20), np.arange(n)
    hour = rng.uniform(0, 336, n)
    x = 0.7 * rng.normal(size=(users, 3))[user] + 0.7 * rng.normal(size=(n, 3))
    x = np.column_stack([x, np.ones(n)])

    def scores():
        return x @ (rng.normal(size=(4, n_actions)) * np.array([[1], [1], [1], [0.5]]))

    likes, habit = scores(), scores()
    rate = 0.03 * np.exp(0.5 * likes) * rng.gamma(2, 0.5, users)[user][:, None]
    rate = np.minimum(rate, 0.9)
    logging = policy(str(rng.choice(FAULTED)), 0.4 * likes + 0.9 * habit)
    follows = 0.8 * likes if better else -0.8 * likes
    target = policy(str(rng.choice(["softmax 1", "softmax 2", "best 0.1"])), follows + 0.5 * habit)
    other = policy("softmax 1", scores())
    near = logging * np.exp(0.2 * scores())
    near /= near.sum(axis=1, keepdims=True)

    def drawn(p):
        action = taken(rng, p)
        return {
            "reward": rng.random(n) < rate[rows, action],
            "time": hour * HOUR,
            "propensity": p[rows, action],
            "target": target[rows, action],
            "action": action,
            "impression": user,
        }

    def kept(x, index):
        return {name: column[index] for name, column in x.items()}

    right = drawn(logging)
    action, reward, b, t = (right[c] for c in ("action", "reward", "propensity", "target"))
    never = logging.copy()  # an action of the target that the logging policy never takes
    never[:, rng.integers(n_actions)] = 0
    least = never.sum(axis=1) > 0
    never = np.where(least[:, None], never, 1 / n_actions)
    never /= never.sum(axis=1, keepdims=True)
    heavy = np.bincount(action, t / b, n_actions).argmax()
    logs = {
        "none": right,
        "propensities shifted by one row": right | {"propensity": np.roll(b, 1)},
        "propensities of another model": right | {"propensity": other[rows, action]},
        "propensities and target swapped": right | {"propensity": t, "target": b},
        "propensities clipped at 0.10": right | {"propensity": np.maximum(b, 0.10)},
        "propensities the shares of the actions": right
        | {"propensity": (np.bincount(action) / n)[action]},
        "propensities of a model slightly off": right | {"propensity": near[rows, action]},
        "propensities clipped at 0.05": right | {"propensity": np.maximum(b, 0.05)},
        "target times 1.05": right | {"target": np.minimum(1.05 * t, 1)},
        "target times 0.95": right | {"target": 0.95 * t},
        "an action never logged": drawn(never),
        "half the rows of an action left out": kept(
            right, (action != heavy) | (rng.random(n) < 0.5)
        ),
        "3 in 10 rewarded rows twice": kept(
            right, np.r_[rows, np.flatnonzero(reward & (rng.random(n) < 0.3))]
        ),
        "rewards of the last 12 hours missing": right | {"reward": reward & (hour < 324)},
        "rewards of the last 36 hours missing": right | {"reward": reward & (hour < 300)},
    }
    return logs, float((target * rate).sum(axis=1).mean())


def checked(log, **arguments):
    """`coverage_check` of the log, or None where it stops, and whether a note or the error
    says that the mean weight looks wrong."""
    try:
        check = coverage_check(log, **arguments)
    except ValueError as error:
        return None, ASTRAY in str(error)
    return check, any(ASTRAY in note for note in check.calibration["notes"])


def judged(job):
    """Of each fault in one log: whether the interval misses, whether the check says that the
    mean weight looks wrong, whether it stops, and the estimate over the target's mean
    reward."""
    logs, known = faulted(*job)
    read = {}
    for name, columns in logs.items():
        log = Log(**columns)
        ci = block_interval(log, minutes="impressions", n_replicates=1_000, seed=job[1])
        check, said = checked(
            log, units=("impressions", 60), n_data_sets=2, n_replicates=2, seed=job[1]
        )
        read[name] = not ci.low <= known <= ci.high, said, check is None, ci.estimate / known
    return job[0], read


def labelled(job):
    """The label of one log with one fault, and whether its interval holds the known value."""
    name, i = job
    logs, known = faulted(i % 2 == 0, 10_000 + i)
    log = Log(**logs[name])
    ci = block_interval(log, minutes="impressions", n_replicates=1_000, seed=i)
    check, said = checked(log, units=("impressions",), n_data_sets=1_000, n_replicates=500, seed=i)
    c = check and check["impressions"]
    read = f"{c.coverage:.3f} {c.label}" if c else "stops"
    holds = "holds" if ci.low <= known <= ci.high else "misses"
    return name, f"{read}, interval {holds}, {'noted' if said else 'not noted'}"


def cleaned(job):
    cell, first, last = job
    return cell, [clean(CELLS[cell], i) for i in range(first, last)]


def print_clean(pool, n_logs):
    jobs = [(c, i, min(i + 250, n_logs)) for c in range(len(CELLS)) for i in range(0, n_logs, 250)]
    read: dict = {}
    for cell, results in pool.imap_unordered(cleaned, jobs):
        read.setdefault(cell, []).extend(results)
    print("logs outside the range, below and above, of those whose target has weight")
    worlds: Counter = Counter()
    for c, cell in enumerate(CELLS):
        side = Counter(x for x, _ in read[c])
        worlds.update(names for x, names in read[c] if x in ("low", "high"))
        total = sum(side.values()) - side[None]
        print(f"  {' '.join(map(str, cell))}: {side['low']} and {side['high']} of {total}")
    print("the policies of these logs:")
    for (logging, target), k in worlds.most_common():
        print(f"  logged by {logging}, target {target}: {k}")


def print_faults(pool, n_logs):
    read: dict = {}
    for better, by_fault in pool.imap_unordered(judged, itertools.product((1, 0), range(n_logs))):
        for name, x in by_fault.items():
            read.setdefault((name, better), []).append(x)
    for better in (1, 0):
        print(f"target that {'follows' if better else 'goes against'} the reward rates: ", end="")
        print("missed, noted, noted of those missed, stopped, estimate over the known value")
        for name in dict.fromkeys(name for name, _ in read):
            missed, said, stopped, over = map(np.array, zip(*read[name, better], strict=True))
            of = f"{said[missed].mean():.2f}" if missed.any() else "-"
            print(f"  {name}: {missed.mean():.2f}, {said.mean():.2f}, {of}, ", end="")
            print(f"{stopped.mean():.2f}, {np.median(over):.3f}")


def print_labels(pool, n_logs):
    names = (
        "none",
        "propensities shifted by one row",
        "3 in 10 rewarded rows twice",
        "rewards of the last 36 hours missing",
    )
    print("what coverage_check reads for users")
    for name, said in pool.imap(labelled, itertools.product(names, range(n_logs))):
        print(f"  {name}: {said}", flush=True)


def print_intervals(pool, n_logs, n_kept):
    counts: dict = {}
    for cell, read in pool.imap(called, itertools.product(CELLS, range(n_logs)), chunksize=50):
        for m, said in read.items():
            counts.setdefault(cell, {}).setdefault(m, []).append(said)
    print("logs with right probabilities whose mean weight block_interval notes, of those it takes")
    for cell, of in counts.items():
        by = (f"by {m}, {sum(of[m])} of {len(of[m])}" for m in ("impressions", 10, 60) if m in of)
        print(f"  {' '.join(map(str, cell))}: {'; '.join(by)}")
    shares: dict = {}
    for span, read in pool.imap(kept, itertools.product(KEPT, range(n_kept)), chunksize=10):
        for way, x in read.items():
            shares.setdefault((span, way), []).append(x)
    print(f"{n_kept} logs whose action is kept: the mean weight is noted, the interval holds")
    for (span, way), x in shares.items():
        said, holds = np.mean(x, axis=0)
        print(f"  for {span}, by {way}: {said:.3f} noted; {holds:.3f} held")


def main():
    part, counts = sys.argv[1], [int(x) for x in sys.argv[2:]]
    package = Path(ope_checks.__file__).parent
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True)
    print(f"ope_checks of commit {commit.stdout.decode().strip()}, ", end="")
    print(f"Python {platform.python_version()}, numpy {np.__version__}; ", end="")
    print(f"{os.cpu_count()} CPUs, load average at the start {os.getloadavg()[0]:.1f}")
    began = time.perf_counter()
    with Pool() as pool:
        parts = {
            "clean": print_clean,
            "faults": print_faults,
            "labels": print_labels,
            "intervals": print_intervals,
        }
        parts[part](pool, *counts)
    print(f"{time.perf_counter() - began:.0f} seconds")


if __name__ == "__main__":
    main()
