"""Rewarded rows that a join wrote more than once, in logs with many rewards (D049).

python docs/joined.py PART..., from the root of the checkout

`joined`  logs of two messages, each sent to half of the rows, where a join repeated the rewarded
          rows: by share of rewarded rows before the join, by lines and by times, the verdicts by
          users and how often `reason` names the copies. The new policy always sends the first
          message, which brings 20% fewer rewards than the second, so `target_better` is wrong. Its
          rewarded rows are there 1 to 5 times, and those of the second message once (`one`) or as
          often (`both`); or 1 in 10 of all rewarded rows is there twice (`few`). Cells with a limit
          are those of `one` and `both` with times to seconds and minutes
`right`   logs without a copy, by kind, share of rewarded rows and times: how often the rule on
          copies names some, and how often it asks for the action

The logs of `joined` have 600 or 3,000 users with 5 rows each in a week, and those of `right` 200 to
3,000 users. Each user has a chance of a reward of their own, from a beta distribution whose two
parameters add up to 2. The kinds of `right`:

- apart: 1 to 9 rows a user at any time of a week, each one of 2 or 10 actions.
- together: 1 to 5 visits a user in a week, in each of which 4 of 10 actions are shown at one time.
- many a day: 20 to 40 rows a user between 8 and 22 o'clock of one day, of 2 or 10 actions.
- all or none: the visits of `together`, where each of the 4 rows has one of 2 actions and all rows
  of a visit are rewarded or none is.
- no action: as together, in a log that does not give the action, with a new policy that shows half
  of the actions.
- clickers: as apart, but 1 user in 20 gets ten times as many rows and has a reward in each.

Every interval takes 1,000 resamples, and every draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import itertools
import platform
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Pool

import numpy as np
from pitfalls import judged

import ope_checks
from ope_checks import Log
from ope_checks.intervals import COPIED, _ids, twice

SEED = int(os.environ.get("JOINED_SEED", 20270123))  # another one for a trial
DAY = 86_400
CUTS = {"seconds": 1, "minutes": 60, "hours": 3_600}
SHARES = (0.03, 0.08, 0.12, 0.16, 0.19, 0.3, 0.5)  # of `joined`
KINDS = ("apart", "together", "many a day", "all or none", "no action", "clickers")


def joined(task):
    """The verdict on a log after the join, and whether `reason` names the copies."""
    share, lines, cut, users, r = task
    rng = np.random.default_rng(
        [SEED, 1, round(1_000 * share), *f"{lines} {cut}".encode(), users, r]
    )
    user, first = np.arange(users).repeat(5), rng.random(5 * users) < 0.5
    chance = rng.beta(2 * share, 2 - 2 * share, users)[user] * np.where(first, 8 / 9, 10 / 9)
    reward = rng.random(len(user)) < chance
    more = reward * (first if lines == "one" else 1) * rng.integers(0, 5, len(user))
    if lines == "few":
        more = reward * (rng.random(len(user)) < 0.1)
    rows = np.arange(len(user)).repeat(1 + more)
    when = rng.random(len(user)) * 7 * DAY // CUTS[cut] * CUTS[cut]
    columns = {
        "reward": reward,
        "time": when,
        "propensity": np.full(len(user), 0.5),
        "target": first,
        "action": first,
        "impression": user,
    }
    got = judged({name: x[rows] for name, x in columns.items()}, r)
    return task[:-1], got.verdict, COPIED in got.reason


def right(task):
    """What the rule on copies says of a log without one: True, False, or None for the action."""
    kind, share, cut, r = task
    rng = np.random.default_rng([SEED, 2, round(100 * share), *f"{kind} {cut}".encode(), r])
    users, actions = int(rng.integers(200, 3_001)), int(rng.choice([2, 10]))
    chance = rng.beta(2 * share, 2 - 2 * share, users)
    visits, shown = rng.integers(1, 6, users), 4
    if kind in ("apart", "many a day", "clickers"):
        low, high = (20, 41) if kind == "many a day" else (1, 10)
        visits, shown = rng.integers(low, high, users), 1
    if kind == "clickers":
        always = rng.random(users) < 0.05
        visits, chance = np.where(always, 10, 1) * visits, np.where(always, 1, chance)
    visit = np.arange(visits.sum()).repeat(shown)
    of = np.arange(users).repeat(visits)
    when = rng.random(len(of)) * 7 * DAY
    if kind == "many a day":
        when = (8 + 14 * rng.random(len(of))) * 3_600
    user, n = of[visit], len(visit)
    if kind in ("together", "no action"):
        actions = 10
        action = (rng.integers(actions, size=len(of))[visit] + np.arange(n)) % actions
    else:
        actions = 2 if kind == "all or none" else actions
        action = rng.integers(actions, size=n)
    target = rng.dirichlet(np.ones(actions))[action]
    if kind == "no action":  # so that items shown at one time look alike
        target = np.where(action < 5, 0.2, 0)
    luck = rng.random(len(of))[visit] if kind == "all or none" else rng.random(n)
    log = Log(
        reward=luck < chance[user],
        time=when[visit] // CUTS[cut] * CUTS[cut],
        propensity=np.full(n, 1 / actions),
        target=target,
        action=None if kind == "no action" else action,
        impression=user,
    )
    said = twice("log", log, _ids("impression", log), _ids("action", log))
    return task[:-1], "action" if said is None else "copies" if said else "nothing"


def run(part, pool):
    met = []

    def against(value, bound, fine):
        met.append(fine)
        return f"{value} {'met' if fine else 'NOT MET'} ({bound})"

    if part == "joined":
        cells = list(itertools.product(SHARES, ("one", "both", "few"), CUTS, (600, 3_000)))
        found = {cell: Counter() for cell in cells}
        tasks = [(*cell, r) for cell in cells for r in range(200)]
        for cell, verdict, named in pool.imap_unordered(joined, tasks, chunksize=4):
            found[cell].update({verdict: 1, "named": named})
        for cell in cells:
            (share, lines, cut, users), x = cell, found[cell]
            better, named = x["target_better"], x["named"]
            if lines != "few" and cut != "hours":
                better = against(better, "at most 1", better <= 1)
                named = against(named, "at least 198", named >= 198)
            print(
                f"joined, {share:.0%} rewarded, lines of {lines}, times to {cut}, {users:,} users: "
                f"better {better}, worse {x['target_worse']}, cannot_tell "
                f"{x['cannot_tell']}, unreadable {x['unreadable']}, named {named} of 200"
            )
    else:
        cells = list(itertools.product(KINDS, (0.1, 0.2, 0.3, 0.5), CUTS))
        found = {cell: Counter() for cell in cells}
        tasks = [(*cell, r) for cell in cells for r in range(3_000)]
        for cell, said in pool.imap_unordered(right, tasks, chunksize=32):
            found[cell][said] += 1
        for cell in cells:
            (kind, share, cut), x = cell, found[cell]
            named = against(x["copies"], "at most 3", x["copies"] <= 3)
            print(
                f"right, {kind}, {share:.0%} rewarded, times to {cut}: copies named on {named}, "
                f"the action asked for on {x['action']} of 3,000"
            )
    print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"joined", "right"}:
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
