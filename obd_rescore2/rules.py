"""The rules of Section 8 of the registration."""

import numpy as np

from obd_rescore.rules import across_estimators, compare, too_many_removed, wilson

C3_RUNS = 150
C3_SHARES = {"learned": 0.75, "mips_slope": 0.65}  # Section 4.2 of the paper of C3
C4_RUNS, C4_FLOOR = 100, 0.02
C4_SHARES = {  # Fig. 2 of the paper of C4, at x = 1
    50_000: {"chips_ml": 0.81, "mips_slope": 0.78, "chips_map": 0.99},
    100_000: {"chips_ml": 0.90, "mips_slope": 0.79, "chips_map": 1.00},
    500_000: {"chips_ml": 0.99, "mips_slope": 0.92, "chips_map": 1.00},
}


def c3(learned, ips, v):
    """C3: each learned variant against IPS, and the label of the claim over the three."""
    variants = {name: compare(y, ips, v) for name, y in learned.items()}
    return {
        "variants": variants,
        "label": across_estimators([x["label"] for x in variants.values()]),
    }


def newcombe(both, first, second, neither):
    """The 95% interval of p1 - p2 for paired proportions (Newcombe 1998, method 10).

    p1 counts the pairs with the first event, p2 those with the second; the Wilson
    intervals of p1 and p2 (z = 1.959964) are combined with the correlation phi, whose
    numerator is continuity-corrected.
    """
    n = both + first + second + neither
    p1, p2 = (both + first) / n, (both + second) / n
    (l2, u2), (l3, u3) = wilson(both + first, n), wilson(both + second, n)
    product = (both + first) * (second + neither) * (both + second) * (first + neither)
    numerator = both * neither - first * second
    if numerator > 0:
        numerator = max(numerator - n / 2, 0)
    phi = numerator / np.sqrt(product) if product else 0.0
    dl2, du2, dl3, du3 = p1 - l2, u2 - p1, p2 - l3, u3 - p2
    delta = np.sqrt(dl2**2 - 2 * phi * dl2 * du3 + du3**2)
    epsilon = np.sqrt(du2**2 - 2 * phi * du2 * dl3 + dl3**2)
    d = (first - second) / n
    return [float(d - delta), float(d + epsilon)]


def c4(chips, mips, ips, v):
    """C4: d = p_C - p_M, the shares of runs in which CHIPS and MIPS (w/ SLOPE) are each
    strictly closer to `v` than IPS, with Newcombe's interval and the label."""
    chips, mips, ips = (np.asarray(x, float) for x in (chips, mips, ips))
    v = np.broadcast_to(np.asarray(v, float), chips.shape)
    kept = np.isfinite(chips) & np.isfinite(mips) & np.isfinite(ips) & np.isfinite(v)
    n, n_kept = len(chips), int(kept.sum())
    error = {name: np.abs(x - v)[kept] for name, x in (("c", chips), ("m", mips), ("i", ips))}
    c, m = error["c"] < error["i"], error["m"] < error["i"]
    cells = {
        "both": int((c & m).sum()),
        "chips_only": int((c & ~m).sum()),
        "mips_only": int((~c & m).sum()),
        "neither": int((~c & ~m).sum()),
    }
    out = {"runs": n, "removed": n - n_kept, **cells}
    if n_kept:
        out |= {
            "p_chips": float(c.mean()),
            "p_mips": float(m.mean()),
            "d": (cells["chips_only"] - cells["mips_only"]) / n_kept,
            "d_interval": newcombe(*cells.values()),
            "chips_closer_than_mips": float((error["c"] < error["m"]).mean()),
        }
    if too_many_removed(out["removed"], n):
        out["label"] = "not evaluable"
    elif out["d_interval"][0] > 0:
        out["label"] = "holds"
    elif out["d_interval"][1] < 0:
        out["label"] = "flips"
    else:
        out["label"] = "undecided"
    return out


def two_standard_errors(p, n):
    return 2 * np.sqrt(p * (1 - p) / n)


def within(share, published, tolerance):
    """|share - published| <= tolerance, ends included despite the rounding of decimals."""
    return abs(share - published) <= tolerance + 1e-12


def replication_c3(comparison, published):
    """Section 8: a share against V_on over the 150 runs within two binomial standard errors
    of the published share (0.75 +- 0.071, 0.65 +- 0.078)."""
    if comparison["label"] == "not evaluable":
        return "not evaluable"
    if within(comparison["p"], published, two_standard_errors(published, C3_RUNS)):
        return "reproduced"
    return "not reproduced"


def replication_c4(comparison, published, exact=False):
    """Section 8: a share against V_on over the 100 runs within two binomial standard errors
    of the printed share, or 0.02 if that is larger; with `exact`, the count equal to the
    printed count and no run removed."""
    if exact:
        same = comparison["removed"] == 0 and comparison["y_closer"] == round(published * C4_RUNS)
        return "reproduced" if same else "not reproduced"
    if comparison["label"] == "not evaluable":
        return "not evaluable"
    tolerance = max(two_standard_errors(published, C4_RUNS), C4_FLOOR)
    if within(comparison["p"], published, tolerance):
        return "reproduced"
    return "not reproduced"
