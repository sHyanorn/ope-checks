"""Replicates of the quantities under the eight resampling units (Section 6).

The code is `ope_checks.resampling`, here on the week of the logs.
"""

from obd.posthoc import blocks
from obd_coverage.model import STEP, WEEK_MINUTES
from ope_checks import resampling

UNITS = ("rows", "impressions", *blocks.MINUTES)
QUANTITIES = ("ips_ratio", "snips_ratio", "ips", "v_on")
N_REPLICATES = 2000

quantities = resampling.quantities


class Resampler(resampling.Resampler):
    """Block multiplicities are those of `obd.posthoc.blocks`."""

    def __init__(self, random, bts, plan_rng, n_replicates=N_REPLICATES):
        super().__init__(
            random,
            bts,
            plan_rng,
            n_replicates,
            units=UNITS,
            step=STEP,
            span=WEEK_MINUTES,
            multiplicities=blocks.multiplicities,
        )
