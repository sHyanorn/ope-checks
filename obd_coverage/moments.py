"""Second moments of the click model: the calibration and the predicted coverage (Section 5).

The code is `ope_checks.moments`, here on the week of the logs.
"""

from functools import partial

from obd_coverage.model import STEP, WEEK_MINUTES
from ope_checks import moments

Z = moments.Z
Layout, layout = moments.Layout, moments.layout
Part, part = moments.Part, moments.part
variance, true_variance = moments.variance, moments.true_variance
bootstrap_variance = partial(moments.bootstrap_variance, span=WEEK_MINUTES, step=STEP)
coverage = moments.coverage
predicted_coverage = partial(moments.predicted_coverage, span=WEEK_MINUTES, step=STEP)
quantity_parts = moments.quantity_parts
solve = moments.solve
variance_ratio_moments = partial(moments.variance_ratio_moments, span=WEEK_MINUTES)
