# Coming from push-lab-ope

`compare_policies` gives the verdict of [push-lab-ope](https://github.com/sHyanorn/push-lab) 0.5.0. It takes arrays in place of a CSV file, and it needs the time of each row. This is your file, read with pandas:

```python
import pandas as pd
from ope_checks import Log, compare_policies

# with a column more than push-lab-ope read: `time`, when each action was taken
df = pd.read_csv("logs.csv", parse_dates=["time"])
log = Log(
    reward=df.reward,
    time=df.time,
    propensity=df.propensity,
    target=df.target_prob,
    impression=df.cluster,
)
result = compare_policies(log, minutes="impressions", current=df.current_prob)
print(result.verdict, result.reason, sep="\n")
```

Leave `current` out if the current policy made the log. If your file has the columns `segment` or `cost`, pass them to `compare_policies` too, as `segment=df.segment` and `cost=df.cost`.

| Column there | Here |
|---|---|
| none | `time` of `Log`. If you have no times, number the rows before you join them with any other table, pass that number as `time`, leave `parse_dates` out and compare by users. Numbers that are given after a join hide the rows that it wrote several times |
| `cluster` | `impression` of `Log`, with `minutes="impressions"` |
| `reward`, `propensity` | the same, of `Log` |
| `target_prob` | `target` of `Log` |
| `current_prob` | `current` of `compare_policies` |
| `cost`, `segment` | the same, of `compare_policies` |
| `q_logged`, `q_target`, `q_current` | none: DM and DR are left out |
| `propensity_target` | none: see below |

| Field there | Here |
|---|---|
| `verdict`, `reason` | the same. `reason` is there for every verdict and holds the text of `warning` |
| `warning`, `lacks` | in `reason` |
| `estimates.IPS`, `estimates.SNIPS` | `ips`, `snips` |
| their `value`, `current` | `target`, `current` |
| their `difference`: `value`, `ci_low`, `ci_high` | `difference`, `low`, `high` |
| `clusters` | `blocks` |
| the interval of `value`, `effective_size`, `mean_weight`, `warns_beyond` | `low`, `high`, `ess`, `mean_weight` and `mean_weight_range` of `block_interval` on the same log |
| `note`, `inconclusive`, `segments`, `cost_per_push`, `max_weight` | none |
| `--samples`, `--seed` | `n_replicates`, `seed` |

What differs in the verdict:

- **The mean weight** is judged by the range of this package. With right probabilities it calls fewer logs `unreadable`, and it finds a wrong column more often where some action is rare. A mean weight that got a `note` there can be `unreadable` here.
- **One id with more than a fifth of the rows** gives `cannot_tell`. In such a log a wrong probability column can stay unseen.
- **Rows that a join wrote several times** give `unreadable`, where the log holds the time and the user. Give `action` to `Log` too if you show several items at one time: without it the verdict is `cannot_tell` where rewarded rows may be copies, and with a reward on more than a fifth of the rows nothing is said. Copies also go unseen where times are so coarse, as with dates alone, that many other rows look alike too, and where each copy holds the amount of its own line ([D049](DECISIONS.md)). Count the rows before and after each join.
- **A log that is only short** gives `cannot_tell` in place of `unreadable`: fewer than 50 users in whom the policies differ, or an effective sample size below 50 without heavy weights.
- **Actions that the log shows rarely** can give `cannot_tell` where push-lab-ope gives a direction: their rewards may be missing from the log. Of 130,560 logs drawn as in its own runs 295 lost a direction by this, and 152 of these were wrong.
- **Rewards below the most common one**, such as costs and refunds, are counted apart from those above it, since a log can lack either. Of the same logs 252 gained a direction by this, 3 of them wrong, and 77 lost a right one. The counts by users and by size ([D034 to D036](DECISIONS.md)) took one from 12 more and gave one to 1. The count of orders of different sizes ([D037](DECISIONS.md)) took one from 128 more.
- **DR has no counterpart, and the resamples are others.** If your log had an outcome model, the verdict there went by DR too. The draws alone gave another verdict on 784 of 130,560 simulated logs, where another seed gives the same one.
- **`propensity_target`** has no counterpart. If you had it, know what it found alone: an action that a small group of users never got, in a log where another action comes in 1% of the rows. Compare the policies on each group alone if you know of such a case.

[DECISIONS.md](DECISIONS.md) has the reasons and the runs, D021 to D036.
