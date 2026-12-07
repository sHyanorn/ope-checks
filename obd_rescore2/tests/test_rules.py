"""T8, the rules of A8: Newcombe's interval, the labels of C3 and C4, the replications."""

import numpy as np
import pytest

from obd_rescore2 import rules

# Newcombe (1998), Table III, method 10: (e, f, g, h) and the printed interval of
# (f - g) / n, where e counts the pairs with both events and h those with neither.
TABLE_III = [
    ((36, 12, 2, 0), (0.0569, 0.3404)),
    ((20, 12, 2, 16), (0.0562, 0.3292)),
    ((18, 12, 2, 18), (0.0562, 0.3290)),
    ((36, 14, 0, 0), (0.1528, 0.4167)),
    ((35, 14, 0, 1), (0.1461, 0.4175)),
    ((18, 14, 0, 18), (0.1441, 0.3963)),
    ((2, 97, 1, 0), (0.8721, 0.9854)),
    # printed 0.8736; with eh < fg method 10 is method 8, printed 0.8737, and gives 0.87367
    ((1, 97, 1, 1), (0.8737, 0.9850)),
    ((0, 29, 1, 0), (0.6666, 0.9882)),
    ((2, 98, 0, 0), (0.9178, 0.9945)),
    ((1, 98, 0, 1), (0.9171, 0.9916)),
    ((0, 30, 0, 0), (0.8395, 1.0)),
    ((54, 0, 0, 0), (-0.0664, 0.0664)),
]


@pytest.mark.parametrize(("cells", "printed"), TABLE_III)
def test_t8_the_paired_interval_is_newcombes_method_10(cells, printed):
    np.testing.assert_allclose(rules.newcombe(*cells), printed, rtol=0, atol=6e-5)


def runs(cells, removed=0):
    """CHIPS, MIPS and IPS against a reference 0 in runs of each cell of A8."""
    closer, farther = 0.1, 0.3  # IPS is at 0.2
    pairs = {"both": (closer, closer), "chips_only": (closer, farther)}
    pairs |= {"mips_only": (farther, closer), "neither": (farther, farther)}
    chips, mips = [], []
    for name, count in cells.items():
        chips += [pairs[name][0]] * count
        mips += [pairs[name][1]] * count
    n = len(chips) + removed
    return chips + [np.nan] * removed, mips + [0.1] * removed, [0.2] * n


@pytest.mark.parametrize(
    ("chips_only", "mips_only", "label"),
    [(14, 5, "holds"), (13, 5, "undecided"), (5, 13, "undecided"), (5, 14, "flips")],
)
def test_t8_c4_holds_when_the_interval_of_d_lies_above_zero(chips_only, mips_only, label):
    cells = {"both": 60, "chips_only": chips_only, "mips_only": mips_only, "neither": 20}
    out = rules.c4(*runs(cells), 0)
    assert out["label"] == label
    assert out["d_interval"] == rules.newcombe(*cells.values())
    n = sum(cells.values())
    assert out["d"] == (chips_only - mips_only) / n
    assert out["p_chips"] == (60 + chips_only) / n
    assert out["p_mips"] == (60 + mips_only) / n
    assert out["chips_closer_than_mips"] == chips_only / n


def test_t8_c4_ties_with_ips_count_as_not_closer_and_removed_runs_as_in_c1():
    chips, mips, ips = runs({"both": 50, "chips_only": 0, "mips_only": 0, "neither": 50})
    chips[:10] = [0.2] * 10
    out = rules.c4(chips, mips, ips, 0)
    assert (out["both"], out["mips_only"]) == (40, 10)
    cells = {"both": 60, "chips_only": 30, "mips_only": 0, "neither": 10}
    assert rules.c4(*runs(cells, removed=1), 0)["label"] == "holds"
    assert rules.c4(*runs(cells, removed=2), 0)["label"] == "not evaluable"


def learned(labels):
    """Three variants against IPS at 0.2 with the given labels, reference 0, 100 runs."""
    y = {"holds": [0.1] * 70 + [0.3] * 30, "flips": [0.1] * 30 + [0.3] * 70}
    y |= {"undecided": [0.1] * 50 + [0.3] * 50, "not evaluable": [np.nan] * 2 + [0.1] * 98}
    return {
        name: y[label]
        for name, label in zip(("onehot", "finetune", "combined"), labels, strict=True)
    }


@pytest.mark.parametrize(
    ("labels", "label"),
    [
        (["holds"] * 3, "holds"),
        (["holds", "holds", "undecided"], "undecided"),
        (["holds", "not evaluable", "undecided"], "not evaluable"),
        (["holds", "not evaluable", "flips"], "flips"),
    ],
)
def test_t8_c3_is_labelled_over_the_three_learned_variants(labels, label):
    out = rules.c3(learned(labels), [0.2] * 100, 0)
    assert [x["label"] for x in out["variants"].values()] == labels
    assert out["label"] == label


def comparison(k, n):
    return {"label": "holds", "p": k / n, "y_closer": k, "removed": 0}


@pytest.mark.parametrize(
    ("published", "inside", "outside"),
    [
        (rules.C3_SHARES["learned"], (102, 123), (101, 124)),
        (rules.C3_SHARES["mips_slope"], (86, 109), (85, 110)),
    ],
)
def test_t8_c3_replication_allows_two_standard_errors(published, inside, outside):
    for k in inside:
        assert rules.replication_c3(comparison(k, 150), published) == "reproduced"
    for k in outside:
        assert rules.replication_c3(comparison(k, 150), published) != "reproduced"


def test_t8_c4_replication_allows_two_standard_errors_and_at_least_two_points():
    ml, mips = rules.C4_SHARES[50_000]["chips_ml"], rules.C4_SHARES[100_000]["mips_slope"]
    map_ = rules.C4_SHARES[100_000]["chips_map"]
    assert (ml, mips, map_) == (0.81, 0.79, 1.00)
    assert rules.replication_c4(comparison(74, 100), ml) == "reproduced"  # 2 SE = 0.078
    assert rules.replication_c4(comparison(73, 100), ml) == "not reproduced"
    assert rules.replication_c4(comparison(98, 100), map_) == "reproduced"  # the floor
    assert rules.replication_c4(comparison(97, 100), map_) == "not reproduced"
    assert rules.replication_c4(comparison(79, 100), mips, exact=True) == "reproduced"
    assert rules.replication_c4(comparison(80, 100), mips, exact=True) == "not reproduced"
    removed = comparison(79, 100) | {"label": "not evaluable", "removed": 2}
    assert rules.replication_c4(removed, mips) == "not evaluable"
    assert rules.replication_c4(removed, mips, exact=True) == "not reproduced"
