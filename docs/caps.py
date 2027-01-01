"""What a cap on the orders does to wrong directions, by how many orders the rare action brought.

python docs/caps.py bulk [NAME...]
python docs/caps.py counted ZIP [NAME...]
python docs/caps.py fewer, from the root of the checkout

`bulk`     three shops with a few bulk orders, or those with these names, two with 20,000 users and
           one with 40,000: of 2,000 logs, or 1,000 in the third, where both policies earn the same
           those with a direction, and of 500 where the new one earns half those with `target_worse`
`counted`  policies that earn the same in eight shops, or in those with these names, from few users
           to many, on 400 logs each: the logs with a direction, by the number of orders that the
           action of the new policy brought in the log. ZIP is that of docs/retail.py
`fewer`    a new policy that brings two thirds as many orders, each one and a half times as large:
           the logs with a direction, and the share of the orders that reach the cap, among those of
           its action and among the others

Every log is read by users three times: as it is, and with every order cut at the 99th and at the
95th percentile of earlier orders, which are 1,000 of the same shop, and in docs/retail.py those of
the first 13 weeks. All users get the action of the new policy with a probability of 2%, or of 1% in
the two shops with orders 50 times as large. In one of these and in the two shops of docs/orders.py
it is half of the users. The others get it often, and their orders of it are not counted. Every
interval takes 1,000 resamples, and every draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import platform
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Pool

import numpy as np
import orders
import retail
from pitfalls import judged

import ope_checks

SEED = int(os.environ.get("CAPS_SEED", 20270118))  # another one for a trial
CAPS = {"as they are": None, "at the 99th percentile": 0.99, "at the 95th": 0.95}
BULK = {  # the share of the rows with an order, that of the orders that are bulk, and their size
    "orders in 10%, 1 in 100 of them 30 times as large": (0.1, 0.01, 30),
    "orders in 5%, 1 in 50 of them 20 times as large": (0.05, 0.02, 20),
    "orders in 10%, 1 in 200 of them 50 times as large": (0.1, 0.005, 50),
    "orders in 5%, 2 in 25 of them 20 times as large": (0.05, 0.08, 20),
}
LARGE = dict(zip(BULK, ((20_000, 2_000), (20_000, 2_000), (40_000, 1_000)), strict=False))
FEWER, WIDE = "orders in 10%, sigma 1.5", (0.1, 0, 1, 1.5)  # the shop of `fewer`
GROWN = {5_000: 400, 10_000: 400, 20_000: 400, 50_000: 400, 200_000: 200}  # its users and logs
HALF = "orders in 5%, sigma 1, 1 in 200 of them 50 times as large, for half"
LEAST = {list(BULK)[2]: 0.01, HALF: 0.01}  # the probability of the rare action, where not 2%
LOGNORMAL = {"orders in 5%, sigma 1": 1, "orders in 5%, sigma 1.5": 1.5}
RETAIL = "orders of docs/retail.py"
SHOPS = {  # the numbers of users in `counted`: about 10 to 300 orders of the rare action
    list(BULK)[0]: (1_250, 2_500, 5_000, 10_000, 20_000, 40_000),
    list(BULK)[1]: (2_500, 5_000, 10_000, 20_000, 40_000, 80_000),
    list(BULK)[2]: (5_000, 10_000, 20_000, 40_000, 80_000),
    list(BULK)[3]: (2_500, 5_000, 10_000, 20_000, 40_000, 80_000),
    HALF: (20_000, 40_000, 80_000),
    list(LOGNORMAL)[0]: (5_000, 10_000, 20_000, 40_000, 80_000),
    list(LOGNORMAL)[1]: (5_000, 10_000, 20_000, 40_000, 80_000),
    RETAIL: (1_500, 3_000, 6_000, 12_000, 24_000, 48_000),
}
FROM = (0, 25, 50, 100, 200)  # orders of the rare action in the log
SIDES = ("target_better", "target_worse")


def bulk(rng, n, share, times, sigma=0.5):
    """The sizes of n orders, of which this share is so many times as large."""
    return np.exp(rng.normal(0, sigma, n)) * np.where(rng.random(n) < share, times, 1)


def logs(name, users, rng, factor=1, size=1):
    """The columns of a log three times, by `CAPS`. The action of the new policy brings `factor`
    times as many orders, each `size` times as large."""
    p = LEAST.get(name, 0.02)
    if name == RETAIL:
        yield from (columns for _, columns in retail.log(rng, users, factor))
        return
    if name in LOGNORMAL:
        columns, _ = orders.store(rng, users, 0.02, 0.05, LOGNORMAL[name], factor)
        earlier = orders.drawn(rng, 1_000, LOGNORMAL[name])
    elif name == HALF:
        columns, _ = orders.store(rng, users, p, 0.05, lambda *x: bulk(*x, 0.005, 50, 1), factor)
        earlier = bulk(rng, 1_000, 0.005, 50, 1)
    else:
        rate, *sizes = WIDE if name == FEWER else BULK[name]
        user = np.repeat(np.arange(users), 1 + rng.poisson(3, users))
        n = len(user)
        rare = rng.random(n) < p
        often = rate * np.where(rare, factor, 1) * rng.choice([0.5, 1.5], users)[user]
        columns = {
            "reward": (rng.random(n) < often) * bulk(rng, n, *sizes) * np.where(rare, size, 1),
            "time": rng.random(n) * 7 * 86_400,
            "propensity": np.where(rare, p, 1 - p),
            "target": rare.astype(float),
            "action": rare.astype(int),
            "impression": user,
        }
        earlier = bulk(rng, 1_000, *sizes)
    for share in CAPS.values():
        cap = np.inf if share is None else np.quantile(earlier, share)
        yield columns | {"reward": np.minimum(columns["reward"], cap)}


def read(task):
    """The verdicts, and how many orders the rare action brought."""
    name, users, factor, r = task
    rng = np.random.default_rng([SEED, users, round(10 * factor), r, *name.encode()])
    verdicts = []
    for columns in logs(name, users, rng, factor):
        verdicts.append(judged(columns, r).verdict)
        least = columns["propensity"] == LEAST.get(name, 0.02)
    return task[:3], verdicts, np.count_nonzero(columns["reward"][least])


def reached(task):
    """The verdicts of a log of `fewer` as it is and with the cap at the 95th percentile, and by
    whether the rows have its action, how many there are, their orders, those that reach the cap
    and the capped income."""
    users, r = task
    rng = np.random.default_rng([SEED, users, r, *FEWER.encode()])
    whole, _, capped = logs(FEWER, users, rng, 2 / 3, 1.5)
    reward, cap = capped["reward"], capped["reward"].max()
    sums = [
        [np.count_nonzero(x), np.count_nonzero(x * reward), (x * reward == cap).sum(), x @ reward]
        for x in (capped["target"], 1 - capped["target"])
    ]
    return users, [judged(x, r).verdict for x in (whole, capped)], np.array(sums)


def fewer(pool):
    found, sums = Counter(), {users: 0 for users in GROWN}
    tasks = [(users, r) for users, k in GROWN.items() for r in range(k)]
    for users, verdicts, x in pool.imap_unordered(reached, tasks):
        sums[users] += x
        found.update((users, i, v) for i, v in enumerate(verdicts))
    for users, k in GROWN.items():
        plain, capped = (" / ".join(str(found[users, i, side]) for side in SIDES) for i in range(2))
        rows, brought, at, income = sums[users].T
        print(
            f"fewer, {FEWER}, {users:,} users: as they are {plain}; at the 95th {capped}; {k} logs "
            f"with {brought[0] / k:.0f} orders of its action in the mean; {at[0] / brought[0]:.1%} "
            f"of these reach the cap and {at[1] / brought[1]:.1%} of the others; a row of its "
            f"action brings {income[0] / rows[0] / (income[1] / rows[1]):.3f} times the capped "
            "income of the others"
        )


def run(part, names, pool):
    if part == "fewer":
        return fewer(pool)
    if part == "bulk":
        cells = {
            (name, LARGE[name][0], x): k
            for name in names
            for x, k in ((1, LARGE[name][1]), (0.5, 500))
        }
    else:
        cells = {(name, users, 1): 400 for name in names for users in SHOPS[name]}
    found, tasks = Counter(), [(*cell, r) for cell, k in cells.items() for r in range(k)]
    for (name, users, factor), verdicts, count in pool.imap_unordered(read, tasks, chunksize=2):
        group = (users, factor) if part == "bulk" else max(x for x in FROM if x <= count)
        found[name, group, "logs"] += 1
        for how, verdict in zip(CAPS, verdicts, strict=True):
            found[name, group, how, verdict] += 1
    for name, group in sorted({key[:2] for key in found}, key=lambda x: (names.index(x[0]), x[1])):
        text = "; ".join(
            f"{how} " + " / ".join(str(found[name, group, how, side]) for side in SIDES)
            for how in CAPS
        )
        what = f"{group} orders or more of the rare action"
        if part == "bulk":
            what = f"{group[0]:,} users, the new policy earns "
            what += "as much" if group[1] == 1 else "half"
        print(f"{part}, {name}, {what}: {text}; {found[name, group, 'logs']:,} logs")


if __name__ == "__main__":
    part, *rest = sys.argv[1:] or [""]
    if part == "counted" and rest:
        path, *names = rest
        names = names or list(SHOPS)
    elif part == "bulk" or part == "fewer" and not rest:
        names = rest or list(LARGE)
    else:
        sys.exit(__doc__)
    if {*names} - {*(SHOPS if part == "counted" else LARGE)}:
        sys.exit(__doc__)
    folder = os.path.dirname(ope_checks.__file__)
    commit = subprocess.run(
        ["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    print(
        f"ope_checks of commit {commit}, Python {platform.python_version()}, numpy "
        f"{np.__version__}; {os.cpu_count()} CPUs"
    )
    began = time.perf_counter()
    given = [retail.shop(path, [x for x in CAPS.values() if x])] if RETAIL in names else [None]
    with Pool(initializer=retail.take, initargs=given) as pool:
        run(part, names, pool)
    print(f"{part}: {time.perf_counter() - began:,.0f} seconds")
