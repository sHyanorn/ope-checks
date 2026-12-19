from statistics import NormalDist

import pytest

from ope_checks import reading


@pytest.mark.parametrize("k, n", [(0, 10), (95, 100), (287, 300), (3_800, 4_000), (50, 50)])
def test_the_ends_of_the_wilson_interval_lie_z_standard_errors_from_the_share(k, n):
    z = NormalDist().inv_cdf(0.975)
    low, high = reading.wilson(k, n)
    assert low < high
    for p in (low, high):  # the two roots of (k/n - p)^2 = z^2 p (1 - p) / n
        assert (k / n - p) ** 2 == pytest.approx(z**2 * p * (1 - p) / n, rel=1e-9, abs=1e-15)


@pytest.mark.parametrize(
    "interval, expected",
    [
        ((0.925, 0.975), "adequate"),
        ((0.93, 0.98), "unresolved"),
        ((0.92, 0.97), "unresolved"),
        ((0.92, 0.98), "unresolved"),
        ((0.90, 0.9249), "under-covers"),
        ((0.9751, 0.99), "over-covers"),
    ],
)
def test_the_label_reads_the_wilson_interval_against_the_band(interval, expected):
    assert reading.label(interval) == expected


def test_adequate_needs_a_share_of_the_data_sets_whose_wilson_interval_fits_the_band():
    adequate = [k for k in range(301) if reading.label(reading.wilson(k, 300)) == "adequate"]
    assert adequate == [287] and reading.can_be_adequate(300)
    assert not reading.can_be_adequate(200) and not reading.can_be_adequate(250)
