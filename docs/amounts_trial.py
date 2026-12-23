"""Trials for a check of logs of amounts: what ways of drawing them say, and what is true.

python docs/amounts_trial.py real LOGS OUT, from the root of the checkout,
python docs/amounts_trial.py check LOGS OUT,
python docs/amounts_trial.py largest LOGS OUT,
python docs/amounts_trial.py table REAL CHECK,
python docs/amounts_trial.py alone REAL LARGEST, and
python docs/amounts_trial.py big LOGS

A log holds 2,000, 20,000 or 200,000 rows over a week, 10 rows a user on average at any
time, each row one of 20 actions logged uniformly, and a target that gives each action a
probability of its own. The worlds:

- click: a reward of 1 in 0.8% to 3.2% of the rows by action (2% on average), times a
  factor of each user's own, from a gamma distribution with mean 1 and variance 1.
- ln0.8, ln1.5, ln2: these purchases with a lognormal amount whose logarithm has that
  standard deviation: a fifth of its variance between actions, three tenths between users.
- pareto: these purchases with an amount from a Pareto distribution of index 1.5, times
  lognormal factors by action and by user.
- minutes: a lognormal amount in every row, sigma 1.
- margin: these purchases with a lognormal amount (sigma 1) times a margin from a normal
  distribution with mean 0.15 and standard deviation 0.2, below 0 in 23% of them.
- "ln2 capped" and the like: amounts cut at the 99th percentile of a purchase in that world,
  and the known value is the mean of what is left.

`real` counts how many 95% intervals of `block_interval` hold the target's mean reward over
LOGS logs, with users and with blocks of 60 minutes resampled (1,000 replicates).
`check` reads, on each of LOGS logs, the coverage of these intervals over 1,000 simulated
data sets (1,000 replicates), drawn in each of these ways:

- action, all: the rows stay; a row has an amount with the rate of its action, and the
  purchases of a user depend on each other as today's model draws them; the amounts are
  those of the action or of all actions.
- wild: the rows stay; how far a user's rewards lie from the means of their actions is
  multiplied by one random number a user, with mean 0, variance 1 and third moment 1.
- users: as many users as the log has are drawn from it, each with all its rows, and each
  moved round the week by a number of blocks of its own. The known value is the log's own
  estimate.
- pareto_tail, gpd_tail, lognormal: users drawn as above, with every amount above the 90th
  percentile drawn anew from a Pareto tail (Hill) or a generalised Pareto tail (probability
  weighted moments), or with every amount drawn anew from a lognormal distribution. The first
  and the last of these are left out at 200,000 rows.

Beside them it keeps what the log shows of its tail: the share of the largest user in the sum
of squares that the estimate's variance is made of, the skewness of that sum, and the two
tail indices. `largest` gives that share, and how many equal parts would give the same
(sum of x^2)^2 / sum of x^4, on the logs of `real`: by user, by row and by block. `big` gives the
second on logs of small amounts where one user has a twentieth or a fifth of the rows.
Every draw comes from a fixed seed.
"""

import functools
import json
import os
import sys
import time

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
from multiprocessing import Pool

import numpy as np

from ope_checks import Log, block_interval, model, reading

SEED = 990015  # of trials
WEEK, A = 7 * 86_400, 20
SIZES = (2_000, 20_000, 200_000)
WORLDS = ("click", "ln0.8", "ln1.5", "ln2", "pareto", "minutes", "margin")
RATE = 0.02 * np.linspace(0.4, 1.6, A)
TARGET = np.random.default_rng(1).dirichlet(np.full(A, 2.0))
LEVEL = np.random.default_rng(2).standard_normal(A)
LEVEL = (LEVEL - LEVEL.mean()) / LEVEL.std()
D, R = 1_000, 1_000  # data sets, replicates


def amounts(rng, world, action, h):
    """Amounts of rows with these actions and user effects `h`, and the mean by action."""
    n, e = len(action), rng.standard_normal(len(action))
    if world == "click":
        return np.ones(n), np.ones(A)
    if world == "pareto":
        x = np.exp(0.4 * LEVEL[action] + 0.5 * h - 0.125) * (1 - rng.random(n)) ** (-1 / 1.5)
        return x, np.exp(0.4 * LEVEL) * 3
    s = float(world[2:]) if world.startswith("ln") else 1.0
    x = np.exp(s * (0.2**0.5 * LEVEL[action] + 0.3**0.5 * h + 0.5**0.5 * e))
    mean = np.exp(s * 0.2**0.5 * LEVEL + 0.4 * s**2)
    if world == "margin":
        return x * rng.normal(0.15, 0.2, n), mean * 0.15
    return x, mean


@functools.cache
def cap(world):
    """The 99th percentile of a purchase's amount, and the mean by action of amounts cut there."""
    rng = np.random.default_rng([SEED, 8])
    action = np.repeat(np.arange(A), 200_000)
    x, _ = amounts(rng, world, action, rng.standard_normal(len(action)))
    # a purchase is of an action in proportion to its rate
    order = np.argsort(x)
    share = np.cumsum(RATE[action][order])
    most = x[order][np.searchsorted(share, 0.99 * share[-1])]
    return most, np.bincount(action, np.minimum(x, most)) / 200_000


def draw(world, n, i):
    """Log i of a world and the target's mean reward in it."""
    rng = np.random.default_rng([SEED, i, n, *world.encode()])
    users = n // 10
    user = rng.integers(users, size=n)
    action = rng.integers(A, size=n)
    bought = rng.random(n) < RATE[action] * rng.gamma(1, 1, users)[user]
    name, _, cut = world.partition(" ")
    x, mean = amounts(rng, name, action, rng.standard_normal(users)[user])
    if cut:
        most, mean = cap(name)
        x = np.minimum(x, most)
    if world == "minutes":
        bought, known = np.ones(n, bool), TARGET @ mean
    else:
        known = TARGET @ (RATE * mean)
    columns = {
        "reward": np.where(bought, x, 0.0),
        "time": rng.uniform(0, WEEK, n),
        "propensity": np.full(n, 1 / A),
        "target": TARGET[action],
        "action": action,
        "impression": user,
    }
    return columns, float(known)


def real(job):
    world, n, i = job
    columns, known = draw(world, n, i)
    log, held = Log(**columns), {}
    for unit in ("impressions", 60):
        ci = block_interval(log, minutes=unit, n_replicates=R, seed=[SEED, 1, i])
        held[str(unit)] = [bool(ci.low <= known), bool(known <= ci.high)]
    return {"world": world, "n": n, "i": i, "held": held}


def counts(z, ids):
    """The largest share one unit has in the sum of squares, and how many equal parts would
    give the same (sum of x^2)^2 / sum of x^4."""
    x = (z if ids is None else np.bincount(ids, z)) ** 2
    return [float(x.max() / x.sum()), float(x.sum() ** 2 / (x @ x))]


def largest(job):
    """Both measures of a long tail, by user, by row and by blocks of 60 and 240 minutes."""
    world, n, i = job
    x, _ = draw(world, n, i)
    z = x["reward"] * x["target"] / x["propensity"]
    z -= z.mean()
    t = x["time"] - x["time"].min()
    by = {"user": x["impression"], "row": None}
    by |= {str(m): (t // (60 * m)).astype(int) for m in (60, 240)}
    return {"world": world, "n": n, "i": i} | {name: counts(z, ids) for name, ids in by.items()}


def big(job):
    """The same measures on a log where one user has `share` of the rows, and whether the
    intervals over users and over blocks of 60 minutes hold the target's mean reward."""
    n, share, i = job
    rng = np.random.default_rng([5, n, i])
    users = n // 10
    user = rng.integers(1, users, size=n)
    user[rng.random(n) < share] = 0
    action, factor = rng.integers(A, size=n), rng.gamma(2, 0.5, users)
    bought = rng.random(n) < RATE[action] * factor[user]
    reward = bought * np.exp(0.4 * rng.standard_normal(n) - 0.08)
    t = rng.uniform(0, WEEK, n)
    log = Log(reward, t, np.full(n, 1 / A), TARGET[action], action, user)
    held = []
    for unit in ("impressions", 60):
        ci = block_interval(log, minutes=unit, n_replicates=500, seed=1)
        held.append(ci.low <= TARGET @ RATE <= ci.high)
    z = log.weight * reward
    z -= z.mean()
    return [*held, *(counts(z, x)[1] for x in (user, None, (t // 3_600).astype(int)))]


def hill(top, u):
    xi = float(np.log(top / u).mean())
    return xi, u * xi / (1 - xi) if xi < 1 else np.inf, lambda g: u * g ** (-xi) - u


def gpd(top, u):
    """Generalised Pareto by probability weighted moments (Hosking and Wallis, 1987)."""
    y = np.sort(top - u)
    k = len(y)
    a0, a1 = y.mean(), float(y @ (1 - (np.arange(1, k + 1) - 0.35) / k)) / k
    xi = 2 - a0 / (a0 - 2 * a1)
    beta = 2 * a0 * a1 / (a0 - 2 * a1)
    if abs(xi) < 1e-9:
        return 0.0, beta, lambda g: -beta * np.log(g)
    return float(xi), beta / (1 - xi) if xi < 1 else np.inf, lambda g: beta * (g**-xi - 1) / xi


_plans = {}


def plan(units):
    """How often each of `units` is drawn in each replicate, the same for every data set."""
    if units not in _plans:
        rng = np.random.default_rng([SEED, 2, units])
        _plans[units] = np.stack(
            [np.bincount(rng.integers(units, size=units), minlength=units) for _ in range(R)]
        ).astype(np.float32)
    return _plans[units]


def covered(z, size, known):
    """Share of data sets whose interval holds `known`; z and size are [unit, data set]."""
    w = plan(len(z))
    size = np.broadcast_to(size, z.shape) if size.ndim == 2 else size[:, None]
    r = (w @ z.astype(np.float32)) / (w @ size.astype(np.float32))
    low, high = np.percentile(r, [2.5, 97.5], axis=0)
    return int(((low <= known) & (known <= high)).sum())


def by_users(rng, x, user, block, w, reward, tails):
    """Counts of covering intervals when users are drawn from the log, by way of drawing.

    A data set holds as many users as the log, each with all its rows, and each copy of a
    user is moved in time by whole blocks, round the week, so that two copies share no block.
    `tails` maps a name to the rows whose amount is drawn anew, the mean of each and a
    function that draws them; "users" draws none anew.
    """
    users, blocks, n = user.max() + 1, block.max() + 1, len(user)
    size, z, got = np.bincount(user, minlength=users), w * reward, np.flatnonzero(reward)
    known = {"users": z.sum() / n}
    for name, (rows, mean, _) in tails.items():
        known[name] = (z.sum() - z[rows].sum() + (w[rows] * mean).sum()) / n

    def by_user(rows):
        order = rows[np.argsort(user[rows], kind="stable")]
        each = np.bincount(user[rows], minlength=users)
        return order, each, np.cumsum(each) - each

    def of(table, drawn):
        """The rows of the users drawn, and which draw each belongs to."""
        order, each, first = table
        k = each[drawn]
        at = np.repeat(np.arange(users), k)
        return order[np.repeat(first[drawn] - np.cumsum(k) + k, k) + np.arange(len(at))], at

    every, rewarded = by_user(np.arange(n)), by_user(got)
    zs = {name: np.empty((D, users)) for name in known}
    zbs = {name: np.empty((D, blocks)) for name in known}
    sizes, nbs = np.empty((D, users)), np.empty((D, blocks))
    anew = {name: np.isin(np.arange(n), rows) for name, (rows, _, _) in tails.items()}
    for d in range(D):
        drawn, shift = rng.integers(users, size=users), rng.integers(blocks, size=users)
        sizes[d] = size[drawn]
        row, at = of(every, drawn)
        nbs[d] = np.bincount((block[row] + shift[at]) % blocks, minlength=blocks)
        if len(got) < n:
            row, at = of(rewarded, drawn)
        b = (block[row] + shift[at]) % blocks
        for name in known:
            value = z[row]
            if name != "users":
                new = anew[name][row]
                value[new] = w[row[new]] * tails[name][2](rng, row[new])
            zs[name][d] = np.bincount(at, value, users)
            zbs[name][d] = np.bincount(b, value, blocks)
    return {
        name: {
            "impressions": covered(zs[name].T, sizes.T, known[name]),
            "60": covered(zbs[name].T, nbs.T, known[name]),
        }
        for name in known
    }


def wild(rng, action, user, block, w, reward):
    """Counts when the rows stay and the distance of a user's rewards from the means of
    their actions is multiplied by one number a user, with mean 0, variance 1 and third
    moment 1 (Mammen's two points)."""
    n, users, blocks = len(user), user.max() + 1, block.max() + 1
    m = np.bincount(action, reward, A) / np.maximum(np.bincount(action, minlength=A), 1)
    mu, size = m[action], np.bincount(user, minlength=users)
    known = (w * mu).sum() / n
    xu, off = np.bincount(user, w * mu, users), w * (reward - mu)
    mean2 = ((xu - known * size) ** 2).sum()
    known = known + np.sqrt(mean2) / n * rng.standard_normal(D)
    root = 5**0.5
    v = np.where(rng.random((D, users)) < (root + 1) / (2 * root), (1 - root) / 2, (1 + root) / 2)
    cell = np.bincount(user * blocks + block, off, users * blocks).reshape(users, blocks)
    zs = xu + v * np.bincount(user, off, users)
    zbs = np.bincount(block, w * mu, blocks) + v @ cell
    return {
        "impressions": covered(zs.T, size, known),
        "60": covered(zbs.T, np.bincount(block, minlength=blocks), known),
    }


def by_rows(rng, action, user, block, w, reward, pooled):
    """Counts when the rows stay and purchases are drawn as today, each with an amount."""
    n, users, blocks = len(user), user.max() + 1, block.max() + 1
    got = reward != 0
    q_a = np.bincount(action, got, A) / np.maximum(np.bincount(action, minlength=A), 1)
    if q_a.max() > 0.5:
        return None
    of = [reward[got] if pooled else reward[got & (action == a)] for a in range(A)]
    m = np.array([x.mean() if len(x) else 0.0 for x in of])
    s = np.array([(x**2).mean() if len(x) else 0.0 for x in of])
    q, mu = q_a[action], (q_a * m)[action]
    # the spread over users, over that over rows, that the observed rewards show
    z = w * reward
    est = z.sum() / n
    size = np.bincount(user, minlength=users)
    seen = ((np.bincount(user, z, users) - est * size) ** 2).sum() / ((z - est) ** 2).sum()
    known = (w * mu).sum() / n
    v0 = (w**2 * ((q_a * s)[action] - mu**2)).sum()
    x2, xu = ((w * mu) ** 2).sum(), np.bincount(user, w * mu, users)
    mean2 = ((xu - known * size) ** 2).sum()
    over_rows = v0 + ((w * mu - known) ** 2).sum()
    e = (seen * over_rows - v0 - mean2) / ((xu**2).sum() - x2)
    e = min(max(float(e), 0.0), 1 / q.max() - 1)
    known = known + np.sqrt(mean2) / n * rng.standard_normal(D)
    zs, zbs = np.empty((D, users)), np.empty((D, blocks))
    start = np.cumsum([0] + [len(x) for x in of])
    amounts, count = np.concatenate(of), np.diff(start)
    for d in range(D):
        row = model.draw(rng, q, user, None, (e, 0, 0))
        a = action[row]
        zd = w[row] * amounts[start[a] + (rng.random(len(row)) * count[a]).astype(int)]
        zs[d] = np.bincount(user[row], zd, users)
        zbs[d] = np.bincount(block[row], zd, blocks)
    return {
        "impressions": covered(zs.T, size, known),
        "60": covered(zbs.T, np.bincount(block, minlength=blocks), known),
        "e": e,
    }


def check(job):
    world, n, i = job
    x, _ = draw(world, n, i)
    began = time.perf_counter()
    action, reward, w = x["action"], x["reward"], x["target"] / x["propensity"]
    user = np.unique(x["impression"], return_inverse=True)[1]
    block = ((x["time"] - x["time"].min()) // 3_600).astype(int)
    size = np.bincount(user)
    z = np.bincount(user, w * reward)
    d = z - (w * reward).sum() / n * size
    squares = float(d @ d)
    out = {
        "world": world,
        "n": n,
        "i": i,
        "purchases": int((reward != 0).sum()),
        "largest": float((d**2).max() / squares),
        "skew": float((d**3).sum() / squares**1.5),
        "four": float((d**4).sum() / squares**2),
        "top": float(np.sort(np.abs(z))[-10:].sum() / np.abs(z).sum()),
    }
    said = {"wild": wild(np.random.default_rng([SEED, 7, i]), action, user, block, w, reward)}
    for name in ("action", "all"):
        rng = np.random.default_rng([SEED, 4, i])
        said[name] = by_rows(rng, action, user, block, w, reward, name == "all")
    amount, sign, tails = np.abs(reward), np.sign(reward), {}
    rows = np.flatnonzero(amount)
    if world != "click":
        order = rows[np.argsort(amount[rows])]
        k = max(len(rows) // 10, 5)
        above, u = order[-k:], amount[order[-k - 1]]
        for name, fit in (("gpd_tail", gpd), ("pareto_tail", hill))[: 1 if n > 20_000 else 2]:
            xi, mean, add = fit(amount[above], u)
            out[name], said[name] = xi, None
            if xi < 1:

                def tail(rng, row, u=u, add=add):
                    return sign[row] * (u + add(1 - rng.random(len(row))))

                tails[name] = (above, sign[above] * (u + mean), tail)
        logs = np.log(amount[rows])
        middle, s = float(logs.mean()), float(logs.std(ddof=1))
        out["sigma"] = s

        def body(rng, row):
            return sign[row] * np.exp(middle + s * rng.standard_normal(len(row)))

        if n <= 20_000:
            tails["lognormal"] = (rows, sign[rows] * np.exp(middle + s**2 / 2), body)
    rng = np.random.default_rng([SEED, 3, i])
    said |= by_users(rng, x, user, block, w, reward, tails)
    out["said"] = said
    out["seconds"] = time.perf_counter() - began
    return out


WAYS = ("action", "all", "wild", "users", "gpd_tail", "pareto_tail", "lognormal")


def table(real_path, check_path, least=0.1):
    """By world, size and unit: the real coverage, and for each way the coverage read (its
    median) and the share of the logs that read adequate, all and then only those on which no
    user holds more than `least` of the sum of squares."""
    held, read = {}, {}
    for line in open(real_path):
        r = json.loads(line)
        for unit, ends in r["held"].items():
            held.setdefault((r["n"], r["world"], unit), []).append(all(ends))
    for line in open(check_path):
        r = json.loads(line)
        for unit in ("impressions", "60"):
            read.setdefault((r["n"], r["world"], unit), []).append(r)
    print("real: the share of logs whose interval holds the truth; largest: the share of the logs")
    print(f"with a user of more than {least:.0%} of the squares; then median read, adequate,")
    print("and adequate without those logs")
    sums = {}
    for key in sorted(read):
        logs, real = read[key], float(np.mean(held[key]))
        n, world, unit = key
        few = np.array([r["largest"] <= least for r in logs])
        line = f"{n:>7} {world:<13}{unit:<12}{real:.3f} {1 - few.mean():5.0%} "
        for way in WAYS:
            said = [(r["said"].get(way) or {}).get(unit) for r in logs]
            if all(s is None for s in said):
                line += f" | {way}: -"
                continue
            good = np.array(
                [s is not None and reading.label(reading.wilson(s, D)) == "adequate" for s in said]
            )
            middle = np.median([s for s in said if s is not None]) / D
            line += f" | {way}: {middle:.3f} {good.mean():.0%} {(good & few).mean():.0%}"
            sums.setdefault((way, real >= reading.BAND[0]), []).append(
                (good.mean(), (good & few).mean())
            )
        print(line)
    for (way, right), x in sorted(sums.items()):
        a, b = np.mean(x, axis=0)
        worst = np.max(x, axis=0)
        print(
            f"{way}, {len(x)} rows of the table with a real coverage "
            f"{'of at least' if right else 'below'} 0.925: adequate on {a:.1%} of the logs "
            f"({worst[0]:.1%} at most), {b:.1%} ({worst[1]:.1%}) without a largest user"
        )


def alone(real_path, largest_path, least=0.1, few=20):
    """By world and size: the real coverage of users; by user, row and block, the share of
    the logs with more than `least` of the squares in one, the share with a count of equal
    parts below `few`, and the median count; and the coverage of the logs whose count by
    user is below `few`, and of the others."""
    held, seen = {}, {}
    for line in open(real_path):
        r = json.loads(line)
        held[r["n"], r["world"], r["i"]] = all(r["held"]["impressions"])
    for line in open(largest_path):
        r = json.loads(line)
        seen.setdefault((r["n"], r["world"]), []).append((r, held[r["n"], r["world"], r["i"]]))
    print(
        f"real coverage of users; by unit: logs with more than {least:.0%} of the squares in one,"
    )
    print(f"logs with a count of equal parts below {few}, median count; and the coverage of the")
    print(f"logs with a count by user below {few}, and of the others")
    for (n, world), logs in sorted(seen.items(), key=lambda x: np.mean([ok for _, ok in x[1]])):
        ok = np.array([h for _, h in logs])
        line = f"{n:>7} {world:<13}{ok.mean():.3f}"
        for by in ("user", "row", "60", "240"):
            share, count = np.array([r[by] for r, _ in logs]).T
            line += f" | {by}: {(share > least).mean():6.1%} {(count < few).mean():6.1%}"
            line += f" {np.median(count):6.1f}"
        under = np.array([r["user"][1] < few for r, _ in logs])
        parts = [f"{ok[k].mean():.3f}" if k.any() else "  -  " for k in (under, ~under)]
        print(line, "|", *parts)


def bigs(n_logs):
    print("one user with a share of the rows: the intervals over users and over blocks of 60")
    print("minutes hold; median count of equal parts by user, row and block; logs with it below 20")
    with Pool(4) as pool:
        for n, share in ((20_000, 0.05), (20_000, 0.2), (200_000, 0.05), (200_000, 0.2)):
            x = np.array(pool.map(big, [(n, share, i) for i in range(n_logs)], chunksize=4))
            few = " ".join(f"{v:.0%}" for v in (x[:, 2:] < 20).mean(0))
            median = " ".join(f"{v:.1f}" for v in np.median(x[:, 2:], 0))
            print(f"{n:>7} {share:.0%}: {x[:, 0].mean():.3f} {x[:, 1].mean():.3f}; {median}; {few}")


def main():
    if sys.argv[1] == "big":
        return bigs(int(sys.argv[2]))
    if sys.argv[1] in ("table", "alone"):
        of = {"table": table, "alone": alone}[sys.argv[1]]
        return of(sys.argv[2], sys.argv[3], *map(float, sys.argv[4:]))
    part, n_logs, path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    sizes = [int(s) for s in sys.argv[4].split(",")] if len(sys.argv) > 4 else SIZES
    worlds = sys.argv[5].split(",") if len(sys.argv) > 5 else WORLDS
    jobs = [(w, n, i) for n in sizes for w in worlds for i in range(n_logs)]
    each = {"real": real, "check": check, "largest": largest}[part]
    with Pool(4) as pool, open(path, "a") as f:
        for r in pool.imap(each, jobs, chunksize=4):
            f.write(json.dumps(r) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
