# ope-checks

[![CI](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml?query=branch%3Amain)

`ope_checks` tells you how far to trust an off-policy estimate on your own log. Such an estimate says from the log of one policy, for example a recommender, what another would have earned. The package puts a 95% interval around it and tests how often such intervals hold the true value on a log like yours. It is for anyone who logs each action with its probability and its reward.

Such intervals can be too narrow. On the logs of a fashion site, with simulated clicks, 95% intervals that treat rows as independent held the true value only [85% to 87% of the time](#the-studies).

Try it on a synthetic log of 3,000 users who come back over a week:

```
pip install ope-checks
curl -O "https://raw.githubusercontent.com/sHyanorn/ope-checks/main/docs/example.py"
python example.py
```

```
impressions 0.961 (0.9471306895804986, 0.9713410390958196) adequate
10 0.915 (0.8960871089966438, 0.9307366814603455) unresolved
60 0.911 (0.8917426484378812, 0.9271117560869926) unresolved
...
IPS 0.04184, 95% interval 0.03910 to 0.04468
mean weight 1.004, expected within 0.977 to 1.021
```

Act on the first line: intervals that resample whole users held the true value in 96% of 1,000 simulated data sets, so you can report the one on the `IPS` line. Those that resample blocks of 10 or 60 minutes held it in about 91%. `unresolved` means that 1,000 data sets are too few to say whether they reach 92.5%, the least that `adequate` allows.

To ask whether a new policy beats the current one, use [push-lab-ope](https://github.com/sHyanorn/push-lab). It looks at the difference between two policies, and this package at the interval of one.

## Check your own log

`coverage_check` says which interval to trust, and `block_interval` computes it. `Log` takes one row per logged action. You need ope-checks 0.6.0 and Python 3.10, or later, with pandas and pyarrow:

```python
import pandas as pd
from ope_checks import Log, block_interval, coverage_check

df = pd.read_parquet("bandit_log.parquet")
log = Log(
    reward=df.click,
    time=df.timestamp,  # datetime64, or seconds as numbers
    propensity=df.pscore,  # of the policy that made the log
    target=df.new_policy_prob,  # of the policy to evaluate
    action=df.item_id,
    impression=df.user_id,  # or df.request_id: see below
)
check = coverage_check(log, units=("impressions", 10, 60), seed=7)
for unit, c in check.items():
    print(unit, round(c.coverage, 3), c.wilson, c.label)
print(*check.calibration["notes"], sep="\n")  # read first: whether a column looks wrong

ci = block_interval(log, minutes="impressions", seed=7)  # a unit that reads adequate
print(f"IPS {ci.estimate:.5f}, 95% interval {ci.low:.5f} to {ci.high:.5f}")
print(f"{ci.blocks:,} users, effective sample size {ci.ess:,.0f} of {len(log):,} rows")
low, high = ci.mean_weight_range
print(f"mean weight {ci.mean_weight:.3f}, {low:.3f} to {high:.3f} if the probabilities are right")
```

The mean weight should be about 1. Outside the printed range `block_interval` warns and says which columns to check. On a short log the range is wide, and a mean inside it can still be wrong.

The estimate is the mean reward weighted by `target / propensity`, known as IPS. `estimator="snips"` gives SNIPS. [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md) explains every argument and the model behind the check.

## Which id to pass as `impression`

When in doubt, pass the user's id and resample users with `minutes="impressions"`. The id says which rewards depend on each other:

- Within one request: the request's id.
- Within one visit of a user: the visit's id.
- Over all rounds of a user, however far apart: the user's id.

Without the user's id the check cannot see that a user's visits depend on each other, and its labels are too good. On synthetic weeks of returning users, intervals of rows and of blocks of 10 and 60 minutes held the true value in 0.855 to 0.863 of the weeks. The check sees this only with the id: it read 0.829 to 0.879 with it and 0.925 to 0.952 without ([more on users](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#users-who-come-back)).

## How to read a label

Report an interval only if its unit reads adequate. For each unit the check prints the share of simulated intervals that hold the true value, the range that chance leaves for this share (its 95% Wilson interval), and a label:

- adequate: the range lies within 0.925 to 0.975. Pass this unit to `block_interval`, as `minutes=10` or `minutes="impressions"`.
- under-covers: the range lies below. The intervals hold the true value too rarely; choose another unit.
- over-covers: the range lies above. The intervals are wider than they need to be.
- unresolved: the range crosses an edge. Run the check with more data sets than the default of 1,000. Some units stay unresolved with any number.

A label takes the probabilities and the rewards of the log as right. It says nothing about a wrong propensity column, a wrong target or rewards that are not in yet ([what the check cannot see](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#what-the-check-cannot-see)).

In your own CI, keep the default of 1,000 data sets and assert `label != "under-covers"`. This catches intervals that cover 90% in 81% of runs.

`intervals={"mine": f}` checks an interval of your own beside these units.

## Revenue, minutes and other amounts

`block_interval` takes any reward. `coverage_check` takes 0 or 1 alone: one log cannot say how large the amounts are that it has not seen. For amounts, print on how many equal rewards the estimate rests:

```python
revenue = Log(
    reward=df.revenue,
    time=df.timestamp,
    propensity=df.pscore,
    target=df.new_policy_prob,
    action=df.item_id,
    impression=df.user_id,
)
money = block_interval(revenue, minutes="impressions", seed=7)
print(*money.notes, sep="\n")  # read first: whether a column or the orders look wrong
print(f"IPS {money.estimate:.4f}, 95% interval {money.low:.4f} to {money.high:.4f}, ", end="")
print(f"on about {money.equal_rewards:,.0f} equal rewards")
```

A note says one of two things, and `block_interval` warns of it too:

- The mean weight lies further from 1 than right probabilities allow. Check the propensity column first: at half its true value it doubles the IPS estimate and both ends.
- The log holds copies of its orders, as after a join with a table of order lines. If each copy repeats the order's total, the estimate is too high: keep one. If each holds its own line's amount, sum them into one row.

If it prints a handful of equal rewards, a few large orders or one user decide the estimate, and the interval can miss too often. At 4 to 6, it held the true value on 64% to 90% of simulated logs ([rewards.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/rewards.txt)). Then ask a question the log can answer:

- Did the row bring a purchase? Pass `reward=df.revenue != 0` to both functions.
- What do amounts bring up to a fixed level? Choose the level before you see the log, and cut them there. In trials the mean was then 9% to 22% lower, and the intervals held on 92% to 95% of logs of 20,000 rows, but on only 78% to 87% of those of 2,000 ([amounts_trial.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/amounts_trial.txt)).

A large number is no proof either: it knows only the amounts in the log.

## What it costs

On a million rows the check takes 23 seconds to 12 minutes, or an hour if you add `"rows"`. Times for 1,000 data sets on a shared machine of 4 CPUs, with 6.4% of the rows rewarded ([timing-1m.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/timing-1m.txt)):

| Rows | `units` | Time |
|---|---|---|
| 60,000 of 3,000 users | `("impressions", 10, 60)` | 14 seconds |
| 1,000,000 of 50,000 users | `("impressions", 10, 60)` | about 6 minutes, 1 GB of memory |
| 1,000,000 of 333,334 requests | `("impressions", 10, 60)` | about 12 minutes, 2 GB of memory |
| 1,000,000 | `(10, 60)` | 23 seconds |
| 1,000,000 | `("rows", 10, 60)` | about an hour |

The time also grows with the number of blocks, empty ones included, and so with the span of the log: the 60,000 rows above lie in one week, and spread over eight weeks they take 26 seconds. The check prints nothing meanwhile.

The interval over the 50,000 users takes 24 seconds.

## Limits

- **Drift.** The check cannot see a click rate that drifts over hours. There it read 0.932 to 0.948 for blocks whose intervals held the true value in 0.705 to 0.785 of cases.
- **Few heavy weights.** Where the effective sample size `ess` is below 10% of the rows, do not trust "adequate" or "over-covers": the log may miss the heaviest weights. A note says so.
- **Few blocks.** `block_interval` needs rows in at least 12 blocks. From 12 to 48 blocks its intervals still cover 0.910 to 0.942, and less where rewards are rare.
- **Few users.** With 12 or 30 users the reading of `"impressions"` can lie far from the real coverage.
- **The studies** rest on one week of one site's logs. Their technical reports are not peer-reviewed.

[docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#limits) has the full list for the package, and each study's README its own.

## The studies

The package grew from four studies of the [Open Bandit Dataset](https://research.zozo.com/data.html), a week of a fashion site's logs under a random policy and under Bernoulli Thompson sampling (BTS). An estimate of BTS from the random log can be checked there against the click rate BTS really had. The rules of each study were committed before its results.

| Study | Question | Result |
|---|---|---|
| [`obd`](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md) ([rules](https://github.com/sHyanorn/ope-checks/blob/main/obd/PREREGISTRATION.md), [report](https://github.com/sHyanorn/ope-checks/blob/main/obd/report.pdf)) | How much of the benchmark's gap comes from the target it evaluates? | On the two campaigns tested no gap was left to explain: IPS over the real click rate is 0.974 (0.915 to 1.036). The published target is not the policy that ran. |
| [`obd_rescore`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/README.md) ([rules](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/PREREGISTRATION.md), [report](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/report.pdf)) | Do two published comparisons of estimators hold? | No. With each target probability on its own item and position, MIPS (w/ SLOPE) is closer than IPS in 91 of 500 runs; about 80% was published. "BLUE remains unbiased" is contradicted at the full size of the data. |
| [`obd_rescore2`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/README.md) ([rules](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/PREREGISTRATION.md)) | Do two later papers with the same target hold? | One does: learned MIPS stays closer than IPS in most runs. The other flips: CHIPS, published as ahead of MIPS (w/ SLOPE), is closer than IPS in 61 of 500 runs, and MIPS in 88. |
| [`obd_coverage`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/README.md) ([rules](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/PREREGISTRATION.md)) | Do intervals that resample rows cover 95%? | No. Under the dependence that the logs imply, rows cover 0.866 and 0.846 on two campaigns, and blocks of ten minutes 0.951 on both. Its rules were set with the results of `obd` known. |

To rerun them, use a checkout, Python 3.12 or later and `pip install -e ".[study]"`. The commands are in each README and, for `obd`, in [docs/obd-results.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md#reproduce).

Why the package works as it does is in the [decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md). MIT licence.
