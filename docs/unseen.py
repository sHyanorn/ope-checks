"""The rule of D031 on policies that prefer actions which the log shows rarely.

python docs/unseen.py PART..., from the root of the checkout

`rare`     policies that earn the same, where one of them prefers an action that 5% to 50% of the
           users got with a probability of 1% to 10%: logs with `target_better` and with
           `target_worse`, each against its bound
`kept`     policies that do not earn the same, in logs with 6 actions and probabilities at random:
           the right directions with the rule and without it, against the share that has to stay
`own`      the same where every row has probabilities of its own, without a bound

The logs are those of `shop` in docs/pitfalls.py. The rule only turns a direction into
`cannot_tell`, and `reason` then starts with `HIDDEN`, so one run of a log shows both. Every
interval takes 1,000 resamples, and every draw comes from a fixed seed. The part `rule` of
docs/compare.py tells which verdicts of D021 change. With UNSEEN_SLICE=1/3 `rare` runs the first of
every three cells, with 2/3 the second, so that a run of hours can be cut. The logs stay the same.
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
from pitfalls import judged, rare, shop

import ope_checks

SEED = int(os.environ.get("UNSEEN_SEED", 20270110))  # another one for a trial
HIDDEN = "the log may hide"
USERS = (2_000, 10_000)
GROUPS = (0.3, 0.25, 0.2, 0.15, 0.1)  # of the parts `kept` and `own`
VALUE = 0.05  # what the current policy earns a row there, for a user in the middle


def undone(result):
    """The verdict without the rule."""
    if not result.reason.startswith(HIDDEN):
        return result.verdict
    return "target_better" if result.ips.low > 0 else "target_worse"


def rare_cells():
    """The name, the arguments of `shop` and the bound, of 1,000 logs, by cell."""
    cells = {}

    def cell(name, p, share, rate, bound=45, whose="new", lift=1, **more):
        # the action that is rare for the last group: 2 is the new policy's, 0 the other's
        world = {
            "groups": (0.6 * (1 - share), 0.4 * (1 - share), share),
            "sender": rare(p, 2 if whose == "new" else 0),
            "rate": np.array([[rate], [rate], [rate * lift]]),
        } | more
        if whose == "other":
            world["current"] = (0, 0, 0)
        for users in USERS:
            text = f"{name}{p:.0%} for {share:.0%} of the users, a reward in {rate:.0%}"
            cells[f"{text}, {users:,} users"] = world | {"users": users}, bound

    for p in (0.01, 0.02, 0.05, 0.1):
        for share in (0.05, 0.15, 0.5):
            for rate in (0.02, 0.05, 0.1):
                cell("clicks, ", p, share, rate)
    for p in (0.01, 0.02):
        cell("the other policy's action, ", p, 0.15, 0.05, whose="other")
        cell("4 times the rewards there, ", p, 0.15, 0.02, lift=4)
        cell("8 times the rewards there, ", p, 0.15, 0.02, lift=8)
        cell("amounts, sigma 1, ", p, 0.15, 0.05, bound=60, size=1.0)
    cell("a cost for each action, ", 0.02, 0.15, 0.05, cost=0.02)
    first, step = map(int, os.environ.get("UNSEEN_SLICE", "1/1").split("/"))
    return dict(list(cells.items())[first - 1 :: step])


def rare_log(task):
    name, r = task
    world, _ = rare_cells()[name]
    rng = np.random.default_rng([SEED, 1, r, *name.encode()])
    columns, arguments, _ = shop(rng, **world)
    result = judged(columns, r, **arguments)
    return name, result.verdict, undone(result)


def rates(p, factor):
    """The chances of a reward by action where the new policy's one earns `factor` times what the
    current policy earns, which picks it with the probability p."""
    sure = factor * VALUE
    return sure, (VALUE - p * sure) / (1 - p)


def kept_log(task):
    factor, users, r = task
    rng = np.random.default_rng([SEED, 2, users, r, round(100 * factor)])
    if factor > 1:  # the new policy is better, and its action is rare for some
        world = {"groups": (0.51, 0.34, 0.15), "sender": rare(0.02, 2)}
        lift = np.where(np.arange(3) == np.array([[1], [2], [2]]), factor, 1)
        world["rate"] = VALUE * lift
    else:
        chances, best = rng.dirichlet(np.full(6, 2.0), len(GROUPS)), rng.integers(6, size=5)
        world = {"groups": GROUPS, "sender": chances, "best": tuple(best)}
        rate = np.empty((5, 6))
        for g, a in enumerate(best):
            sure, rate[g] = rates(chances[g, a], factor)
            rate[g, a] = sure
        world["rate"] = rate
    columns, _, _ = shop(rng, users=users, **world)
    result = judged(columns, r)
    return (factor, users), result.verdict, undone(result)


def own_log(task):
    """Six actions with probabilities that a model gives for each row, and a new policy that takes
    one of them in each row for sure."""
    factor, users, r = task
    rng = np.random.default_rng([SEED, 3, users, r, round(100 * factor)])
    user = np.repeat(np.arange(users), rng.integers(1, 10, users))
    n = len(user)
    score = np.exp(rng.normal(size=(n, 6)))
    chances = score / score.sum(axis=1, keepdims=True)
    a = (rng.random(n)[:, None] > chances.cumsum(axis=1)[:, :-1]).sum(axis=1)
    best, at = rng.integers(6, size=n), np.arange(n)
    sure, rest = rates(chances[at, best], factor)
    chance = np.where(a == best, sure, np.minimum(rest, 0.99))
    logit = np.log(chance / (1 - chance)) + rng.normal(size=users)[user]
    columns = {
        "reward": (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(float),
        "time": rng.random(n) * 7 * 86_400,
        "propensity": chances[at, a],
        "target": (a == best).astype(float),
        "action": a,
        "impression": user,
    }
    result = judged(columns, r)
    return (factor, users), result.verdict, undone(result)


def sizes(part):
    """The factors, the users and the logs of the parts `kept` and `own`."""
    logs = [(f, n, 1_000) for f in (0.5, 0.8) for n in USERS]
    if part == "kept":
        return [*logs, (1.5, 10_000, 1_000)]
    return [*logs, (0.5, 50_000, 200), (0.8, 50_000, 200)]


def run(part, pool):
    met = []

    def against(value, bound, fine):
        met.append(fine)
        return f"{value} {'met' if fine else 'NOT MET'} ({bound})"

    if part == "rare":
        cells = rare_cells()
        found = {name: Counter() for name in cells}
        before = {name: Counter() for name in cells}
        tasks = [(name, r) for name in cells for r in range(1_000)]
        for name, verdict, without in pool.imap(rare_log, tasks, chunksize=8):
            found[name][verdict] += 1
            before[name][without] += 1
        for name, (_, bound) in cells.items():
            shown = []
            for side in ("target_better", "target_worse"):
                k = found[name][side]
                text = against(k, f"at most {bound}", k <= bound)
                shown.append(f"{side} {text}, {before[name][side]} without the rule")
            print(f"rare, {name}: {'; '.join(shown)}; unreadable {found[name]['unreadable']}")
    else:
        logs = sizes(part)
        tasks = [(f, n, r) for f, n, m in logs for r in range(m)]
        right, without = Counter(), Counter()
        for cell, verdict, old in pool.imap(
            kept_log if part == "kept" else own_log, tasks, chunksize=4
        ):
            side = "target_better" if cell[0] > 1 else "target_worse"
            right[cell] += verdict == side
            without[cell] += old == side
        for factor, users, m in logs:
            k, n = right[factor, users], without[factor, users]
            text = f"{k} of {n} right directions stay"
            if part == "kept":
                least = {0.5: 0.95, 0.8: 0.75, 1.5: 1}[factor]
                text = against(text, f"at least {least:.0%}", k >= least * n)
            what = "its actions, rare for some, bring" if factor > 1 else "it earns"
            print(
                f"{part}, the new policy: {what} {factor} times as much, {users:,} users: {text}, "
                f"in {m:,} logs"
            )
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"rare", "kept", "own"}:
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
