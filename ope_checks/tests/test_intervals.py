import numpy as np
import pytest

from ope_checks import Log, block_interval

MINUTE = 60.0


def two_blocks():
    """Blocks A and B of ten minutes in a logged and an on-policy log.

    Logged: weighted rewards 1 and 0 over 1 and 3 rows; on-policy: rewards 1 and 2 over
    1 and 3 rows. The IPS ratio of the whole is (1/4) / (3/4) = 1/3.
    """
    logged = Log(
        reward=[1, 0, 0, 0],
        time=[0, 10 * MINUTE, 11 * MINUTE, 12 * MINUTE],
        propensity=[0.5, 0.5, 0.5, 0.5],
        target=[0.5, 0.5, 0.5, 0.5],
    )
    on_policy = Log(reward=[1, 1, 1, 0], time=[0, 10 * MINUTE, 11 * MINUTE, 12 * MINUTE])
    return logged, on_policy


def test_replicates_draw_the_same_blocks_in_both_logs():
    logged, on_policy = two_blocks()
    got = block_interval(logged, minutes=10, reference=on_policy, n_replicates=400, seed=5)
    assert got.estimate == pytest.approx(1 / 3) and got.blocks == 2 and got.undefined == 0
    # A draw of A twice gives 1, of B twice 0, of each once 1/3; drawing the two logs
    # apart would also give (1/1) / (2/3) = 1.5.
    expected = {(2, 0): 1.0, (1, 1): 1 / 3, (0, 2): 0.0}
    for i, value in enumerate(got.replicates):
        drawn = np.random.default_rng([5, i]).multinomial(2, [0.5, 0.5])
        assert value == pytest.approx(expected[tuple(drawn)])
    assert (got.low, got.high) == tuple(np.percentile(got.replicates, [2.5, 97.5]))


def test_the_interval_follows_the_level():
    logged, on_policy = two_blocks()
    got = block_interval(logged, minutes=10, reference=on_policy, level=0.5, seed=1)
    assert (got.low, got.high) == tuple(np.percentile(got.replicates, [25, 75]))


def test_snips_divides_by_the_weights_of_each_replicate():
    log = Log(
        reward=[1, 0, 1],
        time=[0, 0, 10 * MINUTE],
        propensity=[0.5, 0.5, 0.25],
        target=[1, 0.5, 1],
    )
    got = block_interval(log, minutes=10, estimator="snips", n_replicates=50, seed=2)
    assert got.estimate == pytest.approx((2 + 4) / (2 + 1 + 4))
    for i, value in enumerate(got.replicates):
        a, b = np.random.default_rng([2, i]).multinomial(2, [0.5, 0.5])
        assert value == pytest.approx((2 * a + 4 * b) / (3 * a + 4 * b))


def test_without_a_seed_the_seed_drawn_is_returned():
    logged, on_policy = two_blocks()
    first = block_interval(logged, minutes=10, reference=on_policy, n_replicates=20)
    again = block_interval(
        logged, minutes=10, reference=on_policy, n_replicates=20, seed=first.seed
    )
    assert (first.replicates == again.replicates).all()


def test_blocks_run_from_start_to_end():
    log = Log(reward=np.arange(60) % 2, time=np.arange(60) * MINUTE)
    got = block_interval(log, minutes=5, start=-10 * MINUTE, end=60 * MINUTE, seed=0)
    assert got.blocks == 14 and got.undefined == 0
    got = block_interval(log, minutes=7, seed=0)  # 59 minutes and one microsecond
    assert got.blocks == 9
    got = block_interval(log, minutes=10, start=np.datetime64("1969-12-31T23:50"), seed=0)
    assert got.blocks == 7


def test_replicates_without_rows_are_counted_and_left_out():
    # rows in 5 of 300 blocks: a replicate misses all five with probability about 0.0065
    time = np.array([0, 60, 120, 180, 299]) * MINUTE
    log = Log(reward=[1, 0, 1, 0, 1], time=time, propensity=np.ones(5), target=np.ones(5))
    got = block_interval(log, minutes=1, n_replicates=10_000, seed=3)
    assert 0 < got.undefined <= 100
    defined = got.replicates[np.isfinite(got.replicates)]
    assert len(defined) == 10_000 - got.undefined
    assert (got.low, got.high) == tuple(np.percentile(defined, [2.5, 97.5]))


@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"minutes": 0}, "minutes must be above 0, got 0"),
        ({"estimator": "dr"}, "estimator must be 'ips' or 'snips', got 'dr'"),
        ({"level": 1}, "level must be between 0 and 1, got 1"),
        ({"n_replicates": 0}, "n_replicates must be at least 1, got 0"),
        ({"seed": -1}, "seed must be a non-negative integer or a sequence of them, got -1"),
        ({"start": 5 * MINUTE}, r"time\[0\] of the log is before start"),
        ({"end": 12 * MINUTE}, r"time\[3\] of the log is not before end"),
        ({"minutes": 20}, "the log has rows in 1 block; it needs at least 2"),
    ],
)
def test_arguments_out_of_range_are_named(arguments, message):
    logged, on_policy = two_blocks()
    with pytest.raises(ValueError, match=message):
        block_interval(logged, reference=on_policy, **({"minutes": 10} | arguments))


def test_a_reference_must_be_on_policy_and_have_reward():
    logged, on_policy = two_blocks()
    with pytest.raises(ValueError, match="the reference is an on-policy log"):
        block_interval(logged, minutes=10, reference=logged)
    silent = Log(reward=[0, 0], time=[0, 10 * MINUTE])
    with pytest.raises(ValueError, match="the reference has no reward"):
        block_interval(logged, minutes=10, reference=silent)
    early = Log(reward=[1, 1], time=[-MINUTE, 0])
    with pytest.raises(ValueError, match=r"time\[0\] of the reference is before start"):
        block_interval(logged, minutes=10, reference=early, start=0)


def test_too_many_replicates_without_rows_stop_the_interval():
    # rows in 3 of 20 blocks: a replicate misses all three with probability 0.85^20 = 0.039
    log = Log(reward=[1, 0, 1], time=np.array([0, 10, 19]) * MINUTE)
    with pytest.raises(
        ValueError,
        match=r"[2-4]\d\d replicates of 10,000 are undefined, over 1%: their blocks hold no "
        "rows, with SNIPS no weight, or no reward of the reference",
    ):
        block_interval(log, minutes=1, n_replicates=10_000, seed=0)


def test_a_target_without_weight_has_no_snips_estimate():
    log = Log(reward=[1, 0], time=[0, 10 * MINUTE], propensity=[1, 1], target=[0, 0])
    with pytest.raises(ValueError, match="the target gives no weight to any row"):
        block_interval(log, minutes=10, estimator="snips")
