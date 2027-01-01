"""What `looks` is worth on a log that grows and is read again and again.

python docs/looks.py PART..., from the root of the checkout

`equal`    policies that earn the same: of 1,000 logs, those with `target_better` and those with
           `target_worse` as the first direction of five looks, with `looks=5` and without `looks`,
           and those with a direction at the last look alone, without `looks`
`bulk`     the same as `equal` in the shop of docs/caps.py with 1 in 100 orders 30 times as large:
           as it is, and as README says to read it, with every order cut at the 95th percentile of
           1,000 earlier ones and from 50 orders of the rare action on
`right`    a new policy that earns about 20% less, 20% more or half: of 500 logs, those with the
           right direction at each look, with `looks=5` and without `looks`
`width`    the interval by IPS with `looks=5` in a log of 8,000 users over that in its first 2,000,
           in each of 200 logs: `reason` says that four times as many users would about halve it

A log grows from 2,000 users to 4,000, 8,000, 16,000 and 32,000, and each time all of it is read, by
users. The worlds are the shops of docs/pitfalls.py, with clicks, and of docs/orders.py, with orders
of different sizes. In one of them every order is cut at the 99th percentile of 1,000 earlier ones,
and that world and those of `bulk` have no bound. Every interval takes 1,000 resamples, and every
draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import math
import platform
import subprocess
import sys
import time
from multiprocessing import Pool

import caps
import numpy as np
from orders import drawn, store
from pitfalls import judged, rare, shop

import ope_checks

SEED = int(os.environ.get("LOOKS_SEED", 20270117))  # another one for a trial
USERS = (2_000, 4_000, 8_000, 16_000, 32_000)
SIDES = ("target_better", "target_worse")
SHOPS = {"groups": (0.5, 0.35, 0.15), "sender": rare(0.02, 2)}
CAPPED = "orders, sigma 1.5, an action at 2% for half, capped"
WORLDS = {  # how a log is drawn, and at most how many of 1,000 give a wrong direction of one kind
    "clicks": (shop, {}, 45),
    "clicks, an action at 2% for 15%": (shop, SHOPS, 45),
    "orders, sigma 1, actions that all got often": (store, {"amounts": 1, "common": True}, 60),
    "orders, sigma 1, an action at 2% for half": (store, {"amounts": 1, "p": 0.02}, 60),
    "orders, sigma 1, an action at 5% for half": (store, {"amounts": 1, "p": 0.05}, 60),
    "orders, sigma 1.5, an action at 2% for half": (store, {"amounts": 1.5, "p": 0.02}, 60),
    CAPPED: (store, {"amounts": 1.5, "p": 0.02}, None),
}
PRICED = [name for name in WORLDS if "5%" not in name and "1.5" not in name]
BULK = ("bulk orders, as they are", "bulk orders, capped and read from 50 on")


def growing(name, factor, r, sizes=USERS):
    """The log at each of these numbers of users, or None where it is not to be read yet."""
    rng = np.random.default_rng([SEED, r, round(10 * factor), *name.encode()])
    draw, world, _ = WORLDS.get(name, (caps.logs, {}, None))
    if draw is caps.logs:
        whole, _, capped = draw(list(caps.BULK)[0], sizes[-1], rng)
        columns = whole if name == BULK[0] else capped
    elif draw is shop:
        columns, *_ = shop(rng, users=sizes[-1], effect=math.log(factor), **world)
    else:
        cap = np.quantile(drawn(rng, 1_000, world["amounts"]), 0.99) if name == CAPPED else None
        world = {"p": 0.02, "cap": cap} | world
        columns, _ = store(rng, sizes[-1], rate=0.05, factor=factor, **world)
    for users in sizes:
        here = columns["impression"] < users
        orders = np.count_nonzero(columns["reward"] * columns["target"] * here)
        wait = name == BULK[1] and orders < 50
        yield None if wait else {column: x[here] for column, x in columns.items()}


def grown(task):
    """The verdicts of the five looks, with `looks=5` and without `looks`."""
    name, factor, r = task
    found = []
    for log in growing(*task):
        once = judged(log, r).verdict if log else ""
        # wider intervals only take directions away
        found.append((judged(log, r, looks=5).verdict if once in SIDES else once, once))
    return name, factor, list(zip(*found, strict=True))


def width(task):
    """The width of the interval with four times as many users, over the one before."""
    name, r = task
    small, large = (
        judged(log, r, looks=5).ips for log in growing(name, 1, r, (USERS[0], 4 * USERS[0]))
    )
    return name, (large.high - large.low) / (small.high - small.low)


def run(part, pool):
    if part == "width":
        found = {name: [] for name in WORLDS}
        for name, x in pool.imap(width, [(name, r) for name in WORLDS for r in range(200)]):
            found[name].append(x)
        for name, x in found.items():
            low, middle, high = np.percentile(x, [10, 50, 90])
            print(f"width, {name}: {middle:.2f} in the median, {low:.2f} to {high:.2f} in 8 of 10")
        return
    factors, logs = ((0.8, 1.2, 0.5), 500) if part == "right" else ((1,), 1_000)
    names = {"equal": WORLDS, "bulk": BULK, "right": PRICED}[part]
    cells = {(name, x): [] for name in names for x in factors}
    tasks = [(*cell, r) for cell in cells for r in range(logs)]
    for name, factor, found in pool.imap_unordered(grown, tasks, chunksize=2):
        cells[name, factor].append(found)
    met = []
    for (name, factor), found in cells.items():
        if part == "right":
            side = SIDES[factor < 1]
            given, once = ([sum(x[i][k] == side for x in found) for k in range(5)] for i in (0, 1))
            print(f"right, {name}, {factor} times: {given} with looks=5, {once} without")
            continue
        first = [[next((v for v in x[i] if v in SIDES), "") for x in found] for i in (0, 1)]
        given, once = ([x.count(side) for side in SIDES] for x in first)
        last = [sum(x[1][-1] == side for x in found) for side in SIDES]
        bound = WORLDS[name][2] if part == "equal" else None
        line = " (no bound)"
        if bound:
            met += [k <= bound for k in given]
            line = f" {'met' if max(given) <= bound else 'NOT MET'} (at most {bound})"
        print(
            f"{part}, {name}: {given[0]} / {given[1]}{line} with looks=5; {once[0]} / {once[1]} "
            f"without; {last[0]} / {last[1]} at the last look alone, without"
        )
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"equal", "bulk", "right", "width"}:
        sys.exit(__doc__)
    folder = os.path.dirname(ope_checks.__file__)
    commit = subprocess.run(
        ["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    print(
        f"ope_checks of commit {commit}, Python {platform.python_version()}, numpy "
        f"{np.__version__}; {os.cpu_count()} CPUs"
    )
    for part in sys.argv[1:]:
        began = time.perf_counter()
        with Pool() as pool:
            run(part, pool)
        print(f"{part}: {time.perf_counter() - began:,.0f} seconds\n", flush=True)
