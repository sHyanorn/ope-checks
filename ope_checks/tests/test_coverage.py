import re
import tracemalloc
import warnings
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from ope_checks import (
    Log,
    block_interval,
    coverage,
    coverage_check,
    model,
    moments,
    reading,
    resampling,
)
from ope_checks.intervals import twice
from ope_checks.resampling import Resampler

N_ACTIONS = 10


def clicks_log(
    seed,
    n_impressions=6_000,
    minutes=1_440,
    excess=(5, 3, 0),
    logged=True,
    by_row=False,
    session_minutes=2,
):
    """Impressions of three rows over `minutes`, with clicks that depend on each other
    within an impression and within sessions of `session_minutes` as `excess` says.

    The target gives each action a probability, or with `by_row` each row its own.
    """
    rng = np.random.default_rng(seed)
    start = np.sort(rng.integers(0, minutes * model.MINUTE_US, n_impressions))
    time = np.repeat(start, 3) + np.tile([0, 200, 400], n_impressions)
    impression = np.repeat(np.arange(n_impressions), 3)
    action = rng.integers(N_ACTIONS, size=len(time))
    rate = np.random.default_rng(0).uniform(0.02, 0.1, N_ACTIONS)
    groups = model.groupings(start, session_minutes, None, rng, span=minutes)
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


def single_click_log():
    """At most one click in an impression, and click rates that move every ten minutes."""
    n_impressions, minutes = 8_000, 1_440
    base = np.linspace(0.02, 0.06, N_ACTIONS)
    rng = np.random.default_rng(0)
    start = np.sort(rng.uniform(0, minutes * 60, n_impressions))
    time = np.repeat(start, 3) + np.tile([0, 0.2, 0.4], n_impressions)
    action = rng.integers(N_ACTIONS, size=3 * n_impressions)
    target = rng.dirichlet(np.ones(N_ACTIONS))[action]
    factor = rng.lognormal(-0.245, 0.7, minutes // 10 + 1)
    rate = base[action].reshape(-1, 3) * factor[(start // 600).astype(int)][:, None]
    clicked = rng.random(n_impressions) < np.minimum(rate.sum(1), 1)
    share = np.cumsum(rate / rate.sum(1, keepdims=True), 1)
    which = (rng.random(n_impressions)[:, None] > share).sum(1)
    reward = np.zeros_like(rate)
    reward[np.flatnonzero(clicked), np.minimum(which[clicked], 2)] = 1
    return Log(
        reward=reward.ravel(),
        time=time,
        propensity=np.full(len(time), 1 / N_ACTIONS),
        target=target,
        action=action,
        impression=np.repeat(np.arange(n_impressions), 3),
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


def test_the_calibration_of_a_log_stays_as_it_was(dependent):
    calibration = dependent[1].calibration
    measured = calibration["measured"]
    assert measured["impressions_over_rows"] == pytest.approx(1.1317362462013185, rel=1e-9)
    ratios = {1: 1.4059207096941542, 10: 2.426783481642539}
    assert measured["variance_ratio"] == [pytest.approx(ratios, rel=1e-9)]
    assert calibration["e_impression"] == pytest.approx(5.1770670308261595, rel=1e-9)
    assert calibration["sessions"] == [{"minutes": 1, "e": pytest.approx(3.0426798321346813)}]
    assert calibration["truth"] == pytest.approx(0.052788863589572244, rel=1e-12)


def test_the_notes_say_when_no_unit_can_read_as_adequate(dependent):
    assert dependent[1].calibration["notes"] == [
        "no unit can read as adequate with 100 data sets: no share of them has its Wilson "
        "interval within 0.925 to 0.975"
    ]


@pytest.mark.parametrize("n_data_sets", [308, 400])
def test_from_308_data_sets_no_note_says_adequate_is_out_of_reach(n_data_sets):
    check = coverage_check(
        clicks_log(0), units=(10,), n_data_sets=n_data_sets, n_replicates=20, seed=1
    )
    assert not any("can read as adequate" in note for note in check.calibration["notes"])


def test_the_span_of_the_sessions_is_the_one_that_fits_the_ratio_at_one_minute():
    log = clicks_log(0, session_minutes=10)
    check = coverage_check(log, units=(10,), n_data_sets=2, n_replicates=10, seed=1)
    assert check.calibration["sessions"] == [{"minutes": 10, "e": pytest.approx(3.4115345503971)}]


def visits_log(seed, *, users=1_500, rounds=20, days=7, minutes=None):
    """`rounds` rows on average of each of `users`, whose id is the impression, over `days`:
    at any time, or with `minutes` within that many of each other. Each user has a
    factor of their own on the click rate."""
    rng = np.random.default_rng(seed)
    n, span = users * rounds, days * 86_400
    user = rng.integers(users, size=n)
    time = rng.uniform(0, span, n)
    if minutes is not None:
        time = rng.uniform(0, span, users)[user] + rng.uniform(0, minutes * 60, n)
    action = rng.integers(N_ACTIONS, size=n)
    rate = np.linspace(0.02, 0.08, N_ACTIONS)[action] * rng.gamma(1, 1, users)[user]
    return Log(
        reward=rng.random(n) < rate,
        time=time,
        propensity=np.full(n, 1 / N_ACTIONS),
        target=np.random.default_rng(1).dirichlet(np.ones(N_ACTIONS))[action],
        action=action,
        impression=user,
    )


def test_users_who_return_over_days_are_drawn_without_sessions():
    # sessions solved from the times of the users' first rows gave a coverage of 0.876 when
    # users are resampled
    check = coverage_check(
        visits_log(19), units=("rows", "impressions", 60), n_data_sets=400, n_replicates=200, seed=1
    )
    assert check["impressions"].predicted > 0.94 and check["impressions"].coverage > 0.92
    assert check["rows"].predicted < 0.925 and check[60].predicted < 0.925
    assert check.calibration["sessions"] == [{"minutes": None, "e": 0.0}]
    assert check.calibration["notes"] == [
        "100% of the rows of the log are in impressions that last more than 10 minutes, as "
        "a user's rounds do: the check draws no sessions, so no dependence between impressions"
    ]


def test_users_who_return_need_no_impressions_near_in_time():
    # 0.03 users a minute: no pair of minutes with two first rows each
    log = visits_log(0, users=300, rounds=5)
    check = coverage_check(log, units=("impressions",), n_data_sets=2, n_replicates=10, seed=1)
    assert check.calibration["sessions"] == [{"minutes": None, "e": 0.0}]


@pytest.mark.parametrize("minutes, drawn", [(9, True), (12, False)])
def test_an_impression_lasts_when_it_is_longer_than_the_longest_session(minutes, drawn):
    log = clicks_log(0)
    # the third row of each impression comes `minutes` after its first
    time = log.time + np.tile([0, 0, minutes * model.MINUTE_US], 6_000).astype("timedelta64[us]")
    log = Log(log.reward, time, log.propensity, log.target, log.action, log.impression)
    check = coverage_check(log, units=(10,), n_data_sets=2, n_replicates=10, seed=1)
    (session,) = check.calibration["sessions"]
    assert (session["minutes"] is not None) == drawn


@pytest.mark.parametrize("which", ["log", "reference"])
def test_each_log_is_drawn_without_sessions_by_its_own_impressions(which):
    logs = {"log": clicks_log(0), "reference": clicks_log(1, logged=False)}
    x = logs[which]
    # each id comes back half a day later
    logs[which] = Log(x.reward, x.time, x.propensity, x.target, x.action, x.impression % 3_000)
    check = coverage_check(**logs, units=(10,), n_data_sets=2, n_replicates=10, seed=1)
    drawn = [s["minutes"] is not None for s in check.calibration["sessions"]]
    assert drawn == [name != which for name in logs]
    assert any(f"of the rows of the {which} are" in n for n in check.calibration["notes"])


@pytest.mark.parametrize("reused, drawn", [(1, True), (1_470, True), (1_530, False)])
def test_sessions_are_drawn_unless_most_rows_are_in_impressions_that_last(reused, drawn):
    log = clicks_log(0)
    # the first `reused` of 6,000 impressions share their ids with those of half a day later
    impression = np.where(log.impression < 3_000 + reused, log.impression % 3_000, log.impression)
    log = Log(log.reward, log.time, log.propensity, log.target, log.action, impression)
    check = coverage_check(log, units=(10,), n_data_sets=2, n_replicates=10, seed=1)
    (session,) = check.calibration["sessions"]
    assert (session["e"] > 0) == drawn
    assert any("no sessions" in note for note in check.calibration["notes"]) != drawn


def test_too_few_impressions_a_minute_say_what_to_leave_out():
    # 500 users in a week, each with 60 rows within five minutes
    log = visits_log(0, users=500, rounds=60, minutes=5)
    columns = {
        name: getattr(log, name) for name in ("reward", "time", "propensity", "target", "action")
    }
    with pytest.raises(
        ValueError,
        match="too few impressions per minute .*: where the rows of an impression lie within a "
        "few minutes of each other, leave `impression` out of the log",
    ):
        coverage_check(log, units=(10,), n_data_sets=2, n_replicates=10, seed=1)
    check = coverage_check(
        Log(**columns), units=("rows", 60), n_data_sets=400, n_replicates=200, seed=1
    )
    assert check["rows"].label == "under-covers" and check[60].predicted > 0.94
    # with no impression to leave out, the message names what is missing alone
    sparse = Log(**{name: x[::50] for name, x in columns.items()})
    with pytest.raises(ValueError, match="too few impressions per minute .* on each other$"):
        coverage_check(sparse, units=(10,), n_data_sets=2, n_replicates=10, seed=1)


def test_the_notes_say_when_the_rewards_are_too_few_for_every_unit():
    rng, n = np.random.default_rng(0), 2_000
    action = rng.integers(10, size=n)
    log = Log(
        reward=(rng.random(n) < 0.02).astype(float),
        time=np.sort(rng.random(n)) * 86_400,
        propensity=np.full(n, 0.1),
        target=np.where(action == 0, 0.91, 0.01),
        action=action,
    )
    counts: dict[str, Any] = dict(n_data_sets=1_000, n_replicates=200, seed=1)
    check = coverage_check(log, units=("rows", 60), **counts)
    assert [c.label for c in check.values()] == ["under-covers"] * 2
    said = f"{log.reward.sum():.0f} rewards are too few"
    assert said in check.calibration["notes"][-1]
    # rows that under-cover only since they depend on each other need another unit
    check = coverage_check(clicks_log(0), units=("rows",), **counts)
    assert check["rows"].label == "under-covers"
    assert not any("too few" in note for note in check.calibration["notes"])


def test_an_understated_dependence_leaves_rows_and_impressions_unresolved():
    # e_I solves to -1 and is cut to 0, and so the strength of the sessions, which it bounds
    check = coverage_check(
        single_click_log(),
        units=("rows", "impressions"),
        n_data_sets=1_000,
        n_replicates=500,
        seed=2,
    )
    assert [check[u].label for u in check] == ["unresolved", "unresolved"]
    assert check.independent["rows"].label == "adequate"
    assert any("read as unresolved" in note for note in check.calibration["notes"])
    assert not any("can read as adequate" in note for note in check.calibration["notes"])


@pytest.mark.parametrize(
    ("log", "rows_and_impressions"),
    [(single_click_log, "unresolved"), (lambda: clicks_log(0), "over-covers")],
)
def test_over_covers_of_rows_and_impressions_reads_unresolved_when_the_dependence_is_understated(
    monkeypatch, log, rows_and_impressions
):
    # every coverage reads over-covers; only that of single_click_log understates its dependence
    monkeypatch.setattr(reading, "label", lambda interval: "over-covers")
    check = coverage_check(
        log(), units=("rows", "impressions", 10), n_data_sets=4, n_replicates=20, seed=2
    )
    labels = [check[u].label for u in check]
    assert labels == [rows_and_impressions, rows_and_impressions, "over-covers"]
    assert [c.label for c in check.independent.values()] == ["over-covers"] * 3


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


def test_the_spread_of_snips_over_impressions_is_solved_with_its_own_linearisation():
    # impressions whose three rows share a weight of 0.2 or 5, with rewards drawn independently
    # at 0.4: IPS spreads more when impressions are resampled than rows, SNIPS hardly does
    rng = np.random.default_rng(0)
    n = 2_000
    start = np.sort(rng.integers(0, 1_440 * model.MINUTE_US, n))
    log = Log(
        reward=rng.random(3 * n) < 0.4,
        time=(np.repeat(start, 3) + np.tile([0, 200, 400], n)).astype("datetime64[us]"),
        propensity=np.full(3 * n, 0.1),
        target=np.repeat(rng.choice([0.02, 0.5], n), 3),
        action=rng.integers(N_ACTIONS, size=3 * n),
        impression=np.repeat(np.arange(n), 3),
    )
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
    ratios = []
    for estimator in ("ips", "snips"):
        check = coverage_check(
            log, units=(10,), estimator=estimator, n_data_sets=2, n_replicates=10, seed=1
        )
        ratios.append(check.calibration["measured"]["impressions_over_rows"])
    # the spread of IPS and of SNIPS when rows and when impressions are resampled
    rows_sd, impressions_sd = np.std(replicates[:, :, :2], axis=1)
    assert impressions_sd / rows_sd == pytest.approx(ratios, rel=0.05)
    assert ratios[0] > 1.15 * ratios[1]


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


def uneven_log():
    """Impressions of 1 to 9 rows spread over up to 40 minutes of a day, as the rounds of
    users who come back, with times that are not sorted by impression."""
    rng = np.random.default_rng(4)
    size = rng.integers(1, 10, 3_000)
    impression = np.repeat(np.arange(len(size)), size)
    n = len(impression)
    time = rng.uniform(0, 84_000, len(size))[impression] + rng.uniform(0, 2_400, n)
    order = np.argsort(time)
    action = rng.integers(N_ACTIONS, size=n)
    return Log(
        reward=rng.random(n) < 0.05,
        time=time[order],
        propensity=np.full(n, 1 / N_ACTIONS),
        target=rng.dirichlet(np.ones(N_ACTIONS))[action],
        action=action,
        impression=impression[order],
    )


def test_an_impression_counts_at_the_time_of_its_first_row():
    log = uneven_log()
    check = coverage_check(log, units=(10,), n_data_sets=2, n_replicates=10, seed=1)
    time = log.time.astype(np.int64) - log.time.min().astype(np.int64)
    start = np.array([time[log.impression == i].min() for i in range(3_000)])
    clicks, size = np.bincount(log.impression, log.reward), np.bincount(log.impression)
    for minutes, value in check.calibration["measured"]["variance_ratio"][0].items():
        expected = moments.variance_ratio(start, clicks, size, minutes, span=1_440)
        assert value == pytest.approx(expected, rel=1e-12)


def test_a_resample_of_impressions_holds_the_rows_of_the_impressions_it_draws(monkeypatch):
    resamplers = []

    class Recorded(Resampler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            resamplers.append(self)

    monkeypatch.setattr(coverage, "Resampler", Recorded)
    log = uneven_log()
    coverage_check(log, units=("impressions",), n_data_sets=2, n_replicates=40, seed=1)
    clicked = np.flatnonzero(log.reward)
    _, replicates = resamplers[0].replicates(clicked, None, np.random.default_rng(0))
    # the draws of the check, from [seed, 4], taken here row by row
    rng, rows = (
        np.random.default_rng([1, 4]),
        [np.flatnonzero(log.impression == i) for i in range(3_000)],
    )
    for ips, snips in replicates[0]:
        drawn = np.concatenate([rows[i] for i in rng.integers(3_000, size=3_000)])
        weighted = (log.weight * log.reward)[drawn].sum()
        assert ips == pytest.approx(weighted / len(drawn))
        assert snips == pytest.approx(weighted / log.weight[drawn].sum())


def test_the_simulated_intervals_run_from_percentile_2_5_to_97_5():
    # replicates evenly spaced from 0 to 1, in place of those of a log
    even = np.random.default_rng(0).permutation(1_001).reshape(1, -1, 1) / 1_000

    def each(data_sets):
        return np.zeros((len(data_sets), 1)), np.stack([even] * len(data_sets))

    spaced = SimpleNamespace(units=("rows",), n=1_001, together=2, each=each)
    setting: dict = {"q": [], "groups": [], "excess": []}
    _, low, high, _ = coverage._simulate(spaced, [], setting, 2, (0,), 0, 0)
    assert low.ravel().tolist() == pytest.approx([0.025, 0.025])
    assert high.ravel().tolist() == pytest.approx([0.975, 0.975])


@pytest.mark.parametrize("by_row", [True, False])  # K draws, or a multinomial by weight
def test_rows_for_ips_alone_have_the_moments_of_a_resample_of_every_row(by_row):
    log = clicks_log(11, 667, excess=(0, 0, 0), by_row=by_row)
    x = log.weight * log.reward
    n, n_replicates = len(x), 20_000
    # moments of the mean of n draws from x, and the standard errors of their estimates
    mean, variance = x.mean(), x.var() / n
    fourth = (((x - x.mean()) ** 4).mean() + 3 * (n - 1) * x.var() ** 2) / n**3
    for ips_only in (False, True):
        rows = Resampler(
            _rows(log),
            None,
            np.random.default_rng(3),
            n_replicates,
            units=("rows",),
            step=10,
            span=1_440,
            multiplicities=None,
            ips_only=ips_only,
        )
        _, replicates = rows.replicates(np.flatnonzero(log.reward), None, np.random.default_rng(2))
        ips = replicates[0, :, 0]
        assert abs(ips.mean() - mean) < 4 * (variance / n_replicates) ** 0.5
        assert abs(ips.var(ddof=1) - variance) < 4 * ((fourth - variance**2) / n_replicates) ** 0.5
        assert np.isnan(replicates[0, :, 1]).all() == ips_only  # SNIPS needs every row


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


def rated_log(highest, *, seed=0, per_impression=1, n=12_000):
    """Independent rewards over two days, at rates by action up to `highest`."""
    rng = np.random.default_rng(seed)
    action = rng.integers(N_ACTIONS, size=n)
    impression = np.arange(n) // per_impression
    return Log(
        reward=rng.random(n) < np.linspace(highest / 4, highest, N_ACTIONS)[action],
        time=np.sort(rng.uniform(0, 172_800, n))[impression * per_impression],
        propensity=np.full(n, 1 / N_ACTIONS),
        target=np.random.default_rng(1).dirichlet(np.full(N_ACTIONS, 2.0))[action],
        action=action,
        impression=impression if per_impression > 1 else None,
    )


def test_intervals_of_independent_rewards_cover_at_high_rates():
    log = rated_log(0.9)
    check = coverage_check(log, units=("rows", 10), n_data_sets=1_000, n_replicates=1_000, seed=2)
    for unit in ("rows", 10):
        assert 0.925 < check.independent[unit].coverage < 0.975
        assert check.independent[unit].predicted == pytest.approx(0.95, abs=0.01)


def test_the_known_value_moves_by_the_rows_where_each_reward_follows_from_its_action():
    # the estimate of every data set is that of the log, so only the draw of the rows,
    # which moves the known value, can put it outside an interval
    log = rated_log(0.5)
    log = Log(log.action < 4, log.time, log.propensity, log.target, log.action)
    check = coverage_check(log, units=("rows",), n_data_sets=2_000, n_replicates=200, seed=1)
    assert check.independent["rows"].coverage == pytest.approx(0.95, abs=0.02)


def test_the_known_value_is_drawn_with_the_spread_of_what_impressions_are_expected_to_give():
    log = rated_log(0.6, per_impression=3)
    reference = rated_log(0.6, per_impression=2, seed=1)
    reference = Log(
        reference.reward, reference.time, action=reference.action, impression=reference.impression
    )

    def spread(x, q, rest):
        """Of the logarithm of the sum of w q over that of `rest`, by the delta method, when
        the impressions of `x` are drawn anew."""
        expected = x.weight * q[x.action]
        over = expected / expected.sum() - rest / rest.sum()
        return (np.bincount(x.impression, over) ** 2).sum()

    counts: dict = {"units": (10,), "n_data_sets": 2, "n_replicates": 10, "seed": 1}
    ips = coverage_check(log, **counts).calibration
    snips = coverage_check(log, estimator="snips", **counts).calibration
    ratio = coverage_check(log, reference=reference, **counts).calibration
    q, both, ones = rates(log), rates(log, reference), np.ones(len(log))
    for calibration, variance in (
        (ips, spread(log, q, ones)),
        (snips, spread(log, q, log.weight)),
        (ratio, spread(log, both, ones) + spread(reference, both, ones)),
    ):
        assert calibration["truth_sd"] / calibration["truth"] == pytest.approx(variance**0.5)


def test_the_ratio_to_a_reference_covers_independent_rewards_under_each_unit():
    log, reference = clicks_log(3, 2_000), clicks_log(4, 2_000, logged=False)
    check = coverage_check(
        log,
        units=("rows", "impressions", 10),
        reference=reference,
        estimator="snips",
        n_data_sets=200,
        n_replicates=200,
        seed=1,
    )
    for unit in check:
        assert abs(check.independent[unit].predicted - 0.95) < 0.01
        assert check.independent[unit].coverage > 0.9
    assert check["rows"].label == "under-covers" and check["rows"].predicted < 0.85


def normal_interval(log):
    """The 95% interval of IPS from its standard error, with weights clipped at 2."""
    x = np.minimum(log.weight, 2) * log.reward
    half = 1.96 * x.std(ddof=1) / len(x) ** 0.5
    return x.mean() - half, x.mean() + half


def test_an_interval_of_one_s_own_reads_what_its_bias_costs():
    # clipped at 2, IPS lies below the target's value: 1,000 draws outside the check, of
    # rewards at the same rates, covered it in 0.537
    n, n_actions = 10_000, 20
    rate = np.linspace(0.4, 1.6, n_actions) * 0.05
    target = np.random.default_rng(1).dirichlet(np.ones(n_actions) * 2)
    rng = np.random.default_rng(0)
    time, action = np.sort(rng.uniform(0, 172_800, n)), rng.integers(n_actions, size=n)
    log = Log(
        reward=np.random.default_rng(5).random(n) < rate[action],
        time=time,
        propensity=np.full(n, 1 / n_actions),
        target=target[action],
        action=action,
    )
    check = coverage_check(
        log,
        units=(10,),
        intervals={"clipped": normal_interval},
        n_data_sets=1_000,
        n_replicates=100,
        seed=1,
    )
    assert list(check) == [10, "clipped"]
    clipped = check.independent["clipped"]
    assert clipped.coverage == pytest.approx(0.537, abs=0.03)
    assert clipped.label == check["clipped"].label == "under-covers"
    assert np.isnan(clipped.predicted) and clipped.mean_width > 0


@pytest.mark.parametrize("with_reference", [False, True])
def test_block_interval_as_an_interval_of_one_s_own_covers_as_its_unit(with_reference):
    log = clicks_log(3, 2_000)
    reference = clicks_log(4, 2_000, logged=False) if with_reference else None
    first = min(x.time.min() for x in (log, reference) if x is not None)

    def blocks(*logs):
        # the draws of the unit 10, on the period of the check
        ci = block_interval(
            logs[0],
            minutes=10,
            reference=logs[1] if len(logs) > 1 else None,
            start=first,
            end=first + np.timedelta64(1_440, "m"),
            n_replicates=100,
            seed=(1, 3, 10),
        )
        return ci.low, ci.high

    check = coverage_check(
        log,
        units=(10,),
        reference=reference,
        intervals={"blocks": blocks},
        n_data_sets=100,
        n_replicates=100,
        seed=1,
    )
    for read in (check.dependent, check.independent):
        assert read["blocks"].coverage == read[10].coverage
        assert read["blocks"].mean_width == pytest.approx(read[10].mean_width, rel=1e-9)


def test_an_interval_of_one_s_own_reads_unresolved_where_the_dependence_is_understated():
    # as rows and impressions do: it always covers, and would with more dependence too
    check = coverage_check(
        single_click_log(),
        units=(10,),
        intervals={"wide": lambda x: (x.reward.mean() - 1, x.reward.mean() + 1)},
        n_data_sets=308,
        n_replicates=10,
        seed=2,
    )
    assert check["wide"].coverage == 1 and check["wide"].label == "unresolved"
    assert check.independent["wide"].label == "over-covers"


def test_an_interval_gets_the_rows_of_the_log_and_can_change_none():
    log = clicks_log(3, 2_000)
    seen = []

    def interval(x):
        seen.append(x.reward)
        assert len(x) == len(log) and set(np.unique(x.reward)) <= {0, 1}
        for name in ("time", "propensity", "target", "action", "impression"):
            assert np.array_equal(getattr(x, name), getattr(log, name))
        for name in ("reward", "time", "propensity", "target", "action", "impression"):
            with pytest.raises(ValueError, match="read-only"):
                getattr(x, name)[0] = getattr(x, name)[1]
        return normal_interval(x)

    before = log.reward.copy()
    coverage_check(
        log, units=(10,), intervals={"own": interval}, n_data_sets=3, n_replicates=10, seed=1
    )
    # on the first data set twice, and with its rewards the other way round
    assert len(seen) == 8 and np.array_equal(seen[0], seen[1])
    assert np.array_equal(seen[2], 1 - seen[0])
    assert not any(np.array_equal(seen[0], x) for x in seen[2:])
    assert np.array_equal(log.reward, before) and log.reward.flags.writeable


def test_an_interval_that_does_not_follow_the_simulated_rewards_stops_the_check():
    log = clicks_log(3, 2_000)
    unseeded, calls = np.random.default_rng(), []

    def counted(interval):
        def called(x):
            calls.append(x)
            return interval(x)

        return called

    def first_log_resampled(x):
        rows = unseeded.integers(len(log), size=len(log))
        mean = (log.weight * log.reward)[rows].mean()
        return mean - 0.01, mean + 0.01

    cases: tuple[tuple[Any, str], ...] = (
        (lambda x: normal_interval(log), "'own' gave the same two ends whatever the rewards"),
        (first_log_resampled, "'own' gave other ends for the same data set when called again"),
        (lambda x: (0, np.nan), "'own' gave the ends 0.0 and nan: they must be finite numbers"),
        (lambda x: normal_interval(x)[::-1], "'own' gave the ends .*, the low one above the high"),
    )
    for interval, message in cases:
        calls.clear()
        with pytest.raises(ValueError, match=message):
            coverage_check(
                log,
                units=(10,),
                intervals={"own": counted(interval)},
                n_data_sets=300,
                n_replicates=10,
                seed=1,
            )
        assert len(calls) <= 3


def test_an_interval_may_stop_on_the_rewards_turned_to_their_opposite():
    # the target takes action 0 alone, whose rows are all rewarded: turned, no row with
    # weight is, and block_interval stops
    log = rated_log(0.5)
    log = Log(
        np.where(log.action == 0, 1, log.reward),
        log.time,
        log.propensity,
        log.action == 0,
        log.action,
    )

    def blocks(x):
        ci = block_interval(x, minutes=60, n_replicates=50, seed=3)
        return ci.low, ci.high

    with np.errstate(divide="ignore"):  # the estimate is the same in every data set
        check = coverage_check(
            log, units=(60,), intervals={"own": blocks}, n_data_sets=3, n_replicates=10, seed=1
        )
    assert np.isfinite(check["own"].mean_width)


def test_ends_that_differ_in_the_last_bits_are_the_same():
    log, calls = clicks_log(3, 2_000), []

    def shaken(interval):
        """As sums over threads: each call to another last bit."""

        def called(x):
            calls.append(x)
            low, high = interval(x)
            return low * (1 + 1e-15 * len(calls)), high * (1 - 1e-15 * len(calls))

        return called

    arguments: Any = {"units": (10,), "n_data_sets": 3, "n_replicates": 10, "seed": 1}
    coverage_check(log, intervals={"own": shaken(normal_interval)}, **arguments)
    assert len(calls) == 8
    with pytest.raises(ValueError, match="the same two ends whatever the rewards"):
        coverage_check(log, intervals={"own": shaken(lambda x: normal_interval(log))}, **arguments)


@pytest.mark.parametrize("name", ["rows", 10])
def test_an_interval_has_a_name_of_its_own(name):
    intervals: Any = {name: normal_interval}
    with pytest.raises(ValueError, match=f"an interval needs a name of its own, got {name!r}"):
        coverage_check(clicks_log(3, 2_000), units=(10,), intervals=intervals, seed=1)


def test_a_low_effective_sample_size_is_noted_and_changes_no_label():
    log, reference = clicks_log(3, 2_000), clicks_log(4, 2_000, logged=False)
    # all the weight on 200 of the 6,000 rows but a little
    heavy = np.where(np.arange(len(log)) % 30 == 0, 1.0, 0.001)
    counts: dict = {"units": (10,), "n_data_sets": 4, "n_replicates": 10, "seed": 1}
    for target, low in ((log.target, False), (heavy, True)):
        x = Log(log.reward, log.time, log.propensity, target, log.action, log.impression)
        ess = x.weight.sum() ** 2 / (x.weight**2).sum()
        assert (ess < len(x) / 10) == low
        # of the log's weights: those of a reference are all 1
        for other in (None, reference):
            notes = coverage_check(x, reference=other, **counts).calibration["notes"]
            said = [note for note in notes if "sample size" in note]
            assert len(said) == low
            if low:
                assert said[0].startswith(
                    f"the effective sample size of the weights is {ess:,.0f} of {len(x):,} rows, "
                    f"{ess / len(x):.1%}: "
                )
                assert said[0].endswith("so adequate and over-covers cannot be trusted")


FEW: dict = {"n_data_sets": 2, "n_replicates": 10, "seed": 1}


def chosen_log(seed=0, *, users=600, rounds=20):
    """Users who return over two days, whose action the logging policy picks by a feature of
    theirs, and a target that picks by it too."""
    rng = np.random.default_rng(seed)
    user = np.repeat(np.arange(users), rounds)
    score = rng.normal(size=(users, 1)) * np.linspace(-1, 1, N_ACTIONS)
    logging, target = (np.exp(k * score) for k in (1, 2))
    logging, target = (p / p.sum(axis=1, keepdims=True) for p in (logging, target))
    action = (rng.random(len(user))[:, None] > logging[user].cumsum(axis=1)).sum(axis=1)
    action = action.clip(max=N_ACTIONS - 1)
    return {
        "reward": rng.random(len(user)) < 0.1,
        "time": rng.uniform(0, 172_800, len(user)),
        "propensity": logging[user, action],
        "target": target[user, action],
        "action": action,
        "impression": user,
    }


@pytest.mark.filterwarnings("ignore:the mean weight is")
@pytest.mark.parametrize("fault", ["none", "above", "below"])
def test_a_mean_weight_away_from_one_is_the_first_note(fault):
    x = chosen_log()
    b = x["propensity"]
    changed = {"none": b, "above": np.roll(b, 7), "below": np.maximum(b, 0.3)}[fault]
    log = Log(**x | {"propensity": changed})
    check = coverage_check(log, units=("impressions", 10), **FEW)
    mean, (low, high) = (check.calibration[f"mean_weight{x}"] for x in ("", "_range"))
    assert mean == pytest.approx(log.weight.mean())
    assert {"none": low <= mean <= high, "above": mean > high, "below": mean < low}[fault]
    said = [i for i, note in enumerate(check.calibration["notes"]) if "mean weight" in note]
    assert said == ([] if fault == "none" else [0])
    # `block_interval` says the same, to the last figure
    ci = block_interval(log, minutes=10, n_replicates=10, seed=0)
    assert list(ci.notes) == check.calibration["notes"][: len(said)]
    if said:
        note = check.calibration["notes"][0]
        assert note.startswith(
            f"the mean weight is {mean:.3f}, where right probabilities keep it within {low:.3f} "
            f"to {high:.3f}: "
        )
        for word in ("propensity column", "target column", "rows left out"):
            assert word in note
        # an action that was never taken cannot raise the mean
        assert ("never took" in note) == (fault == "below")


def test_the_error_names_the_mean_weight_where_the_check_stops():
    # every row of a twentieth of the users is rewarded, more than the click model can hold
    x = chosen_log()
    x["reward"] = x["impression"] < 30
    message = r"click rates up to 0\.\d+ allow"
    with pytest.raises(ValueError, match=message + "$"):
        coverage_check(Log(**x), units=("impressions",), **FEW)
    x["propensity"] = np.roll(x["propensity"], 7)
    with pytest.raises(ValueError, match=message + r"\. Besides, the mean weight is 1\.\d+, where"):
        coverage_check(Log(**x), units=("impressions",), **FEW)


def notes_of(log, reference=None):
    """What the check says of rewards that are twice in the log or missing at its end."""
    notes = coverage_check(log, reference=reference, units=(10,), **FEW).calibration["notes"]
    return [note for note in notes if "exact copies" in note or "hold no reward" in note]


def again(x, rows):
    """The log with these rows a second time, at its end."""
    return {name: np.r_[column, column[rows]] for name, column in x.items()}


def noted_interval(log):
    """That of `block_interval` with a tenth of the rows, all rewarded, in the log twice and the
    propensities at half their value, and a warning of its own."""
    warnings.warn("of one's own", stacklevel=2)
    rows = np.r_[np.arange(len(log)), np.flatnonzero(log.reward)]
    names = ("reward", "time", "propensity", "target", "action", "impression")
    x = {name: getattr(log, name)[rows] for name in names}
    log = Log(**x | {"propensity": x["propensity"] / 2})
    ci = block_interval(log, minutes=10, n_replicates=10, seed=0)
    assert len(ci.notes) == 2
    return ci.low, ci.high


def test_rewarded_rows_that_are_in_the_log_twice_are_named():
    x = chosen_log()
    rewarded, others = np.flatnonzero(x["reward"]), np.flatnonzero(~x["reward"])
    assert notes_of(Log(**x)) == []
    (said,) = notes_of(Log(**again(x, rewarded[:40])))
    assert said.startswith(
        f"40 of the {len(rewarded) + 40:,} rewarded rows of the log are exact copies of another, "
        "with its impression, action and time, "
    )
    assert "the estimate is then too high. Remove the copies" in said
    # said once, in the notes: an interval of one's own that is given these rows adds nothing
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        coverage_check(
            Log(**again(x, rewarded[:40])),
            units=(10,),
            intervals={"noted": noted_interval},
            **FEW,
        )
    assert [str(w.message) for w in warned] == ["of one's own"] * 6
    # without the user's id rows of two users can look alike
    assert notes_of(Log(**again(x, rewarded[:40]) | {"impression": None})) == []
    # rows that differ in one column are no copies
    for column, change in (("time", 1.0), ("target", 1e-3), ("action", 1), ("impression", 1)):
        x2 = again(x, rewarded[:40])
        x2[column] = x2[column].copy()
        x2[column][-40:] = (
            (x2[column][-40:] + change) % N_ACTIONS
            if column == "action"
            else np.abs(x2[column][-40:] - change)
        )
        assert notes_of(Log(**x2)) == [], column
    # nor does the note come where the other rows are in the log twice as often
    both = np.r_[rewarded[:40], others[: len(others) * 40 // len(rewarded)]]
    assert notes_of(Log(**again(x, both))) == []
    # many rewards hide no copies
    many = x | {"reward": np.random.default_rng(1).random(len(x["reward"])) < 0.3}
    many = again(many, np.flatnonzero(many["reward"])[:400])
    (said,) = notes_of(Log(**many))
    assert said.startswith("400 of the ")


def test_times_cut_to_the_day_make_no_copies_of_rewarded_rows_alone():
    x = chosen_log(users=60, rounds=200)
    x["time"] = x["time"] // 86_400 * 86_400
    log = Log(**x)
    rows, actions, _ = coverage._rows([log], log.time.min().astype(np.int64), 10)
    key = np.column_stack([rows[0].impression, actions[0], rows[0].t])
    assert len(np.unique(key, axis=0)) < len(log) / 2  # most rows look like another
    assert twice("log", log, rows[0].impression, actions[0]) == []
    # nor where many rows are rewarded, though chance then pairs thousands of these
    many = Log(**x | {"reward": np.random.default_rng(1).random(len(log)) < 0.5})
    assert twice("log", many, rows[0].impression, actions[0]) == []


def test_a_last_stretch_without_rewards_is_named():
    x = chosen_log()
    assert notes_of(Log(**x)) == []
    late = x["time"] >= 129_600  # the last 12 of 48 hours
    (said,) = notes_of(Log(**x | {"reward": x["reward"] & ~late}))
    found = re.match(
        r"the last ([\d,]+) rows of the log, over (\S+) hours, hold no reward, where ([\d,]+) "
        r"would come at the rate before them: ",
        said,
    )
    assert found
    n, hours, expected = (float(v.replace(",", "")) for v in found.groups())
    assert n == pytest.approx(late.sum(), rel=0.02) and hours == pytest.approx(12, abs=0.1)
    assert expected == pytest.approx(0.1 * n, rel=0.1)
    assert "estimate too low" in said and "End the log before" in said
    # a gap as long earlier in the log is the way of this log, not of its end
    night = (x["time"] >= 43_200) & (x["time"] < 86_400)
    assert notes_of(Log(**x | {"reward": x["reward"] & ~late & ~night})) == []
    # at a rare reward the same stretch is what chance leaves
    rare = x["reward"] & (np.arange(len(late)) % 20 == 0)
    assert 0 < (rare & late).sum() < 20
    assert notes_of(Log(**x | {"reward": rare & ~late})) == []


def test_rows_of_one_time_do_not_look_like_a_stretch_without_rewards():
    # times cut to the day, most rows on the last one, and the rewarded rows stored first
    x = chosen_log(users=60, rounds=200)
    x["time"] = np.where(x["time"] < 7_200, 0.0, 86_400)
    order = np.argsort(~x["reward"], kind="stable")
    log = Log(**{name: column[order] for name, column in x.items()})
    rows, _, _ = coverage._rows([log], log.time.min().astype(np.int64), 10)
    assert coverage._late("log", log, rows[0]) == []


def test_what_is_wrong_with_the_rewards_of_the_reference_is_named_too():
    log, on = clicks_log(3, 2_000), clicks_log(4, 2_000, logged=False)
    end = on.time > np.quantile(on.time.astype(np.int64), 0.7).astype("datetime64[us]")
    late = Log(np.where(end, 0, on.reward), on.time, None, None, on.action, on.impression)
    assert notes_of(log, on) == []
    (said,) = notes_of(log, late)
    assert "rows of the reference, over" in said


@pytest.mark.filterwarnings("ignore:.*are exact copies of another")
@pytest.mark.parametrize("which", ["log", "reference"])
@pytest.mark.parametrize("fault", ["twice", "late"])
def test_the_notes_say_the_way_in_which_the_ratio_moves(which, fault):
    names = ("reward", "time", "propensity", "target", "action", "impression")
    logs = {"log": clicks_log(3, 4_000), "reference": clicks_log(4, 4_000, logged=False)}
    x = {name: getattr(logs[which], name) for name in names}
    if fault == "twice":
        rows = np.r_[np.arange(len(x["reward"])), np.flatnonzero(x["reward"])[::5]]
        x = {name: None if column is None else column[rows] for name, column in x.items()}
    else:
        end = x["time"] > np.quantile(x["time"].astype(np.int64), 0.7).astype("datetime64[us]")
        x["reward"] = np.where(end, 0, x["reward"])
    faulty = logs | {which: Log(**x)}
    right, wrong = (
        block_interval(**y, minutes=10, n_replicates=10, seed=0) for y in (logs, faulty)
    )
    assert abs(wrong.estimate / right.estimate - 1) > 0.1
    way = "high" if wrong.estimate > right.estimate else "low"
    (said,) = notes_of(faulty["log"], faulty["reference"])
    assert f"rows of the {which}" in said and re.findall("too (high|low)", said) == [way]
    assert wrong.notes == ((said,) if fault == "twice" else ())


def test_the_error_names_rewards_that_are_twice_in_the_log_where_the_check_stops():
    x = chosen_log(rounds=1, users=12_000)
    x = again(x, np.flatnonzero(x["reward"]))
    with pytest.raises(ValueError, match=r"allow\. Besides, 1,\d+ of the 2,\d+ rewarded rows"):
        coverage_check(Log(**x), units=("impressions",), **FEW)


def test_the_mean_weight_is_judged_by_the_impressions_and_the_longest_blocks():
    # the action is drawn once for each user, or once for each hour, and kept
    x = chosen_log(users=60)
    rng = np.random.default_rng(3)
    for unit, units in ((x["impression"], ("rows",)), (x["time"] // 3_600, (10, 60))):
        kept = rng.permutation(np.arange(unit.max() + 1) % 10 < 7)[unit.astype(int)]
        columns = x | {"propensity": np.full(len(kept), 0.5), "target": kept * 1.0, "action": kept}
        if units == ("rows",):
            by_unit, apart = Log(**columns), Log(**columns | {"impression": None})
            checks = [coverage_check(log, units=("rows",), **FEW) for log in (by_unit, apart)]
        else:
            log = Log(**columns | {"impression": None})
            checks = [coverage_check(log, units=u, **FEW) for u in ((10, 60), (10,))]
        said = ["mean weight" in "".join(c.calibration["notes"]) for c in checks]
        assert checks[0].calibration["mean_weight"] == pytest.approx(1.4, abs=0.1)
        assert said == [False, True]


@pytest.mark.parametrize("column", ["action", "impression"])
@pytest.mark.parametrize("which", ["log", "reference"])
def test_nan_among_the_labels_of_either_log_is_named_by_its_row(which, column):
    logs = {"log": clicks_log(3, 500), "reference": clicks_log(4, 500, logged=False)}
    x = logs[which]
    names = ("reward", "time", "propensity", "target", "action", "impression")
    labels = getattr(x, column).astype(object)
    labels[700] = float("nan")
    logs[which] = Log(**{name: getattr(x, name) for name in names} | {column: labels})
    with pytest.raises(ValueError, match=rf"{column}\[700\] of the {which} is nan"):
        coverage_check(**logs, units=(10,), n_data_sets=2, n_replicates=10, seed=1)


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


def test_the_counts_of_blocks_are_held_as_integers_and_turned_into_floats_a_part_at_a_time():
    # a day of rows and an impression a year later: 52,560 blocks of 10 minutes and 8,760 of
    # 60, whose counts in 2,000 replicates take 234 MiB as integers of 2 bytes, and a part of
    # them 31 MiB as floats; as floats they took 936 MiB, held twice while they were drawn
    log = clicks_log(12, 2_000)
    time = log.time.copy()
    time[-3:] += np.timedelta64(364, "D")
    year = Log(
        reward=log.reward,
        time=time,
        propensity=log.propensity,
        target=log.target,
        action=log.action,
        impression=log.impression,
    )
    tracemalloc.start()
    try:
        coverage_check(year, units=(10, 60), n_data_sets=2, seed=0)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 300 * 2**20


def test_the_counts_turned_into_floats_a_part_at_a_time_give_the_product_of_them_all():
    # 1,001 replicates of a year of hours: 8.8 million counts in parts of 334, 334 and 333
    rng = np.random.default_rng(0)
    drawn = rng.multinomial(8_760, np.full(8_760, 1 / 8_760), 1_001).astype(np.uint16)
    sums = rng.random((8_760, 3))
    got = resampling._product(drawn, sums)
    assert drawn.size > 2 * resampling.CELLS
    assert got.tobytes() == (drawn.astype(float) @ sums).tobytes()


@pytest.mark.parametrize("sparse", [False, True])
@pytest.mark.parametrize("with_reference", [False, True])
def test_data_sets_that_share_their_floats_give_the_check_of_each_on_its_own(
    monkeypatch, sparse, with_reference
):
    logs = [clicks_log(3, 2_000), clicks_log(4, 2_000, logged=False)][: 1 + with_reference]
    if sparse:  # four quarters of a day, 18 days apart: most blocks of eight weeks are empty
        for log in logs:
            quarter = (log.time - log.time.min()) // np.timedelta64(6, "h")
            log.time[:] += quarter * np.timedelta64(18, "D")
    products = []

    def former(drawn, sums):
        """As in 0.5.0: each part turned into floats again for each data set."""
        assert sums.ndim == 2 or len(sums) == 1
        parts = np.array_split(drawn, -(-drawn.size // resampling.CELLS))
        return np.concatenate([x.astype(float) @ sums for x in parts], axis=-2)

    def counted(drawn, sums, product=resampling._product):
        products.append(len(sums))
        return product(drawn, sums)

    def check():
        c = coverage_check(
            *logs[:1],
            reference=logs[1] if with_reference else None,
            units=("rows", 10, 60),
            n_data_sets=20,
            n_replicates=700,
            seed=1,
        )
        return repr([dict(c), c.independent, c.calibration])

    monkeypatch.setattr(resampling, "_product", counted)
    together = check()
    # 20 data sets in 2 goes of 2 lengths in 2 scenarios
    assert sorted(products) == [4] * len(logs) * 4 + [16] * len(logs) * 4
    monkeypatch.setattr(resampling, "_product", former)
    monkeypatch.setattr(resampling, "TOGETHER", 1)
    assert check() == together


def test_each_simulated_replicate_draws_as_many_blocks_as_there_are(monkeypatch):
    drawn = {}

    class Recorded(Resampler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            drawn.update(self.drawn)

    monkeypatch.setattr(coverage, "Resampler", Recorded)
    coverage_check(clicks_log(0), units=(10, 60), n_data_sets=2, n_replicates=1_001, seed=1)
    # a day: 144 blocks of 10 minutes and 24 of 60, each replicate past the 1,000th its own
    for minutes, n_blocks in ((10, 144), (60, 24)):
        assert drawn[minutes].shape == (1_001, n_blocks)
        assert (drawn[minutes].sum(axis=1) == n_blocks).all()
        assert len(np.unique(drawn[minutes], axis=0)) == 1_001


def test_the_same_seed_gives_the_same_check():
    log = clicks_log(6, 2_000)
    first = coverage_check(log, units=(10,), n_data_sets=4, n_replicates=50)
    again = coverage_check(log, units=(10,), n_data_sets=4, n_replicates=50, seed=first.seed)
    assert again[10] == first[10] and again.independent[10] == first.independent[10]


def test_too_many_undefined_replicates_stop_the_check():
    log = clicks_log(7, 2_000)
    # three rows with weight, one with a reward: about e^-3 of the replicates draw none
    clicked, not_clicked = np.flatnonzero(log.reward), np.flatnonzero(log.reward == 0)
    weighted = np.isin(np.arange(len(log)), [clicked[0], *not_clicked[:2]])
    few = Log(
        reward=log.reward,
        time=log.time,
        propensity=log.propensity,
        target=np.where(weighted, log.target, 0),
        action=log.action,
    )
    with pytest.raises(
        ValueError,
        match=r"under 'rows', [2-5]\.\d% of replicates are undefined, over 1%: their draws hold "
        "no rows, with SNIPS no weight, or no reward of the reference",
    ):
        coverage_check(few, units=("rows",), estimator="snips", n_data_sets=4, seed=1)


def test_a_block_length_needs_two_blocks_with_rows():
    log = clicks_log(10, 2_000, minutes=50, excess=(0, 0, 0))
    with pytest.raises(
        ValueError, match=r"the log has rows in 1 block; it needs at least 2 \(minutes: 60\)"
    ):
        coverage_check(log, units=(60,), n_data_sets=4, n_replicates=50, seed=1)


def with_none(labels, i):
    """The labels as objects, with None in row i."""
    labels = labels.astype(object)
    labels[i] = None
    return labels


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda x: {"propensity": None, "target": None}, "the log needs propensity and target"),
        (lambda x: {"action": None}, "the log needs the action of each row"),
        (
            lambda x: {"reward": np.where(np.arange(len(x)) == 0, 0.5, x.reward)},
            r"reward\[0\] of the log is 0.5: rewards must be 0 or 1\. For amounts, check whether "
            r"each row was rewarded \(reward != 0\), and look at `equal_rewards` of "
            r"`block_interval` for the amounts, or cut them at a level fixed before the log",
        ),
        (
            lambda x: {"target": np.where(x.reward == 1, 0.0, x.target)},
            "the log has no reward that the target gives weight to",
        ),
        (
            lambda x: {"reward": np.ones(len(x)), "target": x.propensity},
            "every row of the log has a reward, and the check needs those without one too",
        ),
        (
            lambda x: {"action": with_none(x.action.astype(str), 3)},
            r"action\[3\] of the log is None, where most labels are str",
        ),
        (
            lambda x: {"impression": with_none(x.impression, 5)},
            r"impression\[5\] of the log is None, where most labels are int",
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
        ({"n_data_sets": 2.5}, "n_data_sets must be an integer, got 2.5"),
        ({"n_replicates": 1e4}, "n_replicates must be an integer, got 10000.0"),
    ],
)
def test_arguments_out_of_range_are_named(arguments, message):
    log = clicks_log(8, 500)
    with pytest.raises(ValueError, match=message):
        coverage_check(log, **{"n_data_sets": 4, "n_replicates": 50, "seed": 1} | arguments)


@pytest.mark.parametrize(
    "counts",
    [
        {"n_data_sets": np.array(4)},
        {"n_replicates": np.array(20)},
        {"n_data_sets": np.int64(4), "n_replicates": np.int64(20)},
    ],
)
def test_the_counts_may_be_numpy_integers(counts):
    log = clicks_log(0)
    want = coverage_check(log, units=(10,), n_data_sets=4, n_replicates=20, seed=1)
    got = coverage_check(
        log, units=(10,), **({"n_data_sets": 4, "n_replicates": 20} | counts), seed=1
    )
    assert (got.dependent, got.independent) == (want.dependent, want.independent)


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
