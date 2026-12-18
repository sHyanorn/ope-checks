"""The kept rows of a log, the synthetic groupings and the click model (Sections 2 to 4).

The click model is `ope_checks.model`, here on the week of the logs.
"""

from functools import partial

import numpy as np

from obd.data import BLOCK_US, FEATURES, N_BLOCKS, WEEK_START_US
from obd.posthoc.units import MINUTE_US, impressions
from ope_checks import model

STEP = 5  # minutes: the shortest block, a divisor of every block length
WEEK_MINUTES = N_BLOCKS * BLOCK_US // MINUTE_US
N_STEPS = WEEK_MINUTES // STEP
HOURS = WEEK_MINUTES // 60
SESSION_SIZE = model.SESSION_SIZE  # impressions, Section 3
SESSIONS_PER_LONG_GROUP = model.SESSIONS_PER_LONG_GROUP
SPANS = model.SPANS  # minutes: the session spans tried in the calibration

Log = model.Rows  # the rows of one log inside the week; clicks are not part of it
Groups = model.Groups
groupings = partial(model.groupings, span=WEEK_MINUTES)
on_probabilities = model.on_probabilities
largest_factor = model.largest_factor
draw = model.draw
cell_rates = model.cell_rates


def kept(frame, pi0=None):
    """The kept part of a log as `obd.posthoc.run.load` returns it.

    With `pi0[item, position]` the rows carry the weights of the fixed-prior
    target against the uniform policy; without it, weights of 1.
    """
    t = frame["timestamp"].to_numpy() - WEEK_START_US
    item, position = frame["item_id"].to_numpy(), frame["position"].to_numpy() - 1
    impression = impressions(frame)
    start = np.full(impression.max() + 1, np.iinfo(np.int64).max)
    np.minimum.at(start, impression, t)
    kind = np.empty(len(start), np.int64)
    kind[impression] = frame.groupby(FEATURES, observed=True).ngroup().to_numpy()
    return Log(
        t=t,
        step=t // (STEP * MINUTE_US),
        cell=3 * item.astype(np.int64) + position,
        weight=np.ones(len(t)) if pi0 is None else len(pi0) * pi0[item, position],
        impression=impression,
        start=start,
        size=np.bincount(impression),
        kind=kind,
    )


def fitted_drift(logs, clicks, rate):
    """`m` at the midpoint of each clock hour (scenario D), before scaling.

    Day d times hour of day h: each is the clicks of the logs in it over the
    sum of `rate[cell]` over their rows.
    """
    hour = [log.t // (60 * MINUTE_US) for log in logs]
    clicked = sum(np.bincount(h, c, HOURS) for h, c in zip(hour, clicks, strict=True))
    expected = sum(np.bincount(h, rate[log.cell], HOURS) for h, log in zip(hour, logs, strict=True))
    clicked, expected = clicked.reshape(-1, 24), expected.reshape(-1, 24)
    day = clicked.sum(axis=1) / expected.sum(axis=1)
    hour_of_day = clicked.sum(axis=0) / expected.sum(axis=0)
    return np.outer(day, hour_of_day).ravel()


def drift(t, by_hour):
    """`m(t)`: linear between the midpoints of the clock hours, constant outside them."""
    return np.interp(t / (60 * MINUTE_US), np.arange(HOURS) + 0.5, by_hour)
