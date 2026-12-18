"""Replicates of the quantities under several resampling units, for simulated clicks."""

import numpy as np


def ratios(r, b):
    """IPS and SNIPS of the target over the on-policy value.

    `r[..., (weight x click, weight, rows)]` are sums over the logged log and
    `b[..., (clicks, rows)]` over the on-policy log.
    """
    v_on = b[..., 0] / b[..., 1]
    return {"ips": r[..., 0] / r[..., 2] / v_on, "snips": r[..., 0] / r[..., 1] / v_on}


def resampled_kinds(kinds, counts, rng, n_replicates):
    """Column sums of resamples, with replacement, of units given as distinct rows
    `kinds[kind, column]` and their counts. Returns [replicate, column]."""
    n = counts.sum()
    batch = max(1, 20_000_000 // len(kinds))
    return np.concatenate(
        [
            rng.multinomial(n, counts / n, min(batch, n_replicates - done)) @ kinds
            for done in range(0, n_replicates, batch)
        ]
    )


def quantities(r, b):
    """The quantities, on the last axis, from sums as for `ratios`.

    With `b`: the IPS ratio, the SNIPS ratio, IPS and the on-policy value.
    Without: IPS and SNIPS.
    """
    if b is None:
        return np.stack([r[..., 0] / r[..., 2], r[..., 0] / r[..., 1]], axis=-1)
    both = ratios(r, b)
    return np.stack(
        [both["ips"], both["snips"], r[..., 0] / r[..., 2], b[..., 0] / b[..., 1]], axis=-1
    )


class Resampler:
    """Everything about the replicates that does not depend on the clicks of a data set.

    `units` holds "rows", "impressions" (each log on its own) and block lengths in
    minutes (the same blocks in both logs), each a multiple of `step`, which
    divides `span`. `multiplicities(minutes, i)` says how often each block of
    `minutes` is drawn in replicate i. `plan_rng` draws, once, how often each
    impression of the logged log enters each replicate. `bts`, the on-policy
    log, may be None.
    """

    def __init__(
        self,
        random,
        bts,
        plan_rng,
        n_replicates,
        *,
        units,
        step,
        span,
        multiplicities,
    ):
        self.random, self.bts, self.n = random, bts, n_replicates
        self.units, self.step, n_steps = units, step, span // step
        self.r_fixed = np.stack(
            [
                np.bincount(random.step, random.weight, n_steps),
                np.bincount(random.step, None, n_steps),
            ],
            axis=1,
        )
        self.drawn = {
            minutes: np.array(
                [multiplicities(minutes, i) for i in range(n_replicates)], dtype=float
            )
            for minutes in units
            if not isinstance(minutes, str)
        }
        self.cell_weight = np.zeros(random.cell.max() + 1)
        self.cell_weight[random.cell] = random.weight
        self.cell_rows = np.bincount(random.cell)
        self.plan_rng, self._plan = plan_rng, None
        if bts is not None:
            self.b_rows = np.bincount(bts.step, minlength=n_steps).astype(float)
            self.bts_sizes = int(bts.size.max()) + 1

    def plan(self):
        """How often each impression of the logged log enters each replicate, as
        [impression, replicate], and the sums of weight and rows of each replicate."""
        if self._plan is None:
            size = self.random.size
            weight = np.bincount(self.random.impression, self.random.weight)
            times = np.empty((len(size), self.n), np.uint8)
            fixed = np.empty((self.n, 2))
            for i in range(self.n):
                drawn = np.bincount(
                    self.plan_rng.integers(len(size), size=len(size)), minlength=len(size)
                )
                times[:, i] = drawn
                fixed[i] = drawn @ weight, drawn @ size
            self._plan = times, fixed
        return self._plan

    def sums(self, r_clicked, b_clicked):
        """Sums by step of a data set: [step, 3] and [step, 2] (None without `bts`)."""
        r = self.random
        n_steps = len(self.r_fixed)
        weighted = np.bincount(r.step[r_clicked], r.weight[r_clicked], n_steps)
        r_sums = np.column_stack([weighted, self.r_fixed])
        if self.bts is None:
            return r_sums, None
        clicks = np.bincount(self.bts.step[b_clicked], minlength=n_steps)
        return r_sums, np.column_stack([clicks, self.b_rows])

    def blocks(self, r_sums, b_sums, minutes):
        drawn = self.drawn[minutes]
        k = minutes // self.step
        b = None if b_sums is None else drawn @ _by_block(b_sums, k)
        return quantities(drawn @ _by_block(r_sums, k), b)

    def rows(self, r_clicked, b_clicked, rng):
        r, b = self.random, self.bts
        clicks = np.bincount(r.cell[r_clicked], minlength=len(self.cell_rows))
        w = self.cell_weight
        kinds = np.concatenate(
            [np.column_stack([w, w, np.ones(len(w))]), np.column_stack([0 * w, w, np.ones(len(w))])]
        )
        counts = np.concatenate([clicks, self.cell_rows - clicks])
        r_sums = resampled_kinds(kinds, counts, rng, self.n)
        if b is None:
            return quantities(r_sums, None)
        b_counts = np.array([len(b_clicked), len(b.t) - len(b_clicked)])
        b_sums = resampled_kinds(np.array([[1.0, 1.0], [0.0, 1.0]]), b_counts, rng, self.n)
        return quantities(r_sums, b_sums)

    def impressions(self, r_clicked, b_clicked, rng):
        r, b = self.random, self.bts
        weighted = np.bincount(r.impression[r_clicked], r.weight[r_clicked], len(r.size))
        hit = np.flatnonzero(weighted)
        times, fixed = self.plan()
        r_sums = np.column_stack([weighted[hit] @ times[hit], fixed])
        if b is None:
            return quantities(r_sums, None)
        clicks = np.bincount(b.impression[b_clicked], minlength=len(b.size))
        count = np.bincount(clicks * self.bts_sizes + b.size)
        kind = np.flatnonzero(count)
        kinds = np.column_stack([kind // self.bts_sizes, kind % self.bts_sizes]).astype(float)
        return quantities(r_sums, resampled_kinds(kinds, count[kind], rng, self.n))

    def replicates(self, r_clicked, b_clicked, rng):
        """The estimates [quantity] and their replicates [unit, replicate, quantity].

        `rng` draws the replicates of rows (logged log, then on-policy log) and then
        of the impressions of the on-policy log.
        """
        r_sums, b_sums = self.sums(r_clicked, b_clicked)
        by_unit = []
        for unit in self.units:
            if unit == "rows":
                by_unit.append(self.rows(r_clicked, b_clicked, rng))
            elif unit == "impressions":
                by_unit.append(self.impressions(r_clicked, b_clicked, rng))
            else:
                by_unit.append(self.blocks(r_sums, b_sums, unit))
        b_total = None if b_sums is None else b_sums.sum(axis=0)
        return quantities(r_sums.sum(axis=0), b_total), np.stack(by_unit)


def _by_block(x, k):
    """Sums over blocks of `k` steps."""
    return x.reshape(-1, k, *x.shape[1:]).sum(axis=1)
