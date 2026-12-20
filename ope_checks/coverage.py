"""How often intervals cover, on simulated rewards for the rows of a user's log.

The rows keep their times, actions, impressions and weights. Rewards are drawn at
each action's observed rate, once independently and once with the dependence
that the observed rewards show: within an impression and within synthetic
sessions of a few minutes, with strengths solved from two statistics of the log.
The value of the estimate is then known, and the share of data sets whose 95%
interval holds it can be counted for each resampling unit.
"""

import dataclasses
import math
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from ope_checks import model, moments, reading
from ope_checks.intervals import MIN_BLOCKS, _integer, _seed, two_blocks
from ope_checks.log import Log
from ope_checks.resampling import Resampler

SCENARIOS = ("independent", "dependent")
LONG_MINUTES = 360  # blocks of the test for dependence longer than the sessions (D007)


@dataclass(frozen=True)
class Coverage:
    """Of nominal 95% intervals under one resampling unit, over the simulated data sets.

    `wilson` is the 95% interval of the coverage; `label` reads it against 0.925 to
    0.975: adequate, under-covers, over-covers or unresolved. `predicted` is the
    coverage that second moments and a normal approximation predict.
    """

    coverage: float
    wilson: tuple[float, float]
    label: str
    mean_width: float
    predicted: float


@dataclass(frozen=True, eq=False)
class CoverageCheck(Mapping[str | int, Coverage]):
    """The coverage of each unit under the dependence measured in the log.

    As a mapping, unit to `Coverage`. `independent` holds the same with rewards
    drawn independently, `calibration` the strengths, the statistics they were
    solved from, the true value and notes, and `seed` the seed that repeats the check.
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
    n_data_sets: int = 1_000,
    n_replicates: int = 2_000,
    seed: int | Sequence[int] | None = None,
) -> CoverageCheck:
    """Coverage of the 95% intervals of `block_interval` and of row resampling on this log.

    `units` holds "rows", "impressions" and block lengths in whole minutes. The log
    needs `action` and rewards of 0 or 1; so does `reference`, an on-policy log.
    With IPS its time grows with the rewarded rows: on 1,000,000 rows, 6.4% of them
    rewarded, a data set took about 3.7 seconds and the defaults about an hour, while
    `units=(10, 60)` took 11.7 seconds for 308 data sets (docs/timing-1m.txt), the fewest
    from which every number of data sets can show a unit adequate.
    """
    if estimator not in ("ips", "snips"):
        raise ValueError(f"estimator must be 'ips' or 'snips', got {estimator!r}")
    n_data_sets = _integer("n_data_sets", n_data_sets)
    n_replicates = _integer("n_replicates", n_replicates)
    if n_data_sets < 2 or n_replicates < 1:
        raise ValueError("n_data_sets must be at least 2 and n_replicates at least 1")
    seed = _seed(seed)
    logs = _checked(log, reference, units)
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
    # blocks as long as LONG_MINUTES, or on a shorter log as long as gives MIN_BLOCKS of them
    log_span = int(log.time.max().astype(np.int64) - log.time.min().astype(np.int64))
    long = max(1, min(LONG_MINUTES, log_span // (MIN_BLOCKS * model.MINUTE_US)))
    by_long = rows[0].t // (long * model.MINUTE_US)
    by_long = by_long, np.bincount(by_long)

    measured = _measured(rows, clicks, quantity, grid)
    calibration = _calibrate(rows, actions, clicks, quantity, measured, grid, seed)
    understated = calibration.pop("_understated")
    if not reading.can_be_adequate(n_data_sets):
        calibration["notes"].append(
            f"no unit can read as adequate with {n_data_sets} data sets: no share of them has "
            f"its Wilson interval within {reading.BAND[0]} to {reading.BAND[1]}"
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
    out, long_ratios = {}, {}
    for x, scenario in enumerate(SCENARIOS):
        setting = calibration.pop(f"_{scenario}")
        parts, truth = _parts(rows, setting, grid)
        truth = truth[quantity]
        j = ("ips", "snips").index(estimator)  # the place of the estimate among the quantities
        estimate, low, high, sd, long_ratios[scenario] = _simulate(
            resampler, rows, setting, n_data_sets, seed, x, j, by_long
        )
        out[scenario] = {
            unit: _coverage(
                reading.cell(estimate, low[:, u], high[:, u], sd[:, u], truth),
                moments.predicted_coverage(parts[quantity], unit, **grid),
            )
            for u, unit in enumerate(units)
        }
        calibration["truth"] = truth
    if understated:  # the scenario has less dependence than the log, so covers more
        for unit in ("rows", "impressions"):
            c = out["dependent"].get(unit)
            if c is not None and c.label in ("adequate", "over-covers"):
                out["dependent"][unit] = dataclasses.replace(c, label="unresolved")
    # dependence longer than the sessions, or drift, which the scenario does not draw (D007)
    observed = _long_ratio(rows[0].weight, np.flatnonzero(clicks[0]), *by_long)
    bound = float(np.nanquantile(long_ratios["dependent"], 0.99))
    calibration["long_dependence"] = {"minutes": long, "log": observed, "simulated_99th": bound}
    if observed > bound:
        calibration["notes"].append(
            f"the variance of IPS over blocks of {long} minutes, over its variance over rows, "
            f"is {observed:.3g} in the log and at most {bound:.3g} in 99% of the simulated data "
            "sets: the log has dependence longer than the simulated sessions, or drift, which "
            "the check does not draw, so every unit reads as unresolved"
        )
        out["dependent"] = {
            unit: dataclasses.replace(c, label="unresolved") for unit, c in out["dependent"].items()
        }
    return CoverageCheck(out["dependent"], out["independent"], calibration, seed)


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
            raise ValueError(f"reward[{i}] of the {name} is {x.reward[i]}: rewards must be 0 or 1")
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
    actions = _codes("action", {name: x.action for name, x in zip(names, logs, strict=False)})
    at = np.cumsum([0] + [len(x) for x in logs])
    rows = []
    for name, x in zip(names, logs, strict=False):
        t = x.time.astype(np.int64) - first
        if x.impression is None:
            impression = np.arange(len(x))
        else:
            impression = _codes("impression", {name: x.impression})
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


def _codes(column, labels):
    """The code of each label among the distinct labels of the logs in `labels`, by name."""
    try:
        return np.unique(np.concatenate(list(labels.values())), return_inverse=True)[1]
    except TypeError:  # labels that do not sort against each other, as None among strings
        kind = Counter(type(v) for x in labels.values() for v in x).most_common(1)[0][0]
        for name, x in labels.items():
            for i, v in enumerate(x):
                if type(v) is not kind:
                    raise ValueError(
                        f"{column}[{i}] of the {name} is {v!r}, where most labels are "
                        f"{kind.__name__}: labels must be of one type"
                    ) from None
        raise


def _measured(rows, clicks, quantity, grid):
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
    if not all(np.isfinite(v) for x in ratios for v in x.values()):
        raise ValueError(
            "too few impressions per minute to measure how rewards depend on each other"
        )
    return {
        "impressions_over_rows": (variance(lambda r: r.impression) / by_rows) ** 0.5,
        "variance_ratio": ratios,
    }


def _calibrate(rows, actions, clicks, quantity, measured, grid, seed):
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
    sessions, groups = [], []
    for i, (r, ratios) in enumerate(zip(rows, measured["variance_ratio"], strict=True)):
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
        name = f"e_S of the {('log', 'reference')[i]} at {best} minutes"
        sessions.append({"minutes": best, "e": noted(name, tried[best][0], 0, upper)})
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


def _long_ratio(weight, clicked, block, rows):
    """Of IPS on a log with the rows `clicked` rewarded: its bootstrap variance when the
    blocks `block[row]` are resampled over that when rows are, to first order, as the sums
    of the linearised terms w r / sum(w r) - 1 / n over each block and each row compare.
    `rows[b]` is the number of rows in block b."""
    w = weight[clicked]
    n = len(weight)
    by_block = np.bincount(block[clicked], w, len(rows)) / w.sum() - rows / n
    return float((by_block**2).sum() / ((w**2).sum() / w.sum() ** 2 - 1 / n))


def _simulate(resampler, rows, setting, n_data_sets, seed, x, j, by_long):
    """Estimates of quantity `j`, interval ends and standard deviations of the replicates,
    over the data sets of scenario `x`, and the ratio of `_long_ratio` of each data set
    for the blocks and their rows in `by_long`."""
    n_units = len(resampler.units)
    estimate = np.empty(n_data_sets)
    long = np.empty(n_data_sets)
    low, high, sd = (np.empty((n_data_sets, n_units)) for _ in range(3))
    undefined = np.zeros(n_units, np.int64)
    for s in range(n_data_sets):
        rng = np.random.default_rng([*seed, 1, x, s])
        clicked = [
            model.draw(rng, q, r.impression, g, e)
            for r, q, g, e in zip(
                rows, setting["q"], setting["groups"], setting["excess"], strict=True
            )
        ]
        with np.errstate(divide="ignore", invalid="ignore"):  # no reward with weight: nan
            long[s] = _long_ratio(rows[0].weight, clicked[0], *by_long)
        if len(clicked) == 1:
            clicked.append(None)
        with np.errstate(divide="ignore", invalid="ignore"):  # undefined ones are counted
            values, replicates = resampler.replicates(
                *clicked, np.random.default_rng([*seed, 2, x, s])
            )
        estimate[s] = values[j]
        r = replicates[:, :, j]
        bad = ~np.isfinite(r)
        undefined += bad.sum(axis=1)
        r = np.where(bad, np.nan, r)
        low[s], high[s] = np.nanpercentile(r, [2.5, 97.5], axis=1)
        sd[s] = np.nanstd(r, axis=1, ddof=1)
    share = undefined / (n_data_sets * resampler.n)
    for unit, value in zip(resampler.units, share, strict=True):
        if value > 0.01:
            raise ValueError(
                f"under {unit!r}, {value:.1%} of replicates are undefined, over 1%: their "
                "draws hold no rows, with SNIPS no weight, or no reward of the reference"
            )
    return estimate, low, high, sd, long


def _coverage(cell, predicted):
    return Coverage(
        cell["coverage"], tuple(cell["wilson"]), cell["label"], cell["mean_width"], predicted
    )
