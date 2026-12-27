# ope-checks

[![CI](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml?query=branch%3Amain)

`ope_checks` tells you from the log of the policy you run whether a new one would earn more, by how much, and how far to trust that. You need not show the new policy to anyone. It is for whoever picks an action for each user, at least partly at random, and logs its probability and what came of it: a shop, a news site, a sender of messages.

Try it on a synthetic log of 3,000 users of a shop:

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

- **Is the new policy better?** Yes, says the first line.
- **By how much?** By 0.0037 clicks a row, about a tenth.
- **How far to trust it?** The last lines come from 1,000 simulated logs like this one. 95% intervals of what the new policy earns held the true value in 94.5% of them with whole users resampled, as here, and in 88% with blocks of 10 or 60 minutes.

## Your own log

You need ope-checks 0.7.0, Python 3.10 or later, and here pandas with pyarrow. Write one row per action, with the columns below. They are read by position, so take them all from one data frame.

| Column | What it holds |
|---|---|
| `reward` | what the action brought: 1 for a click, an amount, or 0 |
| `time` | when, as a datetime or in seconds |
| `propensity` | the probability with which your policy took this action then |
| `target` | the probability with which the new policy would take it: 1 or 0 if it does not pick at random |
| `action` | which action. Needed where you show several items at once, to find copied orders |
| `impression` | the user's id |

```python
import pandas as pd
from ope_checks import Log, compare_policies, coverage_check

df = pd.read_parquet("log.parquet")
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
    print(f"difference {d.difference:+.5f}, 95% interval {d.low:+.5f} to {d.high:+.5f}")
```

Act on a direction only if users and hours both give it, and quote the wider interval. For amounts skip the check, which takes rewards of 0 and 1 alone.

Decide before you start how long you log, and read the verdict once. Stopping at the first direction gives a wrong one more often.

## The verdict

| `verdict` | It means | What to do |
|---|---|---|
| `target_better`, `target_worse` | the difference lies on one side of 0, and the log holds enough to say so | see [what can still be wrong](#what-can-still-be-wrong) |
| `cannot_tell` | the log leaves it open. The policies need not be equal | `reason` says what is missing, mostly more log |
| `unreadable` | something looks wrong in the log, and no number can be trusted | `reason` names the column to look at |

`reason` asks what a careful reader would: is the mean weight of the new policy 1, as with right probabilities? Do at least 50 users and 20 rewards tell the two policies apart? Do a few large orders decide it? Is an order in the log twice?

Four arguments of `compare_policies` fit it to your case:

- `segment`: name the group of each row where your policy used other probabilities for other groups of users, or changed during the log. Probabilities that are right on average and wrong in a group show in no other way.
- `current`: to compare with another policy than the one that made the log, give its probability of each logged action.
- `cost`: what the action of each row cost, known when you took it. The numbers are then net of it.
- `start`: where your policy drew an action once an hour or a day and kept it, resample blocks that long and start them at a draw.

## Which unit to resample

Rows of one user depend on each other, and so may rows of one hour. Intervals that ignore it are too narrow, so compare by both. The check does not replace that: where an action works well in one hour and badly in the next it called users adequate on 20 of 20 logs of 10,000 users, and policies that earn the same got a direction on 9% by users alone and on 2% by both.

The check says for each unit how often its intervals hold the true value:

- adequate: in 92.5% to 97.5%, as they should. Pass this unit to `block_interval`.
- under-covers: too rarely. If all units read so, a note says whether the rewards are too few. Then log for longer.
- over-covers: too often, so they are wider than need be.
- unresolved: 1,000 logs are too few to say. Give the check `n_data_sets=4_000`.

Give each visitor without an account an id of their own in `impression`: one id on more than a fifth of the rows can hide a wrong probability, so the verdict is `cannot_tell`.

## What can still be wrong

The figures count simulated logs. [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#compare_policies) names the run behind each.

- **Chance.** Two policies that earn the same got a direction on 1% to 5% of the logs in each of 24 kinds, and on up to 6% with amounts and a rarely taken action.
- **A direction that comes late.** Rewards of seldom taken actions can be missing from the log. While they could turn the direction, the verdict is `cannot_tell`. Where every row had probabilities of its own, `target_worse` came with 10,000 users for a policy that earns half, and with 50,000 for one that earns 20% less. With `current`, `target_better` can wait too.
- **Probabilities that are wrong and look right.** Shares of the actions in the log, written as `propensity` while your policy went by the user's group, have a mean weight of 1. The verdict was wrong on 200 of 200 such logs, and `unreadable` on all with the group as `segment`. New probabilities 5% too low hide a difference: the right direction came on 7% of the logs in place of 42%.
- **An action your policy never took** for a tenth of the users, beside another that it takes one time in a hundred: wrong on 104 of 200 logs of 2,000 users.
- **A new policy that sells fewer and larger.** The log may lack its largest orders, and the verdict can call it worse. With 0.4 orders for one of the current policy and the same earnings it got a direction on up to 18% of the logs of 2,000 users. Look at its largest orders before you drop it.
- **Rewards that are not in yet.** Two actions earned the same, and the new policy's paid after two days in place of six hours: on the day the log ended the verdict was `target_worse` on 500 of 500 logs. Wait until all rewards are in, or drop the last days.
- **Numbers that are off though the direction is right.** With half of the rows without a click left out, the new policy seemed to earn 1.8 times what it does. [Four such faults](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#compare_policies) show in no reason.

## Going further

- [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md) explains every argument, `block_interval`, amounts and all limits.
- Coming from push-lab-ope? [Its columns and fields here](https://github.com/sHyanorn/ope-checks/blob/main/docs/from-push-lab-ope.md).
- [Four studies](https://github.com/sHyanorn/ope-checks/blob/main/docs/studies.md) of the Open Bandit Dataset came before the package.
- The [decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md) has the reasons.

MIT licence.
