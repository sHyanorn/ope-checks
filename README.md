# ope-checks

[![CI](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml?query=branch%3Amain)

`ope_checks` tells you from the log of the policy you run whether a new one would earn more, by how much, and how far to trust that, before anyone sees it. It is for whoever picks an action for each user, at least partly at random, and logs its probability and what came of it, such as a shop or a news site.

Try it on a synthetic shop of 3,000 users. It computes for up to a minute and then prints:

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

You need ope-checks 0.7.0, Python 3.10 or later, and here pandas with pyarrow. Write a row for each action, and for each user who got nothing, since doing nothing is an action too. Take all columns from one data frame: they are read by position.

| Column | What it holds |
|---|---|
| `reward` | what came of the row: 1 for a click, an amount, or 0. Who got no mail can buy too: count purchases the same way in every row, and not by the mail's link |
| `time` | when, as a datetime or in seconds |
| `propensity` | the probability with which your policy took this row's action then. In a row without a mail it is that of sending none |
| `target` | the probability with which the new policy would take this row's action. Use only what was known before the action. If it does not pick at random and `new_item` is its choice for the row: `(df.item_id == df.new_item).astype(float)` |
| `action` | which action |
| `impression` | the user's id. Give each visitor without an account one of their own |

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

# whole users, then blocks of an hour: leave out 60 if you send at a few times only, as on Mondays
for minutes in ("impressions", 60):
    result = compare_policies(log, minutes=minutes, seed=7)
    print(minutes, result.verdict, result.reason, sep="\n")
    d = result.ips
    print(f"difference {d.difference:+.5f}, interval {d.low:+.5f} to {d.high:+.5f}")
```

The first lines show for each action the share of the rows in which it could be taken, about 1 if always. Well above 1 its `propensity` is too low, or rows with other actions are missing. Well below 1 it is too high, or the action is open to some users only: then look within each group. If your policy goes by groups of users, or changed during the log, look within each group or period: over all rows a wrong column can show 1 too, and it gave a wrong verdict on 200 of 200 logs. Keep the rows without a reward: with half of them gone the new policy seemed to earn 1.8 times what it does.

For amounts, first cap the [large orders](#what-can-still-be-wrong), and give the check `reward=df.amount > 0`: it takes only 0 and 1. It notes last days without orders, but no week that is in the log twice or lacks some of its orders: count rows and orders by day.

Make the new policy from half of the users, and compare on the other half ([how](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#make-the-new-policy-from-other-users)). Where all actions earned the same, a policy with the most clicked one for each of ten groups got `target_better` on 999 of 1,000 logs that it was made from, and `reason` cannot see it. By halves a direction came on up to 36.

Act on a direction only if users and hours both give it, and quote the wider interval: equal policies got a direction on 3% to 9% of the logs by users alone and 2% to 4% by both. If you send at few times only, such as every Monday, it holds for those mailings alone: to decide on later ones, send to a part of the users on each of 56 days, and compare by users and by days (`minutes=1440`).

Decide before you start how often you will look at most, and pass it to `compare_policies` each time: `looks=5`. The log can grow between looks, and you can stop at the first direction. More looks void it. Each policy that you had before the log counts too: three read twice are `looks=6`. Cap amounts first: `looks` makes up for neither large orders nor a policy made from the log.

## The verdict

| `verdict` | It means | What to do |
|---|---|---|
| `target_better`, `target_worse` | the difference lies on one side of 0, and the log holds enough to say so | see [what can still be wrong](#what-can-still-be-wrong) |
| `cannot_tell` | the log leaves it open. The policies need not be equal | `reason` says what is missing, mostly more log |
| `unreadable` | something looks wrong in the log, and no number can be trusted | `reason` says what looks wrong |

Five more arguments of `compare_policies`:

- `looks`: how often you will ask at most.
- `segment`: the group of each row, where your policy used other probabilities for other users, or changed during the log.
- `current`: the probability of each row's action by the policy that you run now. Give it if that policy changed during the log, or if the log is a test on some of the users: without it the new one is compared with the average of what made the log. Work it out for the rows before the change too: `df.pscore` is not it.
- `cost`: what each row's action cost, known when you took it, in the unit of `reward`. `reward` must not hold it already.
- `start`: where your policy drew an action once an hour or a day and kept it, resample blocks that long and start them at a draw.

## What the check says

It counts how often the intervals of each unit hold the true value, and does not see what hours do.

- adequate: in 92.5% to 97.5%. Pass this unit to `block_interval`.
- under-covers: too rarely. If all units read so, a note says whether the rewards are too few. Then log longer.
- over-covers: too often.
- unresolved: 1,000 logs are too few to say. Give the check `n_data_sets=4_000`.

## What can still be wrong

- **Large orders.** Fix a cap before the log, at the 95th percentile of earlier orders, or lower if that is a bulk order. Cut at it once 50 orders lie in rows with a low `propensity` whose action the new policy prefers; until then, log more. The verdict is then on income up to the cap, so count whose orders reach it: at 9% of that action's against 5% of others, a policy that earned as much in all got `target_worse` on 149 of 200 logs of 200,000 users. Below 150 of that action's orders, equal shares prove nothing. Uncapped, equal policies got a direction on up to 24% of logs in three shops with a few bulk orders, and others can be worse. Capped: 4% to 6% in all eight.
- **Rows that a join repeated.** `reason` names them only with ids and times to the minute: count the rows before and after each join.
- **A direction that comes late.** If your policy seldom takes an action that the new one prefers, the verdict is `cannot_tell` while rewards or complaints that the log lacks could turn it. Take it more often, or log more users. Compare clicks and orders in two calls: where the one for orders cannot tell, more clicks decide nothing. A kind that the log does not hold is not looked for: if refunds can come, see that it holds some as large as they can be.
- **Rewards that are not in yet.** A new policy that earned as much after two days as the other after six hours was `target_worse` on 500 of 500 logs. Wait until all are in, or drop the last days.

## Going further

- [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md) explains every argument, limit and figure.
- Coming from push-lab-ope? [Its columns and fields here](https://github.com/sHyanorn/ope-checks/blob/main/docs/from-push-lab-ope.md).
- [Four studies](https://github.com/sHyanorn/ope-checks/blob/main/docs/studies.md) on open data.
- The [decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md) has the reasons.

MIT licence.
