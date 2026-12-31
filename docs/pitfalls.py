"""What `compare_policies` says on logs of a shop that hold a trap, and on logs that hold none.

python docs/pitfalls.py PART..., from the root of the checkout

`late`     two actions that earn the same, one with rewards that come after 6 hours and one, that of
           the new policy, after 48 hours in the mean, in a log of a week that is read when it ends
           or ten days later
`numbers`  a new policy that is better by a known amount, in logs with a fault that leaves the
           direction as it is: how far off the numbers are, as the median of the estimate over the
           known value, for what the new policy earns and for the difference
`units`    policies that earn the same, where the effects of the actions move from hour to hour, or
           from user to user, or both: the logs with a direction by users, by blocks of 60 minutes,
           and by both at once, and the labels of `coverage_check` on the first 20 logs
`mailings` policies that earn the same, in logs whose rows all come at 9 o'clock on 8 Mondays, or
           on each of 56 days: the logs with a direction by users, by days, and by both at once
`equal`    policies that earn the same in the worlds of `WORLDS`, by users: the logs with
           `target_better`, with `target_worse`, with `cannot_tell` and with `unreadable`

A log has 1 to 9 rows for a user at any time of a week and 3 actions, whose probabilities go by the
group of the user, but where `WORLDS` says otherwise. The policy that made the log is the current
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

import numpy as np

import ope_checks
from ope_checks import Log, compare_policies, coverage_check

SEED = int(os.environ.get("PITFALLS_SEED", 20270109))  # another one for a trial
WEEK = 7 * 24  # hours
GROUPS = (0.5, 0.3, 0.2)
SENDER = ((0.5, 0.25, 0.25), (0.6, 0.2, 0.2), (0.25, 0.25, 0.5))  # by group and action
BEST = (1, 2, 2)  # the action of the new policy in each group
EVEN = ((1 / 3,) * 3,) * 3
SURE = ((0.9, 0.05, 0.05), (0.05, 0.9, 0.05), (0.05, 0.05, 0.9))
SOFT = ((0.2, 0.6, 0.2), (0.1, 0.3, 0.6), (0.2, 0.2, 0.6))
MANY = ((0.05,) * 20,) * 3


def rare(p, action):
    """The policy that made the log, which gives `action` the probability p in a group of 15%."""
    last = np.full(3, (1 - p) / 2)
    last[action] = p
    return (*SENDER[:2], tuple(last))


# What differs from the first world. `kept`: one draw decides all rows of a user. `rows`: the most
# rows of a user, or "tail" for a few users with hundreds. `size`: the sigma of the amounts.
WORLDS: dict[str, dict] = {
    "2,000 users": {},
    "500 users": {"users": 500},
    "20,000 users": {"users": 20_000},
    "a click in 200 rows": {"users": 20_000, "rate": 0.005},
    "a click in 2 rows": {"rate": 0.5},
    "one row a user": {"users": 10_000, "rows": 1},
    "a few users with most rows": {"rows": "tail"},
    "users far apart": {"level": 2.5},
    "an action kept for a user": {"kept": True},
    "a new policy that picks at random": {"target": SOFT},
    "a new policy that picks evenly": {"target": EVEN},
    "20 actions": {"sender": MANY, "best": (4, 9, 14)},
    "a policy at 90% for one action": {"sender": SURE, "best": (0, 1, 2)},
    "against a policy at 90%": {"sender": SURE},
    "amounts, sigma 0.8": {"size": 0.8},
    "amounts, sigma 1.6": {"size": 1.6},
    "against another policy": {"current": (0, 0, 0)},
    "a cost for each action": {"cost": 0.02},
    **{
        f"{whose} action at {p:.0%} for 15%": {
            "groups": (0.5, 0.35, 0.15),
            "sender": rare(p, 2 if whose == "the new policy's" else 0),
            "current": (0, 0, 0),
        }
        for whose in ("the new policy's", "the other policy's")
        for p in (0.01, 0.02, 0.05)
    },
}


def shop(
    rng,
    users=2_000,
    rows=9,
    groups=GROUPS,
    sender=SENDER,
    best=BEST,
    target=None,
    current=None,
    rate=0.08,
    effect=0.0,
    level=1.0,
    kept=False,
    size=0.0,
    cost=0.0,
    hourly=0.0,
    taste=0.0,
    loss=0.0,
    sends=0,
):
    """The columns of a log, the arguments of its comparison, and what the new policy and the one
    that made the log earn a row. `rate` is the chance of a reward for a user in the middle, one for
    all or one for each group and action. `effect` is by how much the action of the new policy
    moves the logit of a reward, and `hourly` and `taste` are the spreads of what each action adds
    to it in an hour and for a user. `loss`, given as `rate`, is the chance that a row without a
    reward brings one below 0. With `sends` all rows come at so many times, whose number takes the
    place of the hour."""
    many = rng.integers(1, rows + 1, users) if rows != "tail" else 1 + rng.pareto(1.1, users)
    user = np.repeat(np.arange(users), np.minimum(many, 500).astype(int))
    n, group = len(user), rng.choice(len(groups), users, p=groups)[user]
    chances, hour = np.array(sender), rng.random(n) * WEEK
    if sends:
        hour = hour * sends // WEEK
    u = rng.random(users)[user] if kept else rng.random(n)
    a = (u[:, None] > chances[group].cumsum(axis=1)[:, :-1]).sum(axis=1)
    k = chances.shape[1]
    rates = np.broadcast_to(rate, chances.shape)
    logit = np.log(rates / (1 - rates))[group] + level * rng.normal(size=users)[user][:, None]
    logit = logit + effect * (np.arange(k) == np.array(best)[group][:, None])
    logit = logit + rng.normal(0, 1, (WEEK, k))[hour.astype(int)] * hourly
    logit = logit + rng.normal(0, 1, (users, k))[user] * taste
    chance = 1 / (1 + np.exp(-logit))
    new = np.eye(k)[list(best)] if target is None else np.array(target)
    reward = (rng.random(n) < chance[np.arange(n), a]).astype(float)
    lost = np.broadcast_to(loss, chances.shape)[group]
    if np.any(loss):
        reward -= (reward == 0) & (rng.random(n) < lost[np.arange(n), a])
    if size:
        reward = reward * np.exp(rng.normal(0, size, n))
    columns = {
        "reward": reward,
        "time": hour * 3_600,
        "propensity": chances[group, a],
        "target": new[group, a],
        "action": a,
        "impression": user,
    }
    arguments = {}
    if current is not None:
        arguments["current"] = (a == np.array(current)[group]).astype(float)
    if cost:  # the same for every action, so that the policies still earn the same
        arguments["cost"] = np.full(n, cost)
    values = [
        (x[group] * (chance - (1 - chance) * lost)).sum(axis=1).mean() for x in (new, chances)
    ]
    return columns, arguments, values


def judged(columns, r, minutes="impressions", **arguments):
    return compare_policies(
        Log(**columns), minutes=minutes, n_replicates=1_000, seed=r, **arguments
    )


def late(r):
    """The verdicts on a log whose rewards are read when it ends and ten days later."""
    rng = np.random.default_rng([SEED, 1, r])
    columns, _, _ = shop(rng, users=5_000)
    slow = columns["target"] > 0
    comes = columns["time"] / 3_600 + rng.exponential(np.where(slow, 48, 6))
    return {
        name: judged(columns | {"reward": columns["reward"] * (comes < end)}, r).verdict
        for name, end in (("when it ends", WEEK), ("ten days later", WEEK + 240))
    }


def numbers(r):
    """The verdict, and the two estimates over the known values, by fault."""
    rng = np.random.default_rng([SEED, 2, r])
    columns, _, (new, now) = shop(rng, users=5_000, effect=0.6)
    reward, user = columns["reward"], columns["impression"]
    n, clicked = len(reward), np.bincount(user, columns["reward"])[user] > 0
    twice = np.arange(n).repeat(1 + ((reward > 0) & (rng.random(n) < 0.3)))
    again = {name: x[twice] for name, x in columns.items()}
    copy = np.r_[False, twice[1:] == twice[:-1]]
    again["time"] = again["time"] + copy * rng.integers(1, 600, len(twice))
    keep = {
        "no fault": columns,
        "half of the rows without a reward left out": (reward > 0) | (rng.random(n) < 0.5),
        "users without a reward left out": clicked,
        "rewards joined by user alone": columns | {"reward": clicked.astype(float)},
        "3 in 10 rewarded rows twice, at another time": again,
    }
    out = {}
    for name, x in keep.items():
        if not isinstance(x, dict):
            x = {column: y[x] for column, y in columns.items()}
        got = judged(x, r)
        out[name] = got.verdict, got.ips.target / new, got.ips.difference / (new - now)
    return out


def units(task):
    """The verdicts by users and by blocks of 60 minutes, and the labels of the check."""
    name, spreads, users, r = task
    rng = np.random.default_rng([SEED, 3, users, r, *name.encode()])
    columns, _, _ = shop(rng, users=users, **spreads)
    found = [judged(columns, r).verdict, judged(columns, r, 60, start=0).verdict]
    labels = None
    if r < 20:
        check = coverage_check(Log(**columns), units=("impressions", 60), seed=r)
        labels = tuple(c.label for c in check.values())
    return name, users, found, labels


def mailings(task):
    """The verdicts by users and, where there are enough of them, by days."""
    sends, moves, users, r = task
    rng = np.random.default_rng([SEED, 5, sends, round(10 * moves), users, r])
    columns, _, _ = shop(rng, users=users, hourly=moves, sends=sends)
    apart = 7 if sends == 8 else 1  # days
    columns["time"] = (columns["time"] / 3_600 * apart * 24 + 9) * 3_600
    found = [judged(columns, r).verdict]
    if sends > 8:
        found.append(judged(columns, r, 24 * 60, start=0).verdict)
    return task[:3], found


def equal(task):
    name, r = task
    rng = np.random.default_rng([SEED, 4, r, *name.encode()])
    columns, arguments, _ = shop(rng, **WORLDS[name])
    return name, judged(columns, r, **arguments).verdict


def run(part, pool):
    if part == "late":
        logs = pool.map(late, range(500))
        for name in logs[0]:
            print(f"late, read {name}: {dict(Counter(x[name] for x in logs))} of {len(logs)}")
    if part == "numbers":
        logs = pool.map(numbers, range(200))
        for name in logs[0]:
            verdicts, value, difference = zip(*(x[name] for x in logs), strict=True)
            print(
                f"numbers, {name}: {dict(Counter(verdicts))} of {len(logs)}; the new policy "
                f"{np.median(value):.2f} times what it earns, the difference "
                f"{np.median(difference):.2f} times"
            )
    if part == "units":
        kinds = {
            "hours": {"hourly": 0.5},
            "users": {"taste": 1.0},
            "hours and users": {"hourly": 0.5, "taste": 1.0},
        }
        tasks = [
            (k, s, n, r) for k, s in kinds.items() for n in (2_000, 10_000) for r in range(500)
        ]
        found = {}
        for name, users, verdicts, labels in pool.imap(units, tasks, chunksize=4):
            cell = found.setdefault((name, users), Counter())
            sides = [v in ("target_better", "target_worse") for v in verdicts]
            cell.update({"users": sides[0], "blocks": sides[1]})
            cell["both"] += all(sides) and verdicts[0] == verdicts[1]
            if labels:
                cell.update([f"users {labels[0]}", f"blocks {labels[1]}"])
        for (name, users), cell in found.items():
            print(
                f"units, effects that move with {name}, {users:,} users: a direction on "
                f"{cell['users']} of 500 by users, {cell['blocks']} by blocks of 60 minutes, "
                f"{cell['both']} by both; labels on 20: "
                + ", ".join(f"{k} {v}" for k, v in sorted(cell.items()) if " " in k)
            )
    if part == "mailings":
        cells = [(s, m, n) for m in (0, 0.5) for s in (8, 56) for n in (2_000, 10_000)]
        found = {cell: Counter() for cell in cells}
        tasks = [(*cell, r) for cell in cells for r in range(500)]
        for cell, verdicts in pool.imap(mailings, tasks, chunksize=4):
            sides = [v in ("target_better", "target_worse") for v in verdicts]
            found[cell].update({"users": sides[0], "days": sides[-1]})
            found[cell]["both"] += all(sides) and verdicts[0] == verdicts[-1]
        for (sends, moves, users), cell in found.items():
            what = "effects that move from one to the next" if moves else "the same effects in all"
            days = f", {cell['days']} by days, {cell['both']} by both" if sends > 8 else ""
            print(
                f"mailings, {sends}, {what}, {users:,} users: a direction on {cell['users']} of "
                f"500 by users{days}"
            )
    if part == "equal":
        tasks = [(name, r) for name in WORLDS for r in range(1_000)]
        found = {name: Counter() for name in WORLDS}
        for name, verdict in pool.imap(equal, tasks, chunksize=4):
            found[name][verdict] += 1
        for name, cell in found.items():
            print(
                f"equal, {name}: {cell['target_better']} / {cell['target_worse']} / "
                f"{cell['cannot_tell']} / {cell['unreadable']} of 1,000"
            )


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"late", "numbers", "units", "mailings", "equal"}:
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
