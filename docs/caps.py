"""What a cap on the orders does to wrong directions, by how many orders the rare action brought.

python docs/caps.py bulk
python docs/caps.py counted ZIP [NAME...], from the root of the checkout

`bulk`     two shops with a few bulk orders and 20,000 users: of 2,000 logs where both policies
           earn the same those with a direction, and of 500 where the new one earns half those with
           `target_worse`
`counted`  policies that earn the same in five shops, or in those with these names, from few users
           to many, on 400 logs each: the logs with a direction, by the number of orders that the
           action of the new policy brought in the log. ZIP is that of docs/retail.py

Every log is read by users three times: as it is, and with every order cut at the 99th and at the
95th percentile of earlier orders, which are 1,000 of the same shop, and in docs/retail.py those of
the first 13 weeks. All users get the action of the new policy with a probability of 2%, but in the
two shops of docs/orders.py half of them. Every interval takes 1,000 resamples, and every draw comes
from a fixed seed.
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
}
LOGNORMAL = {"orders in 5%, sigma 1": 1, "orders in 5%, sigma 1.5": 1.5}
RETAIL = "orders of docs/retail.py"
SHOPS = {  # the numbers of users in `counted`: about 10 to 300 orders of the rare action
    list(BULK)[0]: (1_250, 2_500, 5_000, 10_000, 20_000, 40_000),
    list(BULK)[1]: (2_500, 5_000, 10_000, 20_000, 40_000, 80_000),
    list(LOGNORMAL)[0]: (5_000, 10_000, 20_000, 40_000, 80_000),
    list(LOGNORMAL)[1]: (5_000, 10_000, 20_000, 40_000, 80_000),
    RETAIL: (1_500, 3_000, 6_000, 12_000, 24_000, 48_000),
}
FROM = (0, 25, 50, 100, 200)  # orders of the rare action in the log
SIDES = ("target_better", "target_worse")


def bulk(rng, n, share, times):
    """The sizes of n orders, of which this share is so many times as large."""
    return np.exp(rng.normal(0, 0.5, n)) * np.where(rng.random(n) < share, times, 1)


def logs(name, users, rng, factor=1):
    """The columns of a log three times, by `CAPS`."""
    if name == RETAIL:
        yield from (columns for _, columns in retail.log(rng, users, factor))
        return
    if name in LOGNORMAL:
        columns, _ = orders.store(rng, users, 0.02, 0.05, LOGNORMAL[name], factor)
        earlier = orders.drawn(rng, 1_000, LOGNORMAL[name])
    else:
        rate, *sizes = BULK[name]
        user = np.repeat(np.arange(users), 1 + rng.poisson(3, users))
        n = len(user)
        rare = rng.random(n) < 0.02
        often = rate * np.where(rare, factor, 1) * rng.choice([0.5, 1.5], users)[user]
        columns = {
            "reward": (rng.random(n) < often) * bulk(rng, n, *sizes),
            "time": rng.random(n) * 7 * 86_400,
            "propensity": np.where(rare, 0.02, 0.98),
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
        least = columns["propensity"] == 0.02
    return task[:3], verdicts, np.count_nonzero(columns["reward"][least])


def run(part, names, pool):
    if part == "bulk":
        cells = {(name, 20_000, x): k for name in BULK for x, k in ((1, 2_000), (0.5, 500))}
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
            what = "the new policy earns " + ("as much" if group[1] == 1 else "half")
        print(f"{part}, {name}, {what}: {text}; {found[name, group, 'logs']:,} logs")


if __name__ == "__main__":
    part, *rest = sys.argv[1:] or [""]
    if part == "counted" and rest:
        path, *names = rest
        names = names or list(SHOPS)
    elif part == "bulk" and not rest:
        names = list(BULK)
    else:
        sys.exit(__doc__)
    if {*names} - {*SHOPS}:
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
