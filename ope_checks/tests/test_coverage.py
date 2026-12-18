import numpy as np
import pytest

from ope_checks import Log, coverage_check, model
from ope_checks.resampling import Resampler

N_ACTIONS = 10


def clicks_log(
    seed, n_impressions=6_000, minutes=1_440, excess=(5, 3, 0), logged=True, by_row=False
):
    """Impressions of three rows over `minutes`, with clicks that depend on each other
    within an impression and within sessions of two minutes as `excess` says.

    The target gives each action a probability, or with `by_row` each row its own.
    """
    rng = np.random.default_rng(seed)
    start = np.sort(rng.integers(0, minutes * model.MINUTE_US, n_impressions))
    time = np.repeat(start, 3) + np.tile([0, 200, 400], n_impressions)
    impression = np.repeat(np.arange(n_impressions), 3)
    action = rng.integers(N_ACTIONS, size=len(time))
    rate = np.random.default_rng(0).uniform(0.02, 0.1, N_ACTIONS)
    groups = model.groupings(start, 2, None, rng, span=minutes)
    reward = np.zeros(len(time))
    reward[model.draw(rng, rate[action], impression, groups, excess)] = 1
    weights = {}
    if logged:
        target = np.random.default_rng(1).dirichlet(np.ones(N_ACTIONS))
        target = rng.random(len(time)) if by_row else target[action]
        weights = {"propensity": np.full(len(time), 1 / N_ACTIONS), "target": target}
    return Log(
        reward=reward,
        time=time.astype("datetime64[us]"),
        action=action,
        impression=impression,
        **weights,
    )


@pytest.fixture(scope="module")
def dependent():
    log = clicks_log(0)
    return log, coverage_check(
        log, units=("rows", "impressions", 10, 60), n_data_sets=100, n_replicates=200, seed=1
    )


def test_resampling_rows_under_covers_when_rewards_depend_on_each_other(dependent):
    check = dependent[1]
    assert list(check) == ["rows", "impressions", 10, 60]
    assert check["rows"].coverage < 0.85 and check["rows"].predicted < 0.85
    assert check["rows"].label == "under-covers"
    assert check[10].coverage > 0.9 and check[10].predicted > 0.93
    for unit in check:
        assert abs(check.independent[unit].predicted - 0.95) < 0.01
        assert check.independent[unit].coverage > 0.9
        low, high = check[unit].wilson
        assert low <= check[unit].coverage <= high


def test_rows_are_resampled_with_their_own_weights():
    log = clicks_log(9, 1_000, excess=(0, 0, 0), by_row=True)
    check = coverage_check(log, units=("rows",), n_data_sets=40, n_replicates=100, seed=1)
    assert check.independent["rows"].coverage > 0.85 and check["rows"].coverage > 0.85


def test_the_strength_within_an_impression_is_solved_from_its_resampled_spread(dependent):
    log, check = dependent
    rows = Resampler(
        _rows(log),
        None,
        np.random.default_rng(3),
        4_000,
        units=("rows", "impressions"),
        step=10,
        span=1_440,
        multiplicities=None,
    )
    _, replicates = rows.replicates(np.flatnonzero(log.reward), None, np.random.default_rng(2))
    rows_sd, impressions_sd = np.std(replicates[:, :, 0], axis=1)
    measured = check.calibration["measured"]["impressions_over_rows"]
    assert impressions_sd / rows_sd == pytest.approx(measured, rel=0.05)
    assert 3 < check.calibration["e_impression"] < 8


def _rows(log):
    t = log.time.astype(np.int64) - log.time.min().astype(np.int64)
    start = t[::3]
    return model.Rows(
        t=t,
        step=t // (10 * model.MINUTE_US),
        cell=np.unique(log.weight, return_inverse=True)[1],
        weight=log.weight,
        impression=log.impression,
        start=start,
        size=np.bincount(log.impression),
    )


def rates(*logs):
    clicked = sum(np.bincount(x.action, x.reward, N_ACTIONS) for x in logs)
    return clicked / sum(np.bincount(x.action, minlength=N_ACTIONS) for x in logs)


def test_the_truth_is_the_estimate_at_each_action_s_observed_rate():
    log, reference = clicks_log(3, 2_000), clicks_log(4, 2_000, logged=False)
    check = coverage_check(log, units=(10,), n_data_sets=4, n_replicates=50, seed=1)
    q = rates(log)[log.action]
    assert check.calibration["truth"] == pytest.approx(np.mean(log.weight * q))
    check = coverage_check(
        log, units=(10,), estimator="snips", n_data_sets=4, n_replicates=50, seed=1
    )
    assert check.calibration["truth"] == pytest.approx(np.sum(log.weight * q) / log.weight.sum())
    check = coverage_check(
        log, units=(10,), reference=reference, n_data_sets=4, n_replicates=50, seed=1
    )
    q = rates(log, reference)
    on_policy = np.mean(q[reference.action])
    assert check.calibration["truth"] == pytest.approx(
        np.mean(log.weight * q[log.action]) / on_policy
    )
    assert len(check.calibration["sessions"]) == 2


def test_a_log_without_impressions_takes_the_strength_of_its_sessions():
    log = clicks_log(5, 3_000)
    single = Log(
        reward=log.reward,
        time=log.time,
        propensity=log.propensity,
        target=log.target,
        action=log.action,
    )
    check = coverage_check(single, units=("rows", 10), n_data_sets=4, n_replicates=50, seed=1)
    assert check.calibration["e_impression"] == check.calibration["sessions"][0]["e"]


def test_the_same_seed_gives_the_same_check():
    log = clicks_log(6, 2_000)
    first = coverage_check(log, units=(10,), n_data_sets=4, n_replicates=50)
    again = coverage_check(log, units=(10,), n_data_sets=4, n_replicates=50, seed=first.seed)
    assert again[10] == first[10] and again.independent[10] == first.independent[10]


def test_too_many_undefined_replicates_stop_the_check():
    log = clicks_log(7, 2_000)
    # one row with a reward and one without: about e^-2 of the replicates draw neither
    weighted = np.isin(np.arange(len(log)), [np.argmax(log.reward), np.argmin(log.reward)])
    few = Log(
        reward=log.reward,
        time=log.time,
        propensity=log.propensity,
        target=np.where(weighted, log.target, 0),
        action=log.action,
    )
    with pytest.raises(ValueError, match="under 'rows', .* of replicates are undefined, over 1%"):
        coverage_check(few, units=("rows",), estimator="snips", n_data_sets=4, seed=1)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda x: {"propensity": None, "target": None}, "the log needs propensity and target"),
        (lambda x: {"action": None}, "the log needs the action of each row"),
        (
            lambda x: {"reward": np.where(np.arange(len(x)) == 0, 0.5, x.reward)},
            r"reward\[0\] of the log is 0.5: rewards must be 0 or 1",
        ),
        (
            lambda x: {"target": np.where(x.reward == 1, 0.0, x.target)},
            "the log has no reward that the target gives weight to",
        ),
    ],
)
def test_a_log_the_check_cannot_use_is_named(change, message):
    log = clicks_log(8, 500)
    columns = {
        "reward": log.reward,
        "time": log.time,
        "propensity": log.propensity,
        "target": log.target,
        "action": log.action,
        "impression": log.impression,
    }
    columns |= change(log)
    with pytest.raises(ValueError, match=message):
        coverage_check(Log(**columns), n_data_sets=4, n_replicates=50, seed=1)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"units": ()}, "give at least one unit"),
        ({"units": ("blocks",)}, "a unit is 'rows', 'impressions' or whole minutes, got 'blocks'"),
        ({"units": (2.5,)}, "a unit is 'rows', 'impressions' or whole minutes, got 2.5"),
        ({"estimator": "dm"}, "estimator must be 'ips' or 'snips', got 'dm'"),
        ({"n_data_sets": 1}, "n_data_sets must be at least 2"),
    ],
)
def test_arguments_out_of_range_are_named(arguments, message):
    log = clicks_log(8, 500)
    with pytest.raises(ValueError, match=message):
        coverage_check(log, **{"n_data_sets": 4, "n_replicates": 50, "seed": 1} | arguments)


def test_a_reference_must_be_on_policy_with_actions():
    log = clicks_log(8, 500)
    with pytest.raises(ValueError, match="the reference is an on-policy log"):
        coverage_check(log, reference=log, n_data_sets=4, n_replicates=50, seed=1)
    on_policy = Log(reward=log.reward, time=log.time)
    with pytest.raises(ValueError, match="the reference needs the action of each row"):
        coverage_check(log, reference=on_policy, n_data_sets=4, n_replicates=50, seed=1)
    without = Log(reward=log.reward, time=log.time, action=log.action)
    with pytest.raises(ValueError, match="the unit 'impressions' needs the impression"):
        coverage_check(
            log, units=("impressions",), reference=without, n_data_sets=4, n_replicates=50, seed=1
        )
