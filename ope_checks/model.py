"""The click model of the coverage check: rows, synthetic groupings and dependent clicks.

Times are in microseconds and lengths of time in minutes. `span` is the length of the
period the rows lie in.
"""

from dataclasses import dataclass

import numpy as np

MINUTE_US = 60_000_000
SESSION_SIZE = 5.5  # impressions of a session, on average
SESSIONS_PER_LONG_GROUP = 3
SPANS = (1, 2, 3, 5, 10)  # minutes: the session spans tried in a calibration


@dataclass(frozen=True)
class Rows:
    """The rows of one log. Rewards are not part of it."""

    t: np.ndarray  # [row] microseconds since the start of the period
    step: np.ndarray  # [row] step of the period: the shortest block
    cell: np.ndarray  # [row] rows of one cell share a weight, and for cell_rates a click rate
    weight: np.ndarray  # [row] the target's probability over the logging policy's, or 1
    impression: np.ndarray  # [row]
    start: np.ndarray  # [impression] time of its first row
    size: np.ndarray  # [impression] number of rows
    kind: np.ndarray | None = None  # [impression] user type, for sessions of one type


@dataclass(frozen=True)
class Groups:
    session: np.ndarray  # [impression]
    long: np.ndarray | None  # [session]


def groupings(
    start,
    minutes,
    long_minutes,
    rng,
    size=SESSION_SIZE,
    per_long=SESSIONS_PER_LONG_GROUP,
    kind=None,
    *,
    span,
):
    """Sessions of span `minutes` and, with `long_minutes`, long groups of that span.

    A session holds `size` impressions on average and a long group `per_long`
    sessions. With `kind[impression]` a session holds impressions of one kind
    only. The draws for the sessions come first, so the sessions do not depend
    on whether long groups follow.
    """
    window_us = minutes * MINUTE_US
    if kind is None:
        n_labels = max(1, round(len(start) * minutes / span / size))
        label = rng.integers(n_labels, size=len(start))
    else:
        of_kind = np.maximum(1, np.rint(np.bincount(kind) * minutes / span / size))
        of_kind = of_kind.astype(np.int64)
        n_labels = int(of_kind.sum())
        first = np.cumsum(of_kind) - of_kind
        label = first[kind] + (rng.random(len(start)) * of_kind[kind]).astype(np.int64)
    offset = rng.integers(window_us, size=n_labels)
    window = (start + offset[label]) // window_us
    n_windows = span // minutes + 1
    keys, session = np.unique(label * n_windows + window, return_inverse=True)
    if not long_minutes:
        return Groups(session, None)
    label, window = keys // n_windows, keys % n_windows
    per_group = long_minutes // minutes
    n_sub = max(1, round(per_group / per_long))
    sub = rng.integers(n_sub, size=len(keys))
    shift = rng.integers(per_group, size=(n_labels, n_sub))
    period = (window + shift[label, sub]) // per_group
    key = (label * n_sub + sub) * (n_windows // per_group + 2) + period
    return Groups(session, np.unique(key, return_inverse=True)[1])


def on_probabilities(excess):
    """Of a long group, a session and an impression, for excesses (e_I, e_S, e_L)."""
    e_i, e_s, e_l = excess
    if not 0 <= e_l <= e_s <= e_i:
        raise ValueError(f"excesses must satisfy 0 <= e_L <= e_S <= e_I, got {excess}")
    return 1 / (1 + e_l), (1 + e_l) / (1 + e_s), (1 + e_s) / (1 + e_i)


def largest_factor(excess, low=0.0):
    """The largest factor of a click probability under `draw`."""
    return float(np.prod([1 + (1 / p - 1) / (1 - low) for p in on_probabilities(excess)]))


def _factors(rng, n, variance, low):
    """Of `n` groups: `low` or a higher value, with mean 1 and the given variance."""
    if not variance:
        return 1.0
    p = (1 - low) ** 2 / (variance + (1 - low) ** 2)
    return np.where(rng.random(n) < p, low + (1 - low) / p, low)


def draw(rng, q, impression, groups, excess, low=0.0):
    """The rows clicked in one data set.

    `q[row]` is the marginal click probability. Two rows are both clicked with
    probability q_i q_j (1 + e): e is `excess[0]` in one impression, `excess[1]`
    in one session, `excess[2]` in one long group, and 0 otherwise.

    A group that is not on is off. With `low` above 0 no group is off: every
    group has a factor, `low` or a higher value, and a row is clicked with
    probability `q` times the factors of its groups.
    """
    if not any(excess):
        return np.flatnonzero(rng.random(len(q)) < q)
    if low:
        if q.max() * largest_factor(excess, low) > 1:
            raise ValueError("the factors of the groups are more than the click rates allow")
        p_long, p_session, p_impression = on_probabilities(excess)
        factor = _factors(rng, impression.max() + 1, 1 / p_impression - 1, low)
        if excess[1]:
            session = _factors(rng, groups.session.max() + 1, 1 / p_session - 1, low)
            if excess[2]:
                long = _factors(rng, groups.long.max() + 1, 1 / p_long - 1, low)
                session = session * long[groups.long]
            factor = factor * session[groups.session]
        return np.flatnonzero(rng.random(len(q)) < q * factor[impression])
    if (1 + excess[0]) * q.max() > 1:
        raise ValueError("the excess within an impression is more than the click rates allow")
    p_long, p_session, p_impression = on_probabilities(excess)
    on = rng.random(impression.max() + 1) < p_impression
    if excess[1]:
        session_on = rng.random(groups.session.max() + 1) < p_session
        if excess[2]:
            session_on &= (rng.random(groups.long.max() + 1) < p_long)[groups.long]
        on &= session_on[groups.session]
    rows = np.flatnonzero(on[impression])
    return rows[rng.random(len(rows)) < q[rows] * (1 + excess[0])]


def cell_rates(logs, clicks, n_cells):
    """Click rate by cell over several logs together."""
    rows = sum(np.bincount(log.cell, minlength=n_cells) for log in logs)
    clicked = sum(np.bincount(log.cell, c, n_cells) for log, c in zip(logs, clicks, strict=True))
    return clicked / rows
