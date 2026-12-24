"""Replicates of the quantities under several resampling units, for simulated clicks."""

import numpy as np

CELLS = 4_000_000  # counts of blocks turned into floats at a time, at most about 31 MiB
TOGETHER = 16  # data sets that share those floats, fewer where a period has many steps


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
    `minutes` is drawn in replicate i; the counts are kept as integers of the fewest
    bytes that hold the number of blocks. `plan_rng` draws, once, how often each
    impression of the logged log enters each replicate. `bts`, the on-policy
    log, may be None. With `ips_only`, rows are resampled for IPS alone, in time
    that grows with the rewarded rows of the logged log or with their distinct
    weights (`rows_for_ips`); the sum of weights of their replicates, and so SNIPS,
    is nan.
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
        ips_only=False,
    ):
        self.random, self.bts, self.n, self.ips_only = random, bts, n_replicates, ips_only
        self.units, self.step, n_steps = units, step, span // step
        self.together = max(1, min(TOGETHER, CELLS // n_steps))
        self.r_fixed = np.stack(
            [
                np.bincount(random.step, random.weight, n_steps),
                np.bincount(random.step, None, n_steps),
            ],
            axis=1,
        )
        self.drawn = {}
        for minutes in units:
            if not isinstance(minutes, str):
                n_blocks = span // minutes
                drawn = np.empty((n_replicates, n_blocks), np.min_scalar_type(n_blocks))
                for i in range(n_replicates):
                    drawn[i] = multiplicities(minutes, i)
                self.drawn[minutes] = drawn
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
        """Replicates from the sums of a data set, or of several on a first axis."""
        drawn = self.drawn[minutes]
        k = minutes // self.step
        b = None if b_sums is None else _product(drawn, _by_block(b_sums, k))
        return quantities(_product(drawn, _by_block(r_sums, k)), b)

    def rows(self, r_clicked, b_clicked, rng):
        r, b = self.random, self.bts
        if self.ips_only:
            r_sums = self.rows_for_ips(r_clicked, rng)
        else:
            clicks = np.bincount(r.cell[r_clicked], minlength=len(self.cell_rows))
            w = self.cell_weight
            kinds = np.concatenate(
                [
                    np.column_stack([w, w, np.ones(len(w))]),
                    np.column_stack([0 * w, w, np.ones(len(w))]),
                ]
            )
            counts = np.concatenate([clicks, self.cell_rows - clicks])
            r_sums = resampled_kinds(kinds, counts, rng, self.n)
        if b is None:
            return quantities(r_sums, None)
        b_counts = np.array([len(b_clicked), len(b.t) - len(b_clicked)])
        b_sums = resampled_kinds(np.array([[1.0, 1.0], [0.0, 1.0]]), b_counts, rng, self.n)
        return quantities(r_sums, b_sums)

    def rows_for_ips(self, r_clicked, rng):
        """Sums as `rows` draws them for the logged log, with nan for the sum of weights.

        Only the m rewarded rows add to weight x reward. Where they have fewer than a
        quarter as many distinct weights as rows, a replicate draws a multinomial over
        those weights and one cell for the rows without reward; a cell costs about
        four draws. Otherwise K ~ Binomial(n, m / n) of its n rows are rewarded ones,
        and given K they are K draws of them with replacement, each as likely. Both have
        the distribution of `rows` (docs/DECISIONS.md, D002).
        """
        r = self.random
        n, m = len(r.t), len(r_clicked)
        cell, count = np.unique(r.cell[r_clicked], return_counts=True)
        if 4 * len(cell) <= m:
            w = np.append(self.cell_weight[cell], 0.0)
            kinds = np.column_stack([w, np.full(len(w), np.nan), np.ones(len(w))])
            return resampled_kinds(kinds, np.append(count, n - m), rng, self.n)
        w = r.weight[r_clicked]
        k = rng.binomial(n, m / n, self.n)
        weighted = np.empty(self.n)
        batch = max(1, 10_000_000 // m)  # about 10 million draws at a time
        for i in range(0, self.n, batch):
            counts = k[i : i + batch]
            drawn = np.append(w[rng.integers(m, size=int(counts.sum()))], 0.0)
            at = np.cumsum(counts) - counts
            weighted[i : i + batch] = np.where(counts > 0, np.add.reduceat(drawn, at), 0.0)
        return np.column_stack([weighted, np.full(self.n, np.nan), np.full(self.n, float(n))])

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
        estimates, replicates = self.each([(r_clicked, b_clicked, rng)])
        return estimates[0], replicates[0]

    def each(self, data_sets):
        """What `replicates` gives for the arguments of each data set, on a first axis."""
        sums = [self.sums(r, b) for r, b, _ in data_sets]
        r_sums = np.stack([r for r, _ in sums])
        b_sums = None if self.bts is None else np.stack([b for _, b in sums])
        by_unit = []
        for unit in self.units:
            if unit == "rows":
                by_unit.append(np.stack([self.rows(*x) for x in data_sets]))
            elif unit == "impressions":
                by_unit.append(np.stack([self.impressions(*x) for x in data_sets]))
            else:
                by_unit.append(self.blocks(r_sums, b_sums, unit))
        b_total = None if b_sums is None else b_sums.sum(axis=1)
        return quantities(r_sums.sum(axis=1), b_total), np.stack(by_unit, axis=1)


def _product(drawn, sums):
    """`drawn @ sums`, with the counts of a part of the replicates at a time as floats.

    `sums` is [block, column], or [data set, block, column]: a part is then turned into
    floats once for all data sets, and multiplied with each by a product of its own. One
    product of all their columns would be faster and give other last bits (docs/DECISIONS.md,
    D018).

    The parts are of about equal size, at most about `CELLS` counts, and each is
    written into the same array. Parts of at least about 2 million counts, as each
    is where there are two or more unless a replicate has more blocks than that,
    gave each replicate the same last bit as the product of all of them on every
    shape and OpenBLAS kernel tried; parts of one replicate, or of far fewer counts,
    can differ in the last bits.
    """
    parts = np.array_split(drawn, -(-drawn.size // CELLS))
    floats = np.empty(parts[0].shape)
    products = []
    for part in parts:
        x = floats[: len(part)]
        x[...] = part
        products.append(x @ sums)
    return np.concatenate(products, axis=-2)


def _by_block(x, k):
    """Sums over blocks of `k` steps, which are the last axis but one."""
    return x.reshape(*x.shape[:-2], -1, k, x.shape[-1]).sum(axis=-2)
