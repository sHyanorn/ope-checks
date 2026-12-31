"""What a verdict is worth on a policy that was picked from the log that judges it.

python docs/picked.py PART..., from the root of the checkout

`made`     the new policy shows each group of users the action with the most clicks a row in the
           log. It is judged on that log, or picked from half of the users and judged on the others
`weeks`    it is picked from the first week of a log and judged on the second, with the same users
           in both, who draw an action for every row or keep the one they got first
`ready`    ten policies that were there before the log, each with an action for every group. The
           one that earns most in the log is judged on it

All actions earn the same, so that every direction is wrong. Each user has 4 rows in the mean within
two weeks, 5% of the rows have a click, and each of four actions is drawn as often. In `weeks` the
users differ in how much they click, and by action too. Of 1,000 logs those with `target_better` and
those with `target_worse` are counted by users, and by users and hours both, and the gain is what
the new policy seems to earn over the current one, in the median. Every interval takes 1,000
resamples, and every draw comes from a fixed seed.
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
from pitfalls import judged

import ope_checks

SEED = int(os.environ.get("PICKED_SEED", 20270119))  # another one for a trial
ACTIONS, DAYS, LOGS = 4, 14, 1_000
SIDES = ("target_better", "target_worse")
USERS = (5_000, 20_000)
CELLS = {
    "made": [
        (what, groups, looks)
        for groups in (10, 1)
        for what in ("the same log", "the other half of the users")
        for looks in (1, 5)
    ],
    "weeks": [(what, 10, 1) for what in ("an action for every row", "an action that stays")],
    "ready": [("the best of ten", 10, looks) for looks in (1, 10)],
}


def drawn(rng, users, groups, apart=False, kept=False):
    """The columns of a log without `target`, and the group of each row."""
    user = np.repeat(np.arange(users), 1 + rng.poisson(3, users))
    n = len(user)
    action = rng.integers(ACTIONS, size=users)[user] if kept else rng.integers(ACTIONS, size=n)
    chance = np.full(n, 0.05)
    if apart:  # the spreads of docs/pitfalls.py for its users and their tastes
        own = rng.normal(size=users)[user] + rng.normal(0, 0.5, (users, ACTIONS))[user, action]
        chance = 1 / (1 + 19 * np.exp(-own))
    columns = {
        "reward": (rng.random(n) < chance).astype(float),
        "time": rng.random(n) * DAYS * 86_400,
        "propensity": np.full(n, 1 / ACTIONS),
        "action": action,
        "impression": user,
    }
    return columns, rng.integers(groups, size=users)[user]


def clicked(columns, group, groups):
    """The clicks a row of each action in each group."""
    cell = group * ACTIONS + columns["action"]
    rows, clicks = (np.bincount(cell, x, groups * ACTIONS) for x in (None, columns["reward"]))
    return (clicks / np.maximum(rows, 1)).reshape(groups, ACTIONS)


def read(task):
    """For each cell of the part with this many groups, the verdicts and the gain."""
    part, users, groups, r = task
    rng = np.random.default_rng([SEED, users, groups, r, *part.encode()])
    cells = [cell for cell in CELLS[part] if cell[1] == groups]
    found = []
    for what in dict.fromkeys(cell[0] for cell in cells):
        columns, group = drawn(rng, users, groups, part == "weeks", what.endswith("stays"))
        judge = np.ones(len(group), bool)
        if part == "ready":
            policies = rng.integers(ACTIONS, size=(10, groups))
            earned = [columns["reward"][p[group] == columns["action"]].sum() for p in policies]
            policy = policies[np.argmax(earned)]
        else:
            if what == "the other half of the users":
                judge = columns["impression"] >= users // 2
            elif part == "weeks":
                judge = columns["time"] >= DAYS / 2 * 86_400
            pick = ~judge if not judge.all() else judge
            rates = clicked({x: y[pick] for x, y in columns.items()}, group[pick], groups)
            policy = rates.argmax(axis=1)
        columns["target"] = (policy[group] == columns["action"]).astype(float)
        columns = {x: y[judge] for x, y in columns.items()}
        for cell in (cell for cell in cells if cell[0] == what):
            alone, hours = (judged(columns, r, m, looks=cell[2]) for m in ("impressions", 60))
            both = alone.verdict if alone.verdict == hours.verdict else ""
            gain = alone.ips.difference / alone.ips.current
            found.append(((part, *cell, users), alone.verdict, both, gain))
    return found


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {*CELLS}:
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
        began, counts, gains = time.perf_counter(), Counter(), {}
        kinds = dict.fromkeys(cell[1] for cell in CELLS[part])
        tasks = [(part, n, groups, r) for groups in kinds for n in USERS for r in range(LOGS)]
        with Pool() as pool:
            for found in pool.imap(read, tasks, chunksize=2):
                for cell, alone, both, gain in found:
                    counts.update([(cell, "users", alone), (cell, "both", both)])
                    gains.setdefault(cell, []).append(gain)
        for cell, gained in gains.items():
            _, what, groups, looks, users = cell
            shown = (
                " / ".join(str(counts[cell, unit, side]) for side in SIDES)
                for unit in ("users", "both")
            )
            print(
                f"{part}, {what}, groups={groups}, {users:,} users, looks={looks}: "
                f"{' by users, '.join(shown)} by both; gain {np.median(gained):+.1%}"
            )
        print(f"{part}: {time.perf_counter() - began:,.0f} seconds\n", flush=True)
