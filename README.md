# ope-checks

[![CI](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml?query=branch%3Amain)

Off-policy evaluation estimates, from the logs of one policy, what another would have earned, such as a new recommender. `ope_checks` puts an interval around that estimate and checks whether the interval can be trusted on your log. It is for anyone who logs actions with their probabilities and rewards.

- `block_interval` gives the IPS or SNIPS estimate with a 95% interval that resamples blocks of time, or whole users.
- `coverage_check` keeps the rows of your log, draws rewards for them whose true value is known, and counts how often such intervals hold it.

This package looks at the interval of one policy, [push-lab-ope](https://github.com/sHyanorn/push-lab) at the difference between two on the same rows. Use that one to ask whether the new policy is better than the current one; its columns `target_prob` and `cluster` are `target` and `impression` here. The two can part on one log: in a trial, a log whose `target_prob` was 5% too low could not be trusted here and passed there.

The repository also holds the [studies](#the-studies) of the Open Bandit Dataset from which the package grew.

## Example

```
pip install ope-checks
```

This installs the newest [release](https://github.com/sHyanorn/ope-checks/releases). The package needs Python 3.10 or later and numpy; the examples below need version 0.6.0 or later, pandas and pyarrow.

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

[docs/example.py](https://github.com/sHyanorn/ope-checks/blob/main/docs/example.py) runs both functions on a synthetic log.

The mean weight should be about 1. Where it is not, look at the columns first, also when it lies inside a wide range.

### Revenue, minutes and other amounts

`block_interval` takes any reward. `coverage_check` takes 0 or 1 alone: one log cannot say how large the amounts are that it has not seen. For amounts, print on how many equal rewards the estimate rests:

```python
revenue = Log(
    reward=df.revenue,
    time=df.timestamp,
    propensity=df.pscore,
    target=df.new_policy_prob,
    impression=df.user_id,
)
money = block_interval(revenue, minutes="impressions", seed=7)
print(f"IPS {money.estimate:.4f}, 95% interval {money.low:.4f} to {money.high:.4f}, ", end="")
print(f"on about {money.equal_rewards:,.0f} equal rewards")
```

A handful means that a few large orders, or one user, decide the estimate, and that the interval can miss more often than it says. In logs with about 40 purchases of varied amounts the number was 4 to 6, and the intervals held the true value on 64% to 90% of them ([rewards.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/rewards.txt)). Then ask a question the log can answer:

- Did the row bring a purchase? Pass `reward=df.revenue != 0` to both functions.
- What do amounts bring up to a level fixed before the log? Cut them there. Cut at the 99th percentile, the mean was 9% to 22% lower in trials. With 20,000 rows the intervals then held on 92% to 95% of the logs, against 81% to 90%; with 2,000 rows on only 78% to 87% ([amounts_trial.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/amounts_trial.txt)).

A large number is no proof either: it knows only the amounts in the log.

### Which id to pass as `impression`

The id says which rewards depend on each other.

- Within one request: the request's id.
- Within one visit of a user: the visit's id.
- Over all rounds of a user, however far apart: the user's id.

When in doubt, pass the user's id and resample users with `minutes="impressions"`. With request ids alone the check cannot see that a user's visits depend on each other.

The choice matters. On synthetic weeks of returning users, intervals of rows and of blocks of 10 and 60 minutes covered 0.855 to 0.863. Without the user's id the check read 0.925 to 0.952 for them; with it, 0.829 to 0.879 ([more on users](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#users-who-come-back)).

### How to read a label

Each unit gets a label from the share of its simulated 95% intervals that hold the true value, and from the 95% Wilson interval of that share. It takes the probabilities and the rewards of the log as right: "adequate" says nothing about a wrong propensity column, a wrong target or rewards that are not in yet ([what the check cannot see](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#what-the-check-cannot-see)).

- adequate: the Wilson interval lies within 0.925 to 0.975. Pass this unit to `block_interval`, as `minutes=10` or `minutes="impressions"`.
- under-covers: it lies below. The intervals hold the true value too rarely; choose another unit.
- over-covers: it lies above. The intervals are wider than they need to be.
- unresolved: it crosses an edge. Run the check with more data sets than the default of 1,000. Some units stay unresolved with any number.

At 1,000 data sets a unit whose intervals cover exactly 95% reads adequate in about 9 runs in 10; at 308, in about 1 in 10.

In your own CI, assert `label != "under-covers"`. At 1,000 data sets this catches intervals that cover 90% in 81% of runs, at 308 in 36%. Asserting `label == "adequate"` at 308 fails in 90% of runs for intervals that cover exactly 95%.

### What it costs

Times for 1,000 data sets on a shared machine of 4 CPUs, with 6.4% of the rows rewarded ([timing-1m.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/timing-1m.txt)). The users come back over a week, the requests lie in one day:

| Rows | `units` | Time |
|---|---|---|
| 60,000 of 3,000 users | `("impressions", 10, 60)` | 22 seconds |
| 1,000,000 of 50,000 users | `("impressions", 10, 60)` | about 6 minutes, 1 GB of memory |
| 1,000,000 of 333,334 requests | `("impressions", 10, 60)` | about 12 minutes, 2 GB of memory |
| 1,000,000 | `(10, 60)` | 23 seconds |
| 1,000,000 | `("rows", 10, 60)` | about an hour |

The interval over the 50,000 users takes 24 seconds. `intervals={"mine": f}` checks an interval of your own beside these units. Every argument, the model and the study's draws are in [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md); the reasons are in the [decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md).

## Limits

- **Drift.** The check draws dependence within impressions and within 10 minutes, and nothing longer. Under an hourly factor on the click rate it read 0.932 to 0.948 for blocks whose intervals covered 0.705 to 0.785.
- **Few heavy weights.** Where the effective sample size `ess` is below 10% of the rows, do not trust "adequate" or "over-covers": the log may miss the heaviest weights. A note says so. On logs with a median of 3.5%, blocks of 10 minutes covered 0.871 and read adequate on 7 of 14.
- **Few blocks.** `block_interval` needs rows in at least 12 blocks. From 12 to 48 blocks its intervals still cover 0.910 to 0.942, and less where rewards are rare.
- **Few users.** With 12 or 30 users the reading of `"impressions"` can lie far from the real coverage.
- **Rewards.** The check takes rewards of 0 or 1, and both functions take IPS and SNIPS alone. No number of `block_interval` sees large amounts that are not in the log.
- **The studies** rest on one week of one site's logs. Their labels describe resampling or simulation within that week. The technical reports are not peer-reviewed.

[docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#limits) has the full list for the package, and each study's README its own.

## The studies

The [Open Bandit Dataset](https://research.zozo.com/data.html) holds a week of a fashion site's logs under a random policy and under Bernoulli Thompson sampling (BTS), so an estimate of BTS from the random log can be checked against the click rate BTS really had. Each study has a registration, committed before its registered results.

| Study | Question | Result |
|---|---|---|
| [`obd`](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md) ([registration](https://github.com/sHyanorn/ope-checks/blob/main/obd/PREREGISTRATION.md), [report](https://github.com/sHyanorn/ope-checks/blob/main/obd/report.pdf)) | How much of the benchmark's gap comes from the target it evaluates? | The published target is not the policy that ran. On the two confirmatory campaigns no gap was left to explain: IPS over the real click rate is 0.974 (0.915 to 1.036). |
| [`obd_rescore`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/README.md) ([registration](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/PREREGISTRATION.md), [report](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/report.pdf)) | Do two published comparisons of estimators hold? | With each target probability on its own item and position, MIPS (w/ SLOPE) is closer than IPS in 91 of 500 runs of the registered comparison; about 80% was published. "BLUE remains unbiased" is contradicted at the full size of the data. |
| [`obd_rescore2`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/README.md) ([registration](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/PREREGISTRATION.md)) | Do two later papers with the same target hold? | The result of CHIPS flips. Learned MIPS stays closer than IPS in most runs. |
| [`obd_coverage`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/README.md) ([registration](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/PREREGISTRATION.md)) | Do intervals that resample rows cover 95%? | Under the dependence that the logs imply, rows cover 0.866 and 0.846 on two campaigns, and blocks of ten minutes 0.951 on both. Registered with the results of `obd` known. |

The studies run from a checkout with `pip install -e ".[study]"` on Python 3.12 or later. Their commands are in each README and, for `obd`, in [docs/obd-results.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md#reproduce).

MIT licence.
