"""The rule of D033 on rewards below the most common one, such as complaints and refunds.

python docs/losses.py PART..., from the root of the checkout

`mirror`   logs of many kinds, each judged once more with the sign of every reward and cost turned:
           the direction turns, the numbers change their sign and nothing else changes
`mixed`    policies that earn the same, with rewards above and below 0, where one of them prefers an
           action that 5% to 50% of the users got with a probability of 1% to 5%: logs with
           `target_better` and with `target_worse`, each against its bound
`each`     policies that earn the same, each with an action of its own that is rare, at 2%, for 15%
           of the users: directions with the rule and without it, without a bound
`price`    policies that do not earn the same, with rewards above and below 0: the right directions
           with the rule and without it, without a bound
`before`   the logs of docs/unseen.py and of the part `rule` of docs/compare.py, by this package and
           by an earlier checkout of it, whose folder is in BEFORE: how many have another result, by
           where their rewards lie, and which. It needs PUSH_LAB, as docs/compare.py does.
           LOGS="rare kept own rewards" takes some of the parts of the two

The logs are those of `shop` in docs/pitfalls.py. Every interval takes 1,000 resamples, and every
draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import importlib
import platform
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Pool
from unittest import mock

import numpy as np
import pitfalls
import unseen
from pitfalls import judged, rare, shop

import ope_checks
from ope_checks import comparison

SEED = int(os.environ.get("LOSSES_SEED", 20270112))  # another one for a trial
TURNED = {"target_better": "target_worse", "target_worse": "target_better"}
KINDS = (
    "clicks",
    "amounts",
    "complaints",
    "clicks and complaints",
    "purchases and refunds",
    "a click in nearly every row",
    "ratings from -2 to 2",
    "an amount in every row",
    "a profit in every row",
)
MIRRORED = 27_000
USERS = unseen.USERS
UNSEEN = ("rare", "kept", "own")
RULED = ("verdict", "segments", "factors", "rewards", "faults", "blocks", "units")
CHANGED, DRAWN = [], []  # of the part `before`


def any_log(r, part=1, **more):
    """A log of one of `KINDS` and the arguments of its comparison, short ones included."""
    rng = np.random.default_rng([SEED, part, r])
    kind = KINDS[r % len(KINDS)]
    world = {
        "users": round(np.exp(rng.uniform(np.log(30), np.log(3_000)))),
        "sender": rare(rng.choice([0.01, 0.02, 0.05, 0.2]), rng.choice([0, 2])),
        "rate": 0.97 if kind == KINDS[5] else rng.choice([0.02, 0.05, 0.1, 0.3]),
        "effect": rng.choice([-0.8, -0.4, 0, 0, 0.4, 0.8]),
        "kept": rng.random() < 0.2,
        "size": 1.0 if kind in (KINDS[1], KINDS[4]) else 0.0,
        "loss": 0.03 if kind in KINDS[3:5] else 0.0,
    } | more
    columns, arguments, _ = shop(rng, **world)
    a, n = columns["action"], len(columns["action"])
    if kind == "complaints":
        columns["reward"] = -columns["reward"]
    elif kind == KINDS[6]:
        columns["reward"] = rng.binomial(4, 0.4 + 0.2 * columns["reward"]) - 2.0
    elif kind == KINDS[7]:
        columns["reward"] = np.exp(rng.normal(columns["reward"], 1))
    elif kind == KINDS[8]:
        columns["reward"] = rng.normal(columns["reward"], 1)
    if rng.random() < 0.3:
        arguments["current"] = np.array([0.2, 0.5, 0.3])[a]
    if rng.random() < 0.3:
        arguments["segment"] = columns["impression"] % 3
    # beside a cost the most common reward stays 0, since one below 0 is a fault of its own
    if kind in KINDS[:5] and world["rate"] < 0.3 and rng.random() < 0.3:
        arguments["cost"] = rng.random(n) * 0.05
    arguments["minutes"] = "impressions" if rng.random() < 0.6 else 60
    return kind, columns, arguments


def mirrored(r):
    kind, columns, arguments = any_log(r)
    one = judged(columns, r, **arguments)
    turned = arguments | ({"cost": -arguments["cost"]} if "cost" in arguments else {})
    with mock.patch.object(comparison, "_first"):  # which refuses a cost below 0
        other = judged(columns | {"reward": -columns["reward"]}, r, **turned)
    same = other.verdict == TURNED.get(one.verdict, one.verdict) and other.blocks == one.blocks
    for x, y in ((one.ips, other.ips), (one.snips, other.snips)):
        turned = [-y.target, -y.current, -y.difference, -y.high, -y.low]
        same &= np.allclose(list(vars(x).values()), turned, rtol=1e-9, atol=1e-12, equal_nan=True)
    # the most common reward is then another one: a value and its negative come as often
    values, counts = np.unique(columns["reward"], return_counts=True)
    most = np.sort(np.abs(values[counts == counts.max()]))[:2]
    tied = len(most) == 2 and most[0] == most[1]
    hidden = one.reason.startswith(unseen.HIDDEN)
    return kind, [x for x in arguments if x != "minutes"], one.verdict, hidden, same, tied


def mixed_cells():
    """The name, the arguments of `shop` and the bound, of 1,000 logs, by cell."""
    cells = {}

    def cell(name, p, share, rate, loss, bound=45, whose="new", **more):
        world = {
            "groups": (0.6 * (1 - share), 0.4 * (1 - share), share),
            "sender": rare(p, 2 if whose == "new" else 0),
            "rate": rate,
            "loss": loss,
        } | more
        if whose == "other":
            world["current"] = (0, 0, 0)
        for users in USERS:
            text = f"{name}{p:.0%} for {share:.0%} of the users, {rate:.0%} above and {loss:.0%}"
            cells[f"{text} below, {users:,} users"] = world | {"users": users}, bound

    for p in (0.01, 0.02, 0.05):
        for share in (0.05, 0.15, 0.5):
            cell("clicks and complaints, ", p, share, 0.05, 0.01)
        cell("clicks and complaints, ", p, 0.15, 0.02, 0.02)
        cell("the other policy's action, ", p, 0.15, 0.05, 0.01, whose="other")
        cell("purchases and refunds, ", p, 0.15, 0.05, 0.02, bound=60, size=1.0)
    return cells


def mixed_log(task):
    name, r = task
    world, _ = mixed_cells()[name]
    rng = np.random.default_rng([SEED, 2, r, *name.encode()])
    columns, arguments, _ = shop(rng, **world)
    result = judged(columns, r, **arguments)
    return name, result.verdict, unseen.undone(result)


def each_cells():
    """As `mixed_cells`, with whether the sign of the rewards is turned in place of a bound."""
    cells = {}
    for text, rate, loss, turned in (
        ("clicks in 2%", 0.02, 0, False),
        ("clicks in 5%", 0.05, 0, False),
        ("complaints in 2%", 0.02, 0, True),
        ("complaints in 5%", 0.05, 0, True),
        ("clicks in 2% and complaints in 2%", 0.02, 0.02, False),
        ("clicks in 5% and complaints in 1%", 0.05, 0.01, False),
    ):
        world = {
            "groups": (0.42, 0.28, 0.15, 0.15),
            "sender": (*rare(0.02, 2), rare(0.02, 0)[-1]),
            "best": (1, 2, 2, 2),
            "current": (0, 0, 0, 0),
            "rate": rate,
            "loss": loss,
        }
        for users in USERS:
            cells[f"{text}, {users:,} users"] = world | {"users": users}, turned
    return cells


def each_log(task):
    name, r = task
    world, turned = each_cells()[name]
    rng = np.random.default_rng([SEED, 4, r, *name.encode()])
    columns, arguments, _ = shop(rng, **world)
    if turned:
        columns["reward"] = -columns["reward"]
    result = judged(columns, r, **arguments)
    return name, result.verdict, unseen.undone(result)


def price_log(task):
    """As the part `kept` of docs/unseen.py, with 5% clicks and 2% complaints under the current
    policy. The new one has `factor` times as many of `what`."""
    what, factor, users, r = task
    rng = np.random.default_rng([SEED, 3, users, r, round(100 * factor), len(what)])
    groups = len(unseen.GROUPS)
    chances, best = rng.dirichlet(np.full(6, 2.0), groups), rng.integers(6, size=groups)
    rate = np.empty((groups, 6))
    for g, a in enumerate(best):
        sure, rate[g] = unseen.rates(chances[g, a], factor)
        rate[g, a] = sure
    world = {"rate": rate, "loss": 0.02}
    if what == "complaints":
        world = {"rate": unseen.VALUE, "loss": 0.4 * rate}
    columns, _, _ = shop(
        rng, users=users, groups=unseen.GROUPS, sender=chances, best=tuple(best), **world
    )
    result = judged(columns, r)
    return (what, factor, users), result.verdict, unseen.undone(result)


def package(folder):
    """The module `comparison` of the checkout in `folder`, beside the one of this package."""
    kept = {name: x for name, x in sys.modules.items() if name.split(".")[0] == "ope_checks"}
    for name in kept:
        del sys.modules[name]
    sys.path.insert(0, folder)
    try:
        return importlib.import_module("ope_checks.comparison")
    finally:
        sys.path.remove(folder)
        for name in [name for name in sys.modules if name.split(".")[0] == "ope_checks"]:
            del sys.modules[name]
        sys.modules.update(kept)


def drawn(*call):
    """The sums of `_summed`, kept for the other package, which draws the same."""
    DRAWN.append((call[-1][0], SUMMED(*call)))
    return DRAWN[-1][1]


def again(*call):
    sums, found = DRAWN.pop(0)
    assert np.array_equal(sums, call[-1][0])
    return found


def both(log, **arguments):
    """The result of this package. `CHANGED` takes where the rewards lie, the verdict of the other
    package and of this one, and whether all is the same."""
    new, old = (x.compare_policies(log, **arguments) for x in (comparison, OLD))
    usual = comparison._usual(log.reward)
    kinds = {"above": log.reward > usual, "below": log.reward < usual}
    kind = " and ".join(name for name, some in kinds.items() if some.any())
    # each package has a class of its own, and nan is no other nan
    same = repr((new.verdict, new.ips, new.snips)) == repr((old.verdict, old.ips, old.snips))
    CHANGED.append((kind or "none", old.verdict, new.verdict, same))
    return new


def before_log(task):
    """What `both` found on the logs of a task, each with its cell and whether the new policy is
    better, None where the two earn the same."""
    CHANGED.clear()
    part, one = task
    if part in UNSEEN:
        cell = getattr(unseen, f"{part}_log")(one)[0]
        names = [(f"{part}, {cell}", None if part == "rare" else cell[0] > 1)]
    else:
        names = []
        for name, (log, better, t) in compare.logs_of(one).items():
            for form, (x, minutes) in compare.forms_of(part, log, t).items():
                compare.ours(x, one[-1], t, minutes)
                names.append((f"{part}, {name}, {one[2]:,} users, {form}", better))
    return [(*name, *x) for name, x in zip(names, CHANGED, strict=True)]


def before_tasks(part):
    if part == "rare":
        return [(part, (name, r)) for name in unseen.rare_cells() for r in range(1_000)]
    if part in UNSEEN:
        logs = unseen.sizes(part)
        return [(part, (f, n, r)) for f, n, m in logs for r in range(m)]
    return [(part, (part, kind, n, r)) for kind, n, m in compare.cells(part) for r in range(m)]


def run(part, pool):
    met = []

    def against(value, bound):
        met.append(value <= bound)
        return f"{value} {'met' if met[-1] else 'NOT MET'} (at most {bound})"

    if part == "mirror":
        found = list(pool.imap_unordered(mirrored, range(MIRRORED), chunksize=16))
        for kind in KINDS:
            some = [x for x in found if x[0] == kind]
            wrong = sum(not same and not tied for *_, same, tied in some)
            given = sum(verdict in TURNED for _, _, verdict, *_ in some)
            print(
                f"mirror, {kind}: {len(some):,} logs, {given} with a direction and "
                f"{sum(x[3] for x in some)} held back by the rule: {against(wrong, 0)} do not "
                f"turn; {sum(x[-1] for x in some)} more have two most common rewards, a value and "
                f"its negative, and {sum(x[-1] and not x[-2] for x in some)} of them do not turn"
            )
        uses = Counter(name for _, names, *_ in found for name in names)
        print(f"mirror: {len(found):,} logs, of which with {dict(sorted(uses.items()))}")
    elif part in ("mixed", "each"):
        cells, log = (mixed_cells(), mixed_log) if part == "mixed" else (each_cells(), each_log)
        now, without = Counter(), Counter()
        tasks = [(name, r) for name in cells for r in range(1_000)]
        for name, verdict, old in pool.imap_unordered(log, tasks, chunksize=8):
            now[name, verdict] += 1
            without[name, old] += 1
        for name, (_, bound) in cells.items():
            shown = []
            for side in TURNED:
                k = now[name, side]
                text = against(k, bound) if part == "mixed" else k
                shown.append(f"{side} {text}, {without[name, side]} without the rule")
            print(f"{part}, {name}: {'; '.join(shown)}; unreadable {now[name, 'unreadable']}")
    elif part == "price":
        logs = [(x, f, n) for x in ("clicks", "complaints") for f in (0.5, 0.8) for n in USERS]
        right, without = Counter(), Counter()
        tasks = [(*cell, r) for cell in logs for r in range(1_000)]
        for cell, verdict, old in pool.imap_unordered(price_log, tasks, chunksize=8):
            side = "target_worse" if cell[0] == "clicks" else "target_better"
            right[cell] += verdict == side
            without[cell] += old == side
        for what, factor, users in logs:
            cell = what, factor, users
            print(
                f"price, the new policy: {factor} times the {what}, {users:,} users: "
                f"{right[cell]} of {without[cell]} right directions stay, in 1,000 logs"
            )
    else:
        for logs in os.environ.get("LOGS", " ".join((*UNSEEN, *RULED))).split():
            count, other, cells = Counter(), Counter(), {}
            tasks = before_tasks(logs)
            for some in pool.imap_unordered(before_log, tasks, chunksize=4):
                for cell, better, kind, old, new, same in some:
                    count[kind] += 1
                    if not same:
                        other[kind] += 1
                        names = (
                            (old, new)
                            if better is None
                            else [compare.named(x, better) for x in (old, new)]
                        )
                        cells.setdefault((kind, cell), Counter())[" to ".join(names)] += 1
            print(
                f"before, {logs}: of {count['above'] + count['none']:,} logs with rewards above "
                f"the most common one alone {other['above'] + other['none']} have another result; "
                + "; ".join(
                    f"of {count[kind]:,} with rewards {kind} it {other[kind]}"
                    for kind in ("below", "above and below")
                ),
                flush=True,
            )
            for (kind, cell), changes in sorted(cells.items()):
                print(f"  {cell}, rewards {kind}: {dict(sorted(changes.items()))}", flush=True)
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met")


if __name__ == "__main__":
    if not sys.argv[1:] or {*sys.argv[1:]} - {"mirror", "mixed", "each", "price", "before"}:
        sys.exit(__doc__)
    folders = {"ope_checks": os.path.dirname(ope_checks.__file__)}
    if "before" in sys.argv:
        import compare

        folders |= {"BEFORE": os.environ["BEFORE"], "push-lab": os.environ["PUSH_LAB"]}
        OLD, SUMMED = package(os.path.abspath(os.environ["BEFORE"])), comparison._summed
        comparison._summed, OLD._summed = drawn, again
        compare.compare_policies = pitfalls.compare_policies = both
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
