"""Whether a new policy earns more than the current one, and by how much."""

import datetime
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import ArrayLike

from ope_checks.coverage import LOW_ESS
from ope_checks.intervals import (
    CHUNK,
    ESTIMATORS,
    _ids,
    _integer,
    _seed,
    _summed,
    astray,
    blocks,
    effective,
    mean_weight,
    ratio,
    twice,
    unusable,
)
from ope_checks.log import Log, _column, _first, _numbers, codes, indexes
from ope_checks.moments import Z

# What a direction needs (docs/DECISIONS.md, D021): this many units in which the policies differ,
# as large an effective sample size of each, as many rows in which they differ, and rewards there.
FEW, REWARDS = 50, 20
# One id with more of the rows hides an action that was never taken: five standard errors of the
# mean weight then reach from 1 to 0 (D024).
MOST = 0.2
# With r rewards seen on some rows, how many more their mean can hold than an interval of r allows
# for: U - r - 1.96 sqrt(r), where a Poisson count of mean U is r or less in 5% of the logs. From 29
# on it is none (D031).
# fmt: off
UNSEEN = (
    2.9957, 1.7839, 1.5239, 1.3588, 1.2335, 1.1303, 1.0414, 0.9624, 0.8909, 0.8252,
    0.7642, 0.7069, 0.6529, 0.6017, 0.5528, 0.5061, 0.4612, 0.4179, 0.3762, 0.3358,
    0.2966, 0.2586, 0.2216, 0.1856, 0.1504, 0.1161, 0.0825, 0.0497, 0.0176,
)
# fmt: on
# So many rows with the largest weights show whether `reward` holds a cost that differs from row to
# row: of fewer, each may have brought a click (D035).
ROWS = 20
# The rewards of a kind that the log may lack have to count as REWARDS equal ones by size, unless
# this many times what it holds of them could come on top and not turn the direction (D036).
MORE = 2
SPARE = 1.25  # a log just as long as the counts ask for falls short again about as often as not


@dataclass(frozen=True)
class Difference:
    """What `target` and `current` earn a row by one estimator, and `difference`, the first less
    the second, with the ends of its 95% interval over the resamples that both share."""

    target: float
    current: float
    difference: float
    low: float
    high: float


@dataclass(frozen=True)
class Comparison:
    """Whether the target beats the current policy, why, and by how much.

    `verdict` is "target_better" or "target_worse" where the 95% intervals of the difference by
    IPS and by SNIPS lie on that side of 0 and the log holds enough to rest it on, "cannot_tell"
    where the log leaves it open, which does not say that the policies are equal, and
    "unreadable" where something looks wrong in the log and no number here can be trusted.
    `reason` says why, and what to do. `ips` and `snips` hold the numbers, `blocks` is the number
    of blocks, or of impressions, that a replicate draws, and `seed` repeats the draws.
    """

    verdict: Literal["target_better", "target_worse", "cannot_tell", "unreadable"]
    reason: str
    ips: Difference
    snips: Difference
    blocks: int
    seed: tuple[int, ...]


def compare_policies(
    log: Log,
    *,
    minutes: float | Literal["impressions"],
    current: ArrayLike | None = None,
    cost: ArrayLike | None = None,
    segment: ArrayLike | None = None,
    start: float | np.datetime64 | datetime.datetime | None = None,
    n_replicates: int = 10_000,
    seed: int | Sequence[int] | None = None,
) -> Comparison:
    """Whether the target of `log` earns more a row than the current policy.

    The current policy is the one that made the log, or with `current`, its probability of the
    logged action of each row, another one. Both are estimated on the same resamples, of blocks
    of `minutes` from `start` on or of impressions, as `block_interval` draws them.

    `cost` is what the action of each row costs, known when it is taken: the numbers are then of
    the reward less the cost, and the rewards are counted without it. `segment` names the group of
    each row by which the logging policy chose its probabilities, such as a group of users or a
    period: propensities that hold on the whole log and not in a group show in no other way.
    """
    if log.propensity is None:
        raise ValueError("the log needs propensity and target")
    n_replicates = _integer("n_replicates", n_replicates)
    if n_replicates < 100:
        raise ValueError(f"n_replicates must be at least 100, got {n_replicates}")
    seed, n, one = _seed(seed), len(log), np.ones(len(log))
    weights = {"target": log.weight, "current": one}
    if current is not None:
        p = _numbers("current", _column("current", current, n))
        _first("current", p, (p < 0) | (p > 1), "a probability must be between 0 and 1")
        weights["current"] = p / log.propensity
    for name, w in weights.items():
        if not w.any():
            raise ValueError(f"the {name} policy gives no weight to any row")
    given = {"current": current, "cost": cost, "segment": segment}
    indexes(given, vars(log)["_indexes"])
    paid = 0 * one
    if cost is not None:
        paid = _numbers("cost", _column("cost", cost, n))
        _first("cost", paid, paid < 0, "a cost must be 0 or more")
    gain, (new, now) = log.reward - paid, weights.values()
    ids, action = _ids("impression", log), _ids("action", log)
    # without them the rules on users and on copies would be left out
    if ids is None and log.impression is not None:
        raise ValueError(
            f"{unusable('impression', 'log', log)}. Without `impression` a comparison by blocks of "
            "time runs, but does not see that rows of one user depend on each other"
        )
    if action is None and log.action is not None:
        raise ValueError(
            f"{unusable('action', 'log', log)}. Or leave `action` out, and `reason` says where the "
            "verdict needs it"
        )
    coded, counted = blocks({"log": log}, minutes, start)
    block, n_blocks = coded["log"], counted["log"]

    columns = (new * gain, new, one, now * gain, now)
    s = np.stack([np.bincount(block, c, n_blocks) for c in columns], axis=1)
    drawn = np.concatenate(
        [
            _summed(seed, done, min(CHUNK, n_replicates - done), [s])
            for done in range(0, n_replicates, CHUNK)
        ]
    )
    found, sides, wrong = {}, {}, []
    own: dict[str, list[Any]] = {name: [] for name in weights}
    for name in ESTIMATORS:
        values, replicates = [], []
        for policy, of in (("target", [0, 1, 2]), ("current", [3, 4, 2])):
            values.append(float(ratio(s.sum(axis=0)[of], name)))
            replicates.append(ratio(drawn[:, of], name))
            own[policy].append(np.nanpercentile(replicates[-1], [2.5, 97.5]))
        low, high = map(float, np.nanpercentile(replicates[0] - replicates[1], [2.5, 97.5]))
        found[name] = Difference(values[0], values[1], values[0] - values[1], low, high)
        sides[name] = int(low > 0) - int(high < 0)

    by_time = None if minutes == "impressions" else block
    groups = None if segment is None else _column("segment", segment, n)
    for name in weights if current is not None else ("target",):
        wrong += _astray(log, name, weights[name], ids, by_time, groups)
    for name, ((low, high), (least, most)) in own.items():
        if max(low, least) > min(high, most):
            wrong.append(
                f"the 95% intervals by IPS and by SNIPS of what the {name} policy earns do not "
                f"overlap: its mean weight is {weights[name].mean():.3f}, and it is about 1 where "
                f"the propensity and {name} columns are right"
            )
    copies = twice("log", log, ids, action)
    wrong += copies or []
    apart = new - now
    differ = np.count_nonzero(np.bincount(block, apart != 0))
    unit, longer = "users", "times as many users"
    if by_time is not None:
        unit, longer = f"blocks of {minutes} minutes", "times as long a log"
    short = []  # what a sound log lacks as well if it is only short (D032)
    if 0 < differ < FEW:
        short.append(f"the two policies differ in {differ} {unit}, and {FEW} are needed")
    for name, w in weights.items():
        size = effective(w)
        text = f"the effective sample size of the {name} policy is {size:.3g}, "
        if FEW > size >= LOW_ESS * n:
            short.append(f"{text}and {FEW} are needed")
        elif not size >= FEW:
            text += f"below {FEW}: a few rows with heavy weights decide what it earns"
            wrong.append(text)
    usual = _usual(log.reward)
    if usual < 0 and paid.any():
        wrong.append(
            f"the most common reward is {usual:g}, so `reward` most likely holds the cost already, "
            "and it is taken off twice: add it back to `reward`"
        )
    units = [block] if by_time is None or ids is None else [block, ids]
    side = sides["ips"] if sides["ips"] == sides["snips"] else 0
    plain = _plain(log.reward, usual, action)
    away = log.reward - plain
    than = f"{usual:g}" if np.all(plain == usual) else "what their action mostly brings"
    near = min(d.low if side > 0 else -d.high for d in found.values())
    lacks = _lacks(log.reward, away, than, apart, units, side, near, longer)
    if short:
        lacks = f"too little log: {', and '.join(short)}. More rows of the same {unit} hardly help"
    if not lacks and sides["ips"] * sides["snips"] < 0:
        wrong.append(
            "the intervals of the difference by IPS and by SNIPS lie on opposite sides of 0: the "
            "probabilities of one policy are too high or too low, or its actions were hardly ever "
            "taken for some users"
        )

    def told(verdict, reason):
        return Comparison(verdict, reason, found["ips"], found["snips"], n_blocks, seed)

    if wrong:
        return told("unreadable", ". And ".join(wrong))
    if copies is None:
        return told(
            "cannot_tell",
            "give `action` to `Log`: some rewarded rows are copies of others, as after a join with "
            "a table of order lines, or other items shown at the same time, and only the action "
            "can tell which",
        )
    share = 0 if ids is None else np.bincount(ids).max() / n
    if share > MOST:
        return told(
            "cannot_tell",
            f"one id in `impression` holds {share:.0%} of the rows, and with more than {MOST:.0%} "
            "a wrong propensity column can stay unseen. Give each visitor without an account an id "
            "of their own, and run it again",
        )
    if lacks:
        return told("cannot_tell", lacks)
    if not side:
        name = max(
            (name for name in found if not sides[name]),
            key=lambda name: found[name].high - found[name].low,
        )
        reason = (
            f"the difference can lie on either side of 0: its interval by {name.upper()} goes "
            f"from {found[name].low:.3g} to {found[name].high:.3g}"
        )
        # with rewards of several sizes the largest are yet to come, and widen it again
        if _alike(np.abs(away)):
            reason += f". Four {longer} would about halve it"
        return told("cannot_tell", reason)
    if len(units) > 1 and not _by_ids(found, new, now, gain, ids):
        return told(
            "cannot_tell",
            "the rows of an impression depend on each other over more than a block, and by "
            "impressions the difference can lie on either side of 0: use minutes='impressions'",
        )
    few, sign = _scarce(apart, side)
    lacking, b = np.maximum(sign * away, 0), np.maximum(few * apart, 0)
    if _charged(b, away, lacking > 0):
        return told(
            "cannot_tell",
            "`reward` seems to hold a cost that differs from row to row: none of the rows whose "
            f"action one policy prefers most brought {than}, as more than half of the log did, and "
            "so the log does not show how many rewards it lacks there. Take the cost out of "
            "`reward` and pass it as `cost`",
        )
    if lacking.any():
        hidden, k, r = _hidden(b, lacking > 0, units[-1])
        shift = hidden * lacking[lacking > 0].mean() / n
        if near <= shift:
            whose = "new" if few > 0 else "current"
            does, where = ("earns", "above") if sign > 0 else ("loses", "below")
            return told(
                "cannot_tell",
                f"the log may hide what the {whose} policy {does}: only {k:,} "
                f"{unit if ids is None else 'users'} in it have the actions that this policy "
                f"prefers most, and for {r:,} of them these brought rewards {where} {than}. "
                "Take those actions more often in the system that you log, or log more users, or "
                f"try the {whose} policy on some of the users",
            )
    where, verdict = ("above", "target_better") if side > 0 else ("below", "target_worse")
    return told(
        verdict, f"the 95% intervals of the difference by IPS and by SNIPS both lie {where} 0"
    )


def _astray(log, name, w, ids, by_time, segment):
    """What to say of the mean weight of a policy, on the log or else in a segment, where it lies
    outside its range."""
    mean, (low, high) = mean_weight(w, log.propensity, ids, by_time)
    said = astray(mean, low, high, name, f" of the {name} policy")
    if said or segment is None:
        return said
    off, together = w - 1, None
    if ids is not None and off.any():
        # The correlation of two rows of an impression, by analysis of variance on the whole log:
        # where a segment holds no row with weight, its own rows look alike whatever was drawn
        size = np.bincount(ids)
        chance = len(size) / len(ids)
        alike = (np.bincount(ids, off) ** 2 / size).sum() / (off @ off)
        together = min(max((alike - chance) / (1 - chance), 0), 1) if chance < 1 else 0
    group = codes("segment", {"log": segment})
    for g in range(group.max() + 1):
        at = group == g
        act = None
        if together is not None:
            size = np.bincount(ids[at])
            act = 1 + together * (size @ size / at.sum() - 1)
        mean, (low, high) = mean_weight(
            w[at],
            log.propensity[at],
            None if ids is None else ids[at],
            None if by_time is None else by_time[at],
            act,
        )
        where = f" of the {name} policy in segment {segment[at.argmax()]}"
        said += astray(mean, low, high, name, where)
    return said


def _usual(reward):
    """The most common reward, the nearest to 0 of them if there are several."""
    values, counts = np.unique(reward, return_counts=True)
    values = values[counts == counts.max()]
    return values[np.abs(values).argmin()] + 0.0  # -0.0 would be shown as -0


def _plain(reward, usual, action):
    """What each row brings if nothing comes of its action: the most common reward of the log. Where
    the action never brings that, it is the one that more than half of its rows bring, such as less
    the cost of the action. One that an action with the most common reward brings too is a click
    (docs/DECISIONS.md, D035)."""
    if action is None:
        return np.full(len(reward), usual)
    rows = np.bincount(action)
    values, value = np.unique(reward, return_inverse=True)
    pairs, counts = np.unique(action * len(values) + value, return_counts=True)
    of, value = np.divmod(pairs, len(values))
    click = np.bincount(value, np.bincount(action, reward == usual)[of] > 0) > 0
    most = ~click[value] & (counts > 1) & (2 * counts > rows[of])
    own = np.full(len(rows), usual)
    own[of[most]] = values[value[most]]
    return own[action]


def _charged(b, away, other):
    """Whether a cost in `reward` hides what the log lacks: more than half of the log brought the
    plain reward and none of the rows with the largest `b` did, and most of these pass for rows with
    a reward of the kind that `other` marks (docs/DECISIONS.md, D035)."""
    least = np.partition(b, -ROWS)[-ROWS] if len(b) >= ROWS else 0
    first = b >= (1 - 1e-9) * least
    return bool(
        2 * np.count_nonzero(away) < len(b)
        and away[first].all()
        and 2 * np.count_nonzero(other[first]) > np.count_nonzero(first)
    )


def _alike(away):
    """Whether all that lie away from the most common reward lie as far from it."""
    return effective(away) >= (1 - 1e-9) * np.count_nonzero(away)


def _scarce(apart, side):
    """The policy that fewer rows show, 1 for the target and -1 for the current one, and which
    rewards its rows may lack so that a direction on this side of 0 is wrong: 1 for those above the
    most common one, if the direction is against it, and -1 for those below, if it is for it (D031
    and D033). Both are 0 where as many rows show either."""
    now, new = (effective(np.maximum(x, 0)) for x in (-apart, apart))
    few = int(new < now) - int(now < new)
    return few, -few * side


def _hidden(b, other, unit):
    """The most that rewards which the log does not hold could move the difference, as a sum over
    the rows of weight times rewards, and in how many units, of which how many brought one
    (docs/DECISIONS.md, D031 and D034). `b` is by how much each row speaks for the policy that fewer
    rows show, `other` marks the rows with such a reward, and `unit` names the unit of each row."""
    brought = np.bincount(unit, other) > 0
    # In a unit that brings one, how often each of its other rows does too
    again = (other.sum() - brought.sum()) / max(brought[unit].sum() - brought.sum(), 1)
    order = np.argsort(-b, kind="stable")[: np.count_nonzero(b)]
    b, other, unit = b[order], other[order], unit[order]

    def first(rows):
        """Of `rows`, the first of each unit."""
        marked = np.zeros(len(unit), bool)
        marked[rows[np.unique(unit[rows], return_index=True)[1]]] = True
        return marked

    head = first(np.arange(len(unit)))
    # rows with the same weight, but for rounding, count together
    last = np.flatnonzero(np.append(b[1:] < (1 - 1e-9) * b[:-1], True))
    k, r = head.cumsum()[last], first(np.flatnonzero(other)).cumsum()[last]
    more = np.minimum(np.append(UNSEEN, 0)[np.minimum(r, len(UNSEEN))], k)
    adds = more * np.cumsum(b * np.where(head, 1, again))[last] / k
    j = adds.argmax()
    return adds[j], k[j], r[j]


def _lacks(reward, away, than, apart, units, side, near, longer):
    """What the log holds too little of for a direction even where its probabilities are right, or
    None (docs/DECISIONS.md, D021). `away` is by how much each reward lies off the plain one, which
    `than` names, `apart` is by how much the weights of the two policies differ,
    and `side` is 1 or -1 where every interval of the difference lies above or below 0, the nearest
    end `near` away from it. `longer` is what a multiple of the log is a multiple of."""

    def squares(x):
        """Of the rows, or of their sums over a unit: its rows can depend on each other."""
        return max(x @ x, *((np.bincount(unit, x) ** 2).sum() for unit in units))

    more, less, far = np.maximum(apart, 0), np.maximum(-apart, 0), np.abs(apart)
    other = away != 0
    if not far.any():
        return "the two policies are the same in every row"
    # Right probabilities put as much weight above as below: the smaller sum shows what is missing
    rows = 2 * min(more.sum(), less.sum()) * far.sum() / squares(apart)
    rewards = rows * (far @ other) / far.sum()
    rewards_seen = min(rewards, effective(far * other))
    # Each count, how many are needed, how many times the log would hold them, and its name
    counts = [
        (rows, FEW, FEW / max(rows, 1e-9), "rows in which the two policies differ"),
        (
            rewards,
            REWARDS,
            REWARDS / max(rewards_seen, 1e-9),
            f"rewards other than {than} where the two policies differ",
        ),
    ]
    alike = _alike(np.abs(away))
    # A log lacks its largest rewards first, and its largest losses, in the rows that are few
    sign = _scarce(apart, side)[1]
    lacking = np.maximum(sign * away, 0)
    turns = MORE * (far @ lacking) / len(away) >= near  # of so many more (D036)
    if rewards_seen and far @ lacking and turns and not _alike(lacking):
        share = effective(lacking) / np.count_nonzero(lacking)
        equal = (far @ lacking) ** 2 / squares(apart * lacking) * share
        counts.append(
            (
                equal,
                REWARDS,
                REWARDS / equal,
                f"equal rewards {'above' if sign > 0 else 'below'} {than} where the two policies "
                "differ, by size",
            )
        )
    short = [x for x in counts if not x[0] >= x[1]]
    if not short:
        return None
    count, needed, times, name = max(short, key=lambda x: x[2])
    large, times = len(counts) == 3 and not counts[2][0] >= REWARDS, SPARE * times
    said = f"{'at least' if large else 'about'} {times:.{0 if times >= 10 else 1}f}"
    if not times <= 100:
        said = "more than 100"
    count = min(count, rewards_seen if name.startswith("rewards") else count, needed - 1)
    text = (
        f"too little log: it holds about {count:.0f} {name}, and {needed} are needed. "
        f"{said[0].upper()}{said[1:]} {longer} would hold enough"
    )
    if large:
        text += ", and often it takes far more"
    elif not alike:
        text += "; with rewards of different sizes it can take far more"
    if rows < FEW:
        text += ". Or take the actions in which the policies differ more often"
    if (other & (reward < 0)).sum() > other.sum() / 2:
        text += ". If `reward` holds the cost of the actions, take it out and pass it as `cost`"
    return text


def _by_ids(found, new, now, gain, ids):
    """Whether the difference by each estimator also lies 1.96 standard errors from 0 with the
    rows of an impression taken together."""
    for name, d in found.items():
        by = [np.ones(len(w)) if name == "ips" else w for w in (new, now)]
        parts = (new * gain - d.target * by[0]) / by[0].sum()
        parts = parts - (now * gain - d.current * by[1]) / by[1].sum()
        if abs(d.difference) <= Z * math.sqrt((np.bincount(ids, parts) ** 2).sum()):
            return False
    return True
