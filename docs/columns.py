"""What `compare_policies` says of a log whose columns are filled wrongly, and of right ones.

python docs/columns.py PART..., from the root of the checkout

`cost`     a cost that `reward` holds already, and right logs with a cost: how many the two forms of
           D046 call wrong, and how many `compare_policies` does
`cents`    the same with rewards in cents and costs that need not be (D046)
`lacking`  a shop whose mail does nothing and whose new policy sends it to the users that buy more,
           with `propensity` the probability of sending in every row, or without the rows that got
           none (D047): the logs that are unreadable, and those with a direction without the rule
`right`    logs with right probabilities and every row, most of them those of other scripts: how
           often the rule of D047 speaks
`draws`    right logs of a policy that draws one action for an hour or a day and keeps it: the same,
           by blocks of that length from a draw on and by users
`time`     how long a call takes, and how much of it the rule of D047

Neither rule reads the resamples, so a call takes 100 of them, and 1,000 where the direction
without the rule is asked. Every draw comes from a fixed seed. With COLUMNS_SLICE=1/4 `right` runs
the first of every four cells. The logs stay the same.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import platform
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Pool
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pitfalls
import rates
import sizes
import unseen

import ope_checks
from ope_checks import Log, compare_policies, comparison

SEED = int(os.environ.get("COLUMNS_SEED", 20270120))  # another one for a trial
LOGS = 1_000  # in a cell of `right`
TWICE, OFTEN = "taken off twice", "too often: 1 / `propensity`"
BOTH = ("impressions", 60)
DAY, WEEK = 86_400, 7 * 86_400


def judged(columns, r, minutes="impressions", n_replicates=100, **arguments):
    return compare_policies(
        Log(**columns), minutes=minutes, n_replicates=n_replicates, seed=r, **arguments
    )


def speaks(columns, r, minutes="impressions", **arguments):
    """In place of `judged` in the other scripts: the verdict is whether the rule of D047 speaks."""
    return SimpleNamespace(
        verdict=OFTEN in judged(columns, r, minutes, **arguments).reason, reason=""
    )


unseen.judged = sizes.judged = pitfalls.judged = speaks


# `cost`

HELD = ("clicks", "orders", "orders and refunds")
RIGHT = (
    "orders and refunds",
    "a profit or a loss in every row",
    "complaints as large as the cost",
    "a cost of its own in every row",
    "the same cost in most rows",
)
FORMS = {
    "the most common reward of the rows with a cost is below 0": lambda reward, cost: (
        comparison._usual(reward[cost > 0]) < 0
    ),
    "most rows with a cost have a reward of minus that cost": lambda reward, cost: (
        2 * np.count_nonzero((cost > 0) & np.isclose(reward, -cost, atol=0))
        > np.count_nonzero(cost)
    ),
}


def cost_log(task):
    """The kind of a log, and whether each form and `compare_policies` find its cost in `reward`."""
    held, r = task
    rng = np.random.default_rng([SEED, 1, held, r])
    n, kind = int(rng.integers(2_000, 20_001)), (HELD if held else RIGHT)[r % (3 if held else 5)]
    a, size = rng.random(n) < 0.5, rng.choice([0.02, 0.1, 1.0, 5.0])
    some = rng.random(n) < rng.uniform(0.05, 0.7)
    each = [np.ones(n), rng.choice([0.5, 1, 2], n), rng.uniform(0.5, 1.5, n)][rng.integers(3)]
    if kind == "the same cost in most rows":
        some, each = rng.random(n) < rng.uniform(0.5, 0.95), np.ones(n)
    if kind == "a cost of its own in every row":
        some, each = np.ones(n, bool), rng.uniform(0.5, 1.5, n)
    cost = size * each * some
    brings = rng.random(n) < rng.uniform(0.01, 0.3)
    amount = np.ones(n) if kind == "clicks" else np.round(10 * np.exp(rng.normal(size=n)), 2)
    reward = brings * amount
    if kind == "orders and refunds":
        refund = np.round(10 * np.exp(rng.normal(size=n)), 2)
        reward = reward - refund * (rng.random(n) < rng.uniform(0.01, 0.1))
    if kind == "a profit or a loss in every row":
        reward = rng.normal(rng.uniform(-0.5, 0.5), 1, n)
    if kind == "complaints as large as the cost":
        reward = reward - size * each * (~brings & (rng.random(n) < rng.uniform(0.01, 0.3)))
    if held:
        reward = reward - cost
        if rng.random() < 0.25:
            cost = cost.astype(np.float32).astype(float)
    columns = {
        "reward": reward,
        "time": rng.random(n) * WEEK,
        "propensity": np.full(n, 0.5),
        "target": a.astype(float),
        "action": a,
        "impression": np.arange(n),
    }
    found = [form(reward, cost) for form in FORMS.values()]
    return held, kind, [*found, TWICE in judged(columns, r, cost=cost).reason]


# `cents`: what a cost is, as the prices that a row has one of, or as the lowest and the highest of
# those in between; whether one action alone costs something; and how many of the logs must be found
CENTS = {
    "0.0125 for one action and 0.0625 for the other": ((0.0125, 0.0625), False, 99),
    "0.0375 for one action alone": ((0.0375,), True, 99),
    "one of three prices for one action alone": ((0.0125, 0.0225, 0.0475), True, 99),
    "a cost of its own in every row, from 0.6 to 5 cents": ((0.006, 0.05), None, 99),
    "0.045 for one action alone, halves up": ((0.045,), True, 99),
    "one of 0.015, 0.045 and 0.125 in every row, halves up": ((0.015, 0.045, 0.125), False, 99),
    "right, a cost of its own below half a cent": ((0.0005, 0.0049), None, 0),
    "right, the same whole number of cents": ((0.01, 0.02, 0.05), True, 0),
    "right, whole cents beside losses of 1 to 5 cents": ((0.01, 0.02, 0.05), False, 0),
    "right, exactly 0.045 in every row": ((0.045,), False, 0),
}


def cents_log(task):
    """Whether the second form of D046 finds the cost of a log, and whether `compare_policies`."""
    name, r = task
    prices, alone, least = CENTS[name]
    rng = np.random.default_rng([SEED, 6, r, *name.encode()])
    n = int(rng.integers(2_000, 20_001))
    a = rng.random(n) < 0.5
    if alone is None:
        cost = rng.uniform(*prices, n)
    elif not least:
        cost = np.full(n, rng.choice(prices))
    else:
        cost = np.array(prices)[1 * a] if len(prices) == 2 else rng.choice(prices, n)
    if alone:
        cost = cost * a
    brings = rng.random(n) < rng.uniform(0.01, 0.3)
    reward = brings * np.round(10 * np.exp(rng.normal(size=n)), 2)
    if name.endswith("losses of 1 to 5 cents"):
        loses = ~brings & (rng.random(n) < rng.uniform(0.01, 0.3))
        reward = reward - loses * rng.integers(1, 6, n) / 100
    if least:
        reward = reward - cost
        up = np.sign(reward) * np.floor(100 * np.abs(reward) + 0.5 + 1e-9) / 100
        reward = up if name.endswith("halves up") else np.round(reward, 2)
    columns = {
        "reward": reward,
        "time": rng.random(n) * WEEK,
        "propensity": np.full(n, 0.5),
        "target": a.astype(float),
        "action": a,
        "impression": np.arange(n),
    }
    *_, second = FORMS.values()
    return name, second(reward, cost), TWICE in judged(columns, r, cost=cost).reason


# `lacking`: the probability of no mail and of each other action, the one that `propensity` holds in
# every row or None where it is right and the rows without a mail are missing, and the least number
# of 100 logs that are unreadable
WAYS = {
    "the probability of sending, 10%, in every row": ((0.9, 0.1), 0.1, 95),
    "without the 50% that got nothing": ((0.5, 0.5), None, 95),
    "without the 90% that got nothing": ((0.9, 0.1), None, 95),
    "without the 50% that got neither a mail nor a text message": ((0.5, 0.25, 0.25), None, 95),
    "without the 10% that got neither a mail nor a text message": ((0.1, 0.45, 0.45), None, None),
}


def lacking_log(task):
    way, rows, minutes, r = task
    p, written, _ = WAYS[way]
    rng = np.random.default_rng([SEED, 2, rows, r, *way.encode()])
    logged = 1.0 if written else 1 - p[0]
    a = rng.choice(len(p), int(1.5 * rows / logged), p=p)
    a = a[:rows] if written else a[a > 0][:rows]
    buyer = rng.random(rows) < (written or logged)
    columns = {
        "reward": rng.random(rows) < np.where(buyer, 0.15, 0.05),
        "time": rng.random(rows) * 28 * DAY,
        "propensity": np.full(rows, written) if written else np.array(p)[a],
        "target": buyer if written else buyer & (a == 1),
        "action": a,
        "impression": np.arange(rows),
    }
    got = judged(columns, r, minutes)
    with mock.patch.object(comparison, "_often", lambda *_: []):
        without = judged(columns, r, minutes, 1_000)
    return task[:3], got.verdict, OFTEN in got.reason, without.verdict


# `right`

UNEVEN = np.random.default_rng([SEED, 0]).dirichlet(np.full(200, 0.5), 3)
OWN = {  # the arguments of `shop` in docs/pitfalls.py
    f"200 actions, {how}, {users:,} users": {"users": users, "sender": p, "best": (4, 90, 140)}
    for how, p in (("each at 0.5%", np.full((3, 200), 1 / 200)), ("by group of users", UNEVEN))
    for users in (2_000, 10_000)
}


def example(rng):
    """The log of docs/example.py, with other draws."""
    n, n_users, n_items = 60_000, 3_000, 10
    user, item = rng.integers(n_users, size=n), rng.integers(n_items, size=n)
    rate = np.linspace(0.02, 0.06, n_items)[item] * rng.gamma(1, 1, n_users)[user]
    return {
        "reward": rng.random(n) < rate,
        "time": rng.uniform(0, WEEK, n),
        "propensity": np.full(n, 1 / n_items),
        "target": np.linspace(0.05, 0.15, n_items)[item],
        "action": item,
        "impression": user,
    }


def weekly(rng, users):
    """The policy of docs/retail.py over customers with one to eight rows, one a week."""
    many = rng.integers(1, 9, users)
    user, chance = np.arange(users).repeat(many), np.append(0.02, np.full(6, 0.98 / 6))
    week = np.arange(len(user)) - np.append(0, many.cumsum()[:-1]).repeat(many)
    a = rng.choice(7, len(user), p=chance)
    return {
        "reward": (rng.random(len(a)) < 0.06) * np.exp(rng.normal(size=len(a))),
        "time": (week + rng.random(len(a))) * WEEK,
        "propensity": chance[a],
        "target": a == 0,
        "action": a,
        "impression": user,
    }


def at_times(rng, users):
    """Three actions, of which the last can be taken in one hour of ten."""
    user = np.arange(users).repeat(rng.integers(1, 10, users))
    n = len(user)
    when = rng.random(n) * WEEK
    now = (when // 3_600).astype(int) % 10 == 0
    a = np.where(now & (rng.random(n) < 0.25), 2, rng.integers(2, size=n))
    return {
        "reward": rng.random(n) < 0.08,
        "time": when,
        "propensity": np.where(a == 2, 0.25, np.where(now, 0.375, 0.5)),
        "target": np.where(now, a == 2, a == 1),
        "action": a,
        "impression": user,
    }


DRAWN = {"the log of docs/example.py": example} | {
    f"{name}, {users:,} users": lambda rng, f=f, users=users: f(rng, users)
    for name, f in (
        ("the policy of docs/retail.py", weekly),
        ("an action in one hour of ten", at_times),
    )
    for users in (2_000, 10_000)
}


def right_cells():
    """The world, the cell and how many logs."""
    hourly = [(x, "blocks") for x in ("0.005", "0.2", "0.5", "hour", "users", "weeks")]
    first, step = map(int, os.environ.get("COLUMNS_SLICE", "1/1").split("/"))
    cells = [
        *(("rates", x, LOGS) for x in [*hourly, ("users", "users")]),
        *(("rare", x, LOGS) for x in unseen.rare_cells()),
        *((part, (f, n), m) for part in ("kept", "own") for f, n, m in unseen.sizes(part)),
        *(("mixed", x, LOGS) for x in sizes.mixed_cells()),
        *(("refunds", x, LOGS) for x in sizes.refund_cells()),
        *(("right", x, LOGS) for x in sizes.right_cells()),
        *(("drawn", (x, m), LOGS) for x in (*DRAWN, *OWN) for m in BOTH),
        *(("equal", x, LOGS) for x in pitfalls.WORLDS),
        ("no ids", "an action kept for a user in a log without ids, by blocks", LOGS),
    ]
    return cells[first - 1 :: step]


def right_log(task):
    """Whether the rule speaks on a log, and if not, whether it is unreadable."""
    world, cell, r = task
    other = False
    if world == "rates":
        name, unit = cell
        log, _ = rates.draw(name, r)
        got = compare_policies(
            log, minutes=60 if unit == "blocks" else "impressions", n_replicates=100, seed=r
        )
        said = OFTEN in got.reason
    elif world == "rare":
        said = unseen.rare_log((cell, r))[1]
    elif world in ("kept", "own"):
        said = {"kept": unseen.kept_log, "own": unseen.own_log}[world]((*cell, r))[1]
    elif world in ("mixed", "refunds"):
        said = sizes.equal_log((world, cell, r))[1]
    elif world == "right":
        draw, arguments, *_ = sizes.right_cells()[cell]
        rng = np.random.default_rng([sizes.SEED, 2, r, *cell.encode()])
        said = speaks(draw(rng, *arguments), r).verdict
    elif world == "equal":
        said = pitfalls.equal((cell, r))[1]
    else:
        name, minutes = cell if world == "drawn" else (cell, 60)
        rng = np.random.default_rng([SEED, 3, r, *name.encode()])
        if name in DRAWN:
            columns = DRAWN[name](rng)
        else:
            columns, *_ = pitfalls.shop(rng, **OWN.get(name, {"kept": True}))
        if world == "no ids":
            columns["impression"] = None
        got = judged(columns, r, minutes)
        said = OFTEN in got.reason
        other = got.verdict == "unreadable" and not said
    return world, cell, bool(said), other


# `draws`


def draws_log(task):
    """Whether the rule speaks on a log, and if not, whether it is unreadable."""
    p, hours, spans, unit, r = task
    rng = np.random.default_rng([SEED, 5, len(p), hours, spans, r])
    user = np.arange(2_000).repeat(rng.integers(1, 10, 2_000))
    when = rng.random(len(user)) * spans
    a = rng.choice(len(p), spans, p=p)[when.astype(int)]
    if not (a == 1).any():  # the new policy has no weight, and there is no verdict
        return task[:-1], False, False
    columns = {
        "reward": rng.random(len(user)) < 0.08,
        "time": when * hours * 3_600,
        "propensity": np.array(p)[a],
        "target": a == 1,
        "action": a,
        "impression": user,
    }
    by = {"minutes": 60 * hours, "start": 0} if unit == "blocks" else {}
    got = judged(columns, r, **by)
    said = OFTEN in got.reason
    return task[:-1], said, got.verdict == "unreadable" and not said


# `time`


def timed(actions, kept, rows=200_000, users=20_000):
    """The seconds of a call with the default settings, and of the rule in it, the median of 20."""
    rng = np.random.default_rng([SEED, 4, actions, kept])
    user = rng.integers(users, size=rows)
    a = rng.integers(actions, size=users)[user] if kept else rng.integers(actions, size=rows)
    columns = {
        "reward": rng.random(rows) < 0.05,
        "time": rng.random(rows) * WEEK,
        "propensity": np.full(rows, 1 / actions),
        "target": np.linspace(0, 2 / actions, actions)[a],
        "action": a,
        "impression": user,
    }
    log, took = Log(**columns), []
    began = time.perf_counter()
    compare_policies(log, minutes="impressions", seed=1)
    call = time.perf_counter() - began
    ids, action = (np.unique(x, return_inverse=True)[1] for x in (user, a))
    for _ in range(20):
        began = time.perf_counter()
        comparison._often(log, action, ids, None)
        took.append(time.perf_counter() - began)
    return call, float(np.median(took))


def run(part, pool):
    met = []

    def against(value, bound, fine):
        met.append(fine)
        return f"{value} {'met' if fine else 'NOT MET'} ({bound})"

    if part == "cost":
        found, logs = {}, Counter()
        tasks = [(True, r) for r in range(400)] + [(False, r) for r in range(2_500)]
        for held, kind, calls in pool.imap(cost_log, tasks, chunksize=8):
            logs[held, kind] += 1
            found[held, kind] = found.get((held, kind), np.zeros(3, int)) + calls
        for (held, kind), calls in found.items():
            what = "a cost that `reward` holds" if held else "right"
            said = ", ".join(map(str, calls))
            print(f"cost, {what}, {kind}: {said} of {logs[held, kind]}")
        for i, name in enumerate((*FORMS, "`compare_policies`")):
            yes, no = (
                sum(int(x[i]) for (h, _), x in found.items() if h == held) for held in (True, False)
            )
            print(
                f"cost, {name}: finds {against(yes, 'all 400', yes == 400)}, and calls "
                f"{against(no, 'none of 2,500', no == 0)} right ones so"
            )
    if part == "cents":
        found = {name: np.zeros(2, int) for name in CENTS}
        tasks = [(x, r) for x, (*_, least) in CENTS.items() for r in range(100 if least else 500)]
        for name, *calls in pool.imap_unordered(cents_log, tasks, chunksize=8):
            found[name] += calls
        for name, (*_, least) in CENTS.items():
            before, k = found[name]
            text = against(
                k, f"at least {least}" if least else "none", k >= least if least else k == 0
            )
            print(f"cents, {name}: {text} of {100 if least else 500}, {before} without cents")
    if part == "lacking":
        cells = [(way, rows, m) for way in WAYS for rows in (3_000, 20_000) for m in BOTH]
        found = {cell: Counter() for cell in cells}
        tasks = [(*cell, r) for cell in cells for r in range(100)]
        for cell, verdict, said, without in pool.imap_unordered(lacking_log, tasks, chunksize=4):
            found[cell].update({verdict: 1, "said": said, f"without {without}": 1})
        for cell in cells:
            (way, rows, minutes), least, x = cell, WAYS[cell[0]][-1], found[cell]
            text = x["unreadable"]
            if least:
                text = against(text, f"at least {least}", text >= least)
            unit = "users" if minutes == "impressions" else "blocks of 60 minutes"
            print(
                f"lacking, {way}, {rows:,} rows, by {unit}: unreadable {text} of 100, {x['said']} "
                f"of them by the rule; without it {x['without unreadable']} unreadable, and "
                f"{x['without target_better']} better and {x['without target_worse']} worse"
            )
    if part == "right":
        cells, said, other = right_cells(), Counter(), Counter()
        tasks = [(world, cell, r) for world, cell, logs in cells for r in range(logs)]
        for world, cell, speaks_, unreadable in pool.imap_unordered(right_log, tasks, chunksize=8):
            said[world, cell] += speaks_
            other[world, cell] += unreadable
        for world, cell, logs in cells:
            k, name = (
                said[world, cell],
                cell if isinstance(cell, str) else ", ".join(map(str, cell)),
            )
            if world not in ("equal", "no ids"):
                bound = 2 * logs // LOGS
                k = against(k, f"at most {bound}", k <= bound)
            more = f", and {other[world, cell]} unreadable without it" * (world == "no ids")
            print(f"right, {world}, {name}: the rule speaks on {k} of {logs:,}{more}")
        logs = sum(x[-1] for x in cells if x[0] not in ("equal", "no ids"))
        k = sum(x for (world, _), x in said.items() if world not in ("equal", "no ids"))
        print(f"right: the rule speaks on {k} of the {logs:,} logs with a bound")
    if part == "draws":
        cells = [
            (p, hours, spans, unit)
            for p in ((0.5, 0.5), (0.6, 0.3, 0.1))
            for hours, spans in ((1, 168), (24, 14), (24, 28), (24, 56))
            for unit in ("blocks", "users")
        ]
        said, other = Counter(), Counter()
        tasks = [(*cell, r) for cell in cells for r in range(LOGS)]
        for cell, speaks_, unreadable in pool.imap_unordered(draws_log, tasks, chunksize=8):
            said[cell] += speaks_
            other[cell] += unreadable
        for cell in cells:
            (p, hours, spans, unit), k = cell, said[cell]
            if unit == "blocks":
                k = against(k, "at most 2", k <= 2)
            print(
                f"draws, {len(p)} actions, {spans} draws that hold for {hours} hours, by {unit}: "
                f"the rule speaks on {k} of {LOGS:,}, and {other[cell]} unreadable without it"
            )
    if part == "time":
        for actions in (3, 200, 5_000):
            for kept in (False, True):
                call, rule = timed(actions, kept)
                print(
                    f"time, 200,000 rows of 20,000 users, {actions:,} actions, one for each "
                    f"{'user' if kept else 'row'}: {call:.1f} seconds, {rule:.3f} of them the rule"
                )
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"cost", "cents", "lacking", "right", "draws", "time"}:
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
    for part in sys.argv[1:]:
        began = time.perf_counter()
        with Pool() as pool:
            run(part, pool)
        print(f"{part}: {time.perf_counter() - began:,.0f} seconds\n", flush=True)
