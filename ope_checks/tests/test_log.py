import numpy as np
import pytest

from ope_checks import Log, block_interval

TIME = np.array([0.0, 60.0, 120.0])


def test_a_log_keeps_its_rows_as_arrays():
    log = Log(reward=[1, 0, 1], time=TIME, propensity=[0.5, 0.25, 1], target=[0.5, 0.5, 0])
    assert log.reward.dtype == float and log.reward.tolist() == [1, 0, 1]
    assert log.time.dtype == np.dtype("datetime64[us]")
    assert log.time.astype(np.int64).tolist() == [0, 60_000_000, 120_000_000]
    assert log.weight.tolist() == [1, 2, 0]


def test_an_on_policy_log_has_weights_of_one():
    log = Log(reward=[1, 0], time=np.array(["2026-01-01T00:00", "2026-01-01T00:05"], "M8[ns]"))
    assert log.weight.tolist() == [1, 1]
    assert np.diff(log.time.astype(np.int64)).tolist() == [300_000_000]


@pytest.mark.parametrize("start", [0, 1.7e9])
def test_numbers_that_span_decades_are_not_seconds(start):
    # four days of a row a minute, in milliseconds, and nine years of seconds
    minutes = np.arange(4 * 1_440)
    message = r"time\[5260\] is .*: seconds over more than ten years look like milliseconds, "
    with pytest.raises(ValueError, match=message + "microseconds or nanoseconds"):
        Log(reward=minutes % 2, time=start + minutes * 60_000.0)
    nine_years = np.linspace(0, 9 * 365 * 86_400, 100)
    assert len(Log(reward=np.ones(100), time=start + nine_years)) == 100


def test_times_that_say_their_unit_may_span_decades():
    log = Log(reward=[0, 1], time=np.array(["1990-01-01", "2026-01-01"], "M8[ms]"))
    assert log.time[1] - log.time[0] == np.timedelta64(13_149, "D")


def test_columns_of_a_data_frame_are_taken_as_they_are():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame({"click": [0, 1], "ts": pd.to_datetime(["2026-01-01", "2026-01-02"])})
    log = Log(reward=frame.click, time=frame.ts)
    assert log.reward.tolist() == [0, 1]
    assert log.time[1] - log.time[0] == np.timedelta64(1, "D")


@pytest.mark.parametrize("labels", [range(4), list("abcd"), [0, 0, 1, 1], [1, "a", None, 2.5]])
def test_columns_with_the_same_labels_in_another_order_are_refused(labels):
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame(
        {"click": [0, 1, 1, 0], "p": [0.5, 0.2, 0.5, 0.2], "ts": np.arange(4)}, index=labels
    )
    turned = frame[::-1]
    message = "^propensity and reward have the same index labels in different orders.*one data fr"
    with pytest.raises(ValueError, match=message) as error:
        Log(reward=frame.click, time=frame.ts, propensity=turned.p, target=turned.p)
    # an index with a label twice cannot put a column back, and the error does not say so
    assert ("propensity.loc[reward.index]" in str(error.value)) == frame.index.is_unique
    assert ("propensity.to_numpy()" in str(error.value)) == frame.index.is_unique
    # against each other, where the first columns have other labels
    with pytest.raises(ValueError, match="^target and propensity have the same"):
        Log(np.ones(4), pd.Series(range(4), list("wxyz")), propensity=frame.p, target=turned.p)
    for p in (turned.p.to_numpy(), turned.p.set_axis(list("wxyz"))):  # read by position
        log = Log(reward=frame.click, time=frame.ts, propensity=p, target=np.ones(4))
        assert log.weight.tolist() == [5, 2, 5, 2]


def test_an_index_of_two_levels_is_compared_with_one_of_its_kind():
    pd = pytest.importorskip("pandas")
    rows = pd.MultiIndex.from_product([["u", "v"], [0, 1]])
    time, reward = pd.Series(range(4)), pd.Series([0, 1, 0, 1], rows)
    assert len(Log(reward=reward, time=time)) == len(Log(reward=time, time=reward)) == 4
    with pytest.raises(ValueError, match="^time and reward have the same"):
        Log(reward=reward, time=reward[::-1])


def test_a_column_with_a_time_zone_is_taken_in_utc():
    pd = pytest.importorskip("pandas")
    local = pd.Series(pd.to_datetime(["2019-11-24T09:00+09:00", "2019-11-24T09:10+09:00"]))
    log = Log(reward=[0, 1], time=local)
    assert (
        log.time.tolist() == np.array(["2019-11-24T00:00", "2019-11-24T00:10"], "M8[us]").tolist()
    )


def test_a_pyarrow_column_with_a_time_zone_is_taken_as_its_numpy_column():
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    local = pd.Series(pd.date_range("2019-11-24T09:00+09:00", periods=240, freq="min"))
    arrow = local.astype("timestamp[ns, tz=Asia/Tokyo][pyarrow]")
    reward = np.arange(240) % 3 == 0
    expected = Log(reward=reward, time=local)
    want = block_interval(expected, minutes=10, n_replicates=200, seed=0)
    for time in (arrow, pd.Index(arrow)):
        log = Log(reward=reward, time=time)
        assert (log.time == expected.time).all()
        got = block_interval(log, minutes=10, n_replicates=200, seed=0)
        assert (got.blocks, got.low, got.high) == (want.blocks, want.low, want.high)


@pytest.mark.parametrize(
    "columns, message",
    [
        ({"reward": []}, "the log has no rows"),
        ({"reward": [[1, 0, 1]]}, r"reward must be one-dimensional, got shape \(1, 3\)"),
        ({"reward": [1, 0]}, "time has 3 rows and reward 2"),
        ({"reward": [1, np.nan, 0]}, r"reward\[1\] is nan: not a finite number"),
        ({"reward": ["1", "0", "1"]}, "reward must be numbers, got dtype <U1"),
        ({"time": [0, np.inf, 1]}, r"time\[1\] is inf: not a finite number"),
        ({"time": np.array(["2026", "NaT", "2026"], "M8[s]")}, r"time\[1\] is NaT: not a time"),
        ({"time": ["a", "b", "c"]}, r"seconds, got dtype <U1: pandas\.to_datetime"),
        (
            {"time": [1.7e12, 1.7e12 + 6e4, 1.7e12 + 1.2e5]},
            r"time\[0\] is 1700000000000.0: seconds above 1e11 look like milliseconds, "
            "microseconds or nanoseconds",
        ),
        (
            {"time": [1.7e15, 1.7e15 + 6e7, 1.7e15 + 1.2e8]},
            r"time\[0\] is 1700000000000000.0: seconds above 1e11 look like milliseconds, "
            "microseconds or nanoseconds",
        ),
        (
            {"time": [1.7e18, 1.7e18 + 6e10, 1.7e18 + 1.2e11]},
            r"time\[0\] is 1.7e\+18: seconds above 1e11 look like milliseconds, microseconds or "
            "nanoseconds",
        ),
        ({"propensity": [0.5, 0.5, 0.5]}, "give propensity and target together"),
        ({"target": [0.5, 0.5, 0.5]}, "give propensity and target together"),
        (
            {"propensity": [0.5, 0, 0.5], "target": [1, 1, 1]},
            r"propensity\[1\] is 0.0: a propensity must be above 0 and at most 1",
        ),
        (
            {"propensity": [0.5, 0.5, 50], "target": [1, 1, 1]},
            r"propensity\[2\] is 50.0: a propensity must be above 0 and at most 1",
        ),
        (
            {"propensity": [0.5, 0.5, 0.5], "target": [1, -0.1, 1]},
            r"target\[1\] is -0.1: a probability must be between 0 and 1",
        ),
        (
            {"propensity": [0.5, 0.5, 0.5], "target": [1, 1.5, 1]},
            r"target\[1\] is 1.5: a probability must be between 0 and 1",
        ),
        ({"action": [1, 2]}, "action has 2 rows and reward 3"),
        (
            {"impression": [0.0, np.nan, 1.0]},
            r"impression\[1\] is nan: a label must not be missing\. Give each visitor without",
        ),
        ({"action": [0.0, np.inf, 1.0]}, r"action\[1\] is inf: not a finite number"),
    ],
)
def test_a_log_names_the_first_value_it_cannot_take(columns, message):
    with pytest.raises(ValueError, match=message):
        Log(**({"reward": [1, 0, 1], "time": TIME} | columns))
