"""The rule of D037 on orders of different sizes.

python docs/orders.py PART..., from the root of the checkout

`equal`    policies that earn the same, in shops whose orders have different sizes: logs with
           `target_better` and with `target_worse`. A cell where the rare action brings 30 orders
           or more in the mean has no bound
`right`    a new policy that earns half, 20% less or twice as much, by a rare action or by common
           ones: the right directions before the rule and with it
`same`     logs whose rewards have one size, and those of the nine kinds of docs/losses.py, by both
           packages: whether anything changes, and what
`capped NAME...`  the shops with these names as they are, and with every order cut at an amount
           fixed before the log: the 99th percentile of 1,000 earlier orders. The new policy has as
           many orders, half and twice as many

The package before the rule is a checkout whose folder is in BEFORE. ORDERS_SLICE="1/2" takes the
first half of the cells of `equal`, and "1/3" to "3/3" the three new policies of `capped` one by
one. Every interval takes 1,000 resamples, and every draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import platform
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Pool

import losses
import numpy as np
import sizes
import unseen
from pitfalls import judged, shop

import ope_checks

SEED = int(os.environ.get("ORDERS_SEED", 20270115))  # another one for a trial
FEW = 30  # orders of the rare action in the mean, from which on a cell of `equal` has no bound
TURNED = losses.TURNED
LOGGED, RARE = (2_000, 5_000, 10_000, 20_000), (1, 2, 5, 10)  # users, and p in %


def drawn(rng, n, amounts):
    """The sizes of n orders: lognormal with a mean of 1 and this sigma, or prices of 5, 20 and 200
    with these shares, or what a function of `rng` and n gives."""
    if callable(amounts):
        return amounts(rng, n)
    if isinstance(amounts, tuple):
        return rng.choice([5.0, 20.0, 200.0], n, p=amounts)
    return np.exp(rng.normal(-amounts * amounts / 2, amounts, n))


def store(rng, users, p, rate, amounts, factor=1, cost=0.0, common=False, cap=None):
    """The columns of a log and the arguments of its comparison. A user is in one of three groups
    and has 1 row and a Poisson number of mean 3 more. Half of the users order half as often as
    `rate` says and half 1.5 times as often. The new policy takes one action for each group. For
    half of the users that is one which the log shows with the probability p, or with `common` for
    no one: then all have probabilities of 20 to 60%. Its actions bring `factor` times as many
    orders. A row of the third action costs `cost` and brings as much more."""
    user = np.repeat(np.arange(users), 1 + rng.poisson(3, users))
    n = len(user)
    if common:
        groups, best = (0.5, 0.3, 0.2), (1, 2, 2)
        chances = [[0.5, 0.25, 0.25], [0.6, 0.2, 0.2], [0.25, 0.25, 0.5]]
    else:
        groups, best = (0.265, 0.235, 0.5), (1, 0, 2)
        chances = [[0.5, 0.3, 0.2], [0.3, 0.5, 0.2], [0.6 * (1 - p), 0.4 * (1 - p), p]]
    group = rng.choice(3, users, p=groups)[user]
    chance, best = np.array(chances)[group], np.array(best)[group]
    a = (rng.random(n)[:, None] > chance.cumsum(axis=1)[:, :-1]).sum(axis=1)
    often = rate * np.where(a == best, factor, 1) + cost * (a == 2)
    order = rng.random(n) < often * rng.choice([0.5, 1.5], users)[user]
    size = drawn(rng, n, amounts)
    columns = {
        "reward": order * (size if cap is None else np.minimum(size, cap)),
        "time": rng.random(n) * 7 * 86_400,
        "propensity": chance[np.arange(n), a],
        "target": (a == best).astype(float),
        "action": a,
        "impression": user,
    }
    return columns, {"cost": cost * (a == 2)} if cost else {}


def shops():
    """By name, the arguments of `store` and the number of logs in `equal`. Those with 2,000 logs
    had a wrong direction on more than 28 of 1,000 before the rule, or grew towards it with the
    users. The one with 100,000 users has none there and is for `capped`."""
    often = {  # by the chance of an order and sigma: the users, and p in %
        (5, 0.5): {2_000: [5], 10_000: [2], 20_000: [1, 2, 5]},
        (5, 1): dict.fromkeys(LOGGED, RARE),
        (5, 1.5): dict.fromkeys(LOGGED[1:], RARE) | {50_000: [1, 2]},
        (1, 0.5): {10_000: [5], 20_000: [2, 5, 10]},
        (1, 1): dict.fromkeys(LOGGED[1:], RARE),
        (1, 1.5): {20_000: [10], 50_000: [1, 2, 5]},
    }
    common, few, many = (0.6, 0.35, 0.05), (0.7, 0.29, 0.01), (0.45, 0.45, 0.1)
    cells = [
        (amounts, rate, users, p, 0)
        for amounts in (0.5, 1, 1.5, 2, common)
        for rate in (1, 5)
        for users in LOGGED
        for p in RARE
    ]
    cells += [(x, 5, users, p, 0) for x in (few, many) for users in (5_000, 10_000) for p in (2, 5)]
    cells += [(1.5, 5, 50_000, p, 0) for p in (1, 2)] + [(1.5, 1, 50_000, p, 0) for p in (1, 2, 5)]
    cells += [(1, 5, users, 2, 0.02) for users in LOGGED[:2]] + [(1.5, 5, 100_000, 2, 0)]
    named = {}
    for amounts, rate, users, p, cost in cells:
        prices = isinstance(amounts, tuple)
        what = f"prices of 5, 20 and 200 in {amounts}" if prices else f"sigma {amounts}"
        name = f"orders in {rate}%, {what}, an action at {p}%, {users:,} users"
        name += f", which costs {cost} a row and earns it" * (cost > 0)
        world = {"users": users, "p": p / 100, "rate": rate / 100, "amounts": amounts, "cost": cost}
        long = cost or p in often.get((rate, amounts), {}).get(users, [])
        named[name] = world, 0 if users == 100_000 else 2_000 if long else 500
    return named


def others():
    """By name, cells with orders or refunds of different sizes: how a log is drawn, whether the
    cell has a bound, and the number of logs. All but one are those of docs/unseen.py and
    docs/sizes.py. In that one refunds are very large and very rare."""

    def rare(rng, name):
        return shop(rng, **unseen.rare_cells()[name][0])[:2]

    def mixed(rng, name):
        return sizes.mixed_columns(rng, *sizes.mixed_cells()[name][0]), {}

    def refunds(rng, name):
        return sizes.refund_columns(rng, *sizes.refund_cells()[name][0]), {}

    def seldom(rng, _):
        both = [[(0.003, 1, 1)] * 2, ((0, 1, 1), (0.0002, 100, 1))]
        return sizes.refund_columns(rng, sizes.COMMON, 5_000, (0.04, 0.06), both), {}

    cells = {x: (rare, True, 500) for x in unseen.rare_cells() if x.startswith("amounts")}
    cells |= {x: (mixed, True, 500) for x in sizes.mixed_cells() if "different sizes" in x}
    cells |= {x: (refunds, bool(cell[1]), 500) for x, cell in sizes.refund_cells().items()}
    name = "half as many purchases more, and refunds in 0.02% of 100 more, sigma 1"
    return cells | {f"{name}, {sizes.COMMON}, 5,000 users": (seldom, False, 2_000)}


def both(columns, arguments, r):
    """The verdict on a log without the rule, by the package before it, and with it. The rule only
    takes directions away, so a log without one needs no second reading."""
    result = judged(columns, r, **arguments)
    old = result.verdict
    if unseen.undone(result) in TURNED:
        old = sizes.before(columns, r, **arguments).verdict
    assert result.verdict in (old, "cannot_tell")
    return old, result.verdict


def equal_log(task):
    name, r = task
    rng = np.random.default_rng([SEED, 1, r, *name.encode()])
    if name in others():
        return name, both(*others()[name][0](rng, name), r)
    return name, both(*store(rng, **shops()[name][0]), r)


def right_cells():
    return {
        f"{factor} times the orders, sigma 1, {what}, {users:,} users": (
            {"users": users, "common": common, "factor": factor, "p": 0.02},
            {0.5: half.get(users), 2: 0.99}.get(factor),
        )
        for what, common, half in (
            ("a rare action at 2% for half of the users", False, {5_000: 0.6, 10_000: 0.75}),
            ("actions that all users got often", True, dict.fromkeys((2_000, 5_000, 10_000), 0.9)),
        )
        for factor in (0.5, 0.8, 2)
        for users in (2_000, 5_000, 10_000)
    }


def right_log(task):
    name, r = task
    world = right_cells()[name][0]
    rng = np.random.default_rng([SEED, 2, r, *name.encode()])
    right = "target_better" if world["factor"] > 1 else "target_worse"
    return name, *(x == right for x in both(*store(rng, rate=0.05, amounts=1, **world), r))


ONE_SIZE = [losses.KINDS[i] for i in (0, 2, 3, 5)]  # above the most common reward, and below it


def same_log(task):
    kind, r = task
    if kind in losses.KINDS:
        _, columns, arguments = losses.any_log(losses.KINDS.index(kind) + 9 * r, part=7)
    else:
        rng = np.random.default_rng([SEED, 3, r, *kind.encode()])
        world = {"common": "often" in kind, "factor": 0.5 if r % 2 else 1}
        columns, arguments = store(rng, 2_000, 0.02, 0.05, 0, **world)
        columns["reward"] *= 19.99
    new, old = judged(columns, r, **arguments), sizes.before(columns, r, **arguments)
    assert new.verdict in (old.verdict, "cannot_tell")
    return kind, repr(vars(new)) == repr(vars(old)), f"{old.verdict} to {new.verdict}"


def capped_log(task):
    name, factor, r = task
    world, counts = shops()[name][0] | {"factor": factor}, []
    earlier = drawn(np.random.default_rng([SEED, 4, r]), 1_000, world["amounts"])
    for cap in (None, np.quantile(earlier, 0.99)):
        rng = np.random.default_rng([SEED, 5, r, round(10 * factor), *name.encode()])
        columns, arguments = store(rng, **world, cap=cap)
        counts.append(judged(columns, r, **arguments).verdict)
    return name, factor, *counts


def run(part, names, pool):
    met = []
    first, step = map(int, os.environ.get("ORDERS_SLICE", "1/1").split("/"))

    def against(value, bound, low=False):
        if bound is None:
            return f"{value} (no bound)"
        met.append(value >= bound if low else value <= bound)
        most = "at least" if low else "at most"
        return f"{value} {'met' if met[-1] else 'NOT MET'} ({most} {bound:g})"

    if part == "equal":
        cells = {}
        for name, (world, logs) in shops().items():
            # half of 4 rows a user, whose action at p brings what it costs on top
            orders = 2 * world["users"] * world["p"] * (world["rate"] + world["cost"])
            text = f"{name}, {orders:.0f} orders of the rare action"
            if logs:
                cells[name] = text, logs, orders < FEW
        cells |= {name: (name, logs, bound) for name, (_, bound, logs) in others().items()}
        cells = dict(list(cells.items())[first - 1 :: step])
        found = Counter()
        tasks = [(name, r) for name, (_, logs, _) in cells.items() for r in range(logs)]
        for name, (old, new) in pool.imap_unordered(equal_log, tasks, chunksize=8):
            found[name, "before", old] += 1
            found[name, "now", new] += 1
        for name, (text, logs, bound) in cells.items():
            sides = [
                f"{side} {against(found[name, 'now', side], logs * 6 // 100 if bound else None)}, "
                f"{found[name, 'before', side]} before"
                for side in TURNED
            ]
            print(f"equal, {text}: {'; '.join(sides)}; {logs:,} logs")
    elif part == "right":
        cells, count = right_cells(), {}
        tasks = [(name, r) for name in cells for r in range(1_000)]
        for name, *right in pool.imap_unordered(right_log, tasks, chunksize=8):
            count[name] = count.get(name, np.zeros(2, int)) + right
        for name, (_, least) in cells.items():
            old, new = count[name]
            bound = None if least is None else least * old
            print(f"right, {name}: {against(new, bound, low=True)}, {old} before; 1,000 logs")
    elif part == "same":
        kinds = [*losses.KINDS, "orders of 19.99, a rare action", "orders of 19.99, all often"]
        found = Counter()
        tasks = [(kind, r) for kind in kinds for r in range(1_000)]
        for kind, same, change in pool.imap_unordered(same_log, tasks, chunksize=8):
            found[kind, "" if same else change] += 1
        for kind in kinds:
            changed = {x: n for (k, x), n in found.items() if k == kind and x}
            bound = 0 if kind in ONE_SIZE or kind not in losses.KINDS else None
            print(f"same, {kind}: {against(sum(changed.values()), bound)} changed; {changed}")
    else:
        found = Counter()
        logs = dict([(1, 1_000), (0.5, 500), (2, 500)][first - 1 :: step])
        tasks = [(name, x, r) for name in names for x, n in logs.items() for r in range(n)]
        for name, factor, *verdicts in pool.imap_unordered(capped_log, tasks, chunksize=8):
            for how, verdict in zip(("as they are", "capped"), verdicts, strict=True):
                found[name, factor, how, verdict] += 1
        for name in names:
            for factor, n in logs.items():
                text = "; ".join(
                    f"{how} " + ", ".join(f"{x} {found[name, factor, how, x]}" for x in TURNED)
                    for how in ("as they are", "capped")
                )
                print(f"capped, {name}, {factor} times the orders: {text}; {n:,} logs")
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    parts, names = sys.argv[1:], []
    if parts[:1] == ["capped"]:
        parts, names = parts[:1], parts[1:]
    if not parts or {*parts} - {"equal", "right", "same", "capped"} or {*names} - {*shops()}:
        sys.exit(__doc__)
    folders = {"ope_checks": os.path.dirname(ope_checks.__file__), "BEFORE": os.environ["BEFORE"]}
    sizes.OLD = losses.package(os.path.abspath(folders["BEFORE"]))
    commits = [
        f"{name} of commit "
        + subprocess.run(
            ["git", "-C", folder, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for name, folder in folders.items()
    ]
    print(
        f"{', '.join(commits)}, Python {platform.python_version()}, numpy {np.__version__}; "
        f"{os.cpu_count()} CPUs"
    )
    for part in parts:
        began = time.perf_counter()
        with Pool() as pool:
            run(part, names, pool)
        print(f"{part}: {time.perf_counter() - began:,.0f} seconds\n", flush=True)
