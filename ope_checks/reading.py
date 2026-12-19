"""The coverage of simulated intervals, its Wilson interval and its label."""

import numpy as np

from ope_checks.moments import Z

BAND = (0.925, 0.975)  # coverages read as adequate for a nominal 95%


def wilson(k, n):
    """Wilson 95% interval of a proportion of k in n."""
    p, z2 = k / n, Z**2
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z * np.sqrt(p * (1 - p) / n + z2 / (4 * n**2)) / (1 + z2 / n)
    return float(centre - half), float(centre + half)


def label(interval):
    low, high = interval
    if BAND[0] <= low and high <= BAND[1]:
        return "adequate"
    if high < BAND[0]:
        return "under-covers"
    if low > BAND[1]:
        return "over-covers"
    return "unresolved"


def can_be_adequate(n):
    """Whether a coverage over n data sets can read as adequate: whether the Wilson
    interval of some count of 0 to n lies within `BAND`."""
    return any(label(wilson(k, n)) == "adequate" for k in range(n + 1))


def cell(estimate, low, high, sd, truth):
    """What a simulation shows of one quantity under one resampling unit.

    The arguments run over the data sets: the estimate, the ends of its
    interval and the standard deviation of its replicates.
    """
    n = len(estimate)
    covered = int(((low <= truth) & (truth <= high)).sum())
    interval = wilson(covered, n)
    centre = estimate.mean()
    return {
        "coverage": covered / n,
        "wilson": list(interval),
        "label": label(interval),
        "contains_nominal": bool(interval[0] <= 0.95 <= interval[1]),
        "interval_below_truth": float((high < truth).mean()),
        "interval_above_truth": float((low > truth).mean()),
        "mean_width": float((high - low).mean()),
        "median_width": float(np.median(high - low)),
        "sd_of_replicates_over_sd_of_estimate": float(sd.mean() / estimate.std(ddof=1)),
        "coverage_of_mean_estimate": float(((low <= centre) & (centre <= high)).mean()),
    }
