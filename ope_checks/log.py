"""A log of a policy, checked once when it is made."""

from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import ArrayLike

US = 1_000_000  # microseconds in a second
DECADE = 10 * 365.25 * 86_400  # seconds: no log is as long
GIVE = {  # what to do where a label is missing
    "impression": "Give each visitor without an account an id of their own",
    "action": "Give every row its own action. One label for all that are lost can hide copies of "
    "rewarded rows",
}


@dataclass(frozen=True, eq=False, init=False)
class Log:
    """The rows of one log, one row per action shown.

    `reward` is the reward of each row and `time` when it was logged, as datetime64
    or as seconds: a number of minutes is taken for seconds, and nothing says so.
    `propensity` is the logging policy's probability of the logged action and `target`
    the target policy's; give neither for a log of the policy being evaluated (an
    on-policy log). `action` and `impression` name the action of each row and the rows shown
    together: `coverage_check` needs the first, and `block_interval` uses both to find rewarded
    rows that are in the log more than once. Where one user can have several
    rounds in the log, `impression` is the user's id: without it the check takes rounds
    of one user hours apart as independent, and reads as adequate intervals that are too
    narrow (docs/intervals.md, Users who come back).
    Any one-dimensional array works, columns of a DataFrame included. They are read by position:
    two pandas columns with the same index labels in different orders are refused.
    """

    reward: np.ndarray
    time: np.ndarray
    propensity: np.ndarray | None
    target: np.ndarray | None
    action: np.ndarray | None
    impression: np.ndarray | None

    def __init__(
        self,
        reward: ArrayLike,
        time: ArrayLike,
        propensity: ArrayLike | None = None,
        target: ArrayLike | None = None,
        action: ArrayLike | None = None,
        impression: ArrayLike | None = None,
    ) -> None:
        r = _numbers("reward", _column("reward", reward))
        if not len(r):
            raise ValueError("the log has no rows")
        n = len(r)
        columns = {"reward": r, "time": to_time("time", _column("time", _in_utc(time), n))}
        if (propensity is None) != (target is None):
            raise ValueError("give propensity and target together, or neither for an on-policy log")
        columns |= {"propensity": None, "target": None}
        if propensity is not None:
            p = _numbers("propensity", _column("propensity", propensity, n))
            _first(
                "propensity", p, (p <= 0) | (p > 1), "a propensity must be above 0 and at most 1"
            )
            t = _numbers("target", _column("target", target, n))
            _first("target", t, (t < 0) | (t > 1), "a probability must be between 0 and 1")
            columns |= {"propensity": p, "target": t}
        for name, x in (("action", action), ("impression", impression)):
            if x is not None:
                x = _column(name, x, n)
                if x.dtype.kind == "f":
                    _first(name, x, np.isnan(x), f"a label must not be missing. {GIVE[name]}")
                    _numbers(name, x)
            columns[name] = x
        for name, x in columns.items():
            object.__setattr__(self, name, x)
        given = (reward, time, propensity, target, action, impression)
        object.__setattr__(self, "_indexes", indexes(dict(zip(columns, given, strict=True))))

    @property
    def weight(self) -> np.ndarray:
        """The target's probability over the logging policy's; 1 on an on-policy log."""
        if self.propensity is None:
            return np.ones(len(self.reward))
        return self.target / self.propensity

    def __len__(self) -> int:
        return len(self.reward)


def indexes(columns, seen=()):
    """The distinct indexes among those in `seen` and those of the pandas columns in `columns`, by
    the first column with each. Rows are read by position, so columns whose indexes hold the same
    labels in different orders are refused (docs/DECISIONS.md, D028)."""
    seen = dict(seen)
    for name, values in columns.items():
        index: Any = getattr(values, "index", None)
        # the `index` of a list is a method
        if not hasattr(index, "equals") or any(index.equals(x) for x in seen.values()):
            continue
        for other, x in seen.items():
            if index.nlevels == x.nlevels and not len(index.symmetric_difference(x, sort=False)):
                text = (
                    f"{name} and {other} have the same index labels in different orders, and rows "
                    "are read by position. Take all columns from one data frame"
                )
                if index.is_unique:
                    text += (
                        ". If a merge, reset_index or an array gave one of the two new labels, "
                        f"they do not name its rows: pass {name}.to_numpy() if the rows match as "
                        f"they stand. Only if {name} was sorted on its own does "
                        f"{name}.loc[{other}.index] put it back"
                    )
                raise ValueError(text)
        seen[name] = index
    return seen


def to_time(name, x):
    """datetime64 or seconds as datetime64[us]."""
    x = np.asarray(x)
    if x.dtype.kind == "M":
        _first(name, x, np.isnat(x), "not a time")
        return x.astype("datetime64[us]")
    if x.dtype.kind not in "biuf":
        raise ValueError(
            f"{name} must be datetime64 or seconds, got dtype {x.dtype}: "
            "pandas.to_datetime turns text into datetime64"
        )
    seconds = _numbers(name, x)
    _first(
        name,
        seconds,
        np.abs(seconds) > 1e11,
        "seconds above 1e11 look like milliseconds, microseconds or nanoseconds",
    )
    _first(
        name,
        seconds,
        seconds - seconds.min() > DECADE,
        "seconds over more than ten years look like milliseconds, microseconds or nanoseconds",
    )
    return np.round(seconds * US).astype(np.int64).astype("datetime64[us]")


def codes(column, labels):
    """The code of each label among the distinct labels of the logs in `labels`, by name."""
    for name, x in labels.items():
        if x.dtype.kind == "O":  # nan sorts among numbers, to a place that splits a label
            for i, v in enumerate(x):
                if isinstance(v, float) and v != v:
                    text = f"{column}[{i}] of the {name} is nan: a label must not be missing"
                    raise ValueError(f"{text}. {GIVE[column]}" if column in GIVE else text)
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


def missing(x):
    """Whether each label is None, nan or the NA of pandas."""

    def lost(v):
        try:
            return v is None or bool(v != v)
        except TypeError:  # NA is neither equal to itself nor not
            return True

    return np.array([lost(v) for v in x])


def _in_utc(x):
    """A pandas column or index of times with a time zone as UTC times without one."""
    dtype = getattr(x, "dtype", None)
    arrow = getattr(dtype, "pyarrow_dtype", None)
    if arrow is not None and getattr(arrow, "tz", None) is not None:  # pyarrow holds UTC times
        return x.astype(f"timestamp[{arrow.unit}][pyarrow]")
    if getattr(dtype, "tz", None) is None:
        return x
    return x.dt.tz_convert(None) if hasattr(x, "dt") else x.tz_convert(None)


def _column(name, values, n=None):
    x = np.asarray(values)
    if x.ndim != 1:
        raise ValueError(f"{name} must be one-dimensional, got shape {x.shape}")
    if n is not None and len(x) != n:
        raise ValueError(f"{name} has {len(x)} rows and reward {n}")
    return x


def _numbers(name, x):
    if x.dtype.kind not in "biuf":
        raise ValueError(f"{name} must be numbers, got dtype {x.dtype}")
    x = x.astype(float)
    _first(name, x, ~np.isfinite(x), "not a finite number")
    return x


def _first(name, x, bad, rule):
    if bad.any():
        i = int(np.argmax(bad))
        raise ValueError(f"{name}[{i}] is {x[i]}: {rule}")
