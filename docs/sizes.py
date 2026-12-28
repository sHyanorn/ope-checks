"""The rules of D035 and D036 on rewards of different sizes in one log.

python docs/sizes.py PART..., from the root of the checkout

`mixed`    policies that earn the same, in logs that hold small rewards or costs beside large ones
           (D035): logs with `target_better` and with `target_worse`, each against its bound
`refunds`  policies that earn the same, in logs with purchases and refunds of different sizes
           (D036): the same, and on how many of these logs the package before both rules gives
           the direction too. The cells with refunds of 20 times a purchase have no bound
`right`    policies that do not earn the same, in both kinds of logs: the right directions by the
           package before both rules, by this one, and by this one without the rules
`same`     logs of the nine kinds of docs/losses.py by both packages: which verdicts, numbers and
           reasons change, and whether one of the two rules made each change

The package before both rules is a checkout whose folder is in BEFORE. SIZES_SLICE="1/2" takes the
first half of the cells. Users of a log of 2,000 have 1 to 9 rows each, and users of 10,000 one.
Every interval takes 1,000 resamples, and every draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import platform
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Pool
from unittest import mock

import losses
import numpy as np
import unseen
from pitfalls import judged, rare, shop

import ope_checks
from ope_checks import comparison

SEED = int(os.environ.get("SIZES_SEED", 20270114))  # another one for a trial
LOGS, USERS = 2_000, unseen.USERS
COMMON = "actions that all users got often"
RARE = "an action that half of the users got at 5%"
# The rewards of `mixed`: how often a small one, how often a large one and how large, the sigma of
# its size, and what an action costs in the mean, whose it is and whether each row costs the same
COSTS = {
    f"a cost of {whose} that {how}, {what}": (0, 0.05, size, sigma, 0.01, whose, how)
    for whose, what, size, sigma in (
        ("the rare action", "complaints", -1, 0),
        ("the others", "orders", 1, 0),
        ("the others", "orders of different sizes", 1, 0.7),
    )
    for how in ("is fixed", "differs from row to row")
}
MIXED = COSTS | {
    "clicks in 30%, orders of 20 in 1%": (0.3, 0.01, 20, 0, 0, "", ""),
    "clicks in 5%, orders of 20 in 2%": (0.05, 0.02, 20, 0, 0, "", ""),
    "complaints of -1 in 30%, of -20 in 1%": (-0.3, 0.01, -20, 0, 0, "", ""),
}

PRICED = {
    "clicks in 30%, orders of 20 in 1%": MIXED["clicks in 30%, orders of 20 in 1%"],
    "clicks in 5%, orders of 20 in 2%": MIXED["clicks in 5%, orders of 20 in 2%"],
    "orders of 1 in 5%, of 10 in 0.1%": (0.05, 0.001, 10, 0, 0, "", ""),
    "orders of different sizes in 5%": (0, 0.05, 1, 0.7, 0, "", ""),
}


def amounts(rng, n, mean, sigma):
    return mean * np.exp(rng.normal(0, 1, n) * sigma - sigma * sigma / 2)


def mixed_columns(rng, kind, p, users, factor=1):
    """A log in which 15% of the users got an action of their own with the probability `p`, and the
    new policy takes it for all of them. It brings `factor` times as many rewards."""
    small, large, size, sigma, cost, whose, how = (MIXED | PRICED)[kind]
    user = np.repeat(np.arange(users), rng.integers(1, 10, users) if users < 10_000 else 1)
    n = len(user)
    group = rng.choice(3, users, p=(0.5, 0.35, 0.15))[user]
    third = group == 2
    a = np.where(third, np.where(rng.random(n) < p, 2, 3), rng.integers(2, size=n))
    own = a == 2
    pays = own if whose == "the rare action" else ~own
    # what costs more brings as much more, or as much less of a loss
    chance = large + np.where(pays, cost / size, 0)
    chance = np.where(own, factor * chance, chance)
    reward = (rng.random(n) < abs(small) * np.where(own, factor, 1)) * np.sign(small)
    reward = np.where(rng.random(n) < chance, amounts(rng, n, size, sigma), reward)
    each = cost * (rng.uniform(0.5, 1.5, n) if how == "differs from row to row" else 1)
    return {
        "reward": reward - each * pays,
        "time": rng.random(n) * 7 * 86_400,
        "propensity": np.where(third, np.where(own, p, 1 - p), 0.5),
        "target": np.where(third, own, a == group).astype(float),
        "action": a,
        "impression": user,
    }


def refund_columns(rng, where, users, purchases, refunds):
    """A log of one row a user. `purchases` is how often the current and the new policy sell, with
    amounts of a mean of 1 and a sigma of 0.7, and `refunds` how often each has one, its mean and
    its sigma. Those of the new policy can be of two kinds."""
    world = {} if where == COMMON else {"groups": (0.3, 0.2, 0.5), "sender": rare(0.05, 2)}
    columns, _, _ = shop(rng, users=users, rows=1, rate=0.5, **world)
    new, n = columns["target"] > 0, users
    reward = (rng.random(n) < np.where(new, *purchases[::-1])) * amounts(rng, n, 1, 0.7)
    for theirs, own in refunds:
        often, mean, sigma = (np.where(new, x, y) for x, y in zip(own, theirs, strict=True))
        reward -= (rng.random(n) < often) * amounts(rng, n, mean, sigma)
    return columns | {"reward": reward}


def sliced(cells):
    first, step = map(int, os.environ.get("SIZES_SLICE", "1/1").split("/"))
    return dict(list(cells.items())[first - 1 :: step])


def mixed_cells():
    """By name, the arguments of `mixed_columns` and the bound."""
    return sliced(
        {
            f"{kind}, a rare action at {p:.0%}, {users:,} users": (
                (kind, p, users),
                LOGS * (60 if MIXED[kind][3] else 45) // 1_000,
            )
            for kind in MIXED
            for p in (0.02, 0.05)
            for users in USERS
        }
    )


def refund_cells():
    """By name, the arguments of `refund_columns` and the bound, or None."""
    cells, bound, none = {}, LOGS * 60 // 1_000, (0, 1, 1)

    def cell(name, purchases, *refunds, bound=bound, places=(COMMON, RARE)):
        for where in places:
            for users in USERS:
                cells[f"{name}, {where}, {users:,} users"] = (
                    (where, users, purchases, refunds),
                    bound,
                )

    for sigma in (1, 2):
        for often in (0.003, 0.01):
            for mean in (1, 5):
                theirs = (often, mean, sigma)
                cell(
                    f"refunds in {often:.1%} of {mean}, sigma {sigma}",
                    (0.04, 0.04),
                    [theirs] * 2,
                )
        for often, mean in ((0.02, 1), (0.004, 5), (0.001, 20)):
            cell(
                f"half as many purchases more, and refunds in {often:.1%} of {mean} more, sigma "
                f"{sigma}",
                (0.04, 0.06),
                [(0.003, 1, 1)] * 2,
                (none, (often, mean, sigma)),
                bound=None if mean == 20 else bound,
            )
    for share in (0.05, 0.2):
        theirs = (0.04 * share, 1, 0.7)
        cell(
            f"refunds of {share:.0%} of the orders",
            (0.04, 0.04),
            [theirs] * 2,
            places=[COMMON],
        )
    return sliced(cells)


def right_cells():
    """By name, the function that draws the log, its arguments, the right direction, and the least
    share that stays of the directions that no count of large refunds would hold back."""
    cells = {}
    for kind in PRICED:
        for factor, right in ((0.5, "target_worse"), (2, "target_better")):
            for users in USERS:
                name = f"{factor} times the rewards, {kind}, a rare action at 5%, {users:,} users"
                cells[name] = mixed_columns, (kind, 0.05, users, factor), right, 0
    for where in (COMMON, RARE):
        for users in USERS:
            for sigma in (1, 2):
                same = [(0.003, 1, sigma)] * 2
                for factor in (2, 1.5):
                    name = f"{factor} times the purchases, refunds in 0.3%, sigma {sigma}"
                    cells[f"{name}, {where}, {users:,} users"] = (
                        refund_columns,
                        (where, users, (0.03, 0.03 * factor), [same]),
                        "target_better",
                        1 / 3 if factor == 2 and users == USERS[1] else 0,
                    )
            name = f"half the purchases, refunds in 0.3%, sigma 1, {where}, {users:,} users"
            same = [(0.003, 1, 1)] * 2
            cells[name] = (
                refund_columns,
                (where, users, (0.04, 0.02), [same]),
                "target_worse",
                0,
            )
    for share in (0.05, 0.2):
        for users in USERS:
            name = f"1.2 times the purchases, refunds of {share:.0%} of the orders, {users:,} users"
            both = [(0.04 * share, 1, 0.7), (0.048 * share, 1, 0.7)]
            cells[name] = (
                refund_columns,
                (COMMON, users, (0.04, 0.048), [both]),
                "target_better",
                0,
            )
    return sliced(cells)


def equal_log(task):
    part, name, r = task
    draw, cells = (
        (mixed_columns, mixed_cells) if part == "mixed" else (refund_columns, refund_cells)
    )
    rng = np.random.default_rng([SEED, 1, r, *f"{part} {name}".encode()])
    columns = draw(rng, *cells()[name][0])
    result = judged(columns, r)
    ask = part == "refunds" and result.verdict in losses.TURNED
    also = ask and before(columns, r).verdict == result.verdict
    return name, result.verdict, unseen.undone(result), also


def before(columns, r, minutes="impressions", **arguments):
    return OLD.compare_policies(
        OLD.Log(**columns), minutes=minutes, n_replicates=1_000, seed=r, **arguments
    )


def right_log(task):
    name, r = task
    draw, arguments, right, _ = right_cells()[name]
    rng = np.random.default_rng([SEED, 2, r, *name.encode()])
    columns = draw(rng, *arguments)
    with mock.patch.multiple(comparison, APART=np.inf, MORE=0):
        neither = judged(columns, r)
    return name, *(x.verdict == right for x in (before(columns, r), judged(columns, r), neither))


def same_log(r):
    """The kind of a log, whether the packages agree on it, and which rule had a part in it."""
    kind, columns, arguments = losses.any_log(r, part=6)
    new, old = judged(columns, r, **arguments), before(columns, r, **arguments)
    alike = [repr(vars(x) | {"reason": ""}) for x in (new, old)]
    with mock.patch.multiple(comparison, APART=np.inf, MORE=1e300):
        neither = judged(columns, r, **arguments)
    without = repr(vars(neither) | {"reason": ""})
    return (
        kind,
        alike[0] == alike[1],
        without == alike[1],
        f"{old.verdict} to {new.verdict}",
    )


def run(part, pool):
    met = []

    def against(value, bound):
        if bound is None:
            return f"{value}"
        met.append(value <= bound)
        return f"{value} {'met' if met[-1] else 'NOT MET'} (at most {bound})"

    if part == "same":
        found = list(pool.imap_unordered(same_log, range(9_000), chunksize=8))
        changes = Counter((kind, change) for kind, same, _, change in found if not same)
        print(
            f"same: {len(found):,} logs, {sum(not same for _, same, *_ in found)} with another "
            f"result: {dict(sorted(changes.items()))}"
        )
        odd = sum(not explained for *_, explained, _ in found)
        print(f"same: without the two rules {against(odd, 0)} have another result")
    elif part == "right":
        cells, count = right_cells(), {}
        tasks = [(name, r) for name in cells for r in range(1_000)]
        for name, *right in pool.imap_unordered(right_log, tasks, chunksize=8):
            count[name] = count.get(name, np.zeros(3, int)) + right
        for name in cells:
            old, new, neither = count[name]
            text, least = f"{new}", cells[name][-1]
            if least:
                met.append(new >= least * neither)
                text += f" {'met' if met[-1] else 'NOT MET'} (at least {least:.0%} of {neither})"
            print(
                f"right, {name}: {text} right directions, {old} before the two rules, and "
                f"{neither} with neither the breaks nor the 20 equal rewards, in 1,000 logs"
            )
    else:
        cells = mixed_cells() if part == "mixed" else refund_cells()
        now, without, too = Counter(), Counter(), Counter()
        tasks = [(part, name, r) for name in cells for r in range(LOGS)]
        for name, verdict, undone, also in pool.imap_unordered(equal_log, tasks, chunksize=8):
            now[name, verdict] += 1
            without[name, undone] += 1
            too[name, verdict] += also
        for name, (_, bound) in cells.items():
            shown = [
                f"{side} {against(now[name, side], bound)}, "
                + f"{too[name, side]} of them before the two rules too, " * (part == "refunds")
                + f"{without[name, side]} without the rule of D031"
                for side in losses.TURNED
            ]
            print(f"{part}, {name}: {'; '.join(shown)}; unreadable {now[name, 'unreadable']}")
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"mixed", "refunds", "right", "same"}:
        sys.exit(__doc__)
    folders = {"ope_checks": os.path.dirname(ope_checks.__file__)}
    if {"refunds", "right", "same"} & {*sys.argv[1:]}:
        folders["BEFORE"] = os.environ["BEFORE"]
        OLD = losses.package(os.path.abspath(os.environ["BEFORE"]))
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
    for part in sys.argv[1:]:
        began = time.perf_counter()
        with Pool() as pool:
            run(part, pool)
        print(f"{part}: {time.perf_counter() - began:,.0f} seconds\n", flush=True)
