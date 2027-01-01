import datetime
import tracemalloc
import warnings

import numpy as np
import pytest

from ope_checks import Log, block_interval, intervals

MINUTE = 60.0


def six_times(minutes, **columns):
    """A log of two blocks of ten minutes, A and B, six times over: twelve blocks.

    The rows of each pair come `minutes` after its start, with `columns`."""
    time = (np.arange(0, 120, 20)[:, None] + np.array(minutes)).ravel() * MINUTE
    return Log(time=time, **{name: np.tile(x, 6) for name, x in columns.items()})


def drawn_a_and_b(seed, i):
    """How many blocks of A and of B replicate i of a log of `six_times` draws."""
    drawn = np.random.default_rng([seed, i]).multinomial(12, np.full(12, 1 / 12))
    return drawn[::2].sum(), drawn[1::2].sum()


def a_and_b():
    """A logged and an on-policy log of `six_times`.

    Logged: weighted rewards 1 and 0 over 1 and 3 rows of A and B; on-policy: rewards 1
    and 2. The IPS ratio of the whole is (1/4) / (3/4) = 1/3.
    """
    minutes = [0, 10, 11, 12]
    logged = six_times(minutes, reward=[1, 0, 0, 0], propensity=[0.5] * 4, target=[0.5] * 4)
    return logged, six_times(minutes, reward=[1, 1, 1, 0])


def test_replicates_draw_the_same_blocks_in_both_logs():
    logged, on_policy = a_and_b()
    got = block_interval(logged, minutes=10, reference=on_policy, n_replicates=400, seed=5)
    assert got.estimate == pytest.approx(1 / 3) and got.blocks == 12 and got.undefined == 0
    # a draw of a blocks of A and b of B gives a / (a + 2b) when both logs take them;
    # drawn apart, A alone in one log and B alone in the other would give (1/1) / (2/3)
    for i, value in enumerate(got.replicates):
        a, b = drawn_a_and_b(5, i)
        assert value == pytest.approx(a / (a + 2 * b))
    assert (got.low, got.high) == tuple(np.percentile(got.replicates, [2.5, 97.5]))


def test_replicate_i_draws_from_its_own_seed_across_chunks(monkeypatch):
    monkeypatch.setattr(intervals, "CHUNK", 7)  # 1,429 chunks, the last of 4 replicates
    logged, on_policy = a_and_b()
    got = block_interval(logged, minutes=10, reference=on_policy, seed=5)
    expected = [a / (a + 2 * b) for a, b in (drawn_a_and_b(5, i) for i in range(10_000))]
    assert got.replicates.tolist() == pytest.approx(expected)


def test_the_reference_s_mean_reward_is_over_its_own_rows():
    # logged as in a_and_b, 1 and 3 rows of A and B; on-policy: reward 1 in the 1 row of A,
    # rewards 1 and 0 in the 2 rows of B. The IPS ratio of the whole is (1/4) / (2/3) = 3/8
    logged, _ = a_and_b()
    on_policy = six_times([0, 10, 11], reward=[1, 1, 0])
    got = block_interval(logged, minutes=10, reference=on_policy, n_replicates=400, seed=5)
    assert got.estimate == pytest.approx(3 / 8) and got.blocks == 12
    for i, value in enumerate(got.replicates):
        a, b = drawn_a_and_b(5, i)
        # IPS a / (a + 3b) over the reference's mean reward (a + b) / (a + 2b)
        assert value == pytest.approx(a * (a + 2 * b) / ((a + 3 * b) * (a + b)))


def test_the_interval_follows_the_level():
    logged, on_policy = a_and_b()
    got = block_interval(logged, minutes=10, reference=on_policy, level=0.5, seed=1)
    assert (got.low, got.high) == tuple(np.percentile(got.replicates, [25, 75]))


def test_a_level_of_95_percent_takes_the_percentiles_2_5_and_97_5():
    # rewards of any value in 24 blocks: no two replicates tie, so each percentile has its own value
    rng = np.random.default_rng(0)
    log = Log(reward=rng.random(240), time=np.arange(240) * MINUTE)
    got = block_interval(log, minutes=10, n_replicates=1_000, seed=1)
    assert len(np.unique(got.replicates)) == 1_000
    assert (got.low, got.high) == tuple(np.percentile(got.replicates, [2.5, 97.5]))


def test_ips_divides_by_the_rows_of_each_replicate():
    log = six_times([0, 0, 10], reward=[1, 0, 1], propensity=[0.5, 0.5, 0.25], target=[1, 0.5, 1])
    got = block_interval(log, minutes=10, n_replicates=50, seed=2)
    assert got.estimate == pytest.approx((2 + 4) / 3)
    for i, value in enumerate(got.replicates):
        a, b = drawn_a_and_b(2, i)
        assert value == pytest.approx((2 * a + 4 * b) / (2 * a + b))


def test_snips_divides_by_the_weights_of_each_replicate():
    log = six_times([0, 0, 10], reward=[1, 0, 1], propensity=[0.5, 0.5, 0.25], target=[1, 0.5, 1])
    got = block_interval(log, minutes=10, estimator="snips", n_replicates=50, seed=2)
    assert got.estimate == pytest.approx((2 + 4) / (2 + 1 + 4))
    for i, value in enumerate(got.replicates):
        a, b = drawn_a_and_b(2, i)
        assert value == pytest.approx((2 * a + 4 * b) / (3 * a + 4 * b))


def test_without_a_seed_the_seed_drawn_is_returned():
    logged, on_policy = a_and_b()
    first = block_interval(logged, minutes=10, reference=on_policy, n_replicates=20)
    again = block_interval(
        logged, minutes=10, reference=on_policy, n_replicates=20, seed=first.seed
    )
    assert (first.replicates == again.replicates).all()


def test_blocks_run_from_start_to_end():
    log = Log(reward=np.arange(120) % 2, time=np.arange(120) * MINUTE)
    got = block_interval(log, minutes=5, start=-10 * MINUTE, end=120 * MINUTE, seed=0)
    assert got.blocks == 26 and got.undefined == 0
    got = block_interval(log, minutes=7, seed=0)  # 119 minutes and one microsecond
    assert got.blocks == 18
    got = block_interval(log, minutes=10, start=np.datetime64("1969-12-31T23:50"), seed=0)
    assert got.blocks == 13


@pytest.mark.parametrize(
    "moment",
    [
        lambda s: s,
        lambda s: np.datetime64(round(s * 1e6), "us"),
        lambda s: datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=s),
    ],
    ids=["seconds", "datetime64", "datetime"],
)
def test_start_and_end_keep_their_fractions_of_a_second(moment):
    # a row 0.25 seconds before each boundary of the blocks of a minute from 0.5 seconds on,
    # and one at it: with start at 0 both would lie in the later block
    boundary = 0.5 + MINUTE * np.arange(1, 13)
    log = Log(
        reward=np.tile([1, 0], 12),
        time=np.column_stack([boundary - 0.25, boundary]).ravel(),
    )
    got = block_interval(
        log, minutes=1, start=moment(0.5), end=moment(12 * MINUTE + 0.75), n_replicates=50, seed=5
    )
    # 13 blocks, the first with the reward 1, the last with the reward 0, the rest with both
    assert got.blocks == 13
    for i, value in enumerate(got.replicates):
        drawn = np.random.default_rng([5, i]).multinomial(13, np.full(13, 1 / 13))
        assert value == pytest.approx(drawn[:-1].sum() / (drawn[:-1].sum() + drawn[1:].sum()))
    with pytest.raises(ValueError, match=r"time\[23\] of the log is not before end"):
        block_interval(log, minutes=1, end=moment(12 * MINUTE + 0.5))


@pytest.mark.parametrize("kind", ["datetime", "pandas"])
def test_start_and_end_with_a_time_zone_are_taken_in_utc(kind):
    time = np.datetime64("2026-01-01T00:00") + np.arange(120) * np.timedelta64(1, "m")
    log = Log(reward=np.arange(120) % 2, time=time)
    start, end = np.datetime64("2025-12-31T23:50"), np.datetime64("2026-01-01T02:00")
    want = block_interval(log, minutes=10, start=start, end=end, n_replicates=200, seed=0)
    # the same times in Tokyo, nine hours ahead of UTC
    tokyo = datetime.timezone(datetime.timedelta(hours=9))
    ends = [datetime.datetime(2026, 1, 1, h, m, tzinfo=tokyo) for h, m in ((8, 50), (11, 0))]
    if kind == "pandas":
        pd = pytest.importorskip("pandas")
        ends = [pd.Timestamp(f"2026-01-01 {t}", tz="Asia/Tokyo") for t in ("08:50", "11:00")]
    got = block_interval(log, minutes=10, start=ends[0], end=ends[1], n_replicates=200, seed=0)
    assert got.blocks == want.blocks == 13
    assert np.array_equal(got.replicates, want.replicates)
    assert (got.estimate, got.low, got.high) == (want.estimate, want.low, want.high)


def test_replicates_without_weight_are_counted_and_left_out():
    # weight in 5 of 300 blocks: a replicate misses all five with probability about 0.0065
    time = np.array([0, 60, 120, 180, 299, 30, 90, 150, 210, 240, 260, 280]) * MINUTE
    target = np.repeat([1, 0], [5, 7])
    log = Log(reward=np.arange(12) % 2, time=time, propensity=np.ones(12), target=target)
    got = block_interval(log, minutes=1, estimator="snips", n_replicates=10_000, seed=3)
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
        ({"n_replicates": 1e4}, "n_replicates must be an integer, got 10000.0"),
        ({"seed": -1}, "seed must be a non-negative integer or a sequence of them, got -1"),
        ({"start": 5 * MINUTE}, r"time\[0\] of the log is before start"),
        ({"end": 12 * MINUTE}, r"time\[3\] of the log is not before end"),
    ],
)
def test_arguments_out_of_range_are_named(arguments, message):
    logged, on_policy = a_and_b()
    with pytest.raises(ValueError, match=message):
        block_interval(logged, reference=on_policy, **({"minutes": 10} | arguments))


def test_n_replicates_may_be_a_numpy_integer():
    logged, on_policy = a_and_b()
    want = block_interval(logged, minutes=10, reference=on_policy, n_replicates=100, seed=1)
    for count in ({"n_replicates": np.array(100)}, {"n_replicates": np.int64(100)}):
        got = block_interval(logged, minutes=10, reference=on_policy, **count, seed=1)
        assert np.array_equal(got.replicates, want.replicates)
        assert (got.low, got.high) == (want.low, want.high)


def test_a_reference_must_be_on_policy_and_have_reward():
    logged, on_policy = a_and_b()
    with pytest.raises(ValueError, match="the reference is an on-policy log"):
        block_interval(logged, minutes=10, reference=logged)
    silent = Log(reward=[0, 0], time=[0, 10 * MINUTE])
    with pytest.raises(ValueError, match="the reference has no reward"):
        block_interval(logged, minutes=10, reference=silent)
    early = Log(reward=[1, 1], time=[-MINUTE, 0])
    with pytest.raises(ValueError, match=r"time\[0\] of the reference is before start"):
        block_interval(logged, minutes=10, reference=early, start=0)


def test_replicates_drawn_in_parts_are_those_drawn_at_once(monkeypatch):
    # weights of 1 and rewards of 0 or 1: sums over blocks are exact in any order
    log = Log(reward=np.arange(600) % 3 == 0, time=np.arange(600) * MINUTE)
    at_once = block_interval(log, minutes=5, n_replicates=1201, seed=8)  # 120 blocks
    parts, draw = [], intervals._drawn

    def drawn(seed, first, n, n_blocks):
        parts.append(n)
        return draw(seed, first, n, n_blocks)

    monkeypatch.setattr(intervals, "_drawn", drawn)
    monkeypatch.setattr(intervals, "CELLS", 7 * 120)
    got = block_interval(log, minutes=5, n_replicates=1201, seed=8)
    assert (got.replicates == at_once.replicates).all()
    assert sum(parts) == 1201 and 2 <= min(parts) and max(parts) <= 7


def test_the_counts_of_a_part_are_held_once(monkeypatch):
    # 1,000 replicates of about 10,000 blocks in 10 parts of 8 MB as float64; a list of
    # rows turned into an array, and the array cast for the product, held each part twice
    monkeypatch.setattr(intervals, "CELLS", 1_000_000)
    time = np.sort(np.random.default_rng(0).uniform(0, 10_000, 2_000)) * MINUTE
    log = Log(reward=np.arange(2_000) % 2, time=time)
    tracemalloc.start()
    try:
        block_interval(log, minutes=1, n_replicates=1_000, seed=0)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1.5 * 8 * intervals.CELLS


def test_too_many_undefined_replicates_stop_the_interval():
    # weight in 3 of 20 blocks: a replicate misses all three with probability 0.85^20 = 0.039
    time = np.array([0, 10, 19, 1, 3, 5, 7, 9, 11, 13, 15, 17]) * MINUTE
    target = np.repeat([1, 0], [3, 9])
    log = Log(reward=np.ones(12), time=time, propensity=np.ones(12), target=target)
    with pytest.raises(
        ValueError,
        match=r"[2-4]\d\d replicates of 10,000 are undefined, over 1%: their blocks hold no "
        "rows, with SNIPS no weight, or no reward of the reference",
    ):
        block_interval(log, minutes=1, estimator="snips", n_replicates=10_000, seed=0)


def test_a_target_without_weight_has_no_snips_estimate():
    time = np.arange(12) * 10 * MINUTE
    log = Log(reward=np.arange(12) % 2, time=time, propensity=np.ones(12), target=np.zeros(12))
    with pytest.raises(ValueError, match="the target gives no weight to any row"):
        block_interval(log, minutes=10, estimator="snips")


@pytest.mark.parametrize("estimator", ["ips", "snips"])
def test_a_log_without_weighted_reward_has_no_interval(estimator):
    # as coverage_check: every replicate would be 0, and so the interval [0, 0]
    time = np.arange(12) * 10 * MINUTE
    half = np.arange(12) % 2
    silent = Log(reward=np.zeros(12), time=time)
    elsewhere = Log(reward=half, time=time, propensity=np.ones(12), target=1 - half)
    for log in (silent, elsewhere):
        with pytest.raises(ValueError, match="the log has no reward that the target gives weight"):
            block_interval(log, minutes=10, estimator=estimator, seed=0)


def test_a_log_with_rows_in_fewer_than_twelve_blocks_has_no_interval():
    def log(blocks):
        time = (np.array(blocks)[:, None] * 10 + np.arange(10)).ravel() * MINUTE  # a row a minute
        return Log(reward=np.arange(len(time)) % 2, time=time)

    # rows in 6 blocks, and in 6 of 16: the empty blocks between them do not count, and what helps
    # goes by whether the rows of a time come at once
    apart = "a mailing, shorter blocks do not help: resample users, .* over hours or days, shorter"
    for blocks, do in ((range(6), "Shorter blocks give"), (range(0, 16, 3), apart)):
        with pytest.raises(
            ValueError,
            match=r"the log has rows in 6 of its blocks of 10 minutes; block_interval needs "
            rf"at least 12, .*{do}",
        ):
            block_interval(log(blocks), minutes=10, seed=0)
    assert block_interval(log(range(12)), minutes=10, n_replicates=100, seed=0).blocks == 12


def test_the_blocks_of_the_reference_do_not_count_toward_twelve():
    log = Log(reward=np.arange(60) % 2, time=np.arange(60) * MINUTE)  # rows in 6 blocks
    reference = Log(reward=np.ones(120), time=np.arange(120) * MINUTE)  # and in 12
    with pytest.raises(ValueError, match="6 of its blocks of 10 minutes; .*Shorter blocks"):
        block_interval(log, minutes=10, reference=reference, seed=0)


def visits(seed, n_users, n=600, logged=True):
    """Rows of `n_users` users with unequal numbers of rows, whose ids are strings, in time
    order; the code of each row's user in the order of the ids."""
    rng = np.random.default_rng(seed)
    user = np.minimum(rng.integers(n_users, size=n), rng.integers(n_users, size=n))
    weights = {"propensity": np.full(n, 0.5), "target": rng.random(n)} if logged else {}
    log = Log(
        reward=rng.random(n) < 0.3,
        time=np.sort(rng.uniform(0, 86_400, n)),
        impression=[f"user-{i:03}" for i in user],
        **weights,
    )
    return log, np.unique(user, return_inverse=True)[1]


@pytest.mark.parametrize("estimator", ["ips", "snips"])
def test_impressions_are_resampled_with_all_their_rows(estimator):
    log, user = visits(0, 80)
    got = block_interval(
        log, minutes="impressions", estimator=estimator, n_replicates=1_200, seed=5
    )
    n_users = user.max() + 1
    weighted = np.bincount(user, log.weight * log.reward)
    size = np.bincount(user, log.weight if estimator == "snips" else None)
    assert got.blocks == n_users and got.undefined == 0
    assert got.estimate == pytest.approx(weighted.sum() / size.sum())
    for i, value in enumerate(got.replicates):
        drawn = np.random.default_rng([5, i]).multinomial(n_users, np.full(n_users, 1 / n_users))
        assert value == pytest.approx(drawn @ weighted / (drawn @ size))
    assert (got.low, got.high) == tuple(np.percentile(got.replicates, [2.5, 97.5]))


def test_each_log_draws_its_own_impressions():
    (log, user), (reference, other) = visits(0, 80), visits(1, 50, logged=False)
    got = block_interval(
        log, minutes="impressions", reference=reference, n_replicates=200, seed=(5, 6)
    )
    assert got.blocks == user.max() + 1
    for i, value in enumerate(got.replicates):
        rng, means = np.random.default_rng([5, 6, i]), []
        for x, code in ((log, user), (reference, other)):
            n = code.max() + 1
            drawn = rng.multinomial(n, np.full(n, 1 / n))
            sums = np.bincount(code, x.weight * x.reward), np.bincount(code)
            means.append(drawn @ sums[0] / (drawn @ sums[1]))
        assert value == pytest.approx(means[0] / means[1])


def test_impressions_are_resampled_only_where_a_log_has_them():
    log, _ = visits(0, 80)
    columns = {"reward": log.reward, "time": log.time}
    for arguments, changed, message in (
        ({}, {}, "minutes='impressions' needs the impression of each row of the log"),
        ({"start": 0}, {"impression": log.impression}, "minutes='impressions' takes no start"),
        ({"end": 9e4}, {"impression": log.impression}, "minutes='impressions' takes no start"),
        (
            {},
            {"impression": np.arange(600) % 11},
            "the log has 11 impressions; block_interval needs at least 12",
        ),
        (
            {},
            {"impression": np.array([None, *log.impression[1:]], dtype=object)},
            r"impression\[0\] of the log is None, where most labels are str",
        ),
        (
            {},
            {"impression": np.array([*range(599), float("nan")], dtype=object)},
            r"impression\[599\] of the log is nan: a label must not be missing\. Give each visitor",
        ),
        (
            {"reference": Log(**columns)},
            {"impression": log.impression},
            "minutes='impressions' needs the impression of each row of the reference",
        ),
    ):
        x = Log(**columns, **changed)
        with pytest.raises(ValueError, match=message):
            block_interval(x, minutes="impressions", **arguments)
    # and in the reference
    missing = Log(**columns, impression=np.array([0, float("nan"), *range(598)], dtype=object))
    with pytest.raises(ValueError, match=r"impression\[1\] of the reference is nan"):
        block_interval(log, minutes="impressions", reference=missing)
    # those of the reference do not count toward twelve
    few = Log(**columns, impression=np.arange(600) % 11)
    many = Log(**columns, impression=np.arange(600) % 50)
    with pytest.raises(ValueError, match="the log has 11 impressions"):
        block_interval(few, minutes="impressions", reference=many)
    with pytest.raises(ValueError, match="minutes must be a number or 'impressions', got 'rows'"):
        block_interval(log, minutes="rows")  # type: ignore[arg-type]


@pytest.mark.filterwarnings("ignore:the mean weight is")
def test_ess_falls_to_the_rows_that_hold_the_weight():
    time = np.arange(120) * MINUTE
    reward = np.arange(120) % 2
    target = np.full(120, 0.5)
    uniform = Log(reward=reward, time=time, propensity=np.full(120, 0.25), target=target)
    assert block_interval(uniform, minutes=10, n_replicates=10, seed=0).ess == 120
    propensity = np.full(120, 0.5)
    propensity[7] = 1e-6  # a weight of 500,000 among weights of 1
    one = Log(reward=reward, time=time, propensity=propensity, target=target)
    assert block_interval(one, minutes=10, n_replicates=10, seed=0).ess < 10


def amounts_log(rng, n, users=None, logged=True):
    """Rows of ten actions with a long-tailed amount each, by `users` where given."""
    weights = {"propensity": np.full(n, 0.5), "target": rng.uniform(0, 1, n)} if logged else {}
    return Log(
        reward=np.exp(1.5 * rng.standard_normal(n)),
        time=np.arange(n) * MINUTE,
        impression=None if users is None else rng.integers(users, size=n),
        **weights,
    )


@pytest.mark.parametrize("users", [None, 30])
@pytest.mark.parametrize("with_reference", [False, True])
@pytest.mark.parametrize("estimator", ["ips", "snips"])
def test_equal_rewards_counts_what_each_user_or_row_moves_the_estimate(
    estimator, with_reference, users
):
    rng = np.random.default_rng(4)
    log = amounts_log(rng, 240, users)
    reference = amounts_log(rng, 300, users, logged=False) if with_reference else None

    def estimate(rows, on_rows):
        """With these numbers of copies of the rows of the log and of the reference."""
        value = (rows * log.weight * log.reward).sum()
        value /= (rows if estimator == "ips" else rows * log.weight).sum()
        if reference is not None:
            value /= (on_rows * reference.reward).sum() / on_rows.sum()
        return value

    step, moves = 1e-6, []
    for which, x in enumerate([log] if reference is None else [log, reference]):
        ids = np.arange(len(x)) if x.impression is None else x.impression
        for i in np.unique(ids):
            rows = [np.ones(240), np.ones(300)]
            for sign in (1, -1):
                rows[which] = 1 + sign * step * (ids == i)
                moves.append(sign * estimate(*rows))
    move = np.array(moves).reshape(-1, 2).sum(axis=1)
    expected = (move**2).sum() ** 2 / (move**4).sum()
    # the same whether users or blocks of time are resampled
    for minutes in (10, "impressions") if users else (10,):
        ci = block_interval(
            log,
            minutes=minutes,
            reference=reference,
            estimator=estimator,
            n_replicates=10,
            seed=0,
        )
        assert ci.equal_rewards == pytest.approx(expected, rel=1e-4)


def test_one_large_amount_or_one_user_leaves_few_equal_rewards():
    n = 1_200
    columns = {"time": np.arange(n) * MINUTE, "propensity": np.ones(n), "target": np.ones(n)}
    reward = (np.arange(n) % 2).astype(float)

    def equal(reward, impression=None):
        log = Log(reward=reward, impression=impression, **columns)
        return block_interval(log, minutes=60, n_replicates=10, seed=0).equal_rewards

    assert equal(reward) == pytest.approx(n)
    assert equal(np.where(np.arange(n) == 7, 1e4, reward)) == pytest.approx(1, abs=0.01)
    # one user with a quarter of the rows, all of them rewarded, in every block of an hour
    user = np.where(np.arange(n) % 4 == 1, 0, np.arange(n))
    assert equal(reward) == pytest.approx(n) and equal(reward, user) < 2


def test_ids_that_cannot_be_sorted_leave_the_interval_of_blocks_as_it_was_with_a_note():
    log = amounts_log(np.random.default_rng(5), 240)
    ids = np.array([None, *(f"u{i % 30}" for i in range(239))], dtype=object)
    named = Log(log.reward, log.time, log.propensity, log.target, impression=ids)
    one = block_interval(log, minutes=10, n_replicates=50, seed=1)
    with pytest.warns(UserWarning, match="missing in 1 of the 240 rows of the log, first in row 0"):
        other = block_interval(named, minutes=10, n_replicates=50, seed=1)
    assert (one.low, one.high) == (other.low, other.high)
    assert one.equal_rewards > 0 and np.isnan(other.equal_rewards)
    assert one.notes == () and "mean_weight_range" in other.notes[0]
    ids[0] = 7
    named = Log(log.reward, log.time, log.propensity, log.target, impression=ids)
    assert "impression[0] of the log is 7, where most labels are str" in said_of(named, 10)[0]
    named = Log(log.reward, log.time, log.propensity, log.target, impression=np.full(240, None))
    assert "missing in 240 of the 240 rows" in said_of(named, 10)[0]
    # the range of the mean weight does not go by the ids of the reference
    note = said_of(log, 10, Log(log.reward, log.time, impression=ids))[0]
    assert "impression[0] of the reference is 7" in note and "mean_weight_range" not in note


@pytest.mark.parametrize("minutes", [10, "impressions"])
def test_actions_that_cannot_be_sorted_are_noted(minutes):
    log = amounts_log(np.random.default_rng(5), 240)
    action = np.array([None, *(f"a{i % 3}" for i in range(239))], dtype=object)
    columns = log.reward, log.time, log.propensity, log.target
    note, *others = said_of(Log(*columns, action, np.arange(240) // 2), minutes)
    assert "`action` is missing in 1 of the 240 rows of the log, first in row 0" in note
    assert not others and "equal_rewards" not in note


def joined(seed, lines, action=True):
    """A log of orders at three list prices, often with several items shown to a user at one time,
    in which each order stands `lines(order)` times, as after a join with the table of its lines."""
    rng = np.random.default_rng(seed)
    n = 20_000
    visit = np.sort(rng.integers(n // 2, size=n))
    item = (rng.integers(10, size=n)[visit] + np.arange(n)) % 10  # each once in a visit
    x = {
        "reward": np.where(rng.random(n) < 0.03, np.array([9.9, 19.9, 49.9])[item % 3], 0),
        "time": rng.integers(7 * 1_440, size=n)[visit] * MINUTE,
        "propensity": np.full(n, 0.1),
        "target": rng.dirichlet(np.ones(10))[item],
        "impression": rng.integers(2_000, size=n)[visit],
    } | ({"action": item} if action else {})
    order = np.flatnonzero(x["reward"])
    times = np.ones(n, int)
    times[order] = lines(np.arange(len(order)))
    return Log(**{name: np.repeat(column, times) for name, column in x.items()}), len(order)


def said_of(log, minutes, reference=None):
    """The notes, which are the warnings as well, each once and at the line of the call."""
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        ci = block_interval(log, minutes=minutes, reference=reference, n_replicates=10, seed=0)
    assert [str(w.message) for w in warned] == list(ci.notes)
    assert all(w.category is UserWarning and w.filename == __file__ for w in warned)
    return ci.notes


@pytest.mark.parametrize("minutes", [60, "impressions"])
def test_a_propensity_column_at_half_its_value_is_named(minutes):
    log, _ = joined(6, lambda i: 1)
    columns = {name: getattr(log, name) for name in ("reward", "time", "target", "impression")}
    right, half = (Log(propensity=log.propensity / k, **columns) for k in (1, 2))
    assert said_of(right, minutes) == ()
    (note,) = said_of(half, minutes)
    assert note.startswith(f"the mean weight is {2 * right.weight.mean():.3f}, where right ")


def test_users_who_keep_an_action_are_judged_by_their_id_where_blocks_are_resampled():
    # 42 of 60 users drew the action of the target, which had a probability of 0.5
    user = np.repeat(np.arange(60), 50)
    kept = np.random.default_rng(3).permutation(np.arange(60) % 10 < 7)[user]
    time = np.random.default_rng(4).uniform(0, 172_800, len(user))
    with_id, apart = (
        Log(kept, time, np.full(3_000, 0.5), kept, impression=x) for x in (user, None)
    )
    assert with_id.weight.mean() == pytest.approx(1.4)
    assert said_of(with_id, 60) == ()
    (note,) = said_of(apart, 60)
    assert "resample users, with their id as `impression`" in note


@pytest.mark.parametrize("others, enough", [(0, 27), (1, 56)])
def test_copies_among_many_rewards_are_set_against_the_other_rows_alike(others, enough):
    # 500 rewarded rows, some of them twice, and 1,000 without a reward, `others` of them pairs
    def said(copies):
        rows = np.r_[np.arange(1_500 - others), np.arange(copies), 500 + np.arange(others)]
        log = Log(rows < 500, 60 * rows)
        return intervals.twice("log", log, rows, None)

    # as often as 50 times one more pair than there are: 27 / 527 > 50 * 1 / 1,000
    (note,) = said(enough)
    assert note.startswith(f"{enough} of the {500 + enough} rewarded rows of the log are exact")
    # and with fewer nothing is said, not that the action is missing either
    assert said(enough - 1) == []


@pytest.mark.parametrize("minutes", [60, "impressions"])
@pytest.mark.parametrize("action", [False, True])
def test_orders_that_a_join_repeats_are_named(minutes, action):
    def said(log, reference=None):
        return said_of(log, minutes, reference)

    once, _ = joined(6, lambda i: 1, action)
    assert said(once) == ()
    log, n = joined(6, lambda i: 1 + i % 3, action)  # 0, 1 or 2 copies
    copies = sum(i % 3 for i in range(n))
    (note,) = said(log)
    assert note == (
        f"{copies} of the {n + copies:,} rewarded rows of the log are exact copies of another, "
        f"with its impression{', action' * action} and time, as after a join with a table of "
        "order lines. If each copy repeats the order's total, the estimate is too high: keep one. "
        "If each holds its own line's amount, sum them into one row"
    )
    # rewards of 1 have no amount to share out
    lines = {name: getattr(log, name) for name in ("time", "propensity", "target", "action")}
    (clicks,) = said(Log(reward=log.reward != 0, impression=log.impression, **lines))
    assert clicks == note.replace("table of order", "table of clicks or of order").replace(
        note[note.index(". If each copy") :], ": the estimate is then too high. Remove the copies"
    )
    # rows of one order with amounts of their own are no copies
    apart = log.reward * (1 + 1e-3 * np.random.default_rng(1).random(len(log)))
    columns = ("time", "propensity", "target", "action", "impression")
    lines = {name: getattr(log, name) for name in columns}
    assert said(Log(reward=apart, **lines)) == ()
    # an amount below 0 is a reward as well, and its copies lower the estimate
    (refunds,) = said(Log(reward=-log.reward, **lines))
    assert refunds == note.replace("too high", "too low")
    on = Log(log.reward, log.time, action=log.action, impression=log.impression)
    # without weights only the action tells the items of a visit apart
    of_reference = f"{copies} of the {n + copies:,} rewarded rows of the reference are exact copies"
    assert [note.startswith(of_reference) for note in said(once, on)] == [True] * action


@pytest.mark.parametrize("likely", [False, True])
def test_the_mean_weight_and_its_range_are_those_of_the_formula(likely):
    rng = np.random.default_rng(0)
    n, users = 3_000, 40
    user, time = rng.integers(users, size=n), np.arange(n) * MINUTE
    b, target = rng.uniform(0.05, 0.9, n), rng.uniform(0, 0.9, n) ** 2
    if likely:  # every row got a likely action, and the least variance is the largest
        b = rng.uniform(0.9, 0.95, n)
        target = b * rng.uniform(0.94, 0.96, n)
    log = Log(np.arange(n) % 2, time, propensity=b, target=target, impression=user)
    w = target / b
    cut = np.minimum(w, n**0.5)
    units: dict = {"impressions": [user], 60: [user, np.arange(n) // 60]}
    for minutes, by in units.items():

        def together(w):
            x = w - 1
            return sum(x[user == u].sum() ** 2 for u in np.unique(user)) / (x**2).sum()

        def error(w, by=by, together=together):
            left_out = [
                sum((w.mean() - w[unit != u].mean()) ** 2 for u in np.unique(unit)) for unit in by
            ]
            least = together(w) * ((w - 1) ** 2 * b / (1 - b)).sum() / n**2
            return max(*left_out, least, w.var() / n) ** 0.5

        low = 1 - 5 * error(w) - 10 * together(w) / (n * b.min())
        high = 1 + 5 * error(cut) + (w - cut).mean()
        got = block_interval(log, minutes=minutes, n_replicates=10, seed=0)
        assert low > 0 and together(w) > 1
        assert got.mean_weight == pytest.approx(w.mean())
        assert got.mean_weight_range == pytest.approx((low, high))


def test_an_on_policy_log_has_a_mean_weight_of_one():
    got = block_interval(a_and_b()[1], minutes=10, n_replicates=10, seed=0)
    assert (got.mean_weight, got.mean_weight_range) == (1, (1, 1))


def rows_of(b, target, action):
    """The weights and the propensities of rows that took `action` where every row had the
    probabilities `b` under the logging policy and `target` under the target."""
    b, target = np.array(b), np.array(target)
    return target[action] / b[action], b[action]


def chance(name):
    """Weights, propensities, impressions and blocks of a log with right probabilities whose
    mean weight lies far from 1 by chance, for one reason each."""
    if name == "the action of the target was not drawn, but one as rare was":
        # 996 rows of two actions, 4 of one at 0.004 and none of another at 0.004
        w, b = rows_of([0.496, 0.496, 0.004, 0.004], [0.3, 0, 0, 0.7], np.arange(996) % 2)
        return np.r_[w, np.zeros(4)], np.r_[b, np.full(4, 0.004)], None, None
    if name == "no user but got the best action":
        return *rows_of([0.98, 0.02], [0.5, 0.5], np.zeros(60, int)), np.arange(60), None
    if name == "no user got the action of the target":
        # 12 users with 20 rows each, who keep their action
        w, b = rows_of([0.1] * 10, [0.91] + [0.01] * 9, np.repeat(np.arange(1, 13) % 9 + 1, 20))
        return w, b, np.repeat(np.arange(12), 20), None
    if name == "one account has most of the rows and keeps its action":
        user = np.r_[np.zeros(9_000, int), np.repeat(np.arange(1, 101), 5)]
        w, b = rows_of([0.02] * 50, [0.025] * 25 + [0.015] * 25, user % 50)
        return w, b, user, None
    if name == "the action is kept for an hour":
        hour = np.repeat(np.arange(48), 100)
        return *rows_of([0.5, 0.5], [1, 0], (hour >= 30) * 1), None, hour
    if name == "one row has a heavy weight":
        w, b = rows_of([0.9999, 0.0001], [0.5, 0.5], np.r_[np.zeros(9_999, int), 1])
        return w * np.r_[np.full(9_999, 1.9), 1], b, None, None
    if name == "the probabilities are rounded":
        return np.full(100_000, 1.0005), np.full(100_000, 0.3333), None, None
    if name == "the log has one user":
        w, b = rows_of([0.02] * 50, [0.025] * 25 + [0.015] * 25, np.zeros(500, int))
        return w, b, np.zeros(500, int), None


@pytest.mark.parametrize(
    "name",
    [
        "the action of the target was not drawn, but one as rare was",
        "no user but got the best action",
        "no user got the action of the target",
        "one account has most of the rows and keeps its action",
        "the action is kept for an hour",
        "one row has a heavy weight",
        "the probabilities are rounded",
        "the log has one user",
    ],
)
def test_a_mean_weight_that_chance_explains_lies_in_its_range(name):
    mean, (low, high) = intervals.mean_weight(*chance(name))
    assert low <= mean <= high
    assert abs(mean - 1) > 0.0004


def fault(name):
    """The weights and propensities of 20,000 rows with a fault in the probabilities."""
    rng = np.random.default_rng(1)
    b, target = [0.4, 0.3, 0.2, 0.1], [0.1, 0.1, 0.3, 0.5]
    action = rng.choice(4, size=20_000, p=b)
    w, p = rows_of(b, target, action)
    if name == "a few propensities near 0":
        p = np.where(action == 0, 0.2, p)  # 0.4 written as 0.2, and 20 rows at 1e-7
        p[::1000] = 1e-7
        return w * np.array(b)[action] / p, p
    if name == "an action never logged":
        return rows_of([0.5, 0.3, 0.2, 1], target, action[action < 3])
    return w * {"target too high": 1.05, "target too low": 0.9}[name], p


@pytest.mark.parametrize(
    "name, side",
    [
        ("target too high", 1),
        ("target too low", -1),
        ("an action never logged", -1),
        ("a few propensities near 0", 1),
    ],
)
def test_a_mean_weight_that_a_fault_moves_lies_outside_its_range(name, side):
    w, b = fault(name)
    for users in (None, np.arange(len(w)) // 10):
        mean, (low, high) = intervals.mean_weight(w, b, users, np.arange(len(w)) // 500)
        assert mean > high if side > 0 else mean < low
