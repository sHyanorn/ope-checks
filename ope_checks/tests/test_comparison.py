import math
import re

import numpy as np
import pytest

from ope_checks import Log, block_interval, compare_policies, comparison
from ope_checks.intervals import mean_weight

SENDER = np.array([[0.5, 0.25, 0.25], [0.6, 0.2, 0.2], [0.25, 0.25, 0.5]])  # by group and action
BEST = np.array([1, 2, 2])


def shop(seed=0, users=1_500, effect=0.6, kept=False, **changed):
    """The columns of a log of users with 4 rows each over a week. The target takes the action of
    `BEST` in each group, which moves the logit of the reward by `effect`; with `kept` a user gets
    one action in all rows. `changed` replaces columns."""
    rng = np.random.default_rng(seed)
    user = np.repeat(np.arange(users), 4)
    group = rng.choice(3, users, p=[0.5, 0.3, 0.2])[user]
    u = rng.random(users)[user] if kept else rng.random(len(user))
    a = (u[:, None] > SENDER[group].cumsum(axis=1)[:, :-1]).sum(axis=1)
    logit = np.array([-2.5, -2.0, -1.2])[group] + effect * (a == BEST[group])
    logit = logit + rng.normal(size=users)[user]
    columns = {
        "reward": (rng.random(len(a)) < 1 / (1 + np.exp(-logit))).astype(float),
        "time": rng.random(len(a)) * 7 * 86_400,
        "propensity": SENDER[group, a],
        "target": (a == BEST[group]).astype(float),
        "action": a,
        "impression": user,
    }
    return columns | changed, group


def judged(columns, minutes="impressions", n_replicates=500, **arguments):
    """The comparison on a log of `columns`."""
    return compare_policies(
        Log(**columns), minutes=minutes, n_replicates=n_replicates, seed=1, **arguments
    )


def rows(plus, minus, weights=(0.5, 0.5)):
    """One row a user: the target's action has the first of `weights` as its propensity and the
    rewards `plus`, the other action the second and the rewards `minus`."""
    n = len(plus) + len(minus)
    took = np.arange(n) < len(plus)
    return {
        "reward": np.concatenate([plus, minus]),
        "time": np.arange(n) * 60.0,
        "propensity": np.where(took, *weights),
        "target": took.astype(float),
        "impression": np.arange(n),
    }


def test_both_policies_are_drawn_from_the_blocks_that_block_interval_draws():
    columns, _ = shop(users=300)
    now = np.where(columns["action"] == 0, 0.9, 0.05)
    got = judged(columns, minutes=60, current=now, start=-600)
    draws: dict = {"minutes": 60, "start": -600, "n_replicates": 500, "seed": 1}
    for estimator in ("ips", "snips"):
        found = getattr(got, estimator)
        new, old = (
            block_interval(Log(**columns | {"target": p}), estimator=estimator, **draws)
            for p in (columns["target"], now)
        )
        assert (found.target, found.current) == pytest.approx((new.estimate, old.estimate))
        assert found.difference == pytest.approx(new.estimate - old.estimate)
        apart = np.percentile(new.replicates - old.replicates, [2.5, 97.5])
        assert (found.low, found.high) == pytest.approx(tuple(apart))
        assert got.blocks == new.blocks and got.seed == (1,)


def test_without_current_the_policy_that_made_the_log_is_the_current_one():
    columns, _ = shop(users=300)
    got = judged(columns)
    assert got.ips.current == got.snips.current == pytest.approx(columns["reward"].mean())
    assert got.ips == judged(columns, current=columns["propensity"]).ips


@pytest.mark.parametrize("minutes", ["impressions", 60])
def test_the_verdict_names_the_policy_that_earns_more(minutes):
    better, worse = (judged(shop(effect=x)[0], minutes=minutes) for x in (0.6, -0.6))
    assert better.verdict == "target_better" and "above 0" in better.reason
    assert min(better.ips.low, better.snips.low) > 0
    assert worse.verdict == "target_worse" and "below 0" in worse.reason
    assert max(worse.ips.high, worse.snips.high) < 0


@pytest.mark.parametrize("looks, level", [(1, "95%"), (5, "99%")])
def test_each_of_several_looks_takes_its_share_of_the_5_percent(looks, level):
    columns, _ = shop()
    got = judged(columns, looks=looks)
    new, old = (
        block_interval(Log(**columns | x), minutes="impressions", n_replicates=500, seed=1)
        for x in ({}, {"target": columns["propensity"]})
    )
    tail = 2.5 / looks
    apart = np.percentile(new.replicates - old.replicates, [tail, 100 - tail])
    assert (got.ips.low, got.ips.high) == pytest.approx(tuple(apart))
    assert got.reason.startswith(f"the {level} intervals")
    # with the rows of a user together too: here the difference lies 1.96 errors from 0, not 2.58
    columns, _ = shop(1, users=600, effect=0.15, kept=True)
    got = judged(columns, 60, looks=looks)
    assert min(got.ips.low, got.snips.low) > 0
    assert (got.verdict == "target_better") == (looks == 1)


def test_a_difference_that_can_lie_on_either_side_of_0_gives_no_direction():
    columns, _ = shop(effect=0)
    got = judged(columns)
    assert got.verdict == "cannot_tell" and got.reason.startswith("the difference can lie")
    assert got.reason.endswith("Four times as many users would about halve it")
    # amounts of several sizes can bring a larger one, which widens it again
    amounts = judged(columns | {"reward": columns["reward"] * (1 + columns["impression"] % 3)})
    assert amounts.reason.startswith("the difference can lie")
    assert amounts.reason.endswith("halve it; with rewards of different sizes it can take far more")
    same = judged(columns | {"target": columns["propensity"]})
    assert same.verdict == "cannot_tell" and "are the same in every row" in same.reason
    low, high = (
        float(x) for x in got.reason.split("goes from ")[1].split(". Four")[0].split(" to ")
    )
    assert low < 0 < high


def test_a_cost_is_taken_off_and_does_not_count_as_a_reward():
    columns, _ = shop()
    cost = np.array([0, 0.02, 0.05])[columns["action"]]
    got = judged(columns, cost=cost)
    net = judged(columns | {"reward": columns["reward"] - cost})
    assert got.ips.difference == pytest.approx(net.ips.difference)
    assert (got.snips.low, got.snips.high) == pytest.approx((net.snips.low, net.snips.high))
    # 200 rows of which 15 have a reward: the cost of the others is no reward
    few = rows(np.arange(100) < 10, np.arange(100) < 5)
    assert "it holds 15 rewards" in judged(few, cost=np.full(200, 0.1)).reason


@pytest.mark.parametrize("loses", [True, False])
def test_a_cost_that_the_reward_holds_already_is_no_reward_of_a_rare_action(loses):
    # the 4 rare rows are of an action of their own, and it costs more than the others, or less
    columns = hides(0)
    action = np.where(columns["propensity"] == 0.02, 2, columns["target"]).astype(int)
    reward = -columns["reward"] if loses else columns["reward"]
    cost = 0.02 * ((action == 2) == loses)
    given = judged(columns | {"action": action, "reward": reward}, cost=cost)
    held = judged(columns | {"action": action, "reward": reward - cost})
    assert held.verdict == given.verdict == "cannot_tell"
    side = "below" if loses else "above"
    assert f"for 0 of them these brought rewards {side} 0. Take" in given.reason
    assert (
        f"for 0 of them these brought rewards of {'-1 or less' if loses else '0.98 or more'}. Take"
        in held.reason
    )
    asks = ". If `reward` holds the cost of the actions, take it out and pass it as `cost`"
    assert held.reason.endswith(asks) and asks not in given.reason
    # and not where one was passed, as beside small complaints and large ones
    passed = judged(columns | {"action": action, "reward": reward - cost}, cost=np.zeros(1_200))
    assert held.reason == passed.reason + asks
    for x, y in ((held.ips, given.ips), (held.snips, given.snips)):
        assert list(vars(x).values()) == pytest.approx(list(vars(y).values()))


def test_costs_that_the_reward_holds_are_asked_for_where_the_log_holds_too_little():
    large = np.where(np.arange(800) < 3, 200.0, 10.0) * (np.arange(800) < 60)
    columns = rows(np.zeros(200), large - 0.01 - np.arange(800) / 1e5, (0.2, 0.8))
    reason, asks = judged(columns).reason, "take it out and pass it as `cost`"
    assert "2 of equal weight and size" in reason and asks in reason
    # and not where one was passed
    passed = judged(columns, cost=np.zeros(1_000)).reason
    assert reason.startswith(passed) and asks not in passed


@pytest.mark.parametrize("loses", [True, False])
def test_a_cost_that_differs_from_row_to_row_hides_nothing_that_the_log_lacks(loses):
    # 1,000 rows of an action of which 50 brought a complaint or an order, and 51 of a rare one that
    # brought nothing. One of the two costs something else each time
    some = np.arange(1_000) < 50
    columns = rows(np.zeros(51), -1.0 * some if loses else 1.0 * some, (51 / 1_051, 1_000 / 1_051))
    cost = 0.02 * (columns["target"] == loses) * np.random.default_rng(1).uniform(0.5, 1.5, 1_051)
    assert judged(columns, cost=cost).verdict == "cannot_tell"
    held = judged(columns | {"reward": columns["reward"] - cost})
    assert min(held.ips.low, held.snips.low) > 0 if loses else held.ips.high < 0
    assert held.verdict == "cannot_tell" and "for 0 of them these brought" in held.reason
    assert "take it out and pass it as `cost`" in held.reason


def test_clicks_do_not_hide_that_the_log_lacks_orders():
    # 3 in 10 rows of either action brought a click, and 15 rows of the common one an order
    common = np.where(np.arange(1_500) < 15, 20.0, np.arange(1_500) < 465)
    for order in (common, np.minimum(common, 1)):
        got = judged(rows(np.arange(100) < 30, order, (1 / 16, 15 / 16)))
        assert got.verdict == "cannot_tell"
        assert ("rewards of 20 or more. Take" in got.reason) == (order.max() > 1)
        assert (got.ips.high < 0) == (order.max() > 1) and "`cost`" not in got.reason


def test_a_policy_that_is_worse_for_what_its_actions_cost_is_called_worse():
    click = np.arange(4_000) % 20 == 0
    columns = rows(click[:400], click[:3_600], (0.1, 0.9))
    cost = 0.05 * columns["target"] * np.random.default_rng(1).uniform(0.5, 1.5, 4_000)
    assert judged(columns | {"reward": columns["reward"] - cost}).verdict == "target_worse"


@pytest.mark.parametrize("each", [1, np.random.default_rng(1).uniform(0.5, 1.5, 6_000)])
def test_a_cost_that_the_reward_holds_already_is_not_taken_off_twice(each):
    columns, _ = shop()
    # only one of the actions costs something, so the most common reward stays 0
    some = columns["action"] == 1
    cost = 0.1 * each * some
    assert some.mean() < 0.3
    got = judged(columns | {"reward": columns["reward"] - cost}, cost=np.float32(cost))
    k, n = (some & (columns["reward"] == 0)).sum(), some.sum()
    assert got.verdict == "unreadable" and "taken off twice" in got.reason
    assert f"{k:,} of the {n:,} rows with a cost have a reward of minus that cost" in got.reason
    assert judged(columns, cost=cost).verdict != "unreadable"


def test_a_cost_taken_off_twice_shows_in_rewards_of_whole_cents():
    columns, _ = shop()
    cost = np.where(columns["action"] == 1, 0.0625, 0.0125)
    got = judged(columns | {"reward": np.round(columns["reward"] - cost, 2)}, cost=cost)
    assert got.verdict == "unreadable" and "taken off twice" in got.reason
    # SQL and Excel round 0.045 to 0.05, and numpy to 0.04
    for cents in (0.04, 0.05):
        held = columns | {"reward": columns["reward"] - cents}
        assert "taken off twice" in judged(held, cost=np.full(len(cost), 0.045)).reason
    # rounded, a cost below half a cent is 0, as the reward of most rows
    assert "taken off twice" not in judged(columns, cost=cost / 20).reason


def test_a_loss_in_a_row_with_a_cost_is_not_the_cost():
    columns, _ = shop()
    n, rng = len(columns["reward"]), np.random.default_rng(1)
    # in half of the rows with a cost, and not in more, a complaint as large as the cost
    complaints = -0.1 * (np.arange(n) % 2)
    for reward in (complaints, rng.normal(0, 1, n), -rng.uniform(0.5, 1.5, n)):
        got = judged(columns | {"reward": reward}, cost=np.full(n, 0.1))
        assert "taken off twice" not in got.reason
    # nor is a reward of 0 a very small cost
    assert "taken off twice" not in judged(columns, cost=np.full(n, 1e-9)).reason


def test_a_log_with_too_few_rows_in_which_the_policies_differ_gives_no_direction():
    # the target takes one action always and the current policy the other: weights 0 and 2 or, in
    # 160 rows, the same for both, so 40 rows tell them apart
    columns = rows(np.ones(20), np.zeros(20))
    columns = {name: np.concatenate([x, np.repeat(x[-1:], 160)]) for name, x in columns.items()}
    columns["impression"] = np.arange(200)
    now = 1 - columns["target"]
    columns["target"][40:] = now[40:] = 0.5
    now[40:60] = 0.45  # 60 rows, 20 of them hardly
    got = judged(columns, current=now)
    assert got.verdict == "cannot_tell" and "and 50 are needed" in got.reason
    # 15 rows where the target is likelier and 45 where the other is: right probabilities would
    # give as many of both, so the smaller side counts, twice
    at = np.arange(200)
    columns["target"] = np.select([at < 15, at >= 170], [1, 0], 0.5)
    now = np.select([(at >= 15) & (at < 60), at >= 170], [1, 0], 0.5)
    columns["reward"][:60] = 1
    got = judged(columns, current=now)
    rows_there = "rows in which the two policies differ, which tell as much as about"
    assert f"it holds 60 {rows_there} 30 of equal weight, and 50" in got.reason


def test_the_rows_of_a_user_who_keeps_an_action_count_as_one():
    # 60 users with 4 rows of one action: 22 of the target's, so 2 x 22 = 44 effective rows
    columns = rows(np.arange(88) % 9 < 5, np.arange(152) % 9 < 5)
    got = judged(columns | {"impression": np.arange(240) // 4})
    assert "differ, which tell as much as about 44 of equal weight, and 50" in got.reason


def test_rewards_that_tell_as_much_as_none_are_said_to():
    # one user has the 190 rows of the target's action, and 190 others one each of the other
    columns = rows(np.arange(190) % 24 == 0, np.arange(190) % 24 == 0)
    columns = {name: np.concatenate([x, np.repeat(x[-1:], 620)]) for name, x in columns.items()}
    columns["impression"] = np.maximum(np.arange(1_000) - 189, 0)
    now = 1 - columns["target"]
    columns["target"][380:] = now[380:] = 0.5
    got = judged(columns, current=now)
    assert "it holds 16 rewards other than 0 where the two" in got.reason
    assert "which tell as much as less than 1 of equal weight, and 20 are needed" in got.reason


@pytest.mark.parametrize("minutes, unit", [("impressions", "users"), (60, "blocks of 60 minutes")])
def test_a_log_that_is_only_short_is_not_unreadable(minutes, unit):
    """40 users with two rows each, or 40 hours."""
    columns = rows(np.arange(40) % 2, np.zeros(40))
    columns |= {"impression": np.arange(80) % 40, "time": np.arange(80) % 40 * 3_600.0}
    got = judged(columns, minutes)
    assert got.verdict == "cannot_tell"
    assert f"the two policies differ in 40 {unit}, and 50 are needed" in got.reason
    # 90 rows with weights of 0 and 2 hold 45, and no weight is heavy
    got = judged(rows(np.arange(45) % 2, np.zeros(45)))
    assert got.verdict == "cannot_tell"
    assert "effective sample size of the target policy is 45, and 50 are needed" in got.reason


def test_a_log_with_too_few_rewards_gives_no_direction_and_says_how_much_longer():
    # 15 rewards on weights 2 and 0 against 1, all of the target's action: 20 / 15 x 1.25 = 1.7
    got = judged(rows(np.arange(100) < 15, np.zeros(100)))
    assert min(got.ips.low, got.snips.low) > 0
    assert got.verdict == "cannot_tell"
    assert "holds 15 rewards other than 0 where the two policies differ, and 20" in got.reason
    assert "About 1.7 times as many users" in got.reason
    by_time = judged(rows(np.arange(100) < 15, np.zeros(100)), 1)
    assert "About 1.7 times as long a log" in by_time.reason
    enough = judged(rows(np.arange(100) < 25, np.zeros(100)))
    assert enough.verdict == "target_better"
    # 15 rows with weights of 20 bring 2 rewards, which weigh as 3.8 of the others: the log saw 2
    heavy = rows(np.arange(300) < 2, np.zeros(300))
    heavy["propensity"][:15], heavy["target"][15:300] = 0.05, 0.5
    assert "it holds 2 rewards other than 0" in judged(heavy).reason
    assert "About 12 times as many users" in judged(heavy).reason
    # 70 rewards, but 60 of them where the policies hardly differ
    columns = rows(np.arange(150) % 5 == 0, np.arange(150) % 5 == 0)
    now = np.where(np.arange(300) % 5 == 0, 0.5 + 0.02 * (columns["target"] - 0.5), 0.5)
    strong = np.arange(300) % 5 == 1
    columns["reward"][strong] = np.arange(60) < 10
    now[strong] = 1 - columns["target"][strong]
    columns["target"] = np.where(strong, columns["target"], 0.5)
    got = judged(columns, current=now)
    assert "it holds 70 rewards other than 0 where the two policies differ, which" in got.reason


def test_a_few_large_rewards_give_no_direction_against_the_policy_that_fewer_rows_show():
    # the target's action in a fifth of the rows; the other brings 60 rewards, three of them large
    sizes = np.zeros(800)
    sizes[:60] = 10
    small = judged(rows(np.zeros(200), sizes, (0.2, 0.8)))
    assert small.verdict == "target_worse"
    sizes[:3] = 200
    large = judged(rows(np.zeros(200), sizes, (0.2, 0.8)))
    assert max(large.ips.high, large.snips.high) < 0
    assert large.verdict == "cannot_tell" and "of equal weight and size" in large.reason
    assert "At least" in large.reason
    # 60 rewards that weigh as 33 equal ones: a log like it holds that share of what it should
    sizes[:60] = np.where(np.arange(60) < 10, 50, 10)
    got = judged(rows(np.zeros(200), sizes, (0.2, 0.8)))
    assert got.verdict == "cannot_tell" and "about 19 of equal weight and size" in got.reason


def test_the_rewards_that_a_log_can_hide_are_those_of_a_poisson_count():
    for r, hidden in enumerate(comparison.UNSEEN):
        mean = r + 1.96 * math.sqrt(r) + hidden  # with which r or fewer come in 5% of the logs
        chance = sum(math.exp(-mean) * mean**k / math.factorial(k) for k in range(r + 1))
        assert chance == pytest.approx(0.05, abs=1e-5)
    r = len(comparison.UNSEEN)  # from here on an interval of the count reaches as far
    mean = r + 1.96 * math.sqrt(r)
    assert sum(math.exp(-mean) * mean**k / math.factorial(k) for k in range(r + 1)) < 0.05


def hides(rewarded):
    """1,200 users of whom 200 are of a group that the target's action reached with a probability of
    2%: 4 of them got it, of whom `rewarded` brought a reward. The rest got one of two actions, and
    the target's brought fewer rewards."""
    few, took = np.arange(1_200) < 200, np.arange(1_200) % 2 == 0
    took[:200] = np.arange(200) < 4
    reward = np.where(took, np.arange(1_200) % 20 < 4, np.arange(1_200) % 20 < 8)
    reward[:200] = np.where(took[:200], np.arange(200) < rewarded, np.arange(200) % 20 < 6)
    return {
        "reward": reward.astype(float),
        "time": np.arange(1_200) * 60.0,
        "propensity": np.where(few, np.where(took, 0.02, 0.98), 0.5),
        "target": took.astype(float),
        "impression": np.arange(1_200),
    }


@pytest.mark.parametrize("minutes", ["impressions", 1])
def test_rare_rows_without_rewards_give_no_direction_against_the_policy_that_prefers_them(minutes):
    columns = hides(0)
    got = judged(columns, minutes)
    assert max(got.ips.high, got.snips.high) < 0
    # 3.0 unseen rewards on weights of 50 less 1, over 1,200 rows
    shift = 2.996 * 49 / 1_200
    assert -got.ips.high < shift and got.verdict == "cannot_tell"
    assert got.reason.startswith(
        "the log may hide what the new policy earns: only 4 users in it have the actions that this "
        "policy prefers most, and for 0 of them these brought rewards above 0. Take those actions "
        "more often in the system that you log, or log more users, or try the new policy on some "
    )
    # the size of the rewards does not matter, nor in which of two policies the action is rare
    assert judged(columns | {"reward": 10 * columns["reward"]}, minutes).verdict == "cannot_tell"
    turned = judged(columns | {"target": columns["propensity"]}, minutes, current=columns["target"])
    assert min(turned.ips.low, turned.snips.low) > 0 and turned.verdict == "cannot_tell"
    assert turned.reason.startswith("the log may hide what the current policy earns")


def test_a_direction_for_the_policy_that_prefers_rare_rows_stays():
    columns = hides(0)
    columns["reward"] = np.where(columns["target"] > 0, np.arange(1_200) % 20 < 14, 0.0)
    assert judged(columns).verdict == "target_better"


def test_the_rewards_that_rare_rows_can_hide_lie_above_or_below_the_most_common_one():
    columns = hides(0)
    k, took = np.arange(1_200), columns["target"] > 0
    # complaints: the target seems better, and its rare rows can hide those that it brings
    got = judged(columns | {"reward": -columns["reward"]})
    assert min(got.ips.low, got.snips.low) > 0 and got.verdict == "cannot_tell"
    assert "what the new policy loses: only 4 users in it" in got.reason
    assert "for 0 of them these brought rewards below 0. Take" in got.reason
    # more complaints on its other rows: what the rare ones hide makes the target worse still
    lost = (k >= 200) & (k % 20 < np.where(took, 8, 4))
    assert judged(columns | {"reward": np.where(lost, -1.0, 0.0)}).verdict == "target_worse"
    # a complaint on a rare row is no click, and small losses do not tell the size of one
    clicks = np.where((k >= 200) & (k % 20 > 13), -0.1, hides(0)["reward"])
    clicks[0] = -1
    got = judged(columns | {"reward": clicks})
    assert max(got.ips.high, got.snips.high) < 0 and got.verdict == "cannot_tell"
    assert "only 4 users in it" in got.reason and "for 0 of them these brought" in got.reason


def test_the_reason_names_the_most_common_reward():
    columns = hides(0)
    got = judged(columns | {"reward": columns["reward"] + 0.01})
    assert "for 0 of them these brought rewards above 0.01. Take" in got.reason
    few = rows(np.arange(100) < 10, np.arange(100) < 5)
    assert (
        "15 rewards other than 0.01 where" in judged(few | {"reward": few["reward"] + 0.01}).reason
    )


def test_the_policy_with_the_smaller_effective_number_of_rows_is_the_one_that_few_rows_show():
    assert comparison._scarce(np.array([1.0, 1, -1]), 1) == (-1, 1)
    # ten rows of which one has nearly all the weight are fewer than two
    assert comparison._scarce(np.array([9.0, *[0.01] * 9, -1, -1]), 1) == (1, -1)
    assert comparison._scarce(np.array([2.0, 2, -1, -1]), 1) == (0, 0)


def test_refunds_of_different_sizes_ask_for_more_log_only_if_they_could_turn_the_direction():
    # 60 orders of the target's 1,600 rows and 20 of the other 2,400, and a refund in each
    order, shares = rows(np.arange(1_600) < 60, np.arange(2_400) < 20, (0.4, 0.6)), []
    for size in np.linspace(0.01, 6, 60):
        reward = order["reward"].astype(float)
        reward[[100, 2_000]] = -size, -2 * size
        got = judged(order | {"reward": reward})
        near = min(got.ips.low, got.snips.low)
        if near > 0:
            # the target weighs its rows 2.5 less 1, and the others 0 less 1
            shares.append((1.5 * size + 2 * size) / 4_000 / near)
            assert got.verdict == ("cannot_tell" if 3 * shares[-1] >= 1 else "target_better")
            assert ("2 rewards below 0 where" in got.reason) == (3 * shares[-1] >= 1)
    assert 0.29 < max(x for x in shares if 3 * x < 1) and min(x for x in shares if 3 * x > 1) < 0.38


def test_only_rows_that_speak_for_the_policy_that_few_rows_show_can_hide_its_rewards(monkeypatch):
    real, columns = comparison._hidden, hides(0)

    def hidden(b, *more):
        assert np.array_equal(b > 0, columns["target"] > 0)
        return real(b, *more)

    monkeypatch.setattr(comparison, "_hidden", hidden)
    assert judged(columns).verdict == "cannot_tell"


def test_of_several_most_common_rewards_the_nearest_to_0_counts():
    # every amount comes once, and none lies further from 0 than the rest
    for sign in (1, -1):
        assert comparison._usual(sign * np.array([5.0, 2, 3])) == 2 * sign
        assert comparison._usual(sign * np.array([0.0, 0, 1, 1])) == 0


def turned_round():
    """Logs and arguments whose verdict turns with the sign of the reward."""
    rng, (week, group) = np.random.default_rng(3), shop()
    n = len(group)
    sizes = np.where(np.arange(800) < 3, 200.0, 10.0) * (np.arange(800) < 60)
    better = hides(0) | {"reward": hides(0)["target"] * (np.arange(1_200) % 20 < 14)}
    return {
        "hidden": (hides(0), {}, "cannot_tell"),
        "better": (better, {}, "target_better"),
        "a few large ones": (rows(np.zeros(200), sizes, (0.2, 0.8)), {}, "cannot_tell"),
        "large ones for the rare rows": (
            rows(sizes[:400], np.zeros(1_600), (0.2, 0.8)),
            {},
            "target_better",
        ),
        "clicks and complaints": (
            week | {"reward": week["reward"] - (rng.random(n) < 0.05)},
            {"minutes": 60},
            "target_better",
        ),
        "an amount in every row": (
            week | {"reward": 4 * week["reward"] + np.exp(rng.normal(size=n) / 2)},
            {"current": np.where(week["action"] == 0, 0.5, 0.25)},
            "target_better",
        ),
        "a cost and a segment": (
            week,
            {"cost": rng.random(n) / 50, "segment": group},
            "target_better",
        ),
        "short": (rows(np.arange(40) % 2, np.zeros(40)), {}, "cannot_tell"),
    }


@pytest.mark.parametrize("name", turned_round())
def test_the_verdict_turns_with_the_sign_of_the_rewards(monkeypatch, name):
    columns, arguments, verdict = turned_round()[name]
    got = judged(columns, **arguments)
    assert got.verdict == verdict
    monkeypatch.setattr(comparison, "_first", lambda *_: None)  # which refuses a cost below 0
    if "cost" in arguments:
        arguments["cost"] = -arguments["cost"]
    turned = judged(columns | {"reward": -columns["reward"]}, **arguments)
    other = {"target_better": "target_worse", "target_worse": "target_better"}
    assert turned.verdict == other.get(got.verdict, got.verdict)
    hidden, back = (x.reason.startswith("the log may hide") for x in (got, turned))
    assert hidden == back == (name == "hidden")
    for x, y in ((got.ips, turned.ips), (got.snips, turned.snips)):
        ends = [-y.target, -y.current, -y.difference, -y.high, -y.low]
        assert list(vars(x).values()) == pytest.approx(ends)


def test_rare_rows_far_below_the_difference_hide_nothing_that_could_turn_it():
    # weights of 2 in place of 50: what 3 rewards more would add is small
    columns = hides(0)
    columns["propensity"][:200] = 0.5
    columns["target"][:200] = 0.5
    assert judged(columns).verdict == "target_worse"


@pytest.mark.parametrize("rewarded, nearer", [(0, "snips"), (1, "ips")])
def test_the_nearer_of_the_two_intervals_decides(monkeypatch, rewarded, nearer):
    columns = hides(rewarded)
    got = judged(columns)
    ends = {name: -getattr(got, name).high for name in ("ips", "snips")}
    near, far = sorted(ends.values())
    assert 0 < near < far and ends[nearer] == near
    for shift, verdict in (((near + far) / 2, "cannot_tell"), (0.9 * near, "target_worse")):
        # so many rewards unseen beside the first ones, on weights of 50 less 1
        unseen = np.where(np.arange(29) == rewarded, shift * 1_200 / 49, 0)
        monkeypatch.setattr(comparison, "UNSEEN", unseen)
        assert judged(columns).verdict == verdict


def test_only_a_direction_against_the_policy_that_fewer_rows_show_is_held_back(monkeypatch):
    monkeypatch.setattr(comparison, "UNSEEN", (1e9,) * 29)
    columns = rows(np.arange(200) < 60, np.zeros(800), (0.2, 0.8))
    assert judged(columns).verdict == "target_better"


def test_much_larger_rewards_are_a_kind_of_their_own():
    def kinds(*sizes):
        return comparison._kinds(np.array(sizes, float))

    assert kinds(3, 3, 0, 3) == [3] and kinds(1, 2, 4, 8, 16) == kinds(1, 4.9) == [1]
    assert kinds(5, 1) == [1, 5] and kinds(1, 7, 8, 40, 50) == [1, 7, 40]
    # one size is that of most rewards, and the larger ones are 5 times it in the mean
    assert kinds(1, 1, 1, 3, 7) == [1, 3]
    assert kinds(1, 1, 1, 3, 6.9) == kinds(1, 1, 3, 7) == [1]
    assert kinds(0.5, 2, 2, 2, 2, 6, 14) == [0.5, 6] and kinds(1, 2, 2, 2) == [1]


def test_orders_of_different_sizes_tell_as_much_as_fewer_equal_ones():
    # 12 orders on the 400 rows of the rare action, with a mean of 1, and 204 on 3,600 others
    for sizes, verdict in (([1.0], "target_worse"), ([0.2, 0.6, 2.2], "cannot_tell")):
        rare, common = (
            np.resize(sizes, n) * (np.arange(n) < k) for n, k in ((400, 12), (3_600, 204))
        )
        got = judged(rows(rare, common, (0.1, 0.9)))
        assert max(got.ips.high, got.snips.high) < 0 and got.verdict == verdict
    assert "for 12 of them these brought rewards above 0" in got.reason


def test_the_unseen_rewards_are_the_most_over_all_beginnings():
    rng = np.random.default_rng(0)

    def unseen(r):
        """UNSEEN, on a line between two counts."""
        low, table = int(r), [*comparison.UNSEEN, 0, 0]
        return table[low] + (r - low) * (table[low + 1] - table[low]) if r < 29 else 0

    for _ in range(100):
        n = int(rng.integers(9, 60))
        b = np.maximum(rng.choice([-1.0, 2, 3, 4, 5], n), 0)
        amounts, found = rng.lognormal(0, rng.choice([0, 0.7, 1.5]), n), []
        amounts[1:] *= rng.random(n - 1) < rng.choice([0.05, 0.5])
        other = amounts > 0
        times = other.sum() * (amounts**2).sum() / amounts.sum() ** 2
        unit = rng.integers(rng.choice([4, n, 100 * n]), size=n)
        # the rows of a unit that brings one, but for one of them each
        those = [np.flatnonzero(unit == u) for u in set(unit[other])]
        beside = sum(len(x) - 1 for x in those)
        again = sum(other[x].sum() - 1 for x in those) / beside if beside else 0
        for least in set(b[b > 0]):
            rows_ = b >= least
            k, r = len(set(unit[rows_])), len(set(unit[rows_ & other]))
            most = unseen(r) + r + 1.96 * math.sqrt(r)
            hidden = min(times * unseen(r / times), most, k)
            worth = [np.sort(b[rows_ & (unit == u)])[::-1] for u in set(unit[rows_])]
            each = sum(x[0] + again * x[1:].sum() for x in worth) / k
            found.append((hidden * each, k, r))
        assert comparison._hidden(b, amounts, unit) == pytest.approx(max(found))
        # rounding tells no two equal weights apart
        rounded = b * (1 + 1e-12 * rng.random(n))
        assert comparison._hidden(rounded, amounts, unit) == pytest.approx(max(found))


def fixed():
    """1,000 users with 10 rows each, one after another, who click on every other one. The first 50
    always got an action with a chance of 5%, and none of them complained. Of the others 47 did, in
    every row."""
    user = np.repeat(np.arange(1_000), 10)
    rare, clicks = user < 50, np.arange(10_000) % 2.0
    return {
        "reward": np.where(~rare & (user % 20 == 0), -5, clicks),
        "time": np.arange(10_000) * 36.0,
        "propensity": np.where(rare, 0.05, 0.95),
        "target": rare.astype(float),
        "action": rare.astype(int),
        "impression": user,
    }


@pytest.mark.parametrize("sign, does", [(1, "loses"), (-1, "earns")])
def test_ten_rows_of_a_user_who_keeps_an_action_are_one_chance_of_a_reward(sign, does):
    columns = fixed()
    columns["reward"] = sign * columns["reward"]
    got = judged(columns)
    assert min(sign * x for d in (got.ips, got.snips) for x in (d.low, d.high)) > 0
    assert got.verdict == "cannot_tell"
    assert got.reason.startswith(f"the log may hide what the new policy {does}: only 50 users")
    # each row of a user of its own, and 500 of them are enough
    alone = judged(columns | {"impression": np.arange(10_000)})
    assert alone.verdict == ("target_better" if sign > 0 else "target_worse")


def test_the_kind_that_could_move_the_difference_most_decides():
    # a user who complains brings -5 in ten rows, and only one of them -25 in one
    columns = fixed()
    columns["reward"][np.flatnonzero(columns["reward"] < 0)[0]] = -25
    got = judged(columns)
    assert got.verdict == "cannot_tell" and "brought rewards below 0. Take" in got.reason


def test_hidden_rewards_are_counted_by_users_and_without_their_ids_by_blocks():
    columns = fixed()
    assert "only 50 users in it" in judged(columns, minutes=1).reason
    del columns["impression"]
    assert "only 50 blocks of 6 minutes in it" in judged(columns, minutes=6).reason


def test_propensities_that_hold_on_the_whole_log_alone_show_in_a_segment():
    columns, group = shop(effect=0.2)
    # the shares of the actions in the log, as if the policy went by nothing: the mean weight of a
    # target that always takes action 2 is 1
    share = np.bincount(columns["action"]) / len(group)
    columns |= {"propensity": share[columns["action"]], "target": columns["action"] == 2}
    assert judged(columns).verdict != "unreadable"
    got = judged(columns, segment=np.array(["new", "casual", "active"])[group])
    assert got.verdict == "unreadable"
    assert "the mean weight of the target policy in segment active is" in got.reason


def test_the_current_policy_is_judged_in_a_segment_too():
    columns, group = shop()
    now = np.where(columns["action"] == 0, 0.6, 0.2)
    assert judged(columns, current=now, segment=group).verdict != "unreadable"
    # too high in one group and too low in the others, and right on the whole log
    now = now * np.array([1.3, 0.7, 0.7])[group]
    assert judged(columns, current=now).verdict != "unreadable"
    got = judged(columns, current=now, segment=group)
    assert got.reason.startswith("the mean weight of the current policy in segment 0 is 1.3")


def test_the_range_in_a_segment_takes_the_rows_of_a_user_who_keeps_an_action_as_one():
    columns, group = shop(kept=True)
    # too low in one group and too high in the others, and right on the whole log
    target = np.where(columns["target"] > 0, 0.6, 0.2) * np.array([1.2, 0.5, 1.2])[group]
    at = group == 1
    w, p = target[at] / columns["propensity"][at], columns["propensity"][at]
    _, (low, high) = mean_weight(w, p, columns["impression"][at], together=4)
    reason = judged(columns | {"target": target}, segment=group).reason
    assert "of the target policy in segment 1 is" in reason
    assert f"within {low:.3f} to {high:.3f}" in reason


def test_the_range_in_a_segment_takes_the_rows_of_a_block_that_keeps_an_action_as_one():
    # an action for 3 hours, by a seed for which rows alone would call each segment wrong
    columns, group = shop(9)
    span = (columns["time"] // 10_800).astype(int)
    u = np.random.default_rng(9).random(56)[span]
    a = (u[:, None] > SENDER[group].cumsum(axis=1)[:, :-1]).sum(axis=1)
    columns |= {"action": a, "propensity": SENDER[group, a], "target": a == BEST[group]}
    for g in range(3):
        p, target = columns["propensity"][group == g], columns["target"][group == g]
        mean, (low, high) = mean_weight(target / p, p)
        assert not low <= mean <= high
    got = judged(columns | {"impression": None}, minutes=180, start=0, segment=group)
    assert got.verdict == "cannot_tell"


def test_an_action_never_taken_in_a_segment_shows_beside_a_rare_action():
    columns, group = shop(users=2_500, effect=0.2)
    rng = np.random.default_rng(5)
    # group 2 never got the action of the target, and every row gets a fourth action at 1%
    never, rare = (group == 2) & (columns["action"] == 2), rng.random(len(group)) < 0.01
    columns["action"] = np.where(rare, 3, np.where(never, 0, columns["action"]))
    p = np.where(group == 2, np.array([0.75, 0.25, 1, 1])[columns["action"]], columns["propensity"])
    columns["propensity"] = np.where(rare, 0.01, 0.99 * p)
    columns["target"] = columns["action"] == BEST[group]
    got = judged(columns, segment=group)
    assert "the mean weight of the target policy in segment 2 is 0.000" in got.reason


def test_the_columns_of_the_current_policy_are_judged_too():
    columns, _ = shop()
    now = (columns["action"] == 0).astype(float)
    assert judged(columns, current=now).verdict == "target_better"
    got = judged(columns, current=np.ones(len(now)))
    assert got.verdict == "unreadable" and "the mean weight of the current policy is" in got.reason
    assert "at the current column (the current policy's probability" in got.reason


def mails(p, rows=3_000, lacking=True, propensity=None):
    """A log of a shop that sends nothing or one of the mails with the probabilities `p`, which do
    nothing. The new policy sends the first to those who buy more. With `lacking` the rows of users
    who got nothing are missing, and the mean weight of the new policy is about 1."""
    rng = np.random.default_rng(3)
    a = rng.choice(len(p), 20 * rows, p=p)
    a = a[a > 0][:rows] if lacking else a[:rows]
    buyer = rng.random(rows) < (1 - p[0] if lacking or propensity else 0.5)
    return {
        "reward": rng.random(rows) < np.where(buyer, 0.15, 0.05),
        "time": rng.random(rows) * 28 * 86_400,
        "propensity": np.full(rows, propensity) if propensity else np.array(p)[a],
        "target": buyer if propensity else np.where(a == 0, ~buyer, buyer & (a == 1)),
        "action": np.array(["none", "mail", "text"])[a],
        "impression": np.arange(rows),
    }


@pytest.mark.parametrize("minutes", ["impressions", 60])
@pytest.mark.parametrize(
    "columns, least",
    [
        (mails((0.5, 0.5)), 1.9),
        (mails((0.1, 0.9)), 1.1),
        (mails((0.5, 0.25, 0.25)), 1.9),
        (mails((0.9, 0.1), lacking=False, propensity=0.1), 8.5),
    ],
)
def test_an_action_that_the_log_shows_too_often_is_named(minutes, columns, least):
    got = judged(columns, minutes)
    said = re.match(
        r"the log shows action (\w+) too often: 1 / `propensity` over its rows sums to ([\d.]+) "
        r"times the number of rows, and right probabilities keep it below ([\d.]+)\. ",
        got.reason,
    )
    assert got.verdict == "unreadable" and said
    sums = {
        a: ((columns["action"] == a) / columns["propensity"]).mean()
        for a in np.unique(columns["action"])
    }
    assert sums[said[1]] == max(sums.values()) == pytest.approx(float(said[2]), abs=6e-4)
    assert least < float(said[2]) < 10 and 1 < float(said[3]) < float(said[2])
    for cause in ("the propensity column", "actions that are missing", "one name for several"):
        assert cause in got.reason
    # only the action can tell, and no other fault is found
    assert judged(columns | {"action": None}, minutes).verdict != "unreadable"


def test_an_action_that_the_log_shows_seldom_or_by_chance_is_not_named():
    # rows of each action as often as its probability says
    columns = mails((0.5, 0.5), lacking=False)
    assert judged(columns).verdict != "unreadable"
    # where the mean weight shows the fault already, its text alone names it
    got = judged(columns | {"propensity": columns["propensity"] / 2})
    assert got.reason.startswith("the mean weight of the target policy is")
    assert "too often" not in got.reason
    # an action that can be taken in some rows only: its sum is far below 1
    columns, group = shop()
    assert judged(columns | {"action": 3 * group + columns["action"]}).verdict == "target_better"
    # 20 users with 50 rows each who keep one of ten actions, and five of them the same one
    columns = {
        "reward": np.arange(1_000) % 20 == 0,
        "time": np.arange(1_000) * 600.0,
        "propensity": np.full(1_000, 0.1),
        "target": np.full(1_000, 0.1),
        "action": np.repeat(np.r_[np.zeros(5), np.arange(15) % 9 + 1], 50).astype(int),
        "impression": np.repeat(np.arange(20), 50),
    }
    assert "too often" not in judged(columns).reason
    assert "too often" in judged(columns | {"impression": np.arange(1_000)}).reason


def written(factor, plus=0.95, minus=0.95):
    """A log of 4,000 rows whose target is written `factor` times too high, which moves IPS and not
    SNIPS. Its two actions bring a reward in the shares `plus` and `minus` of the rows."""
    share = np.arange(2_000) / 2_000
    columns = rows(share < plus, share < minus)
    return columns | {"target": np.where(columns["target"] > 0, 0.8, 0.2) * factor}


def test_ips_alone_gives_no_direction():
    got = judged(written(1.025))
    assert got.ips.low > 0 and got.snips.low < 0 < got.snips.high
    assert got.verdict == "cannot_tell"
    # the interval that it names is the one that holds 0, though the other is wider
    assert got.ips.high - got.ips.low > got.snips.high - got.snips.low
    assert "its interval by SNIPS goes from -" in got.reason


def test_estimates_of_one_policy_that_do_not_overlap_are_unreadable():
    got = judged(written(1.04))
    assert got.verdict == "unreadable"
    assert got.reason.startswith("the 95% intervals by IPS and by SNIPS of what the target policy")
    assert "its mean weight is 1.040" in got.reason


def test_intervals_on_opposite_sides_of_0_are_unreadable():
    got = judged(written(1.04, 0.90))
    assert got.ips.low > 0 > got.snips.high
    assert got.verdict == "unreadable" and "opposite sides of 0" in got.reason


def test_copies_of_rewarded_rows_are_unreadable():
    columns, _ = shop()
    columns["reward"][::2] = 0  # so that a tenth of the rows have one
    # twice each reward of the target's action, as after a join
    more = 1 + ((columns["reward"] > 0) & (columns["target"] > 0))
    joined = {name: np.repeat(x, more) for name, x in columns.items()}
    got = judged(joined)
    assert got.verdict == "unreadable" and "are exact copies of another" in got.reason


def test_copies_that_bring_the_rewards_above_a_fifth_of_the_rows_are_unreadable():
    # opens on 17% of the rows, and a join with a table that holds those of one message twice as
    # often turns the verdict
    columns, _ = shop(effect=-0.3)
    sent = columns["target"] > 0
    more = 1 + (columns["reward"] > 0) * np.where(sent, 2, 1)
    joined = {name: np.repeat(x, more) for name, x in columns.items()}
    assert columns["reward"].mean() < 0.2 < joined["reward"].mean()
    got = judged(joined)
    assert min(got.ips.low, got.snips.low) > 0 > judged(columns).ips.difference
    assert got.verdict == "unreadable" and "are exact copies of another" in got.reason


def test_copies_among_items_shown_together_need_the_action():
    rng, visits = np.random.default_rng(0), 4_500
    item = (rng.integers(12, size=visits)[:, None] + np.arange(3)).ravel() % 12
    reward = (rng.random(3 * visits) < 0.05).astype(float)
    columns = {
        "reward": reward,
        "time": np.repeat(rng.random(visits) * 7 * 86_400, 3),
        "propensity": np.full(3 * visits, 1 / 12),
        "target": np.where(item < 4, 0.25, 0),
        "action": item,
        "impression": np.repeat(np.arange(visits) // 3, 3),
    }
    # the policies earn the same, and a join doubles the rewards of the target's actions
    more = 1 + ((reward > 0) & (item < 4))
    joined = {name: np.repeat(x, more) for name, x in columns.items()}
    assert judged(joined).verdict == "unreadable"
    got = judged(joined | {"action": None})
    assert got.verdict == "cannot_tell" and got.reason.startswith("give `action` to `Log`")
    # an action that the log gives is not asked for, here the first item of a visit for all three
    first = np.repeat(np.repeat(item[::3], 3), more)
    assert judged(joined | {"action": first}).verdict == "target_better"
    # one for all rows is no log of 12 items at 1 in 12 each
    one = judged(joined | {"action": 0 * first})
    assert one.reason.startswith("the log shows action 0 too often")
    # nor is one where something else is wrong
    wrong = joined | {"action": None, "propensity": joined["propensity"] / 2}
    assert judged(wrong).verdict == "unreadable"
    # items shown together can look like copies where none are, until the action tells
    better = columns | {"reward": np.where(item < 4, rng.random(3 * visits) < 0.1, reward)}
    assert judged(better | {"action": None}).reason == got.reason
    assert judged(better).verdict == "target_better"


def test_an_effective_sample_size_below_50_is_unreadable_below_a_tenth_of_the_rows():
    # 20 rows with weights of 10 or so, and 200 rows or a few more
    text = "the effective sample size of the target policy is 20, "
    for n, verdict, needs in (
        (199, "cannot_tell", "and 50 are needed"),
        (201, "unreadable", "below 50: a few rows with heavy weights decide"),
    ):
        p = 20 / n
        got = judged(rows(np.arange(20) % 2, np.zeros(n - 20), (p, 1 - p)))
        assert got.verdict == verdict and text + needs in got.reason


def test_heavy_weights_on_a_few_rows_are_unreadable():
    columns, _ = shop()
    i = int(np.flatnonzero(columns["target"])[0])
    columns["propensity"][i] = 1e-6
    got = judged(columns)
    assert got.verdict == "unreadable"
    assert "the effective sample size of the target policy is 1.01, below 50" in got.reason
    other = int(np.flatnonzero(columns["target"] == 0)[0])
    changed = columns | {"propensity": columns["propensity"].copy()}
    changed["propensity"][[i, other]] = 0.5, 1e-6
    got = judged(changed, current=np.where(columns["target"] > 0, 0.1, 0.5))
    assert "the effective sample size of the current policy is 1.0" in got.reason
    columns["propensity"][i] = 1e-200  # whose weight has no finite square
    with np.errstate(all="ignore"):
        assert judged(columns).verdict == "unreadable"


@pytest.mark.parametrize("minutes", ["impressions", 60])
def test_an_id_with_more_than_a_fifth_of_the_rows_gives_no_direction(minutes):
    columns, _ = shop()
    user = columns["impression"]
    guests = columns | {"impression": np.where(user < 375, 0, user)}
    got = judged(guests, minutes=minutes)
    assert got.verdict == "cannot_tell" and "one id in `impression` holds 25% of the" in got.reason
    fewer = columns | {"impression": np.where(user < 225, 0, user)}
    assert judged(fewer, minutes=minutes).verdict == "target_better"


def test_blocks_of_time_give_no_direction_that_users_who_keep_an_action_do_not():
    # equal policies, by a seed for which blocks alone would give a direction
    columns, _ = shop(23, effect=0, kept=True)
    got = judged(columns, minutes=60)
    assert min(got.ips.low, got.snips.low) > 0 or max(got.ips.high, got.snips.high) < 0
    assert got.verdict == "cannot_tell" and "use minutes='impressions'" in got.reason
    # here the difference by SNIPS alone lies too near to 0 by users
    got = judged(shop(52, users=400, effect=0.15, kept=True)[0], minutes=60)
    assert got.verdict == "cannot_tell" and "use minutes='impressions'" in got.reason


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"current": [0.5, 1.5]}, r"current\[1\] is 1.5: a probability must be between 0 and 1"),
        ({"current": [0.5]}, "current has 1 rows and reward 1200"),
        ({"current": [0.0, 0.0]}, "the current policy gives no weight to any row"),
        ({"cost": [0.0, -1.0]}, r"cost\[1\] is -1.0: a cost must be 0 or more"),
        ({"segment": [0]}, "segment has 1 rows and reward 1200"),
        ({"n_replicates": 99}, "n_replicates must be at least 100, got 99"),
        ({"looks": 0}, "looks must be at least 1, got 0"),
    ],
)
def test_arguments_that_cannot_be_used_are_refused(arguments, message):
    columns, _ = shop(users=300)
    tiled = {k: np.tile(x, 600) if np.ndim(x) and len(x) > 1 else x for k, x in arguments.items()}
    with pytest.raises(ValueError, match=message):
        judged(columns, **tiled)


@pytest.mark.parametrize("name", ["current", "cost", "segment"])
def test_an_argument_with_the_rows_of_the_log_in_another_order_is_refused(name):
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame(shop(users=300)[0])
    of = {"current": frame.propensity, "cost": 0.1 * frame.action, "segment": frame.action % 2}
    judged(frame, **{name: of[name]})
    with pytest.raises(ValueError, match=f"^{name} and reward have the same index labels"):
        judged(frame, **{name: of[name][::-1]})


@pytest.mark.parametrize("minutes", [60, "impressions"])
@pytest.mark.parametrize("nothing", [None, float("nan"), "NA"])
@pytest.mark.parametrize("name", ["impression", "action"])
def test_a_missing_label_stops_the_comparison(minutes, nothing, name):
    if nothing == "NA":
        nothing = pytest.importorskip("pandas").NA
    columns, _ = shop(users=300)
    labels = np.array([f"u{i}" for i in columns[name]], dtype=object)
    labels[[7, 30, 31]] = nothing
    message = f"`{name}` is missing in 3 of the 1,200 rows of the log, first in row 7. Give "
    with pytest.raises(ValueError, match=message) as error:
        judged(columns | {name: labels}, minutes)
    # one label for all lost actions would hide copies among them
    assert ("One label" in str(error.value)) == (name == "action")
    assert "unknown" not in str(error.value)


def test_an_on_policy_log_is_refused():
    with pytest.raises(ValueError, match="the log needs propensity and target"):
        compare_policies(Log(reward=[1, 0], time=[0, 1]), minutes=10)
