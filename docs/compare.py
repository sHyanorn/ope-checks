"""How often `compare_policies` names the wrong policy, beside push-lab-ope 0.5.0 on the same logs.

python docs/compare.py PUSH_LAB PART..., from the root of the checkout

PUSH_LAB is a checkout of https://github.com/sHyanorn/push-lab at commit 2594ee2 whose folder `ope`
is installed. Its scripts in `ope/tests` draw the logs of most parts, with the seeds of this script.
The parts, with their bounds in docs/DECISIONS.md, D021:

`verdict`   one world with a better or worse target, with policies that earn the same, and with
            columns written wrong (D103 of push-lab)
`segments`  probabilities that are wrong in a group of users or a period (its D105), without the
            groups, with a rare action too (its D106), and with an id that holds many of the rows
`factors`   probabilities a few per cent off, in a world drawn for each log (its D109)
`rewards`   a policy hardly shown, a handful of rewards, a few large ones, costs, teams, and new
            policies that sell fewer and larger (its D111 to D121)
`range`     right probabilities, with a group for each row: how often a mean weight is called wrong
`split`     the two cells of `range` that missed their bound: on the whole log, or in a segment
`groups`    the number of D023 for a segment against that of D014, on right probabilities and on
            faults, with bounds in D027
`faults`    the faults of `spoiled`, by users and by blocks of 60 minutes
`blocks`    the logs of `week` by blocks of 60 minutes, which push-lab-ope does not have
`units`     logs of `week` by users, and what `coverage_check` says there of the unit "impressions"
`rule`      the logs of every part above but `range`, `split` and `groups` once more, in this
            package alone: how many verdicts D031 and D032 change, whether every count in
            docs/compare.txt comes back without the two, and each cell whose counts are others now.
            RULE_PARTS="verdict rewards" takes some of the parts, so that the run can be cut

A line gives the logs of a cell with a wrong direction / the right one / `cannot_tell` /
`unreadable` in this package and, where it can judge them, in push-lab-ope, with 1,000 resamples in
both, and whether the bound is met. Where the policies earn the same every direction is wrong. Then
it counts the logs with two verdicts by why: `range`, one of the two rules on the mean weight; `one
id`, the rule on an id with many rows; `copies`, that on rows twice in the log; `short`, a log that
is only short, which push-lab-ope calls `unreadable` (D032); `no snips`, a
resample without weight, for which push-lab-ope gives no verdict; `draws`, where another of eleven
seeds of either package gives the other verdict; or `?`. docs/compare-differences.txt lists them.
At the end stand the largest distance between the estimates of the two packages, and that between
the ends of their intervals beside that between two seeds of push-lab-ope.
"""

import os
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    os.environ["PUSH_LAB"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, os.path.join(os.environ["PUSH_LAB"], "ope", "tests"))

import platform
import re
import subprocess
import time
from collections import Counter, defaultdict
from dataclasses import replace
from multiprocessing import Pool
from unittest import mock

import direction_rates
import factor_rates
import mean_weight_rates
import numpy as np
import reach_rates
import segment_limits
import segment_rates
import target_rates
import verdict_rates
from push_lab_ope import estimators as est

import ope_checks
from ope_checks import Log, compare_policies, comparison, coverage_check
from ope_checks.comparison import _astray
from ope_checks.intervals import mean_weight

SEED = int(os.environ.get("COMPARE_SEED", 20270106))  # another one for a trial
direction_rates.SEED = SEED
FIRST = SEED % 1_000_000 * 1_000  # of the logs that push-lab draws by their number
VERDICTS = ("wrong", "right", "cannot_tell", "unreadable")
AWAY = "should be about 1 and is", "where right probabilities keep"  # of a mean weight, in each
HIDDEN = "the log may hide"  # how the reason of D031 starts
SHORT = "too little log: the|the same in every row"  # in the reasons of D032
FAULTS = (
    ("none", 0.0),
    ("other model", 0.1),
    ("other model", 0.3),
    ("clipped", 0.05),
    ("target_prob times", 0.95),
    ("target_prob times", 1.05),
    ("propensity times", 0.5),
    ("propensity times", 1.1),
)
# The logging policy of `week` and `spoiled` by group, and the action that the target takes there
GROUPS, BASE, BEST = np.array([0.5, 0.3, 0.2]), np.array([-2.5, -2.0, -1.2]), np.array([1, 2, 2])
SENDER = np.array([[0.5, 0.25, 0.25], [0.6, 0.2, 0.2], [0.3, 0.3, 0.4]])
WEEK = 7 * 1_440  # minutes
IDS = (0.1, 0.15, 0.25, 0.9)  # the share of the rows that one id holds


def column(weight, p):
    """The probabilities that give the weights, but for their last bits at most 1."""
    return np.minimum(weight * p, 1)


def in_columns(log, t=None, action=None):
    """The log of push-lab in this package. Without times `t` the rows come a minute apart, and
    without `action` the group stands for it: only `coverage_check` reads the rates by action, and
    `ours` leaves out the rule of D047, which reads the propensities by action."""
    p = log.propensity
    t = np.arange(len(p)) if t is None else t
    action = log.segment if action is None else action
    return Log(log.reward, 60.0 * t, p, column(log.weight, p), action, log.cluster)


def ours(log, seed, t=None, minutes="impressions"):
    made = (log.current_weight == 1).all()  # whether the current policy made the log
    current = None if made else column(log.current_weight, log.propensity)
    with mock.patch.object(comparison, "_often", lambda *_: []):
        return compare_policies(
            in_columns(log, t),
            minutes=minutes,
            current=current,
            cost=log.cost,
            segment=log.segment,
            start=None if minutes == "impressions" else 0,
            n_replicates=1_000,
            seed=seed,
        )


def theirs(log, seed):
    return est.evaluate(log, 1_000, seed)


def expit(x):
    return 1 / (1 + np.exp(-x))


def drawn(rng, users, chances, kept=None):
    """A row's user, group, minute and action. A user has 1 to 9 rows at any time of a week."""
    user = np.repeat(np.arange(users), rng.integers(1, 10, users))
    group, t = rng.choice(3, users, p=GROUPS)[user], rng.random(len(user)) * WEEK
    of = {"user": user, "hour": (t // 60).astype(int)}.get(kept, np.arange(len(user)))
    u = rng.random(of.max() + 1)[of]
    return user, group, t, (u[:, None] > chances[group].cumsum(axis=1)[:, :-1]).sum(axis=1)


def week(rng, kind, users, effect):
    """A log over a week whose target takes the action of `BEST` and whose current policy always
    takes action 0. `effect` is by how much the first moves the logit of the reward. A user has a
    level of their own. The rows depend on each other in no other way (`rows`), or each action has
    another effect every half hour (`moves`), or one draw decides the action of all users for an
    hour (`hour`) or of all rows of a user (`user`)."""
    user, group, t, a = drawn(rng, users, SENDER, kind)
    logit = BASE[group] + effect * (a == BEST[group]) + rng.normal(size=users)[user]
    if kind == "moves":
        logit = logit + rng.normal(0, 0.5, (WEEK // 30, 3))[(t // 30).astype(int), a]
    p = SENDER[group, a]
    reward = (rng.random(len(a)) < expit(logit)).astype(float)
    weights = (a == BEST[group]) / p, (a == 0) / p
    return est.Logged(reward, weights[0], None, None, user, weights[1], None, group, p), t


def spoiled(rng, fault, users, effect, kept=None):
    """A log like those of `week` with `rows`, whose current policy made it, with a fault: the
    propensities at half (`half`) or 1.1 times (`1.1 times`) their value, 1.4 times in one group
    (`one group`), the same for all (`uniform`) or the actions' shares of the log (`shares`); an
    action of the target that the logging policy never takes in a group (`never`); orders that a
    join repeats for each of their lines, 5 on average for the worse policy and 1 for the other
    (`joined`); amounts with a long tail (`large`). With a number behind it, one id also holds
    that share of the rows. `kept` as in `drawn`."""
    fault, _, share = fault.partition(", id with ")
    chances = SENDER.copy()
    if fault == "never":
        chances[2] = 0.5, 0.5, 0
    user, group, t, a = drawn(rng, users, chances, kept)
    sent = a == BEST[group]
    logit = BASE[group] + effect * sent + rng.normal(size=users)[user]
    reward = rng.random(len(a)) < expit(logit - 2 * (fault in ("joined", "large")))
    if fault in ("joined", "large"):
        sigma = {"joined": 0.8, "large": 2.0}[fault]
        reward = reward * np.exp(rng.normal(3, sigma, len(a))).round(2)
    p = chances[group, a]
    if fault in ("half", "1.1 times"):
        p = np.minimum(p * {"half": 0.5}.get(fault, 1.1), 1)
    elif fault == "one group":
        p = np.where(group == 2, 1.4 * p, p)
    elif fault == "uniform":
        p = np.full(len(a), 1 / 3)
    elif fault == "shares":
        p = (np.bincount(a) / len(a))[a]
    if share:
        user = np.where(rng.random(users)[user] < float(share), 0, user)
    lines = np.ones(len(a), int)
    if fault == "joined":
        more = (reward > 0) & (sent if effect < 0 else ~sent)
        lines[more] += rng.poisson(4, more.sum())
    at = np.repeat(np.arange(len(a)), lines)
    log = est.Logged(
        reward.astype(float), sent / p, None, None, user, np.ones(len(a)), None, group, p
    )
    names = ("reward", "weight", "cluster", "current_weight", "segment", "propensity")
    return replace(log, **{name: getattr(log, name)[at] for name in names}), t[at]


def logs_of(task):
    """The logs of a task by the name of their cell, with whether the target is better, None where
    the policies earn the same, and their times, None by users alone."""
    part, kind, users, r = task
    if part == "verdict":
        if kind == "propensities 1/3":
            log = verdict_rates.without_model(
                mean_weight_rates.nominal_logs(FIRST + r)["written as 1/3"]
            )
            return {kind: (replace(log, propensity=np.full(len(log.reward), 1 / 3)), True, None)}
        segment, a, reward = verdict_rates.draw(1 + (kind == "equal"), users, FIRST + r)
        log = verdict_rates.logged("none", segment, a, 1 - reward if kind == "worse" else reward)
        p = verdict_rates.LOGGING[a]
        ones = {"target 1": "weight", "current 1": "current_weight"}.get(kind)
        log = replace(log, propensity=p, **({ones: 1 / p} if ones else {}))
        return {kind: (log, None if kind == "equal" else kind != "worse", None)}
    if part == "segments":
        log = segment_rates.wrong(kind, users, FIRST + r)["none"]
        rare = segment_limits.rare(log, np.random.default_rng([SEED, 1, kind, users, r]))
        name = segment_rates.NAMES[kind]
        out = {
            name: (log, True, None),
            f"{name}, no groups": (replace(log, segment=None), True, None),
            f"{name}, an action at 1%": (rare, True, None),
        }
        if users == 2_000:
            rng = np.random.default_rng([SEED, 5, kind, users, r])
            t, u = rng.random(len(log.reward)) * WEEK, rng.random(users)[log.cluster]
            for share in IDS:
                one = replace(log, cluster=np.where(u < share, 0, log.cluster))
                out[f"{name}, id with {share}"] = one, True, t
        return out
    if part == "factors":
        rewards, rounds = kind
        rng = np.random.default_rng([SEED, 2, rewards, users, rounds, r])
        w = factor_rates.world(rng, list(factor_rates.REWARDS)[rewards])
        user, x, a, reward = factor_rates.draw(rng, w, users, rounds, r % 4 == 3)
        out = {}
        for fault, size in FAULTS:
            weight, now, p = factor_rates.written(rng, w, x, a, fault, size)
            # no file has a probability above 1
            weight, now = (column(y, p) / p for y in (weight, now))
            log = est.Logged(reward, weight, None, None, user, now, None, None, p)
            out[f"{fault} {size or ''}".strip() + f", {rounds} rows a user"] = log, w.better(), None
        return out
    if part == "rewards":
        number, sort, other, rounds = kind
        found = direction_rates.drawn((number, sort, other, users, rounds, r))
        name = {
            1: lambda: f"hidden {direction_rates.HIDDEN[sort // 2]} {sort % 2} {other}",
            2: lambda: f"both shown, {list(direction_rates.WELL)[sort]}",
            3: lambda: f"few, {list(direction_rates.FEW)[sort]}",
            4: lambda: f"large, {list(direction_rates.TAILS)[sort]}",
            5: lambda: f"costs up to {list(direction_rates.COSTS)[sort]}",
            7: lambda: f"teams {direction_rates.TEAMS[sort]}",
            9: lambda: f"fewer and larger, sigma {direction_rates.SIGMAS[sort]}",
            10: lambda: f"fewer and larger {direction_rates.BETTER[sort]}",
            11: lambda: f"fewer and larger {direction_rates.EQUAL[sort]}",
        }[number]()
        if number in (3, 4, 5):
            name += f", {direction_rates.FAMILIES[other]}"
        # one row per push, so that a cost does not make copies of rows without a reward
        return {f"{number}: {name}, {form}": (*pair, None) for form, pair in found.items()}
    rng = np.random.default_rng(
        [SEED, 3, users, r, round(1_000 * kind[1]) % 2**32, *kind[0].encode()]
    )
    log, t = (spoiled if part == "faults" else week)(rng, kind[0], users, kind[1])
    side = {0: "equal"}.get(kind[1], "better" if kind[1] > 0 else "worse")
    return {f"{side}, {kind[0]}": (log, None if side == "equal" else side == "better", t)}


def named(verdict, better):
    if verdict not in ("target_better", "target_worse"):
        return verdict
    return "wrong" if better is None or (verdict == "target_better") != better else "right"


def why(log, seed, t, a, b):
    """Why the two packages give two verdicts."""
    if b.reason.startswith("one id"):
        return "one id"
    if "are exact copies" in b.reason:
        return "copies"
    if a["verdict"] == "unreadable" and re.search(SHORT, b.reason):
        return "short"
    warning = a.get("warning", "")
    if (AWAY[0] in warning) != (AWAY[1] in b.reason):
        return "range"
    if "SNIPS has no value" in warning:
        return "no snips"
    for other in range(seed + 1, seed + 11):
        if (
            theirs(log, other)["verdict"] == b.verdict
            or ours(log, other, t).verdict == a["verdict"]
        ):
            return "draws"
    return "?"


def judged(task):
    """For each cell of a task, what its logs add: the verdicts and how the two packages differ."""
    part, _, users, r = task
    out = []
    for name, (log, better, t) in logs_of(task).items():
        found = defaultdict(list)
        if t is not None and part != "units":
            b = ours(log, r, t, 60)
            found["by blocks"] = [named(b.verdict, better)]
            if part == "blocks":
                # without the ids of the users
                rows = np.arange(len(t))
                b = ours(replace(log, cluster=rows), r, t, 60)
                found["by blocks, no ids"] = [named(b.verdict, better)]
        if part == "units":
            b = ours(log, r, t)
            found["by users"] = [named(b.verdict, better)]
            if r < 10 and better is None:
                # one of the two that the target and the current policy take there, or the third
                best = BEST[log.segment]
                action = np.where(
                    log.weight > 0, best, np.where(log.current_weight > 0, 0, 3 - best)
                )
                columns = in_columns(log, t, action)
                check = coverage_check(columns, units=("impressions", 60), seed=r)
                found["label by users"] = [check["impressions"].label]
                found["label by blocks"] = [check[60].label]
        if part not in ("blocks", "units"):
            try:
                a, b = theirs(log, r), ours(log, r, t)
            except ValueError as error:
                if "never chooses" not in str(error):
                    raise
                continue
            found["ours"], found["theirs"] = (
                [named(b.verdict, better)],
                [named(a["verdict"], better)],
            )
            again = theirs(log, r + 1_000_003) if r % 5 == 0 else None
            for e in ("ips", "snips"):
                x, y = a["estimates"][e.upper()], getattr(b, e)
                d = x["difference"]
                pairs = (
                    (x["value"], y.target),
                    (x["current"], y.current),
                    (d["value"], y.difference),
                )
                found["gap"].append(max(abs(p - q) for p, q in pairs))
                if again and d["ci_low"] is not None and y.high > y.low:
                    z, wide = again["estimates"][e.upper()]["difference"], y.high - y.low
                    if z["ci_low"] is not None:
                        ends = (
                            (d["ci_low"], y.low, z["ci_low"]),
                            (d["ci_high"], y.high, z["ci_high"]),
                        )
                        found["ends"] += [(p - q) / wide for p, q, _ in ends]
                        found["noise"] += [(p - q) / wide for p, _, q in ends]
            if a["verdict"] != b.verdict:
                said = why(log, r, t, a, b)
                text = (a.get("warning") or a.get("reason") or "")[:90]
                line = f"{part} {name} {users:,} {r}: {a['verdict']} there ({text}), "
                found["why"] = [said]
                found["line"] = [f"{said}: {line}{b.verdict} here ({b.reason[:90]})"]
        out.append(((name, users), dict(found)))
    return out


def right(task):
    """The cell and a log with right probabilities, None where a policy has no weight."""
    (family, kept), users, r = task
    rng = np.random.default_rng([SEED, 4, family, kept, users, r])
    name = factor_rates.FAMILIES[family]
    if name == "follows":
        log = reach_rates.follows(rng, 0.35, users, bool(kept))
    elif name == "stochastic":
        log = segment_rates.right(rng, False, bool(kept), users)
    else:
        log = target_rates.right(rng, name, bool(kept), users, bool(rng.random() < 0.5))
    some = log.weight.any() and log.current_weight.any()
    return (name, segment_rates.DRAWS[kept], users), log if some else None


def called(log):
    """How a policy's mean weight is called wrong: `log`, on the whole log; or else only in a
    segment, `here` by the number of D023 and `alone` by that of D014 in the segment alone."""
    ids = np.unique(log.cluster, return_inverse=True)[1]
    found = set()
    for name, w in (("target", log.weight), ("current", log.current_weight)):
        mean, (low, high) = mean_weight(w, log.propensity, ids)
        if not low <= mean <= high:
            return {"log"}
        if _astray(in_columns(log), name, w, ids, None, log.segment):
            found.add("here")
        for group in () if log.segment is None else np.unique(log.segment):
            at = log.segment == group
            mean, (low, high) = mean_weight(w[at], log.propensity[at], ids[at])
            if not low <= mean <= high:
                found.add("alone")
    return found


def ranges(task):
    """How the mean weights of a log with right probabilities are called wrong, by cell."""
    cell, log = right(task)
    return cell, None if log is None else called(log)


def splits(task):
    """As `ranges`, with whether push-lab-ope calls them wrong too."""
    cell, log = right(task)
    if log is None:
        return cell, None
    out = est.evaluate(replace(log, propensity_target=None), est.MIN_SAMPLES, task[-1])
    return cell, called(log) | ({"there"} if AWAY[0] in out.get("warning", "") else set())


def faulty(task):
    """How the mean weights of a log with a fault are called wrong, by cell."""
    (fault, form), users, r = task
    if form == "kept":
        rng = np.random.default_rng([SEED, 6, users, r, *fault.encode()])
        log = spoiled(rng, fault, users, 0, "user")[0]
        return (f"{fault}, an action kept for a user", users), called(log)
    log = segment_rates.wrong(fault, users, FIRST + r)["none"]
    if form:
        rng = np.random.default_rng([SEED, 1, fault, users, r])
        log = segment_limits.rare(log, rng)
    return (segment_rates.NAMES[fault] + ", an action at 1%" * form, users), called(log)


def cells(part):
    """The cells of a part: the kind, the users and the logs."""
    if part == "verdict":
        some = [("better", n, k) for n, k in ((2_000, 200), (20_000, 200), (100_000, 60))]
        some += [("worse", n, 200) for n in (2_000, 20_000)]
        some += [("equal", n, 1_000) for n in (2_000, 20_000)]
        return some + [(k, 2_000, 200) for k in ("propensities 1/3", "target 1", "current 1")]
    if part == "segments":
        return [(k, n, m) for k in segment_rates.NAMES for n, m in ((2_000, 200), (20_000, 50))]
    if part == "factors":
        sizes = ((1_000, 5), (6_000, 20))
        return [((k, rounds), users, 400) for k in range(3) for users, rounds in sizes]
    if part == "rewards":
        one = range(2 * len(direction_rates.HIDDEN))
        some = [((1, k, f, 5), n, 400) for k in one for f in (0, 1) for n in (500, 1_000, 2_000)]
        some += [((2, k, 0, 5), n, m) for k in range(3) for n, m in ((1_000, 1_000), (6_000, 400))]
        some += [((3, k, f, 5), n, 500) for k in range(4) for f in (0, 1) for n in (1_000, 5_000)]
        some += [((4, k, f, 5), n, 1_000) for k in range(6) for f in (0, 1) for n in (1_000, 5_000)]
        some += [((5, k, f, 5), n, 500) for k in range(2) for f in (0, 1) for n in (1_000, 5_000)]
        some += [((7, k, 0, 10), n, m) for k in range(10) for n, m in ((2_000, 400), (20_000, 100))]
        some += [
            ((9, k, 0, 10), n, m) for k in range(4) for n, m in ((2_000, 1_000), (20_000, 200))
        ]
        some += [((10, k, 0, 10), 2_000, 500) for k in range(len(direction_rates.BETTER))]
        return some + [((11, k, 0, 10), 2_000, 400) for k in range(len(direction_rates.EQUAL))]
    if part == "faults":
        kinds = ["half", "1.1 times", "one group", "uniform", "shares", "never", "joined", "large"]
        kinds += ["right, id with 0.1", "half, id with 0.9"]
        return [((k, e), n, 200) for k in kinds for e in (0.35, -0.35) for n in (2_000, 10_000)]
    kinds = ("rows", "moves", "hour", "user") if part == "blocks" else ("rows", "moves")
    return [
        ((k, e), n, 1_000 if e == 0 else 400)
        for k in kinds
        for e in (0, 0.2, -0.2)
        for n in (2_000, 10_000)
    ]


def bound(part, name, users, n, counts):
    """The bound of D021 on a cell and whether it is met, or None where there is none."""

    def count(form, *verdicts):
        return sum(counts[form][v] for v in verdicts)

    def at_most(form, most, *verdicts):
        found = count(form, *verdicts)
        return f"{form}: {' and '.join(verdicts)} <= {most}", found <= most

    def at_least(least, verdict):
        return f"{verdict} >= {least}", count("ours", verdict) >= least

    if part == "verdict":
        if name in ("better", "worse"):
            few = (
                at_most("ours", n // 20, "unreadable"),
                at_most("ours", 0 if name == "better" else n // 40, "wrong"),
            )
            large = name == "better" and users > 2_000
            return [*few, *([at_least(n * 19 // 20, "right")] if large else [])]
        if name == "equal":
            return [at_most("ours", 70, "wrong")]
        return [at_least(190 if name == "propensities 1/3" else 200, "unreadable")]
    if "id with" in name:
        most = 2 if not name.endswith("0.1") else count("theirs", "wrong") + 2
        return [at_most("ours", most, "wrong"), at_most("by blocks", most, "wrong")]
    if part == "segments":
        if name.startswith("1/4 as 1/5") or "1%" in name:
            return [at_most("ours", count("theirs", "wrong") + 3 * n // 100, "wrong")]
        if "no groups" in name and "never" not in name:
            return []
        least = 99 * n // 100
        if users == 2_000 and (name.startswith("(iv)") or "second world, no" in name):
            least = 180 if name.startswith("(iv)") else 150
        return [at_least(least, "unreadable")]
    if part == "factors":
        return [at_most("ours", n * (42 if users == 1_000 else 24) // 1_200, "wrong")]
    if part == "rewards":
        number = int(name.split(":")[0])
        if number == 11:
            return [at_most("ours", count("theirs", "wrong") + n * 3 // 200, "wrong")]
        if number == 7 and ", 0.0, " in name:  # the two earn the same
            return [at_most("ours", count("theirs", "wrong") + n * 3 // 200, "wrong")]
        most = n // 40
        # where push-lab-ope passes the bound on the same logs, the rules it shares do too
        return [at_most("ours", max(most, count("theirs", "wrong") + n // 200), "wrong")]
    if part == "faults":
        most = count("theirs", "wrong") + 2
        return [at_most("ours", most, "wrong"), at_most("by blocks", most, "wrong")]
    if part == "blocks":
        return [
            at_most("by blocks", 7 * n // 100 if name.startswith("equal") else n // 40, "wrong")
        ]
    return []


def run_ranges(part, pool):
    """The lines of the parts that only read whether a mean weight is called wrong."""
    sizes = {60: 2_000, 200: 2_000, 1_000: 2_000, 5_000: 2_000, 20_000: 500}
    families = range(len(factor_rates.FAMILIES))
    worlds = [(family, kept) for family in families for kept in (0, 1)]
    if part == "split":  # the two cells that D023 did not meet
        worlds, sizes = [(factor_rates.FAMILIES.index("heavy"), 1)], {5_000: 2_000, 20_000: 500}
    tasks = [(world, users, r) for world in worlds for users, n in sizes.items() for r in range(n)]
    tasks.sort(key=lambda task: -task[1])
    counts, logs, met = defaultdict(Counter), Counter(), []
    for cell, how in pool.imap_unordered(splits if part == "split" else ranges, tasks, 20):
        if how is not None:
            logs[cell] += 1
            counts[cell].update(how)
            counts[cell]["here in all"] += bool(how & {"log", "here"})
    for cell, n in sorted(logs.items()):
        name, draw, users = cell
        count, most = counts[cell], {60: 20, 200: 20, 20_000: 1}.get(users, 4)
        title = f"{part}, {name}, {draw}, {users:,} users, {n:,} logs"
        if part == "range":
            met.append(count["here in all"] <= most)
            said = f"{count['here in all']} of {n:,}, <= {most}"
            print(f"{name}, {draw}, {users:,} users: {said}: {met[-1]}")
            continue
        said = (
            f"on the log {count['log']}; only in a segment {count['here']} here and "
            f"{count['alone']} by the number of D014"
        )
        if part == "split":
            print(f"{title}: {said}; push-lab-ope in all {count['there']}")
            continue
        met.append(count["here"] <= most)
        print(f"{title}: {said} | here <= {most}: {met[-1]}")
    if part == "groups":
        kinds = [(fault, form) for fault in segment_rates.NAMES for form in (False, True)]
        tasks = [(k, users, r) for k in kinds for users in (500, 1_000, 2_000) for r in range(200)]
        tasks += [
            ((fault, "kept"), users, r)
            for fault in ("never", "shares")
            for users in (500, 2_000, 5_000)
            for r in range(200)
        ]
        found, total = defaultdict(Counter), Counter()
        for cell, how in pool.imap_unordered(faulty, tasks, 20):
            found[cell]["here"] += bool(how & {"log", "here"})
            found[cell]["alone"] += bool(how & {"log", "alone"})
        for (name, users), count in sorted(found.items()):
            total.update(count)
            met.append(count["here"] >= count["alone"] - 4)
            print(
                f"groups, {name}, {users:,} users, 200 logs: found {count['here']} here and "
                f"{count['alone']} by the number of D014 | at most 4 fewer: {met[-1]}"
            )
        met.append(total["here"] > total["alone"])
        said = f"{total['here']:,} here, more than {total['alone']:,} by the number of D014"
        print(f"groups: found in all {said}: {met[-1]}")
    if met:
        print(f"{part}: {sum(met)} of {len(met)} met", flush=True)


def forms_of(part, log, t):
    """How the part `rule` judges a log: the form, the log and the minutes of the blocks."""
    if part == "blocks":
        alone = replace(log, cluster=np.arange(len(t)))
        return {"by blocks": (log, 60), "by blocks, no ids": (alone, 60)}
    if part == "units":
        return {"by users": (log, "impressions")}
    return {"ours": (log, "impressions")} | ({} if t is None else {"by blocks": (log, 60)})


def ruled(task):
    """The verdicts on the logs of a task, and what they were before D031 and D032."""
    part, _, users, r = task
    out = []
    for name, (log, better, t) in logs_of(task).items():
        for form, (x, minutes) in forms_of(part, log, t).items():
            b = ours(x, r, t, minutes)
            before, why = b.verdict, None
            if b.reason.startswith(HIDDEN):
                before, why = ("target_better" if b.ips.low > 0 else "target_worse"), "D031"
            elif re.search(SHORT, b.reason):
                before, why = "unreadable", "D032"
            cell = f"{part}, {name}", users, form
            out.append((cell, named(before, better), named(b.verdict, better), before, why))
    return out


def run_rule(pool):
    """Whether the counts of docs/compare.txt come back without D031 and D032, and what changes."""
    parts = "verdict segments factors rewards faults blocks units"
    recorded = {}
    with open(os.path.join(os.path.dirname(__file__), "compare.txt"), encoding="utf-8") as f:
        for cell in re.findall(r"^(.+), ([\d,]+) users, [\d,]+ logs: (.*)$", f.read(), re.M):
            for form in ("ours", "by blocks", "by blocks, no ids", "by users"):
                if counts := re.search(form + r" (\d+) / (\d+) / (\d+) / (\d+)", cell[2]):
                    users = int(cell[1].replace(",", ""))
                    recorded[cell[0], users, form] = [int(x) for x in counts.groups()]
    for part in os.environ.get("RULE_PARTS", parts).split():
        tasks = [(part, kind, n, r) for kind, n, m in cells(part) for r in range(m)]
        found, final, changed = defaultdict(Counter), defaultdict(Counter), Counter()
        for some in pool.imap_unordered(ruled, tasks, chunksize=4):
            for cell, verdict, now, before, why in some:
                found[cell][verdict] += 1
                final[cell][now] += 1
                if why:
                    changed[f"{why}, {before} ({verdict}), {cell[2]}"] += 1
        same = [[counts[v] for v in VERDICTS] == recorded[cell] for cell, counts in found.items()]
        print(
            f"rule, {part}: {sum(same)} of {len(same)} counts as recorded without D031 and D032; "
            f"cannot_tell now, of {sum(map(Counter.total, found.values())):,}: "
            f"{dict(sorted(changed.items()))}",
            flush=True,
        )
        for (name, users, form), counts in sorted(final.items()):
            was, now = ([x[v] for v in VERDICTS] for x in (found[name, users, form], counts))
            if was != now:
                was, now = (" / ".join(map(str, x)) for x in (was, now))
                print(f"  {name}, {users:,} users, {form}: {was} before, {now} now", flush=True)


def run(part, pool, listed):
    """The lines of a part."""
    if part in ("range", "split", "groups"):
        return run_ranges(part, pool)
    if part == "rule":
        return run_rule(pool)
    sizes = {}
    tasks = []
    for kind, users, n in cells(part):
        sizes[users] = n
        tasks += [(part, kind, users, r) for r in range(n)]
    tasks.sort(key=lambda task: -task[2])
    found = defaultdict(lambda: defaultdict(list))
    for some in pool.imap_unordered(judged, tasks, chunksize=4):
        for cell, marks in some:
            for key, values in marks.items():
                found[cell][key] += values
    met, pooled = [], Counter()
    for (name, users), marks in sorted(found.items()):
        forms = [
            f
            for f in ("ours", "theirs", "by blocks", "by blocks, no ids", "by users")
            if f in marks
        ]
        counts = {form: Counter(marks[form]) for form in forms}
        n = len(marks[forms[0]])
        said = "; ".join(f"{f} {' / '.join(str(counts[f][v]) for v in VERDICTS)}" for f in forms)
        checks = bound(part, name, users, n, counts)
        met += [ok for _, ok in checks]
        labels = "".join(
            f"; {k} {dict(Counter(marks[k]))}"
            for k in ("label by users", "label by blocks")
            if k in marks
        )
        differ = f"; differ {dict(Counter(marks['why']))}" if marks["why"] else ""
        text = ", ".join(f"{text}: {'met' if ok else 'NOT MET'}" for text, ok in checks)
        title = f"{part}, {name}, {users:,} users, {n:,} logs"
        print(f"{title}: {said}{labels}{differ} | {text or 'reported'}")
        listed += marks["line"]
        for form in ("ours", "theirs"):
            if form in counts:
                pooled[form] += counts[form]["right"]
    gaps = [x for marks in found.values() for x in marks["gap"]]
    if gaps:
        ends, noise = (
            np.sqrt(np.mean(np.square([x for marks in found.values() for x in marks[key]])))
            for key in ("ends", "noise")
        )
        print(
            f"{part}: right verdicts {pooled['ours']:,} here and {pooled['theirs']:,} there; "
            f"estimates at most {max(gaps):.1e} apart; the ends of the intervals {ends:.4f} of the "
            f"width apart, two seeds of push-lab-ope {noise:.4f}"
        )
    print(f"{part}: {sum(met)} of {len(met)} met", flush=True)


if __name__ == "__main__":
    commits = [
        subprocess.run(
            ["git", "-C", where, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        for where in (os.path.dirname(os.path.dirname(ope_checks.__file__)), os.environ["PUSH_LAB"])
    ]
    print(
        f"ope_checks of commit {commits[0]}, push-lab of {commits[1]}, Python "
        f"{platform.python_version()}, numpy {np.__version__}; {os.cpu_count()} CPUs"
    )
    for part in sys.argv[2:]:
        began, listed = time.perf_counter(), []
        with Pool() as pool:
            run(part, pool, listed)
        print(f"{part}: {time.perf_counter() - began:,.0f} seconds\n", flush=True)
        if listed:
            with open(os.path.join(os.path.dirname(__file__), "compare-differences.txt"), "a") as f:
                f.write("\n".join(sorted(listed)) + "\n")
