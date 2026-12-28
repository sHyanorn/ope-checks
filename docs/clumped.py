"""The rule of D034: users who keep an action, and rewards that few of the users bring.

python docs/clumped.py PART..., from the root of the checkout

`equal`    policies that earn the same: logs with `target_better` and with `target_worse`, each
           against its bound. CLUMPED_SLICE="1/3" takes the first of three parts of the cells, and
           CLUMPED_KINDS="amounts purchases" those whose rewards start with one of these words
`right`    policies that do not earn the same: the right directions with the rule and without it,
           without a bound
`single`   logs of the nine kinds of docs/losses.py with one row a user, by this package and by an
           earlier checkout of it, whose folder is in BEFORE: nothing but words of `reason` may
           change

Every user keeps one action. A share of the users brings the rewards, each on all of the own rows
or on some of them, and the others bring clicks or nothing. The logs are those of `shop` in
docs/pitfalls.py. Every interval takes 1,000 resamples, and every draw comes from a fixed seed.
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
import unseen
from pitfalls import judged, rare, shop

import ope_checks

SEED = int(os.environ.get("CLUMPED_SEED", 20270113))  # another one for a trial
LOGS, USERS = 2_000, unseen.USERS
# How often the other users click, the share of the users who bring the rewards, on how many of
# their rows, the reward, and the sigma of its size
KINDS = {
    "clicks of 5% of the users in every row": (0, 0.05, 1, 1, 0),
    "clicks of 20% in 30% of their rows": (0, 0.2, 0.3, 1, 0),
    "clicks in 5%, complaints of 5% in every row": (0.05, 0.05, 1, -1, 0),
    "clicks in 5%, complaints of 20% in 30% of their rows": (0.05, 0.2, 0.3, -1, 0),
    "clicks in 30%, complaints of -5 of 5% in every row": (0.3, 0.05, 1, -5, 0),
    "amounts of 5% in every row": (0, 0.05, 1, 1, 1),
    "purchases in 5%, refunds of 5% in half of their rows": (0.05, 0.05, 0.5, -1, 1),
}
RARE = (("new", 0.05, 0.5), ("new", 0.02, 0.5), ("new", 0.05, 0.15), ("other", 0.05, 0.5))


def clumped(rng, whose, p, share, kind, users, factor=1):
    """The columns of a log and the arguments of its comparison. With the action of the new policy
    `factor` times as many users bring the rewards."""
    clicks, few, often, value, sigma = KINDS[kind]
    columns, arguments, _ = shop(
        rng,
        users=users,
        rows=19,
        groups=(0.6 * (1 - share), 0.4 * (1 - share), share),
        sender=rare(p, 2 if whose == "new" else 0),
        current=None if whose == "new" else (0, 0, 0),
        rate=clicks or 0.5,
        kept=True,
    )
    n = len(columns["reward"])
    few = few * np.where(columns["target"] > 0, factor, 1)
    brings = (rng.random(users)[columns["impression"]] < few) & (rng.random(n) < often)
    columns["reward"] = np.where(brings, value, columns["reward"] * (clicks > 0))
    if sigma:
        columns["reward"] = columns["reward"] * np.exp(rng.normal(0, sigma, n))
    return columns, arguments


def named(whose, p, share, kind, users):
    return f"the {whose} policy's action, {p:.0%} for {share:.0%}, {kind}, {users:,} users"


def equal_cells():
    words = tuple(os.environ.get("CLUMPED_KINDS", "").split()) or ("",)
    kinds = [kind for kind in KINDS if kind.startswith(words)]
    cells = [(*x, kind, users) for x in RARE for kind in kinds for users in USERS]
    first, step = map(int, os.environ.get("CLUMPED_SLICE", "1/1").split("/"))
    return cells[first - 1 :: step]


def right_cells():
    kinds = [kind for kind, (*_, sigma) in KINDS.items() if not sigma][:3]
    return [
        (*x, kind, users, factor)
        for x in (RARE[0], RARE[2])
        for kind in kinds
        for factor in (0.5, 0.8)
        for users in USERS
    ]


def clumped_log(task):
    part, cell, r = task
    rng = np.random.default_rng([SEED, 1, r, *repr((part, cell)).encode()])
    columns, arguments = clumped(rng, *cell)
    result = judged(columns, r, **arguments)
    return cell, result.verdict, unseen.undone(result)


def single(r):
    """A log with one row a user: whether it has a direction, whether the rule holds one back, and
    whether both packages say the same."""
    rng = np.random.default_rng([SEED, 2, r])
    users = round(np.exp(rng.uniform(np.log(300), np.log(20_000))))
    _, columns, arguments = losses.any_log(r, part=5, users=users, rows=1)
    new = judged(columns, r, **arguments)
    old = OLD.compare_policies(
        OLD.Log(**columns), **{"minutes": "impressions"} | arguments, n_replicates=1_000, seed=r
    )
    hidden = [x.reason.startswith(unseen.HIDDEN) for x in (new, old)]
    said = [
        (x.verdict, x.ips, x.snips, x.blocks, hidden or x.reason)
        for x, hidden in zip((new, old), hidden, strict=True)
    ]
    return new.verdict in losses.TURNED, hidden[0], repr(said[0]) == repr(said[1])


def run(part, pool):
    met = []

    def against(value, bound):
        met.append(value <= bound)
        return f"{value} {'met' if met[-1] else 'NOT MET'} (at most {bound})"

    if part == "single":
        n = 9_000
        given, hidden, same = sum(map(np.array, pool.imap_unordered(single, range(n), 8)))
        print(
            f"single: {n:,} logs, {given} with a direction and {hidden} held back by the rule: "
            f"{against(n - same, 0)} differ"
        )
    else:
        cells, logs = (equal_cells(), LOGS) if part == "equal" else (right_cells(), 1_000)
        now, without = Counter(), Counter()
        tasks = [(part, cell, r) for cell in cells for r in range(logs)]
        for cell, verdict, old in pool.imap_unordered(clumped_log, tasks, chunksize=8):
            now[cell, verdict] += 1
            without[cell, old] += 1
        for cell in cells:
            name, value = named(*cell[:5]), KINDS[cell[3]][3]
            if part == "right":
                side = "target_worse" if value > 0 else "target_better"
                print(
                    f"right, {name}, {cell[5]} times as many: {now[cell, side]} of "
                    f"{without[cell, side]} right directions stay, in {logs:,} logs"
                )
                continue
            bound = logs * (60 if KINDS[cell[3]][4] else 45) // 1_000
            shown = [
                f"{side} {against(now[cell, side], bound)}, {without[cell, side]} without the rule"
                for side in losses.TURNED
            ]
            print(f"equal, {name}: {'; '.join(shown)}; unreadable {now[cell, 'unreadable']}")
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"equal", "right", "single"}:
        sys.exit(__doc__)
    folders = {"ope_checks": os.path.dirname(ope_checks.__file__)}
    if "single" in sys.argv:
        folders["BEFORE"] = os.environ["BEFORE"]
        OLD = losses.package(os.path.abspath(os.environ["BEFORE"]))
    commits = [
        f"{name} of commit "
        + subprocess.run(
            ["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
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
