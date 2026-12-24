"""How often intervals cover, on simulated rewards for the rows of a user's log.

The rows keep their times, actions, impressions and weights. Rewards are drawn at
each action's observed rate, once independently and once with the dependence
that the observed rewards show: within an impression and within synthetic
sessions of a few minutes, with strengths solved from two statistics of the log.
The value of the estimate is then known, and the share of data sets whose 95%
interval holds it can be counted for each resampling unit.
"""

import copy
import dataclasses
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from ope_checks import model, moments, reading
from ope_checks.intervals import _integer, _seed, effective, mean_weight, two_blocks
from ope_checks.log import Log, codes
from ope_checks.resampling import Resampler

SCENARIOS = ("independent", "dependent")
# With more than this share of a log's rows in impressions that last longer than any
# session, the log is drawn without sessions (docs/DECISIONS.md, D009).
MOST = 0.5
# Below this share of the rows, a note gives the effective sample size (D013).
LOW_ESS = 0.1
# For the notes on rewards twice in the log or missing at its end (D016): the most rows that
# may be rewarded and the fewest copies for the one, the fewest rewards missing for the other.
SELDOM, COPIES, LATE = 0.2, 5, 30


@dataclass(frozen=True)
class Coverage:
    """Of nominal 95% intervals under one resampling unit, over the simulated data sets.

    `wilson` is the 95% interval of the coverage; `label` reads it against 0.925 to
    0.975: adequate, under-covers, over-covers or unresolved. `predicted` is the
    coverage that second moments and a normal approximation predict, and nan for an
    interval of one's own.
    """

    coverage: float
    wilson: tuple[float, float]
    label: str
    mean_width: float
    predicted: float


@dataclass(frozen=True, eq=False)
class CoverageCheck(Mapping[str | int, Coverage]):
    """The coverage of each unit under the dependence measured in the log.

    As a mapping, unit, or name of an interval of one's own, to `Coverage`.
    `independent` holds the same with rewards drawn independently, `calibration` the
    strengths, the statistics they were solved from, the known value (`truth`) with the
    spread that the draw of the rows gives it (`truth_sd`), the mean weight with the range
    that right probabilities keep it in, and notes, and `seed` the seed that repeats the
    check.
    """

    dependent: dict[str | int, Coverage]
    independent: dict[str | int, Coverage]
    calibration: dict[str, Any]
    seed: tuple[int, ...]

    def __getitem__(self, unit: str | int) -> Coverage:
        return self.dependent[unit]

    def __iter__(self) -> Iterator[str | int]:
        return iter(self.dependent)

    def __len__(self) -> int:
        return len(self.dependent)


def coverage_check(
    log: Log,
    *,
    units: Sequence[str | int] = ("rows", 10, 60),
    reference: Log | None = None,
    estimator: Literal["ips", "snips"] = "ips",
    intervals: Mapping[str, Callable[..., tuple[float, float]]] | None = None,
    n_data_sets: int = 1_000,
    n_replicates: int = 2_000,
    seed: int | Sequence[int] | None = None,
) -> CoverageCheck:
    """Coverage of the 95% intervals of `block_interval` and of row resampling on this log.

    `units` holds "rows", "impressions" and block lengths in whole minutes; where the
    log's `impression` is a user's id, "impressions" resamples users. The log needs
    `action` and rewards of 0 or 1; so does `reference`, an on-policy log.
    With IPS its time grows with the rewarded rows: on 1,000,000 rows, 6.4% of them
    rewarded, a data set took about 3.7 seconds and the defaults about an hour, while
    `units=(10, 60)` took 22.8 seconds for the 1,000 data sets (docs/timing-1m.txt).

    `intervals` holds intervals of one's own by name, each a function that takes a `Log`,
    and the reference as a second one where there is one, and returns the two ends of its
    95% interval for the value that `estimator` estimates. It is called on every data set
    of both scenarios, twice `n_data_sets` times, with the simulated rewards. It must take
    the rewards from the log it is given, keep nothing from one call to the next, and draw
    from a fixed seed if it draws; the arrays it gets are read-only.
    """
    if estimator not in ("ips", "snips"):
        raise ValueError(f"estimator must be 'ips' or 'snips', got {estimator!r}")
    n_data_sets = _integer("n_data_sets", n_data_sets)
    n_replicates = _integer("n_replicates", n_replicates)
    if n_data_sets < 2 or n_replicates < 1:
        raise ValueError("n_data_sets must be at least 2 and n_replicates at least 1")
    seed = _seed(seed)
    logs = _checked(log, reference, units)
    own = dict(intervals or {})
    for name in own:
        if not isinstance(name, str) or name in ("rows", "impressions"):
            raise ValueError(f"an interval needs a name of its own, got {name!r}")
    lengths = [u for u in units if not isinstance(u, str)]
    step = math.gcd(10, *lengths)
    period = math.lcm(20, *lengths)  # the variance ratio pairs blocks of 10 minutes
    first = min(x.time.min() for x in logs).astype(np.int64)
    for m in lengths:
        two_blocks((log.time.astype(np.int64) - first) // (m * model.MINUTE_US), m)
    last = max(x.time.max() for x in logs).astype(np.int64)
    span = -(-(last - first + 1) // (period * model.MINUTE_US)) * period
    rows, actions, clicks = _rows(logs, first, step)
    quantity = estimator + ("_ratio" if reference is not None else "")
    grid = {"span": int(span), "step": step}

    mean, (low, high) = mean_weight(
        log.weight,
        log.propensity,
        None if log.impression is None else rows[0].impression,
        rows[0].t // (max(lengths) * model.MINUTE_US) if lengths else None,
    )
    said = [_wrong(mean, low, high)] if not low <= mean <= high else []
    for name, x, r, a in zip(("log", "reference"), logs, rows, actions, strict=False):
        said += _twice(name, x, r, a) + _late(name, x, r)
    lasting = [_lasting(r) for r in rows]
    try:
        measured = _measured(logs, rows, clicks, quantity, lasting, grid)
        calibration = _calibrate(rows, actions, clicks, quantity, measured, lasting, grid, seed)
    except ValueError as error:  # a fault in the log can be what stops it
        if not said:
            raise
        raise ValueError(f"{error}. Besides, {'. And '.join(said)}") from error
    calibration |= {"mean_weight": mean, "mean_weight_range": (low, high)}
    understated = calibration.pop("_understated")
    calibration["notes"][:0] = said
    if not reading.can_be_adequate(n_data_sets):
        calibration["notes"].append(
            f"no unit can read as adequate with {n_data_sets} data sets: no share of them has "
            f"its Wilson interval within {reading.BAND[0]} to {reading.BAND[1]}"
        )
    ess = effective(log.weight)
    if ess < LOW_ESS * len(log):
        calibration["notes"].append(
            f"the effective sample size of the weights is {ess:,.0f} of {len(log):,} rows, "
            f"{ess / len(log):.1%}: the check knows only the weights that the log holds, and "
            "the heaviest may be missing, so adequate and over-covers cannot be trusted"
        )
    n = {m: span // m for m in lengths}
    resampler = Resampler(
        rows[0],
        rows[1] if len(rows) > 1 else None,
        np.random.default_rng([*seed, 4]),
        n_replicates,
        units=tuple(units),
        multiplicities=lambda m, i: np.random.default_rng([*seed, 3, m, i]).multinomial(
            n[m], np.full(n[m], 1 / n[m])
        ),
        ips_only=estimator == "ips",  # rows for IPS from the rewarded rows (D002)
        **grid,
    )
    out = {}
    for x, scenario in enumerate(SCENARIOS):
        setting = calibration.pop(f"_{scenario}")
        parts, truth = _parts(rows, setting, grid)
        parts, truth = parts[quantity], truth[quantity]
        # The rows are one draw of those the log could hold: the value they are expected
        # to give lies about the known one with this spread (docs/DECISIONS.md, D010).
        spread = moments.known_variance(parts)
        variance = moments.true_variance(parts) + spread
        truth_sd = truth * math.sqrt(spread)
        moved = np.random.default_rng([*seed, 5, x]).standard_normal(n_data_sets)
        known = truth + truth_sd * moved
        j = ("ips", "snips").index(estimator)  # the place of the estimate among the quantities
        estimate, low, high, sd = _simulate(
            resampler, rows, setting, n_data_sets, seed, x, j, logs, own
        )
        expected = [
            moments.coverage(moments.bootstrap_variance(parts, unit, **grid) / variance)
            for unit in units
        ] + [math.nan] * len(own)
        out[scenario] = {
            unit: _coverage(
                reading.cell(estimate, low[:, u], high[:, u], sd[:, u], known), expected[u]
            )
            for u, unit in enumerate([*units, *own])
        }
        calibration |= {"truth": truth, "truth_sd": truth_sd}
    if understated:  # the scenario has less dependence than the log, so covers more
        for unit in ("rows", "impressions", *own):
            c = out["dependent"].get(unit)
            if c is not None and c.label in ("adequate", "over-covers"):
                out["dependent"][unit] = dataclasses.replace(c, label="unresolved")
    return CoverageCheck(out["dependent"], out["independent"], calibration, seed)


def _wrong(mean, low, high):
    """What to say of a mean weight outside its range (docs/DECISIONS.md, D014)."""
    return (
        f"the mean weight is {mean:.3f}, where right probabilities keep it within {low:.3f} to "
        f"{high:.3f}: neither the estimate nor its interval can be trusted, whatever the labels "
        "say. Look at the propensity column (the logging policy's probability of the logged "
        "action, in its own row and not clipped), at the target column (the new policy's "
        "probability of the same action) and for rows left out of the log"
        + (", and for actions of the target that the logging policy never took" * (mean < 1))
    )


def _twice(name, log, r, action):
    """What to say where rows alike in all but the reward are mostly pairs of rewarded ones,
    and rewards are too few for chance to pair them (docs/DECISIONS.md, D016). Without the
    impressions no rows are alike."""
    if log.reward.mean() > SELDOM:
        return []
    columns = (log.reward, r.cell, action, r.impression, r.t)
    order = np.lexsort(columns)
    alike = np.logical_and.reduce([np.diff(x[order]) == 0 for x in columns[1:]])
    pair = log.reward[order]
    k, rewarded = int((alike * pair[1:] * pair[:-1]).sum()), int(pair.sum())
    if k < COPIES or k <= 0.01 * rewarded or 2 * k <= alike.sum():
        return []
    return [
        f"{k:,} of the {rewarded:,} rewarded rows of the {name} are exact copies of another, with "
        "its impression, action and time, as after a join with a table of clicks: the estimate is "
        "then too high. Remove the copies"
    ]


def _late(name, log, r):
    """What to say of a last stretch without a reward that chance does not explain (D016)."""
    order = np.lexsort((log.reward, r.t))  # rows at one time as if its rewards came last
    at = np.flatnonzero(log.reward[order])
    last = len(log) - 1 - at[-1]
    expected = last * len(at) / (at[-1] + 1)
    if expected < LATE or last <= 3 * np.diff(at, prepend=-1).max():
        return []
    hours = (r.t.max() - r.t[order[at[-1]]]) / (60 * model.MINUTE_US)
    return [
        f"the last {last:,} rows of the {name}, over {hours:.3g} hours, hold no reward, where "
        f"{expected:,.0f} would come at the rate before them: rewards that come late may be "
        "missing, and the estimate too low. End the log before the first hour whose rewards are "
        "still coming in"
    ]


def _checked(log, reference, units):
    logs = [log] if reference is None else [log, reference]
    if log.propensity is None:
        raise ValueError("the log needs propensity and target")
    if reference is not None and reference.propensity is not None:
        raise ValueError("the reference is an on-policy log: give it no propensity or target")
    for name, x in zip(("log", "reference"), logs, strict=False):
        if x.action is None:
            raise ValueError(f"the {name} needs the action of each row")
        bad = (x.reward != 0) & (x.reward != 1)
        if bad.any():
            i = int(np.argmax(bad))
            raise ValueError(
                f"reward[{i}] of the {name} is {x.reward[i]}: rewards must be 0 or 1. For amounts, "
                "check whether each row was rewarded (reward != 0), and look at `equal_rewards` of "
                "`block_interval` for the amounts, or cut them at a level fixed before the log "
                "(docs/intervals.md, Amounts)"
            )
        if not (x.weight * x.reward).any():
            raise ValueError(f"the {name} has no reward that the target gives weight to")
    if not units:
        raise ValueError("give at least one unit")
    for unit in units:
        if unit == "impressions" and any(x.impression is None for x in logs):
            raise ValueError("the unit 'impressions' needs the impression of each row")
        if unit not in ("rows", "impressions") and not (
            isinstance(unit, int | np.integer) and unit > 0
        ):
            raise ValueError(f"a unit is 'rows', 'impressions' or whole minutes, got {unit!r}")
    return logs


def _rows(logs, first, step):
    """The rows of each log as `model.Rows`, the code of each row's action and the rewards.

    Rows that share a weight share a cell: resampling rows draws counts of cells.
    """
    names = ("log", "reference")
    actions = codes("action", {name: x.action for name, x in zip(names, logs, strict=False)})
    at = np.cumsum([0] + [len(x) for x in logs])
    rows = []
    for name, x in zip(names, logs, strict=False):
        t = x.time.astype(np.int64) - first
        if x.impression is None:
            impression = np.arange(len(x))
        else:
            impression = codes("impression", {name: x.impression})
        start = np.full(impression.max() + 1, np.iinfo(np.int64).max)
        np.minimum.at(start, impression, t)
        rows.append(
            model.Rows(
                t=t,
                step=t // (step * model.MINUTE_US),
                cell=np.unique(x.weight, return_inverse=True)[1],
                weight=x.weight,
                impression=impression,
                start=start,
                size=np.bincount(impression),
            )
        )
    return rows, np.split(actions, at[1:-1]), [x.reward for x in logs]


def _lasting(r):
    """The share of the rows in impressions that last longer than the longest session."""
    end = np.zeros(len(r.start), np.int64)
    np.maximum.at(end, r.impression, r.t)
    lasts = end - r.start > max(model.SPANS) * model.MINUTE_US
    return float(r.size[lasts].sum() / len(r.t))


def _measured(logs, rows, clicks, quantity, lasting, grid):
    """The statistics of the observed rewards that the strengths are solved from."""

    def variance(unit):
        """Of the logarithm of the estimate, when `unit` of each log is resampled."""
        r, c = rows[0], clicks[0]
        weighted = r.weight * c
        rest = 1 / len(r.t) if quantity.startswith("ips") else r.weight / r.weight.sum()
        z = [(weighted / weighted.sum() - rest, unit(r))]
        if len(rows) > 1:
            b, c = rows[1], clicks[1]
            z.append((1 / len(b.t) - c / c.sum(), unit(b)))
        return sum(float((np.bincount(ids, x) ** 2).sum()) for x, ids in z)

    by_rows = variance(lambda r: np.arange(len(r.t)))
    if by_rows == 0:
        raise ValueError("the estimate is the same in every resample of rows")
    with np.errstate(invalid="ignore", divide="ignore"):
        ratios = [
            {
                m: moments.variance_ratio(
                    r.start, np.bincount(r.impression, c), r.size, m, span=grid["span"]
                )
                for m in (1, 10)
            }
            for r, c in zip(rows, clicks, strict=True)
        ]
    for log, share, x in zip(logs, lasting, ratios, strict=True):
        if share <= MOST and not all(map(np.isfinite, x.values())):
            message = "too few impressions per minute to measure how rewards depend on each other"
            if log.impression is not None:
                message += (
                    ": where the rows of an impression lie within a few minutes of each other, "
                    "leave `impression` out of the log, and the check measures from their times "
                    "how they depend on each other"
                )
            raise ValueError(message)
    return {
        "impressions_over_rows": (variance(lambda r: r.impression) / by_rows) ** 0.5,
        "variance_ratio": ratios,
    }


def _calibrate(rows, actions, clicks, quantity, measured, lasting, grid, seed):
    """Strengths of the dependence, solved as `obd_coverage` solves scenario M."""
    n_actions = int(max(a.max() for a in actions)) + 1
    rate = np.sum(
        [np.bincount(a, c, n_actions) for a, c in zip(actions, clicks, strict=True)], axis=0
    )
    rate = rate / np.sum([np.bincount(a, minlength=n_actions) for a in actions], axis=0)
    q = [rate[a] for a in actions]
    notes = []

    def clipped(e, low, high):
        """e within [low, high]; low if e is not a number."""
        return low if np.isnan(e) else min(max(e, low), high)

    def noted(name, e, low, high):
        if clipped(e, low, high) != e:
            notes.append(f"{name} solved as {e:.4g}, set to {clipped(e, low, high):.4g}")
        return clipped(e, low, high)

    def solved(target, numerator, denominator):
        with np.errstate(divide="ignore", invalid="ignore"):
            return float(moments.solve(np.float64(target), numerator, denominator))

    with_impressions = any(r.size.max() > 1 for r in rows)
    e_i, understated = 0.0, False
    if with_impressions:
        none, one = (
            _parts(rows, {"q": q, "groups": [None] * len(rows), "excess": [e] * len(rows)}, grid)[
                0
            ][quantity]
            for e in ((0, 0, 0), (1, 0, 0))
        )
        by_rows = moments.bootstrap_variance(none, "rows", **grid)
        e_i = solved(
            measured["impressions_over_rows"] ** 2,
            [moments.bootstrap_variance(p, "impressions", **grid) for p in (none, one)],
            (by_rows, by_rows),
        )
        e_i = noted("e_I", e_i, 0, np.inf)
    upper = e_i if with_impressions else 1 / rate.max() - 1
    sessions: list[dict[str, Any]] = []
    groups: list[model.Groups | None] = []
    for i, (r, ratios) in enumerate(zip(rows, measured["variance_ratio"], strict=True)):
        name = ("log", "reference")[i]
        if lasting[i] > MOST:
            sessions.append({"minutes": None, "e": 0.0})
            groups.append(None)
            notes.append(
                f"{lasting[i]:.0%} of the rows of the {name} are in impressions that last more "
                f"than {max(model.SPANS)} minutes, as a user's rounds do: the check draws no "
                "sessions, so no dependence between impressions"
            )
            continue
        tried = {}
        for minutes in model.SPANS:
            rng = np.random.default_rng([*seed, 0, i])
            g = model.groupings(r.start, minutes, None, rng, span=grid["span"])
            at_ten = moments.variance_ratio_moments(r, q[i], g.session, e_i, 10, span=grid["span"])
            solution = solved(ratios[10], *at_ten)
            e_s = clipped(solution, 0, upper)
            (n0, n1), (d0, d1) = moments.variance_ratio_moments(
                r, q[i], g.session, e_i, 1, span=grid["span"]
            )
            tried[minutes] = (solution, (n0 + e_s * (n1 - n0)) / (d0 + e_s * (d1 - d0)), g)
        best = min(tried, key=lambda m: abs(tried[m][1] - ratios[1]))
        # a session strength cut back to its bound: the scenario has less dependence
        understated = understated or not tried[best][0] <= upper
        e_s = noted(f"e_S of the {name} at {best} minutes", tried[best][0], 0, upper)
        sessions.append({"minutes": best, "e": e_s})
        groups.append(tried[best][2])
    if understated:
        notes.append(
            "the scenario has less dependence than the log shows, so adequate and "
            "over-covers of rows and impressions read as unresolved"
        )
    if not with_impressions:
        e_i = max(s["e"] for s in sessions)  # an impression of one row has no pair
    if (1 + e_i) * rate.max() > 1:
        raise ValueError(
            f"the dependence measured (e_I = {e_i:.3g}) is more than click rates up to "
            f"{rate.max():.3g} allow"
        )
    independent = [(0, 0, 0)] * len(rows)
    dependent = [(e_i, s["e"], 0) for s in sessions]
    return {
        "measured": measured,
        "e_impression": e_i,
        "sessions": sessions,
        "notes": notes,
        "_independent": {"q": q, "groups": [None] * len(rows), "excess": independent},
        "_dependent": {"q": q, "groups": groups, "excess": dependent},
        "_understated": understated,
    }


def _parts(rows, setting, grid):
    lays = [moments.layout(r, g) for r, g in zip(rows, setting["groups"], strict=True)]
    pad = [None] * (2 - len(rows))
    return moments.quantity_parts(
        rows[0],
        *(rows[1:] + pad),
        *(setting["q"] + pad),
        *(lays + pad),
        *(setting["excess"] + pad),
    )


def _read_only(log):
    """The log with arrays that cannot be written to; those of `log` still can."""
    log = copy.copy(log)
    for field in dataclasses.fields(log):
        x = getattr(log, field.name)
        if x is not None:
            x = x.view()
            x.flags.writeable = False
            object.__setattr__(log, field.name, x)
    return log


def _rewarded(log, clicked):
    """The rows of `log`, made by `_read_only`, with a reward of 1 in those `clicked`."""
    reward = np.zeros(len(log))
    reward[clicked] = 1
    reward.flags.writeable = False
    log = copy.copy(log)
    object.__setattr__(log, "reward", reward)
    return log


def _ends(name, interval, logs):
    """The two ends that the function `interval` gives on `logs`."""
    low, high = map(float, interval(*logs))
    if not (math.isfinite(low) and math.isfinite(high)):
        raise ValueError(
            f"the interval {name!r} gave the ends {low} and {high}: they must be finite numbers"
        )
    if low > high:
        raise ValueError(
            f"the interval {name!r} gave the ends {low} and {high}, the low one above the high"
        )
    return low, high


def _follows(name, interval, logs, ends):
    """Stop unless the function gives `ends` again on `logs`, and others on other rewards."""

    def same(others):
        # to 1e-9 of the larger end: sums over threads can differ in the last bits
        return np.allclose(others, ends, rtol=0, atol=1e-9 * max(map(abs, ends)))

    if not same(_ends(name, interval, logs)):
        raise ValueError(
            f"the interval {name!r} gave other ends for the same data set when called again: "
            "it must draw from a fixed seed and keep nothing from one call to the next"
        )
    turned = [_rewarded(log, np.flatnonzero(log.reward == 0)) for log in logs]
    try:
        others = _ends(name, interval, turned)
    except Exception:
        # Turned, the rewards can leave no row with weight a reward, and the function may
        # rightly stop. It took the true ones, so it reads the rewards it is given.
        return
    if same(others):
        raise ValueError(
            f"the interval {name!r} gave the same two ends whatever the rewards: it must take "
            "them from the log it is given"
        )


def _simulate(resampler, rows, setting, n_data_sets, seed, x, j, logs=(), own=None):
    """Estimates of quantity `j`, interval ends and standard deviations of the replicates,
    over the data sets of scenario `x`: of the units of `resampler` and then of the
    intervals `own`, by name, on `logs` with the simulated rewards."""
    own, n_units = own or {}, len(resampler.units)
    logs = [_read_only(log) for log in logs] if own else ()
    estimate = np.empty(n_data_sets)
    low, high, sd = (np.full((n_data_sets, n_units + len(own)), np.nan) for _ in range(3))
    undefined = np.zeros(n_units, np.int64)
    for first in range(0, n_data_sets, resampler.together):
        data_sets = range(first, min(first + resampler.together, n_data_sets))
        drawn = []
        for s in data_sets:
            rng = np.random.default_rng([*seed, 1, x, s])
            clicked = [
                model.draw(rng, q, r.impression, g, e)
                for r, q, g, e in zip(
                    rows, setting["q"], setting["groups"], setting["excess"], strict=True
                )
            ]
            simulated = [_rewarded(log, c) for log, c in zip(logs, clicked, strict=False)]
            for u, (name, interval) in enumerate(own.items(), n_units):
                low[s, u], high[s, u] = _ends(name, interval, simulated)
                if x == s == 0:
                    _follows(name, interval, simulated, (low[s, u], high[s, u]))
            if len(clicked) == 1:
                clicked.append(None)
            drawn.append((*clicked, np.random.default_rng([*seed, 2, x, s])))
        with np.errstate(divide="ignore", invalid="ignore"):  # undefined ones are counted
            values, replicates = resampler.each(drawn)
        for s, value, of_units in zip(data_sets, values, replicates, strict=True):
            estimate[s] = value[j]
            r = of_units[:, :, j]
            bad = ~np.isfinite(r)
            undefined += bad.sum(axis=1)
            r = np.where(bad, np.nan, r)
            low[s, :n_units], high[s, :n_units] = np.nanpercentile(r, [2.5, 97.5], axis=1)
            sd[s, :n_units] = np.nanstd(r, axis=1, ddof=1)
    share = undefined / (n_data_sets * resampler.n)
    for unit, value in zip(resampler.units, share, strict=True):
        if value > 0.01:
            raise ValueError(
                f"under {unit!r}, {value:.1%} of replicates are undefined, over 1%: their "
                "draws hold no rows, with SNIPS no weight, or no reward of the reference"
            )
    return estimate, low, high, sd


def _coverage(cell, predicted):
    return Coverage(
        cell["coverage"], tuple(cell["wilson"]), cell["label"], cell["mean_width"], predicted
    )
