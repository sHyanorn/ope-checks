"""The note of `block_interval` on orders that a join put in the log more than once (D017).

python docs/copies.py SOUND JOINED, from the root of the checkout

It first draws SOUND logs without a copy of each of seven kinds and counts those that get the
note. Six kinds are those of docs/rewards.py (`sound`), all but the one without ids, with seeds
of their own; in the seventh, `items`, a user is shown 2 to 10 items at one time. Each reward is
an amount from a list of 1, 2, 5 or 20 prices, which belong to the items in half of the logs and
are drawn for each order in the others.

Then it draws JOINED logs in each of 18 cells: 2,000, 20,000 or 100,000 rows over a week, 10 rows
a user on average, each one of 10 items logged uniformly, and a target that gives each item a
probability of its own or, in half of the logs, shows one item always. Orders come on 0.8% to
3.2% of the rows by item, times a factor of each user's own, at a price of the item from a list
of 1, 2, 5 or 20. The join repeats the row of an order for each of its lines, with the total of
the order in each: 1 more line for 1 order in 10 (`few`), or 1 + Poisson(1) lines (`many`). Times
are exact or cut to the second or minute (`minute`), to the hour or to the day. It gives how
often the 95% interval over users holds the target's mean reward before the join and after, by
how much the estimate moves, and the share of the joined logs that get the note, of all and of
those whose interval misses. Logs without an order of the target are left out.

Both parts read the note with the item as `action` and without it. Every draw comes from a fixed
seed.
"""

import itertools
import os
import platform
import subprocess
import sys
import time
from multiprocessing import Pool

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np
import rewards

from ope_checks import Log, block_interval
from ope_checks.intervals import COPIED

SEED = 20261230
rewards.SEED = SEED  # the logs of `sound` here are not those of D016
KINDS = ("even", "visits", "hours", "sparse", "dawn", "alike", "items")
PRICES = (1, 2, 5, 20)
CUTS = {"minute": (0, 1, 60), "hour": (3_600,), "day": (rewards.DAY,)}


def listed(rng, item):
    """An amount for each row, from a list of prices."""
    prices = np.round(np.exp(rng.normal(3, 0.8, rng.choice(PRICES))), 2)
    of_items = rng.integers(len(prices), size=item.max() + 1)[item]
    return prices[of_items if rng.random() < 0.5 else rng.integers(len(prices), size=len(item))]


def items(i):
    """Log i of the kind of that name."""
    rng = np.random.default_rng([SEED, 1, i])
    n, shown = int(rng.choice([2_000, 20_000, 100_000])), int(rng.choice([2, 5, 10]))
    n_items = int(rng.choice([10, 50]))
    visit = np.arange(n) // shown
    visits, users = visit[-1] + 1, max(12, n // int(rng.choice([10, 50])))
    item = (rng.integers(n_items, size=visits)[visit] + np.arange(n)) % n_items
    user = rng.integers(users, size=visits)[visit]
    cut = int(rng.choice([1, 60, 3_600]))
    # visits in which more is bought than in others
    rate = rng.choice([0.005, 0.02, 0.1]) * rng.gamma(0.5, 2, visits)[visit]
    target = rng.dirichlet(np.ones(n_items))[item]
    return Log(
        rng.random(n) < rate,
        rng.uniform(0, rewards.WEEK, visits)[visit] // cut * cut,
        np.full(n, 1 / n_items),
        target,
        item,
        user,
    )


def noted(log, reward):
    """Whether the note comes for these amounts, with the item as action and without."""
    said = []
    for action in (log.action, None):
        x = Log(reward, log.time, log.propensity, log.target, action, log.impression)
        ci = block_interval(x, minutes="impressions", n_replicates=1, seed=0)
        said.append(any(COPIED in text for text in ci.notes))
    return said


def judged(job):
    kind, i = job
    log = items(i) if kind == "items" else rewards.sound(kind, i)
    # `block_interval` refuses a log of fewer than 12 users, or without a weighted reward
    if log is None or len(np.unique(log.impression)) < 12 or not (log.weight * log.reward).any():
        return job, None
    rng = np.random.default_rng([SEED, 2, i, *kind.encode()])
    return job, noted(log, log.reward * listed(rng, log.action))


def joined(job):
    """Of a log and the same log after the join: the estimates, whether each interval holds the
    known value, and whether the second gets the note."""
    n, lines, cut, i = job
    rng = np.random.default_rng([SEED, 3, i, n, *lines.encode(), *cut.encode()])
    users = n // 10
    user, item = rng.integers(users, size=n), rng.integers(rewards.A, size=n)
    prices = np.round(np.exp(rng.normal(3, 0.8, rng.choice(PRICES))), 2)
    price = prices[rng.integers(len(prices), size=rewards.A)]
    ordered = rng.random(n) < rewards.RATE[item] * rng.gamma(2, 0.5, users)[user]
    seconds = int(rng.choice(CUTS[cut]))
    moment = rng.uniform(0, rewards.WEEK, n)
    moment = moment // seconds * seconds if seconds else moment
    more = rng.random(n) < 0.1 if lines == "few" else rng.poisson(1, n)
    target = rewards.TARGET if rng.random() < 0.5 else np.eye(rewards.A)[rng.integers(rewards.A)]
    known = target @ (rewards.RATE * price)
    if not (ordered * target[item]).any():
        return job, None
    out = []
    for times in (np.ones(n, int), 1 + ordered * more):
        rows = np.repeat(np.arange(n), times)
        log = Log(
            (ordered * price[item])[rows],
            moment[rows],
            np.full(len(rows), 1 / rewards.A),
            target[item[rows]],
            item[rows],
            user[rows],
        )
        ci = block_interval(log, minutes="impressions", n_replicates=1_000, seed=i)
        out += [ci.estimate, ci.low <= known <= ci.high]
    return job, (*out, *noted(log, log.reward))


def main():
    n_sound, n_joined = map(int, sys.argv[1:])
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    print(f"$ python docs/copies.py {n_sound} {n_joined}")
    print(f"commit {commit.strip()}, Python {platform.python_version()}, numpy {np.__version__}")
    began = time.perf_counter()
    with Pool() as pool:
        said: dict = {kind: [] for kind in KINDS}
        jobs = itertools.product(KINDS, range(n_sound))
        for (kind, i), x in pool.imap(judged, jobs, chunksize=8):
            said[kind] += [] if x is None else [(i, x)]
        print("logs without a copy: how many, and how many get the note, with action and without")
        for kind, logs in said.items():
            counts = [[i for i, x in logs if x[k]] for k in (0, 1)]
            print(f"  {kind}: {len(logs):,}, {len(counts[0])} and {len(counts[1])}", *counts)
        cells: dict = {}
        jobs = itertools.product((2_000, 20_000, 100_000), ("few", "many"), CUTS, range(n_joined))
        for (n, lines, cut, _), x in pool.imap(joined, jobs):
            cells.setdefault((n, lines, cut), []).extend([] if x is None else [x])
    print("joined logs, by rows, lines and times: how many; the interval holds before the join")
    print("and after; the estimate after over that before; the note is given, with action and")
    print("without; it is given of those missed, with action and without, and how many missed")
    for (n, lines, cut), logs in cells.items():
        one, held, two, still, *notes = map(np.array, zip(*logs, strict=True))
        of = [f"{x[~still].mean():.3f}" if not still.all() else "-" for x in notes]
        print(
            f"  {n:,}, {lines}, {cut}: {len(logs)}, {held.mean():.3f}, {still.mean():.3f}; "
            f"{two.sum() / one.sum():.2f}; {notes[0].mean():.3f}, {notes[1].mean():.3f}; "
            f"{of[0]}, {of[1]} ({(~still).sum()})"
        )
    print(f"{time.perf_counter() - began:.0f} seconds")


if __name__ == "__main__":
    main()
