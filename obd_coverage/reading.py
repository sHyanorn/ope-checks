"""Coverage, its Monte Carlo interval and the labels of Section 9."""

import numpy as np

from ope_checks import reading

BAND = reading.BAND
wilson, label, cell = reading.wilson, reading.label, reading.cell


def spread(x):
    """Mean and percentiles of a ratio over the data sets."""
    low, median, high = np.percentile(x, [2.5, 50, 97.5])
    return {
        "mean": float(x.mean()),
        "p2.5": float(low),
        "median": float(median),
        "p97.5": float(high),
    }


def shortest_adequate(labels):
    """Item 3 of Section 9, from the labels by block length in increasing order.

    Returns the shortest adequate length and whether every longer one is
    adequate too, or (None, False).
    """
    lengths = list(labels)
    for i, minutes in enumerate(lengths):
        if labels[minutes] == "adequate":
            return minutes, all(labels[m] == "adequate" for m in lengths[i:])
    return None, False
