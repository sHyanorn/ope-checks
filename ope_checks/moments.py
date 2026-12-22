"""Second moments of the click model: the calibration and the predicted coverage.

Nothing here generates a click. A quantity is linearised as a sum over rows of
a_i c_i minus a centring c_i, one `Part` per log; its variance follows from the
probabilities that two rows are both clicked (`ope_checks.model.draw`). Lengths of
time are in minutes: `span` is the period's, `step` its shortest block's.
"""

import math
from dataclasses import dataclass

import numpy as np

from ope_checks.model import MINUTE_US

Z = 1.959963984540054  # 97.5th percentile of the standard normal


@dataclass(frozen=True)
class Layout:
    """The rows of a log cut into atoms: the rows of one impression in one step of the grid."""

    atom: np.ndarray  # [row]
    impression: np.ndarray  # [atom]
    step: np.ndarray  # [atom]
    session: np.ndarray | None  # [atom]
    long: np.ndarray | None  # [atom]


def layout(log, groups=None):
    steps = int(log.step.max()) + 1
    key, atom = np.unique(log.impression * steps + log.step, return_inverse=True)
    impression = key // steps
    session = None if groups is None else groups.session[impression]
    long = None if groups is None or groups.long is None else groups.long[session]
    return Layout(atom, impression, key % steps, session, long)


@dataclass(frozen=True)
class Part:
    x: np.ndarray  # [atom] sum of a q
    mean: np.ndarray  # [atom] sum of a q - centring: the expected contribution
    x2: float  # sum over rows of (a q)^2
    v0: float  # sum over rows of a^2 q (1 - q): the variance under independence
    rows_mean2: float  # sum over rows of (a q - centring)^2
    lay: Layout
    excess: tuple  # (e_I, e_S, e_L)


def part(lay, q, a, centring, excess=(0, 0, 0)):
    aq, n = a * q, len(lay.impression)
    return Part(
        x=np.bincount(lay.atom, aq, n),
        mean=np.bincount(lay.atom, aq - centring, n),
        x2=float((aq**2).sum()),
        v0=float((a * aq * (1 - q)).sum()),
        rows_mean2=float(((aq - centring) ** 2).sum()),
        lay=lay,
        excess=excess,
    )


def _squares(x, *ids):
    """Sum, over the sets of atoms that share every id, of the squared sum of x."""
    key = ids[0]
    for i in ids[1:]:
        key = key * (int(i.max()) + 1) + i
    return float((np.bincount(np.unique(key, return_inverse=True)[1], x) ** 2).sum())


def variance(p, unit=None):
    """Variance of the part's sum over each unit, added over the units.

    `unit[atom]` cuts the log into pieces whose sums are taken separately, so
    only pairs of rows inside one unit count. Without it the log is one unit.
    """
    ids = () if unit is None else (unit,)
    e_i, e_s, e_l = p.excess
    total, inner = p.v0, 0.0
    for e, group in ((e_i, p.lay.impression), (e_s, p.lay.session), (e_l, p.lay.long)):
        if not e:
            break
        pairs = _squares(p.x, group, *ids) - p.x2
        total += e * (pairs - inner)
        inner = pairs
    return total


def true_variance(parts):
    return sum(variance(p) for p in parts)


def known_variance(parts):
    """Variance of the parts' expected value, relative to it, between draws of the
    impressions: it moves with the actions taken and the weights, not with the rewards."""
    return sum(float((np.bincount(p.lay.impression, p.mean) ** 2).sum()) for p in parts)


def bootstrap_variance(parts, unit, *, span, step):
    """Expected variance of the replicates under a resampling unit.

    `unit` is "rows", "impressions" (each log on its own) or a block length in
    minutes (the same blocks in every log).
    """
    if unit == "rows":
        return sum(p.v0 + p.rows_mean2 for p in parts)
    if unit == "impressions":
        return sum(
            variance(p, p.lay.impression)
            + float((np.bincount(p.lay.impression, p.mean) ** 2).sum())
            for p in parts
        )
    k = unit // step
    mean = np.sum([np.bincount(p.lay.step // k, p.mean, span // step // k) for p in parts], axis=0)
    return sum(variance(p, p.lay.step // k) for p in parts) + float((mean**2).sum())


def coverage(variance_ratio):
    """Coverage of a nominal 95% interval whose variance is `variance_ratio` times the true
    one and that is otherwise right (normal approximation)."""
    return math.erf(Z * math.sqrt(variance_ratio) / 2**0.5)


def predicted_coverage(parts, unit, *, span, step):
    return coverage(bootstrap_variance(parts, unit, span=span, step=step) / true_variance(parts))


def quantity_parts(random, bts, q_random, q_bts, lay_random, lay_bts, excess_random, excess_bts):
    """The parts of each quantity, and their true values.

    `random` is the logged log and `bts` the on-policy one. Without `bts` the
    quantities are IPS and SNIPS; with it, also their ratios to the on-policy value.
    """
    w = random.weight
    n_star = float((w * q_random).sum())
    a = w / n_star
    r_rows = part(lay_random, q_random, a, np.full(len(w), 1 / len(w)), excess_random)
    r_weights = part(lay_random, q_random, a, w / w.sum(), excess_random)
    if bts is None:
        parts = {"ips": [r_rows], "snips": [r_weights]}
        return parts, {"ips": n_star / len(w), "snips": n_star / float(w.sum())}
    c_star = float(q_bts.sum())
    b = part(
        lay_bts,
        q_bts,
        np.full(len(q_bts), -1 / c_star),
        np.full(len(q_bts), -1 / len(q_bts)),
        excess_bts,
    )
    v_on, ips = c_star / len(q_bts), n_star / len(w)
    parts = {"ips_ratio": [r_rows, b], "snips_ratio": [r_weights, b], "ips": [r_rows], "v_on": [b]}
    truth = {
        "ips_ratio": ips / v_on,
        "snips_ratio": n_star / float(w.sum()) / v_on,
        "ips": ips,
        "v_on": v_on,
    }
    return parts, truth


def solve(target, numerator, denominator):
    """e with numerator(e) / denominator(e) = target, both linear in e, as (value at 0, at 1)."""
    (n0, n1), (d0, d1) = numerator, denominator
    return (target * d0 - n0) / ((n1 - n0) - target * (d1 - d0))


def variance_ratio_moments(log, q, session, e_i, minutes, *, span):
    """Expectations behind `variance_ratio` on one log.

    Returns the expected numerator and the expected denominator, each summed
    over the pairs of blocks that the statistic keeps and each as (value
    without sessions, value at e_S = 1); both are linear in e_S.
    """
    mu = np.bincount(log.impression, q)  # expected clicks of an impression
    s2 = np.bincount(log.impression, q**2)
    own = mu - s2 + e_i * (mu**2 - s2)  # variance of its clicks
    block = log.start // (minutes * MINUTE_US)
    n_blocks = span // minutes
    g = np.bincount(block, minlength=n_blocks)
    n = np.bincount(block, log.size, n_blocks)

    def shared(x, unit, n_units):
        """By unit: the sum of x_g x_h over pairs of its impressions in one session."""
        _, cell = np.unique(session * n_units + unit, return_inverse=True)
        by_cell = np.bincount(cell, x)
        of_cell = np.zeros(len(by_cell), np.int64)
        of_cell[cell] = unit
        return np.bincount(of_cell, by_cell**2, n_units) - np.bincount(unit, x**2, n_units)

    with np.errstate(invalid="ignore", divide="ignore"):
        rate = np.bincount(block, mu, n_blocks) / n
        within = np.bincount(block, own, n_blocks) / n**2
        spread = np.bincount(block, (mu - rate[block] * log.size) ** 2, n_blocks) / n**2
        # The statistic estimates a block's variance from the spread of its impressions,
        # which misses what impressions of one session have in common.
        missed = shared(mu, block, n_blocks) / ((g - 1) * n**2)
        signed = np.where(block % 2 == 0, 1, -1) * mu / n[block]
    between = shared(signed, block // 2, n_blocks // 2)
    kept = (g.reshape(-1, 2) >= 2).all(axis=1)
    rate, within, spread, missed = (x.reshape(-1, 2)[kept] for x in (rate, within, spread, missed))
    numerator = float(((rate[:, 0] - rate[:, 1]) ** 2).sum() + within.sum())
    denominator = float(within.sum() + spread.sum())
    return (
        (numerator, numerator + float(between[kept].sum())),
        (denominator, denominator - float(missed.sum())),
    )


def variance_ratio(start, clicks, rows, minutes, small_sample=True, *, span):
    """Variance of the difference in click rate between adjacent time blocks, over the
    variance it would have if impressions were independent.

    `start`, `clicks` and `rows` are, by impression, the time of the first row in
    microseconds since the start of the period, the sum of clicks and the number of
    rows. The period is cut into blocks of `minutes`, and the blocks are paired
    without overlap: the first with the second, the third with the fourth. The
    numerator sums the squared difference of the two click rates over the pairs.
    The denominator sums, over the same pairs, the two blocks' variance of a click
    rate with impressions as independent clusters: for a block of G impressions,
    G / (G - 1) times the sum over them of (clicks - rate x rows) squared, over
    the squared rows of the block. A pair with a block of fewer than two
    impressions is left out.

    Without `small_sample` the factor G / (G - 1) is dropped and only pairs with
    an empty block are left out. That ratio exceeds 1 for independent impressions
    when blocks hold few of them.
    """
    block = start // (minutes * MINUTE_US)
    n_blocks = span // minutes
    g = np.bincount(block, minlength=n_blocks)
    n, total = np.bincount(block, rows, n_blocks), np.bincount(block, clicks, n_blocks)
    with np.errstate(invalid="ignore", divide="ignore"):
        rate = total / n
        variance = np.bincount(block, (clicks - rate[block] * rows) ** 2, n_blocks) / n**2
        if small_sample:
            variance *= g / (g - 1)
    rate, variance = (x.reshape(-1, 2) for x in (rate, variance))
    kept = (g.reshape(-1, 2) >= (2 if small_sample else 1)).all(axis=1)
    return float(((rate[kept, 0] - rate[kept, 1]) ** 2).sum() / variance[kept].sum())
