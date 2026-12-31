# ope-checks

[![CI](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml?query=branch%3Amain)

`ope_checks` tells you from the log of the policy you run whether a new one would earn more, by how much, and how far to trust that, before anyone sees it. It is for whoever picks an action for each user, at least partly at random, and logs its probability and what came of it, such as a shop or a news site.

Try it on a synthetic shop of 3,000 users:

```
pip install ope-checks
curl -O "https://raw.githubusercontent.com/sHyanorn/ope-checks/main/docs/example.py"
python example.py
```

```
target_better: the 95% intervals of the difference by IPS and by SNIPS both lie above 0
0.0377 clicks a row now, 0.0415 with the new policy
difference +0.0037, 95% interval +0.0032 to +0.0042
impressions 0.945 adequate
10 0.88 under-covers
60 0.879 under-covers
...
```

- **Is the new policy better?** Yes, says the first line. IPS and SNIPS are two ways to weigh the rows by how much likelier the new policy takes their action.
- **By how much?** By 0.0037 clicks a row, about a tenth. Times your rows a week, that is the weekly gain.
- **How far to trust it?** In 1,000 simulated logs like this one, 95% intervals held the true value in 94.5% by whole users and in 88% by blocks of 10 or 60 minutes.

## Your own log

You need ope-checks 0.7.0, Python 3.10 or later, and here pandas with pyarrow. Write one row per action, and take all columns from one data frame, since they are read by position.

| Column | What it holds |
|---|---|
| `reward` | what the action brought: 1 for a click, an amount, or 0 |
| `time` | when, as a datetime or in seconds |
| `propensity` | the probability with which your policy took this action then |
| `target` | the probability with which the new policy would take it: 1 or 0 if it does not pick at random |
| `action` | which action |
| `impression` | the user's id, so that a user's rows are taken together. Give each visitor without an account one of their own |

```python
import pandas as pd
from ope_checks import Log, compare_policies, coverage_check

df = pd.read_parquet("log.parquet")
print((1 / df.pscore).groupby(df.item_id).sum() / len(df))
log = Log(
    reward=df.click,
    time=df.timestamp,
    propensity=df.pscore,
    target=df.new_policy_prob,
    action=df.item_id,
    impression=df.user_id,
)

check = coverage_check(log, units=("impressions", 10, 60), seed=7)
for unit, c in check.items():
    print(unit, round(c.coverage, 3), c.label)
print(*check.calibration["notes"], sep="\n")

for minutes in ("impressions", 60):  # whole users, then blocks of an hour
    result = compare_policies(log, minutes=minutes, seed=7)
    print(minutes, result.verdict, result.reason, sep="\n")
    d = result.ips
    print(f"difference {d.difference:+.5f}, interval {d.low:+.5f} to {d.high:+.5f}")
```

The first lines show for each action the share of the rows in which it could be taken, about 1 if always. Well above 1 its `propensity` is too low. If your policy goes by groups of users, look within each group: over all rows a wrong column can show 1 too. Keep the rows without a reward: with half of them gone the new policy seemed to earn 1.8 times what it does.

For amounts, give the check `reward=df.amount > 0`: it takes only 0 and 1, and notes where the last days hold no orders.

Act on a direction only if users and hours both give it, and quote the wider interval. Rows of one user depend on each other, and so may rows of one hour: equal policies got a direction on 3% to 9% of the logs by users alone and 2% to 4% by both. If you send at a few times only, such as every Monday, it holds for those mailings alone: to decide on later ones, send to a part of the users on each of 56 days, and compare by users and by days (`minutes=1440`).

Decide before you start how often you will look at most, and pass it each time, as in `looks=5`. The log can grow between looks, and you can stop at the first direction. Each new policy that you compare counts as a look. More looks than that void it.

## The verdict

| `verdict` | It means | What to do |
|---|---|---|
| `target_better`, `target_worse` | the difference lies on one side of 0, and the log holds enough to say so | see [what can still be wrong](#what-can-still-be-wrong) |
| `cannot_tell` | the log leaves it open. The policies need not be equal | `reason` says what is missing, mostly more log |
| `unreadable` | something looks wrong in the log, and no number can be trusted | `reason` names the column to look at |

Four more arguments of `compare_policies`:

- `segment`: the group of each row, where your policy used other probabilities for other users, or changed during the log.
- `current`: the probability of each logged action by another policy, to compare with that one.
- `cost`: what the action of each row cost, known when you took it. `reward` must not hold it already.
- `start`: where your policy drew an action once an hour or a day and kept it, resample blocks that long and start them at a draw.

## What the check says

It counts how often the intervals of each unit hold the true value, and does not see what hours do.

- adequate: in 92.5% to 97.5%. Pass this unit to `block_interval`.
- under-covers: too rarely. If all units read so, a note says whether the rewards are too few. Then log longer.
- over-covers: too often.
- unresolved: 1,000 logs are too few to say. Give the check `n_data_sets=4_000`.

## What can still be wrong

[docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#compare_policies) names the simulated logs behind each figure.

- **Chance.** Equal policies got a direction on 1% to 5% of the logs in each of 24 kinds.
- **Large orders.** The log may lack the few large orders of a rarely taken action. Equal policies got a direction on 17% of the logs, mostly `target_worse`, in the worst shop tried: 20,000 users, orders in 10% of the rows, one in a hundred 30 times as large, and an action taken 2% of the time. A cap on each order, fixed before the log, can help or harm: on real orders wrong directions rose from 2.0% to 6.1% with 10,000 users, and fell from 8.5% to 5.5% with 50,000. The verdict is then on income up to the cap. A new policy with fewer and larger orders and the same earnings got one on up to 17%: look at the largest before you drop it.
- **A direction that comes late.** If your policy seldom takes an action that the new one prefers, the verdict is `cannot_tell` while rewards or complaints that the log lacks could turn it. Take that action more often in the system that you log, or log more users. Compare clicks and orders in two calls: where the one for orders cannot tell, more clicks decide nothing. A kind that the log does not hold is not looked for: if refunds can come, see that it holds some as large as they can be.
- **The actions' shares of the log as `propensity`**, while your policy went by the user's group, gave a wrong verdict on 200 of 200 logs, and `unreadable` on all with the group as `segment`.
- **An action your policy never took** for a tenth of the users, beside another taken one time in a hundred: wrong on 104 of 200 logs of 2,000 users.
- **Rewards that are not in yet.** Both policies earned the same, the new one after two days in place of six hours: at the log's end it was `target_worse` on 500 of 500 logs. Wait until all rewards are in, or drop the last days.

## Going further

- [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md) explains every argument and limit.
- Coming from push-lab-ope? [Its columns and fields here](https://github.com/sHyanorn/ope-checks/blob/main/docs/from-push-lab-ope.md).
- [Four studies](https://github.com/sHyanorn/ope-checks/blob/main/docs/studies.md) of the Open Bandit Dataset.
- The [decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md) has the reasons.

MIT licence.
