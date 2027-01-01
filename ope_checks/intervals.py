"""Percentile intervals from a bootstrap of clock blocks."""

import datetime
import math
import operator
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

import numpy as np

from ope_checks.log import GIVE, US, Log, codes, missing, to_time

ESTIMATORS = ("ips", "snips")
CHUNK = 1000  # replicates drawn at a time
# At most about this many counts of blocks, or of impressions, are drawn at a time, 305 MiB
# as floats. On 1,000,000 rows over a year of one-minute blocks, 1,000 replicates raised the
# peak memory by 339 MiB, to 433 MiB.
CELLS = 40_000_000
MIN_BLOCKS = 12  # with fewer, 95% intervals covered less than 90% (docs/DECISIONS.md, D001)
# How far from 1 chance puts the mean weight (D014): this many standard errors, and at least
# what rounding a probability can do; below 1 also this many of the largest weights the log allows.
ERRORS, ROUNDING, UNSEEN = 5, 0.001, 10
# For the note on rewarded rows twice in the log (D016): up to which share of rewarded rows copies
# need only be most of the rows alike, the fewest copies, and above that share how many times as
# often a rewarded row has to have one as another row has a row alike (D049).
SELDOM, COPIES, TIMES = 0.2, 5, 50
COPIED = "are exact copies of another"
ASTRAY = "the mean weight is"


@dataclass(frozen=True, eq=False)
class Interval:
    """An estimate, the ends of its interval and the replicates behind them.

    `undefined` counts the replicates whose ratio is undefined, as when a draw
    holds no row; they are left out of the interval. `seed` repeats the draws.
    `ess`, the effective sample size (sum of w)^2 / (sum of w^2) of the log's
    weights w, is the number of rows when the weights are equal, and falls toward
    the number of the largest weights where a few hold most of the weight.
    `mean_weight` is about 1 when the probabilities are right and the logging policy could
    take every action of the target; outside `mean_weight_range` it lies further from 1
    than chance explains, and the estimate cannot be trusted, nor its interval.
    `equal_rewards` is on how many rewards of one size the estimate rests: where a few large
    amounts, or one user, hold most of its spread it is near their number, and the interval
    can miss the true value more often than it says. It is nan where the ids in `impression`
    cannot be sorted.
    `notes` says what looks wrong in the log and what to do, and `block_interval` warns of it
    too: a mean weight outside its range, as with a wrong propensity column, and rewarded rows
    that are in the log more than once, as after a join with a table of order lines. The estimate
    can then be far off, and its interval with it. It is empty where nothing is found. Copies are
    found by the ids in `impression`, and more of them with `action`.
    """

    estimate: float
    low: float
    high: float
    replicates: np.ndarray
    blocks: int
    undefined: int
    seed: tuple[int, ...]
    ess: float
    mean_weight: float
    mean_weight_range: tuple[float, float]
    equal_rewards: float
    notes: tuple[str, ...]


def block_interval(
    log: Log,
    *,
    minutes: float | Literal["impressions"],
    reference: Log | None = None,
    estimator: Literal["ips", "snips"] = "ips",
    start: float | np.datetime64 | datetime.datetime | None = None,
    end: float | np.datetime64 | datetime.datetime | None = None,
    level: float = 0.95,
    n_replicates: int = 10_000,
    seed: int | Sequence[int] | None = None,
) -> Interval:
    """The estimate of the target's mean reward with its percentile interval.

    The time from `start` to `end` (by default the first and the last row) is cut
    into blocks of `minutes`, empty blocks included; the rows of `log` must lie in
    at least `MIN_BLOCKS` of them. A replicate draws as many blocks as there are,
    with replacement, and recomputes the estimate from the sums over the blocks
    drawn. With `reference`, an on-policy log, the estimate is the ratio of the
    target's estimate to the reference's mean reward, and a replicate draws the same
    blocks in both logs. Replicate i draws from `numpy.random.default_rng([*seed, i])`.
    `start` and `end` are datetime64, seconds or datetimes, such as a pandas Timestamp,
    taken in UTC where they have a time zone.

    With `minutes="impressions"` the impressions of the log are resampled in place of
    blocks of time, each with all its rows, as `coverage_check` does for the unit of that
    name: for a log whose `impression` is a user's id, users. A replicate draws as many
    impressions as the log has, and then, from the same generator, as many of the
    reference as it has. The time grows with the number of impressions.
    """
    if estimator not in ESTIMATORS:
        raise ValueError(f"estimator must be 'ips' or 'snips', got {estimator!r}")
    if not 0 < level < 1:
        raise ValueError(f"level must be between 0 and 1, got {level}")
    n_replicates = _integer("n_replicates", n_replicates)
    if n_replicates < 1:
        raise ValueError(f"n_replicates must be at least 1, got {n_replicates}")
    seed = _seed(seed)
    logs = {"log": log}
    if reference is not None:
        if reference.propensity is not None:
            raise ValueError("the reference is an on-policy log: give it no propensity or target")
        if not reference.reward.any():
            raise ValueError("the reference has no reward, so its mean reward is 0")
        logs["reference"] = reference
    block, n_blocks = blocks(logs, minutes, start, end)

    def sums(name, columns):
        return np.stack([np.bincount(block[name], c, n_blocks[name]) for c in columns], axis=1)

    w = log.weight
    s = [sums("log", (w * log.reward, w, np.ones(len(log))))]
    if reference is not None:
        s.append(sums("reference", (reference.reward, np.ones(len(reference)))))
        if minutes != "impressions":  # the same blocks in both logs
            s = [np.hstack(s)]
    estimate = ratio(np.concatenate([x.sum(axis=0) for x in s]), estimator)
    if not np.isfinite(estimate):
        raise ValueError("the target gives no weight to any row")
    if not (w * log.reward).any():
        raise ValueError("the log has no reward that the target gives weight to")

    replicates = np.concatenate(
        [
            ratio(_summed(seed, done, min(CHUNK, n_replicates - done), s), estimator)
            for done in range(0, n_replicates, CHUNK)
        ]
    )
    defined = replicates[np.isfinite(replicates)]
    undefined = n_replicates - len(defined)
    if undefined > n_replicates / 100:
        raise ValueError(
            f"{undefined:,} replicates of {n_replicates:,} are undefined, over 1%: "
            "their blocks hold no rows, with SNIPS no weight, or no reward of the reference"
        )
    ids = {name: _ids("impression", x) for name, x in logs.items()}
    by_time = None if minutes == "impressions" else block["log"]
    mean, within = mean_weight(w, log.propensity, ids["log"], by_time)
    said = astray(mean, *within)
    for name, x in logs.items():
        action = _ids("action", x)
        if ids[name] is None and x.impression is not None:
            by = ", and `mean_weight_range` goes by blocks of time alone" * (name == "log")
            said.append(
                f"{unusable('impression', name, x)}. Until then no copies of rewarded rows are "
                f"looked for in the {name}, `equal_rewards` is nan{by}"
            )
        if action is None and x.action is not None:
            said.append(
                f"{unusable('action', name, x)}. Until then copies of rewarded rows can stay "
                f"unseen in the {name} where a user has several rows at one time"
            )
        said += twice(name, x, ids[name], action) or []
    # rounded so that a level of 0.95 gives the percentiles 2.5 and 97.5 exactly
    tail = round(50 * (1 - level), 12)
    low, high = np.percentile(defined, [tail, 100 - tail])
    for text in said:  # for those who read no more than the two ends (D017, D019)
        warnings.warn(text, stacklevel=2)
    return Interval(
        float(estimate),
        float(low),
        float(high),
        replicates,
        n_blocks["log"],
        undefined,
        seed,
        effective(w),
        mean,
        within,
        equal_rewards(logs, ids, float(estimate), estimator),
        tuple(said),
    )


def blocks(logs, minutes, start=None, end=None):
    """The code of each row's block, or impression, and how many of them there are, by log."""
    if minutes == "impressions":
        if start is not None or end is not None:
            raise ValueError("minutes='impressions' takes no start or end: it cuts no time")
        for name, x in logs.items():
            if x.impression is None:
                raise ValueError(
                    f"minutes='impressions' needs the impression of each row of the {name}"
                )
        block = {name: codes("impression", {name: x.impression}) for name, x in logs.items()}
        n_blocks = {name: int(b.max()) + 1 for name, b in block.items()}
        if n_blocks["log"] < MIN_BLOCKS:
            raise ValueError(
                f"the log has {n_blocks['log']} impressions; block_interval needs at least "
                f"{MIN_BLOCKS}, as with fewer its 95% intervals cover less than 90% of the time"
            )
    elif isinstance(minutes, str):
        raise ValueError(f"minutes must be a number or 'impressions', got {minutes!r}")
    else:
        first, length, n = clock(logs, minutes, start, end)
        block = {name: (_us(x.time) - first) // length for name, x in logs.items()}
        n_blocks = dict.fromkeys(logs, n)
        held = np.count_nonzero(np.bincount(block["log"]))
        if held < MIN_BLOCKS:
            do = (
                "Shorter blocks give more of them, and coverage_check shows how often the "
                "intervals of a block length cover on this log"
            )
            if np.ptp(block["log"]) >= MIN_BLOCKS:  # as of a weekly mailing, or a log in two parts
                do = (
                    "Its rows come at few times, with gaps between them. Where all rows of a time "
                    "come at once, as with a mailing, shorter blocks do not help: resample users, "
                    "with their id as `impression` and minutes='impressions'. What comes out holds "
                    "for these times, and at others the actions can do better or worse. Where they "
                    "are spread over hours or days, shorter blocks give more of them"
                )
            raise ValueError(
                f"the log has rows in {held} of its blocks of {minutes} minutes; block_interval "
                f"needs at least {MIN_BLOCKS}, as with fewer its 95% intervals cover less than "
                f"90% of the time. {do}"
            )
    return block, n_blocks


def effective(w):
    """The effective sample size of the weights `w`, by Kish; 0 where all are 0."""
    return float(w.sum() ** 2 / (w**2).sum()) if w.any() else 0.0


def _ids(column, log):
    """The code of each row's label, or None without labels or where they cannot be sorted:
    blocks of time do not need them."""
    x = getattr(log, column)
    try:
        return None if x is None else codes(column, {"log": x})
    except (TypeError, ValueError):
        return None


def unusable(column, name, log):
    """Why `_ids` gives None for the labels of a log, and what to do (docs/DECISIONS.md, D029 and
    D030)."""
    lost = missing(getattr(log, column))
    if lost.any():
        return (
            f"`{column}` is missing in {lost.sum():,} of the {len(log):,} rows of the {name}, "
            f"first in row {lost.argmax()}. {GIVE[column]}"
        )
    try:
        codes(column, {name: getattr(log, column)})
    except (TypeError, ValueError) as error:
        return str(error)


def astray(mean, low, high, column="target", where=""):
    """What to say of a mean weight outside its range (docs/DECISIONS.md, D014 and D019). `column`
    holds the policy whose weights they are, and `where` names it and its rows if there are more."""
    if low <= mean <= high:
        return []
    whose, policy = {"target": ("target", "new"), "current": ("current policy", "current")}[column]
    never = f" for actions of the {whose} that the logging policy never took," * (mean < 1)
    return [
        f"the mean weight{where} is {mean:.3f}, where right probabilities keep it within "
        f"{low:.3f} to {high:.3f}: "
        "neither the estimate nor its interval can be trusted, whatever the labels of "
        "`coverage_check` say. Look at the propensity column (the probability with which the "
        "logging policy took the logged action at that time, in its own row and not clipped),"
        f"{never} at the {column} column (the {policy} policy's probability of the same action) "
        "and for "
        "rows left out of the log. If the logging policy drew an action once and kept it for a "
        "user or for hours, the probabilities can be right and the interval too narrow: resample "
        "users, with their id as `impression`, or blocks at least that long, with `start` at a "
        "draw. Neither will do with fewer than 12 draws"
    ]


def twice(name, log, impression, action):
    """What to say where rows alike in all but the reward are mostly pairs of rewarded ones with
    the same reward, and rewards are too few for chance to pair them, or the other rows are hardly
    ever alike (docs/DECISIONS.md, D016, D017 and D049). `impression` and `action` hold the code of
    each row, or None: without the impressions no rows are alike. The estimate is divided by the
    mean of the reference, so copies there move it the other way, as copies of amounts below 0 do.

    None where only the action of each row, which the log does not give, could tell copies from
    rows shown at one time (D030)."""
    rewarded = log.reward != 0
    if impression is None:
        return []
    columns = [log.reward, log.weight, impression, log.time]
    if action is not None:
        columns.append(action)
    order = np.lexsort(columns)
    same, *others = (x[order][1:] == x[order][:-1] for x in columns)
    alike, pair = np.logical_and.reduce(others), rewarded[order][1:]
    copies = alike & same & pair
    k, n = int(copies.sum()), int(rewarded.sum())
    chance = int(alike.sum()) - k  # pairs of rows alike that are no copies
    if k < COPIES or k <= 0.01 * n:
        return []
    if rewarded.mean() > SELDOM:
        if k * (len(log) - n) <= TIMES * n * (chance + 1):
            return []
    elif k <= chance:
        return None if action is None else []
    adds = log.weight * log.reward
    high = (adds[order][1:][copies].mean() > adds.mean()) == (name == "log")
    if (log.reward[rewarded] == 1).all():
        rest = (
            "clicks or of order lines: the estimate is then too "
            f"{'high' if high else 'low'}. Remove the copies"
        )
    else:
        rest = (
            "order lines. If each copy repeats the order's total, the estimate is too "
            f"{'high' if high else 'low'}: keep one. If each holds its own line's amount, sum "
            "them into one row"
        )
    return [
        f"{k:,} of the {n:,} rewarded rows of the {name} {COPIED}, with "
        f"its impression{', action' if action is not None else ''} and time, as after a join with "
        f"a table of {rest}"
    ]


def equal_rewards(logs, ids, estimate, estimator):
    """How many equal parts would spread the estimate as the parts of the log do: the squared
    sum of their squares over the sum of their fourth powers (docs/DECISIONS.md, D015).

    A part is what an impression, or a row without one, adds to the estimate less what it
    would add at the mean, to first order, whatever is resampled. `ids` holds the code of each
    row's impression, or None.
    """
    w, on = logs["log"].weight, logs.get("reference")
    value = estimate if on is None else estimate * on.reward.mean()
    size = np.ones(len(w)) if estimator == "ips" else w
    parts = {"log": (w * logs["log"].reward - value * size) / size.sum()}
    if on is not None:
        parts["reference"] = estimate * (on.reward - on.reward.mean()) / len(on)
    for name, x in parts.items():
        if ids[name] is not None:
            parts[name] = np.bincount(ids[name], x)
        elif logs[name].impression is not None:  # ids that cannot be sorted
            return math.nan
    squares = np.concatenate(list(parts.values())) ** 2
    return float(squares.sum() ** 2 / (squares @ squares)) if squares.any() else math.nan


def mean_weight(w, b, impression=None, block=None, together=None):
    """The mean of the weights `w` of rows logged with the propensities `b`, None on an
    on-policy log, and the range in which right probabilities keep it.

    `impression` and `block` hold the code of each row's impression and block of time. The
    rows of an impression may share one draw of the action (docs/DECISIONS.md, D014). How many of
    them act as one is taken from their weights, unless `together` says it.
    """
    if b is None:
        return 1.0, (1.0, 1.0)
    odds = 1 - b
    np.divide(b, odds, out=odds, where=odds > 0)
    n, off, units = len(w), w - 1, [x for x in (impression, block) if x is not None]
    size, mean = [np.bincount(x) for x in units], float(1 + off.mean())

    def error():
        """Of the mean of `off`, and how many rows of an impression act as one."""
        centre, squares, alike = off.mean(), off @ off, together or 1.0
        if together is None and impression is not None and squares:
            alike = max(alike, (np.bincount(impression, off) ** 2).sum() / squares)
        # at least the variance that the logged action gives against all the others
        least = alike * np.einsum("i,i,i", off, off, odds)
        spread = [least, squares - n * centre**2]
        for unit, rows in zip(units, size, strict=True):
            rest = 1 - rows / n
            moved = np.bincount(unit, off) - centre * rows  # over `rest`, by leaving a unit out
            moved = np.divide(moved, rest, out=np.full(len(rows), np.inf), where=rest > 0)
            spread.append(moved @ moved)
        return math.sqrt(max(spread)) / n, alike

    # Weights are never below 0: rows that chance kept out of the log can only lower the mean.
    sd, alike = error()
    low = 1 - max(ROUNDING, ERRORS * sd + UNSEEN * alike / (n * b.min()))
    # A few heavy weights can raise it. Cut at any height, its expected value is at most 1.
    np.minimum(off, math.sqrt(n) - 1, out=off)
    high = mean - float(off.mean()) + max(ROUNDING, ERRORS * error()[0])
    return mean, (float(max(low, 0)), high)


def two_blocks(block, minutes):
    """Stop unless the rows of the log lie in at least two blocks of `minutes`."""
    if len(np.unique(block)) < 2:
        raise ValueError(f"the log has rows in 1 block; it needs at least 2 (minutes: {minutes})")


def ratio(s, estimator):
    """IPS or SNIPS from sums (weight x reward, weight, rows[, reward, rows]) on the last axis.

    With the two columns of a reference, divided by the reference's mean reward.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        value = s[..., 0] / s[..., 2 if estimator == "ips" else 1]
        if s.shape[-1] == 5:
            value = value / (s[..., 3] / s[..., 4])
    return value


def clock(logs, minutes, start, end):
    """Start in microseconds, block length in microseconds and number of blocks."""
    if not minutes > 0:
        raise ValueError(f"minutes must be above 0, got {minutes}")
    length = round(minutes * 60 * US)
    times = {name: _us(log.time) for name, log in logs.items()}
    if start is None:
        first = min(t.min() for t in times.values())
    else:
        first = _moment("start", start)
    if end is None:
        last = max(t.max() for t in times.values()) + 1
    else:
        last = _moment("end", end)
    for name, t in times.items():
        for bad, rule in ((t < first, "before start"), (t >= last, "not before end")):
            if bad.any():
                raise ValueError(f"time[{int(np.argmax(bad))}] of the {name} is {rule}")
    return int(first), length, int(-(-(last - first) // length))


def _moment(name, x):
    """`start` or `end` in microseconds; a datetime in UTC where it has a time zone."""
    if isinstance(x, datetime.datetime):
        if x.tzinfo is not None:
            x = x.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        x = np.datetime64(x, "us")
    return _us(to_time(name, [x]))[0]


def _us(time):
    return time.astype(np.int64)


def _summed(seed, first, n, s):
    """The sums over the blocks drawn in replicates first to first + n - 1, of each table
    `s[k][block, column]`, side by side.

    Where n x blocks is above `CELLS`, the counts are drawn in parts of about equal
    size, so that no part holds a lone replicate: numpy would sum it by another path
    than a matrix product, to another last bit.
    """
    sizes = [len(x) for x in s]
    parts = np.array_split(np.arange(first, first + n), min(n, -(-n * sum(sizes) // CELLS)))
    return np.concatenate(
        [
            np.hstack([d @ x for d, x in zip(_drawn(seed, p[0], len(p), sizes), s, strict=True)])
            for p in parts
        ]
    )


def _drawn(seed, first, n, sizes):
    """How often each block is drawn in replicates first to first + n - 1, by table: as
    many draws from each table as it has blocks, one table after the other.

    As floats, written row by row into one array a table, so that the product with the
    sums makes no copy.
    """
    p = [np.full(size, 1 / size) for size in sizes]
    drawn = [np.empty((n, size)) for size in sizes]
    for row, i in enumerate(range(first, first + n)):
        rng = np.random.default_rng([*seed, i])
        for d, size, each in zip(drawn, sizes, p, strict=True):
            d[row] = rng.multinomial(size, each)
    return drawn


def _integer(name, value):
    """`value` as an int: an int, a numpy integer or a 0-d array of one, not a float."""
    try:
        return operator.index(value)
    except TypeError:
        raise ValueError(f"{name} must be an integer, got {value!r}") from None


def _seed(seed: Any) -> tuple[int, ...]:
    if seed is None:
        return (cast(int, np.random.SeedSequence().entropy),)
    values = (seed,) if np.ndim(seed) == 0 else tuple(seed)
    if not values or not all(isinstance(v, int | np.integer) and v >= 0 for v in values):
        raise ValueError(f"seed must be a non-negative integer or a sequence of them, got {seed!r}")
    return tuple(int(v) for v in values)
