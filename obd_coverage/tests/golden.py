"""Outputs of the coverage code on small synthetic logs, kept in golden.json.

Moving the code into `ope_checks` must leave every number as it was, bit for bit, except
those under `BLAS`, which may differ by 1e-12 relative because their last bits depend on the
CPU: matrix products through BLAS sum in an order set by the CPU, and the predicted
coverages (in `calibration` and `predicted.*`) differed in the last bit between CI runners.

    python -m obd_coverage.tests.golden    # writes golden.json
"""

import hashlib
import json
from pathlib import Path

import numpy as np

from obd.posthoc.units import ratios, resampled_kinds, variance_ratio
from obd_coverage import model, moments, reading, run
from obd_coverage.intervals import Resampler, quantities
from obd_coverage.tests import small

PATH = Path(__file__).with_name("golden.json")
BLAS = ("calibration", "predicted.A", "predicted.M", "predicted.H", "replicates", "cell")


def outputs():
    logs, clicks, _ = small.logs(0)
    random, bts = logs
    out = {"calibration": run.calibrate(logs, clicks, small.TARGET, "all")}
    calibration = json.loads(json.dumps(out["calibration"], default=lambda x: x.tolist()))

    groups = {}
    for name, long_minutes, kind in (("M", None, None), ("H", 60, None), ("typed", 60, bts.kind)):
        g = model.groupings(bts.start, 2, long_minutes, np.random.default_rng(1), 5.5, 3, kind)
        groups[name] = g
        out[f"groupings.{name}"] = [g.session, g.long]
    q = np.array(calibration["rate"])[bts.cell]
    draws = {
        "A": ((0, 0, 0), None, 0.0),
        "I": ((5, 0, 0), None, 0.0),
        "M": ((5, 3, 0), groups["M"], 0.0),
        "H": ((5, 3, 1), groups["H"], 0.0),
        "low": ((1, 0.5, 0.2), groups["typed"], 0.5),
    }
    for name, (excess, g, low) in draws.items():
        rng = np.random.default_rng(2)
        out[f"draw.{name}"] = model.draw(rng, q, bts.impression, g, excess, low)
    out["largest_factor"] = model.largest_factor((1, 0.5, 0.2), 0.5)
    out["cell_rates"] = model.cell_rates(logs, clicks, 3 * 6)

    for scenario in ("A", "M", "H"):
        parts, truth = run.scenario_parts(logs, calibration, scenario, "all")
        out[f"truth.{scenario}"] = truth
        out[f"predicted.{scenario}"] = run.predicted(parts)
    lay = moments.layout(bts, groups["H"])
    out["layout"] = [lay.atom, lay.impression, lay.step, lay.session, lay.long]
    for minutes in (1, 10, 60):
        out[f"variance_ratio_moments.{minutes}"] = moments.variance_ratio_moments(
            bts, q, groups["M"].session, 5.0, minutes
        )
        clicked = np.bincount(bts.impression, clicks[1], len(bts.size))
        out[f"variance_ratio.{minutes}"] = [
            variance_ratio(bts.start, clicked, bts.size, minutes, small_sample)
            for small_sample in (True, False)
        ]

    resampler = Resampler(*logs, np.random.default_rng(5), 40)
    clicked = [np.flatnonzero(c) for c in clicks]
    estimate, replicates = resampler.replicates(*clicked, np.random.default_rng(6))
    out["replicates"] = [estimate.tolist(), replicates.tolist()]
    out["quantities"] = quantities(np.array([6.0, 4.0, 3.0]), np.array([10.0, 20.0]))
    out["ratios"] = ratios(np.array([[6.0, 4.0, 3.0]]), np.array([[10.0, 20.0]]))
    kinds, counts = np.array([[1.0, 2.0], [0.0, 1.0]]), np.array([3, 5])
    out["resampled_kinds"] = resampled_kinds(kinds, counts, np.random.default_rng(7), 20)

    low, high = np.percentile(replicates, [2.5, 97.5], axis=1)
    sd = replicates.std(axis=1, ddof=1)
    truth = out["truth.A"]["ips_ratio"]
    spread = estimate[0] * np.array([0.99, 1.0, 1.01])
    out["cell"] = reading.cell(spread, low[:3, 0], high[:3, 0], sd[:3, 0], truth)
    out["wilson"] = reading.wilson(950, 1000)
    out["labels"] = [reading.label(i) for i in ((0.94, 0.96), (0.9, 0.92), (0.98, 0.99))]
    return json.loads(json.dumps(out, default=_plain))


def _plain(x):
    """Numbers as they are; a long array as the digest of its bytes."""
    if isinstance(x, np.ndarray) and x.size > 20:
        digest = hashlib.sha256(np.ascontiguousarray(x).tobytes()).hexdigest()
        return {"dtype": str(x.dtype), "shape": list(x.shape), "sha256": digest}
    if isinstance(x, np.ndarray | np.generic):
        return x.tolist()
    if isinstance(x, tuple):
        return list(x)
    raise TypeError(type(x))


if __name__ == "__main__":
    PATH.write_text(json.dumps(outputs(), indent=0) + "\n")
    print(f"wrote {PATH}")
