# Intervals for your own log

The package `ope_checks` holds the intervals that the studies of this repository use, for a log of your own, and a check of how often they cover. It needs Python 3.10 or later and numpy 2.0 or later. The wheel holds only `ope_checks`; the studies run from the checkout. Its functions and the classes they take and return carry type annotations, which type checkers such as mypy read from the installed package.

```
pip install ope-checks
```

This installs the newest [release](https://github.com/sHyanorn/ope-checks/releases); this page describes version 0.7.0.

`compare_policies` says whether a new policy beats the current one, `block_interval` gives the interval of one policy, and `coverage_check` says which interval to trust on the log. [`example.py`](example.py) runs the first and the last on a synthetic log of users who come back over a week. For those who come from push-lab-ope, [from-push-lab-ope.md](from-push-lab-ope.md) names its columns and fields here.

## A log

`Log(reward, time, propensity=None, target=None, action=None, impression=None)` holds one row per logged action, as arrays or columns of a data frame. Doing nothing is an action too: a user who got no mail has a row, with the probability of sending none and with what the user bought all the same. With a 0 in place of these purchases a mail that does nothing looks as if it brought them. Count purchases the same way in every row, and not by the mail's link, which misses what a user with a mail buys without it.

- Columns are read by position. Two pandas columns whose indexes hold the same labels in different orders stop the construction, as after sorting one of them alone. Take all columns from one data frame. Where a merge, `reset_index` or an array gave a column new labels, they do not name its rows: pass `.to_numpy()` if the rows match as they stand, and do not align by them. Only a column that was sorted on its own comes back into place with `.loc` ([D028](DECISIONS.md)). The arguments `current`, `cost` and `segment` of `compare_policies` are held against the log in the same way.
- `time` is datetime64, or seconds as numbers. Numbers above 1e11, and numbers that span more than ten years, look like milliseconds, microseconds or nanoseconds and stop the construction. Minutes are taken for seconds, and nothing says so: multiply them by 60. A pandas column or index with a time zone is taken in UTC, pyarrow timestamps included. Times as text stop the construction: turn them into datetime64 with `pandas.to_datetime`.
- `propensity` is the logging policy's probability of the logged action, in (0, 1]; `target` is the probability that the policy under evaluation gives it, in [0, 1]. A row's weight is `target / propensity`. Give both, or neither for an on-policy log, whose weights are 1. Both are probabilities of this row's action: where a row holds no mail, those of sending none.
- For a policy that does not pick at random `target` is 1 where the row holds the action that it would take, and 0 elsewhere: `(df.item_id == df.new_item).astype(float)`, with its choice for each row in `new_item`. Write doing nothing as a name in both columns, such as "none": a missing value does not equal another missing one, so these rows would get a `target` of 0. With "does the new policy send" in its place, and as many mails as before, the mean weight is 1 and no verdict shows the fault. One line does: `(df.new_policy_prob / df.pscore).groupby(df.new_item).mean()` is about 1 for each choice, and with the wrong column about 2 for the mail and 0 for none where half of the users got one ([D048](DECISIONS.md)).
- `target` may use only what was known before the action. A score that was made after the clicks knows some of them, and the policy then looks better than it is.
- `action` and `impression` are labels of one type each, such as strings or integers. `coverage_check` stops at labels that cannot be sorted against each other, such as None among strings, and at nan among objects, and names the first such row. Rows with the same `impression` were shown together. `coverage_check` needs `action`. `block_interval` uses both to find rewarded rows that are in the log more than once, and leaves labels out that it cannot sort. A note says so then, and `compare_policies` stops, since its rules on users and on copies need them ([D029](DECISIONS.md), [D030](DECISIONS.md)). It runs without the column, at a price: without `impression` blocks of time do not see what a user does over hours, and policies that earn the same get a direction more often ([below](#compare_policies)). Without `action` the verdict is "cannot_tell" where copies may hide among items shown at one time. One label in place of all lost actions hides them too. `compare_policies` finds it where the lost rows are many for their propensities ([D047](DECISIONS.md)), and otherwise nothing says so.

A value it cannot take stops the construction with a message that names the column and the first row, as in `propensity[12] is 0.0: a propensity must be above 0 and at most 1`.

## Make the new policy from other users

A policy that was made from a log looks better on that log than it is, since it shows what was lucky there. The log does not say where `target` comes from, so no `reason` can warn of it. Make the policy from some of the users, and judge it on the others:

```python
users = df.user_id.drop_duplicates()
makes = df.user_id.isin(users.sample(frac=0.5, random_state=7))
# make the new policy from df[makes] alone, and the log to compare from df[~makes]
```

The same goes for a model that is trained on the log. In the runs of the table all four actions earned the same, so that every direction was wrong. The new policy showed each group of users the action with the most clicks a row. `target_better` and `target_worse` came by users on so many of 1,000 logs ([picked.txt](picked.txt), [D043](DECISIONS.md)):

| Users in the log | Groups | Judged on the same log | With `looks=5` | Made from half of the users, judged on the others | With `looks=5` |
|---|---|---|---|---|---|
| 5,000 | 10 | 999 / 0 | 947 / 0 | 12 / 21 | 2 / 3 |
| 20,000 | 10 | 999 / 0 | 956 / 0 | 15 / 21 | 7 / 1 |
| 5,000 | 1 | 80 / 0 | 11 / 0 | 12 / 29 | 2 / 7 |
| 20,000 | 1 | 68 / 0 | 8 / 0 | 19 / 25 | 4 / 4 |

On the log that it was made from, the policy for ten groups seemed to earn 20.0% more in the median with 5,000 users and 9.9% with 20,000. More users make this smaller and the verdict no better. `looks` does not make up for it either, since four actions in ten groups are a million policies to pick from.

- A later period with the same users is enough where every row draws its action anew. A policy for ten groups was made from the first of two weeks and judged on the second, and got a wrong direction on 39 of 1,000 logs with 5,000 users and on 41 with 20,000. Where each user kept the first action, `target_better` came on 45 and 68, and `target_worse` on 7 and 6: those who like to click are in both weeks with the same action. Judge on other users there.
- Policies that were there before the log are another matter: each counts as a look. Of ten of them, the one that earned most in the log got `target_better` on 174 of 1,000 logs with 5,000 users and on 171 with 20,000, and with `looks=10` on 19 and 25. Its gain still looks larger than it is, by 8.0% and 4.0% in the median.

## `compare_policies`

`compare_policies(log, *, minutes, current=None, cost=None, segment=None, start=None, looks=1, n_replicates=10_000, seed=None)`

It estimates what the target and the current policy earn a row, each by IPS and by SNIPS, on the same resamples, and says whether the difference is one that the log can vouch for ([D021](DECISIONS.md)).

- `minutes`, `start`, `n_replicates` (at least 100) and `seed` are those of `block_interval`, and with the same ones both draw the same resamples.
- `current` is the current policy's probability of the logged action of each row, in [0, 1]. Without it the current policy is the one that made the log, whose weights are 1 and whose value is the mean reward. Give the policy that you run now if it changed during the log, or if the log is a test on some of the users. Without `current` the new policy is compared with the average of what made the log, and it can be better than that and worse than what you run. Work `current` out for the rows before the change too, as the probability with which the policy of now would take their action: `df.pscore` is that of the policy of then.
- `cost` is what the action of each row cost, 0 or more and known when it was taken. Every number is then of the reward less the cost, and the rewards are counted without it. Leave it out of `reward`: in there it counts as a small reward or loss of its own. A discount that is paid only with an order is known after it and belongs in `reward`.
- `segment` is a label for each row: the group by which the logging policy chose its probabilities, such as the user's group at that time, or the period if the policy changed during the log. It must be fixed before the action is drawn. The mean weights are then judged in each segment too.
- `looks` is how often at most you will ask this question, fixed before the first time, as when the log grows and you read it again. The interval of the difference is then one of 1 - 0.05 / `looks`, 99% with `looks=5`, so that the chances of a wrong direction at each look add up to those of one ([D038](DECISIONS.md)). Give the same number each time, and stop at the first direction. Several new policies that you compare with the current one count as well, if you had them before the log: three policies read twice are six looks. It does not make up for [large orders](#compare_policies) that the log lacks, so cap amounts first. A policy that was made from the log needs [other users](#make-the-new-policy-from-other-users), and no number of looks makes up for that. With more looks than you said this no longer holds. With many looks raise `n_replicates`, since the ends then rest on few resamples.

It returns `Comparison(verdict, reason, ips, snips, blocks, seed)`. `ips` and `snips` are each a `Difference(target, current, difference, low, high)`, whose last two are the ends of the interval of the difference, a 95% one without `looks`. SNIPS leaves out resamples without weight. `blocks` is the number of blocks or impressions that a replicate draws.

`verdict` is the first of these that holds, and `reason` says which, and what to do:

1. "unreadable", where something looks wrong in the log:
   - The mean weight of a policy lies outside the range that right probabilities keep it in, on the log or in a segment ([below](#block_interval), [D023](DECISIONS.md)).
   - The intervals of one policy by IPS and by SNIPS do not overlap, or those of the difference lie on opposite sides of 0 in a log that holds enough for a direction. A factor on a policy's probabilities moves IPS and leaves SNIPS as it is.
   - The effective sample size of a policy is below 50 and below a tenth of the rows, so that a few rows with heavy weights decide what it earns.
   - Rewarded rows are in the log more than once, as after a join with a table of order lines ([D017](DECISIONS.md)). Where more than a fifth of the rows are rewarded, copies have to be more than 50 times as frequent among these as rows alike are among the others, since chance pairs rewarded rows too ([D049](DECISIONS.md)). Times cut to the day hide the copies, and so does a number that was given to each row after the join. Without `action` they go unseen in such a log where several items are shown at one time. A part of the log that was loaded twice, with its rows without a reward, is not found. Nor is a last week that lacks most of its orders: only days without any bring a note of `coverage_check`. Count rows and orders by day.
   - The log shows an action more often than its propensities allow: 1 / `propensity`, summed over its rows and divided by the number of rows, lies further above 1 than chance explains. Its probabilities are then too low, as with the probability of sending in a row without a mail, or rows with other actions are missing, as those of users who got nothing. This is looked for where the log gives `action` and the mean weights are in their range ([D047](DECISIONS.md)). It found 1,600 of 1,600 logs without the rows of users who got nothing, or with the probability of sending in every row, of 3,000 and of 20,000 rows ([columns.txt](columns.txt)). It goes by the whole log, and so it does not see rows that are missing where each action is open to some users only. In a shop with three languages, each with a mail of its own at 50%, and without the rows of those who got none, each sum is about 0.67. Within the users of one language it is 2, so look there.
   - More than half of the rows with a `cost` have a reward of minus that cost, as it is or rounded to cents, so that it is most likely taken off twice ([D046](DECISIONS.md)). This shows only where most of these rows brought nothing.
2. "cannot_tell", where the log leaves it open:
   - The log gives no `action`, and some rewarded rows are either copies of others or items shown at the same time ([D030](DECISIONS.md)).
   - One id holds more than a fifth of the rows ([D024](DECISIONS.md)).
   - The log is short: the two policies differ in fewer than 50 users, or blocks of time, or the effective sample size of one is below 50 though no weights are heavy ([D032](DECISIONS.md)). A log of 36 hours holds 36 blocks of an hour. Compare it by users, or log for longer. With rows in fewer than 12 blocks the call stops with a `ValueError`, as the second round of the README's loop does on a log of 10 hours or of 8 mailings. The first round, by users, has given its verdict by then.
   - The log holds too little: fewer than 50 effective rows in which the policies differ, or fewer than 20 rewards there other than the most common one. The rows of an impression that share a draw count as one. A direction against the policy that fewer rows show, mostly the new one, also needs rewards that count by size as 20 equal ones, since a log lacks its largest rewards first. A direction for that policy needs as much of the rewards below the most common one, such as refunds. This holds for rewards that differ in size, and only where three times as many more of them could turn the direction ([D036](DECISIONS.md)). `reason` names the count that is furthest from enough, and how many times as many users, or how many times as long a log, would hold it, with a quarter to spare. More rows of the same users help less.
   - An interval of the difference holds 0.
   - Blocks of time are resampled, and with the rows of an impression taken together the difference can lie on either side of 0.
   - The log may hide what the policy that fewer rows show earns or loses. Against this policy a direction is in doubt where the rows whose action it prefers most brought few rewards above the most common one. For this policy it is in doubt where they brought few below it, such as complaints or refunds. The verdict stays open while as many more as they could have brought unseen would move an interval to 0 ([D031 and D033](DECISIONS.md)). It counts users, or blocks of time where the log has no `impression`: the rows of a user who keeps an action are one chance of a complaint ([D034](DECISIONS.md)). It does not count by time where the log has users. Rewards 5 times as large as the others are looked for apart as well, so that clicks do not hide that orders are lacking ([D035](DECISIONS.md)). A kind that the log does not hold at all has no size, and nothing is looked for. Take those actions more often in the system that you log, or log more users, or try the policy on some of the users.
3. "target_better" or "target_worse", where the intervals of the difference by IPS and by SNIPS both lie above 0, or both below.

What it still gets wrong, and how often. Where no other run is named, the counts are those of [compare.txt](compare.txt), with what D031 and D032 changed in [rule.txt](rule.txt), D033 in [losses.txt](losses.txt), D034 to D036 in [sizes.txt](sizes.txt), and D037 in [orders.txt](orders.txt), which holds the later runs of other scripts too:

- Chance. Policies that earn the same got a direction on 6 to 46 of 1,000 logs in each of 24 kinds of worlds ([pitfalls.txt](pitfalls.txt)). In 90 more, where one policy prefers an action that 5% to 50% of the users got with a probability of 1% to 10%, it was on up to 52 of 1,000 with clicks and on up to 26 with amounts ([unseen.txt](unseen.txt), [orders.txt](orders.txt)). In 36 with clicks and complaints, or purchases and refunds, in one log it was on up to 43 and on up to 42 ([orders.txt](orders.txt)). In 88 with a cost left in `reward`, clicks and orders in one log, or refunds of different sizes, it was on up to 80 of 2,000 ([orders.txt](orders.txt)).
- Several looks at a log that grows. It had 2,000 users at first and 4,000, 8,000, 16,000 and 32,000 later, and was read by users each time. Both policies earn the same. On so many of 1,000 logs a direction came at some look, or at the last one ([looks.txt](looks.txt)):

  | The world | Five looks, `looks=5` | Five looks without `looks` | The last look alone |
  |---|---|---|---|
  | Clicks | 32 | 114 | 30 |
  | Clicks, an action at 2% for 15% of the users | 23 | 96 | 37 |
  | Orders, sigma 1, actions that all got often | 48 | 153 | 52 |
  | Orders, sigma 1, an action at 2% for half | 58 | 150 | 80 |
  | Orders, sigma 1, an action at 5% for half | 61 | 191 | 83 |
  | Orders, sigma 1.5, an action at 2% for half | 23 | 51 | 35 |
  | The same, with a cap on each order | 56 | 121 | 63 |
  | Orders in 10% of the rows, 1 in 100 of them 30 times as large, an action at 2% | 173 | 291 | 125 |
  | The same, with a cap on each order, read from 50 orders of the action on | 27 | 83 | 44 |

  Wider intervals find a difference later. A new policy earned 20% less, and at each size it was called worse on so many of 500 logs with `looks=5` and without it:

  | The world | 2,000 users | 4,000 | 8,000 | 16,000 | 32,000 |
  |---|---|---|---|---|---|
  | Clicks | 221 of 334 | 407 of 465 | 493 of 499 | 500 of 500 | 500 of 500 |
  | Orders, sigma 1, actions that all got often | 49 of 88 | 85 of 172 | 173 of 293 | 315 of 412 | 469 of 492 |
  | Orders, sigma 1, an action at 2% for half | 4 of 7 | 10 of 22 | 40 of 79 | 68 of 129 | 133 of 222 |

  Four times as many users about halve an interval, says `reason`. From 2,000 to 8,000 users the one with `looks=5` went to 0.50 times its width in the median with clicks and to 0.52 to 0.68 times with orders. With orders and an action at 2% it was 1.24 times as wide or wider on one log in ten.
- Orders of different sizes. In 175 shops both policies earn the same: 2,000 to 50,000 users, orders in 1% or 5% of the rows, amounts with a sigma of 0.5 to 2 or prices of 5, 20 and 200, and an action that half of the users got at 1% to 10% and the new policy always takes ([orders.txt](orders.txt)). In the 135 where this action brings fewer than 30 orders in the mean, a direction came on up to 5.0% of the logs. "target_worse" alone came on up to 83 of 2,000, and on 163 before [D037](DECISIONS.md). From 30 orders on no count of hidden orders helps, and the interval itself is too short: a resample cannot draw the large orders that the log lacks. There a direction came on up to 133 of 2,000 logs, with 10,000 users, orders in 5%, a sigma of 1 and an action at 5%. More users did not end it. With orders in 5% and a sigma of 1.5, where one order in a hundred is above 10 times the mean, "target_worse" came on so many logs:

  | The action at | 10,000 users | 20,000 | 50,000 | 100,000 |
  |---|---|---|---|---|
  | 1% | 1 of 2,000 | 12 of 2,000 | 65 of 2,000 | not run |
  | 2% | 14 of 2,000 | 56 of 2,000 | 118 of 2,000 | 79 of 1,000 |

  The shop of 100,000 users was added when the others had been seen. With "target_better" it had a direction on 88 of 1,000 logs, the most of these.
- Large orders, and what a cap on them does. A log can lack the few large orders of a rarely taken action, and its interval does not show it, since no resample holds an order that the log lacks. So fix a cap before the log, at the 95th percentile of other, earlier orders. Count the orders in the rows with a low `propensity` whose action the new policy prefers, and cut all orders at the cap from 50 on ([D039, D044](DECISIONS.md)). Leave out the rows of users who get that action often: with them the 50 come too early. In eight shops where both policies earn the same a direction came by users on so many logs, with fewer of these orders and with more. The action had a probability of 2%, or of 1% in the shops with orders 50 times as large, and "for half" means that the other users got it often ([caps.txt](caps.txt)):

  | The shop | Fewer than 50 orders of the action | 50 or more |
  |---|---|---|
  | Orders in 10% of the rows, 1 in 100 of them 30 times as large | 6 of 1,166, capped 38 | 161 of 1,234, capped 53 |
  | Orders in 5%, 1 in 50 of them 20 times as large | 38 of 1,172, capped 41 | 144 of 1,228, capped 68 |
  | Orders in 5%, sigma 1, for half | 53 of 1,175, capped 61 | 63 of 825, capped 47 |
  | Orders in 5%, sigma 1.5, for half | 18 of 1,161, capped 51 | 48 of 839, capped 43 |
  | The orders of the wholesaler | 22 of 1,348, capped 72 | 51 of 1,052, capped 47 |
  | Orders in 10%, 1 in 200 of them 50 times as large | 2 of 775, capped 19 | 189 of 1,225, capped 57 |
  | Orders in 5%, 2 in 25 of them 20 times as large | 40 of 1,173, capped 72 | 63 of 1,227, capped 63 |
  | Orders in 5%, sigma 1, 1 in 200 of them 50 times as large, for half | 1 of 774, capped 30 | 7 of 426, capped 19 |

  From 50 on a cap did the most where a few orders are bulk orders and the action is rare for all users. In the seventh shop the 95th percentile lies among the bulk orders. The cap did not help there: 63 of 1,227 logs in all, with it and without, and from 50 to 100 orders 14 of 421 as they are and 20 with it. In the second shop the 99th lies among them, and with a cap at that one it was still 104 of 1,228. So put the cap below the bulk orders. In the last shop it left more wrong directions, though on fewer than 5 in 100 logs. In the three shops without bulk orders it changed little between 50 and 200 orders: 144 of 2,408 logs as they are and 132 with it. With fewer than 50 orders it made them more in every shop, but not in every group: in the second shop it was 32 of 427 logs as they are and 16 with it between 25 and 50. So below 50 neither way is safe: log more first.

  A cap changes the question. The verdict is on income up to it, and what larger orders bring above it is left out. In a shop with orders in 10% of the rows and a sigma of 1.5 a new policy brought two thirds as many orders, each one and a half times as large, and earned the same. Of its orders 8.6% reached the cap, of the others 5.1%, and up to the cap it earned 0.887 times as much. So it was called worse, the more often the longer the log was. The counts are of `target_better` and `target_worse`:

  | Users | As the orders are | With the cap |
  |---|---|---|
  | 5,000 | 1 / 5 of 400 | 0 / 27 of 400 |
  | 10,000 | 1 / 9 of 400 | 2 / 42 of 400 |
  | 20,000 | 3 / 27 of 400 | 2 / 61 of 400 |
  | 50,000 | 3 / 27 of 400 | 0 / 91 of 400 |
  | 200,000 | 2 / 11 of 200 | 0 / 149 of 200 |

  So count first how many orders reach the cap, among those of that action and among the others. Where the shares differ, the verdict does not hold for all income. With 50 to 150 of that action's orders, equal shares prove nothing, since chance moves them too much. Say what the cap was, and look at the orders above it by themselves.

  A cap brings more right directions as well. On the orders of the wholesaler, each cut at the 99th percentile of earlier ones, with a new policy that always takes an action at 2%, users and hours both gave a direction on so many logs ([retail.txt](retail.txt)):

  | Users | Both earn the same | Called worse, and it earns 20% less | Called worse, and it earns half |
  |---|---|---|---|
  | 2,000 | 3 of 400, capped 13 | 10 of 400, capped 38 | 19 of 400, capped 77 |
  | 10,000 | 20 of 1,000, capped 61 | 25 of 400, capped 77 | 73 of 400, capped 247 |
  | 50,000 | 34 of 400, capped 22 | not run | not run |

  In five simulated shops, by users alone, a cap took a few wrong directions away, most in the largest ([orders.txt](orders.txt)). All have orders in 5% of the rows:

  | Users, sigma, the action at | A direction, though both earn the same | Called worse, and it earns half |
  |---|---|---|
  | 10,000, 1, 5% | 46 of 1,000, capped 47 | 471 of 500, capped 490 |
  | 20,000, 1, 2% | 66 of 1,000, capped 62 | 447 of 500, capped 473 |
  | 20,000, 1.5, 10% | 59 of 1,000, capped 48 | 383 of 500, capped 499 |
  | 50,000, 1.5, 2% | 74 of 1,000, capped 64 | 375 of 500, capped 488 |
  | 100,000, 1.5, 2% | 88 of 1,000, capped 62 | 439 of 500, capped 500 |

  Three of the shops with bulk orders were read at one size too. Each order was cut at the 99th or the 95th percentile of 1,000 earlier ones ([caps.txt](caps.txt)):

  | Orders in the rows, and their sizes | Users | A direction, though both earn the same | Called worse, and it earns half |
  |---|---|---|---|
  | 10%, 1 in 100 of them 30 times as large | 20,000 | 348 of 2,000, capped 108 or 77 | 296 of 500, capped 488 or 500 |
  | 5%, 1 in 50 of them 20 times as large | 20,000 | 292 of 2,000, capped 248 or 101 | 264 of 500, capped 347 or 500 |
  | 10%, 1 in 200 of them 50 times as large | 40,000 | 239 of 1,000, capped 40 or 36 | 332 of 500, capped 499 or 500 |

  The third was tried after the first two and is worse than both. Other shops can be worse still, so none of these is a bound. A policy with twice the orders was called better on all logs of the five simulated shops of the table before, capped or not.
- What the rule on orders of different sizes holds back. A new policy earned less by an action at 2% for half of the users, with orders in 5% of the rows and a sigma of 1. It was called worse on so many of 1,000 logs, with the rule and without it ([orders.txt](orders.txt)):

  | The new policy earns | 2,000 users | 5,000 users | 10,000 users |
  |---|---|---|---|
  | half | 117 of 434 | 431 of 615 | 713 of 792 |
  | 20% less | 18 of 140 | 97 of 231 | 223 of 306 |

  Log more users, or take the action more often in the system that you log. With actions that all users got at 20% to 60% it was 783 of 812 with 2,000 users where the policy earns half. No "target_better" was lost.
- Complaints or refunds of which the log holds none. The package cannot know that they exist, and a new policy that brings them can come out as "target_better" with nothing in `reason`. If rewards can be below 0, see that the log holds some before you trust this verdict, and some as large as they can be: refunds that are rare and very large are missed too. Where a new policy sold half as much more and lost it by refunds in 0.1% of its rows, each of 20 purchases in the mean, it was called better on 4 to 79 of 2,000 logs in 8 kinds. Rarer and larger ones are missed more often: with refunds in 0.02% of the rows, each of 100 purchases, it was 110 of 2,000 logs of 5,000 users ([orders.txt](orders.txt)).
- Right directions that D031 to D035 hold back. A new policy earned less, and the logs with a right direction are counted with the rule and without it. In the first column the logging policy's probabilities go by five groups of users, in the second every row has its own:

  | The new policy earns | Users | By group | By row |
  |---|---|---|---|
  | half | 2,000 | 926 of 971 | 311 of 941 |
  | half | 10,000 | 998 of 1,000 | 993 of 998 |
  | 20% less | 2,000 | 351 of 462 | 10 of 368 |
  | 20% less | 10,000 | 900 of 914 | 283 of 852 |

  With 50,000 users and probabilities by row all directions stayed, on 200 logs each. "target_better" is held back too, where the log may lack complaints about the new policy, or rewards of the current one. The second needs `current`, or a log with few rewards. With clicks in 5% of the rows, complaints in 2% and probabilities by group, a new policy that has fewer complaints was called better on so many logs with the rule and without it ([losses.txt](losses.txt)):

  | Complaints of the new policy | 2,000 users | 10,000 users |
  |---|---|---|
  | half | 96 of 193 | 637 of 692 |
  | 20% fewer | 22 of 53 | 120 of 144 |
- Rewards that few users bring. Where 5% of the users clicked or complained in every row, every user kept an action and the new one had a probability of 5%, 3,899 of 4,455 right directions stayed with 10,000 users and 94 of 1,815 with 2,000 ([clumped.txt](clumped.txt)). In the small logs at most 3 users with the new action would bring a reward in the mean. If none did, that may be chance. Give the new action to more users, or try the policy on some of them.
- Clicks and orders in one reward. Where the new policy prefers a rare action that has brought no order yet, its clicks do not stand in for one. With clicks in 30% of the rows, orders of 20 in 1% and 10,000 users, a new policy that earned half was called worse on 0 of 1,000 logs. It was 107 without this rule, and 347 without that of [D037](DECISIONS.md) as well ([orders.txt](orders.txt), [sizes.txt](sizes.txt)). In a shop where 2% of the orders are 10 times as large the trials of [D035](DECISIONS.md) lost all of 520 to 640 right directions in 1,000 logs. Compare clicks and orders in two calls, and act on the one for orders: where it cannot tell, a gain in clicks does not decide. Or cap the largest orders at an amount fixed before the log, below 5 times the usual order, and say that the numbers are of capped orders. From 5 times on they still count as a kind of their own.
- Refunds of different sizes. With twice the purchases, refunds in 0.3% of the rows and 10,000 users, 239 to 580 of 1,000 logs got the right direction in 4 kinds of logs, and 487 to 980 without the count of 20 equal refunds. With half as many purchases more it was 31 to 129, and 84 to 521 ([orders.txt](orders.txt)). With 2,000 users there are fewer still. Log more users.
- Propensities written as the actions' shares of the log while the policy went by a group, without `segment`: the mean weight is 1 and the verdict follows the wrong numbers, on 200 of 200 logs of 2,000 users. README sums 1 / `propensity` over the rows of each action and divides by the number of rows ([D040](DECISIONS.md)). With right probabilities that is the share of the rows in which the action could be taken. Over the whole log such shares give 1 for every action, so look within each group, where they do not. A sum well above 1 says that the action's probabilities are too low, or that rows with other actions are missing. One well below 1 says that they are too high, as where 0.02 was written as 0.2, or that the action could not always be taken, which only you know. Chance moves the sum of an action with few rows: with 40 rows expected at a probability of 1% it is 1.2 or more in 12% of the logs whose probabilities are right, and with 400 rows in fewer than 1 in 10,000.
- The new policy's probabilities 5% too low, with 6,000 users: the right direction came on 83 of 1,200 logs, and with right probabilities on 504.
- An action that a tenth of the users never got, beside another action at 1%: the rare one widens the range of the mean weight until the gap stays inside it. With 2,000 users the direction was wrong on 104 of 200 logs. push-lab-ope finds this with its column `propensity_target`, which this package does not have ([D022](DECISIONS.md)).
- Effects of the actions that move every half hour, with users resampled: policies that earn the same got a direction on 50 of 1,000 logs of 2,000 users and on 118 of 1,000 of 10,000 users. With blocks of 60 minutes it was 36 and 38. `coverage_check` draws no such dependence, and it read "impressions" as under-covers on none of 20 such logs. So compare by users and by blocks of an hour, and act on a direction only if both give it. Policies that earn the same got one on so many of 500 logs ([pitfalls.txt](pitfalls.txt)):

  | The effects of the actions move with | Users | By users | By 60 minutes | By both |
  |---|---|---|---|---|
  | hours | 2,000 | 27 | 20 | 20 |
  | hours | 10,000 | 44 | 9 | 9 |
  | users | 2,000 | 17 | 15 | 15 |
  | users | 10,000 | 17 | 17 | 14 |
  | hours and users | 2,000 | 21 | 16 | 15 |
  | hours and users | 10,000 | 40 | 19 | 19 |

  Blocks of an hour come close to both, since a direction by blocks has to hold by users as well where the log gives `impression`. Their interval does not, so quote the wider of the two.
- Rows that come at a few times, as with a mailing every Monday. Policies earned the same over many mailings, and the effects of the actions moved from one to the next. On so many of 500 logs a direction came by users, and by users and days both ([mailings.txt](mailings.txt), [D041](DECISIONS.md)):

  | Users | 8 mailings, by users | 56 days, by users | 56 days, by both |
  |---|---|---|---|
  | 2,000 | 129 | 52 | 29 |
  | 10,000 | 307 | 120 | 28 |

  A direction from 8 mailings says what the actions did in these eight. More users do not make it hold for later ones. To decide on those, send to a part of the users each day and compare by users and with `minutes=1440`, `start` at a midnight. From 12 to 49 days the second verdict is "cannot_tell", since 50 blocks are needed.
- Users who keep an action, with blocks of 60 minutes: policies that earn the same got a direction on 72 and 66 of 1,000 logs without the users' id, and on 27 and 22 with it.
- Right probabilities called wrong, where a few users hold most of the rows: 21 of 2,000 logs were unreadable for it ([D023](DECISIONS.md)). An action was called shown too often on 0 of 260,400 logs with right probabilities, in 262 kinds of worlds. Where one draw of the action holds for an hour or a day it can be, if the log is read by users: on up to 226 of 1,000 logs, and on 0 of 8,000 by blocks as long as a draw, with `start` at one ([columns.txt](columns.txt)).
- Rewards that are not in yet. The rewards of two actions came after 6 and after 48 hours in the mean and were the same in the end. In a log of a week with 5,000 users that was read on its last day, the policy with the slow action was called worse on 500 of 500 logs. Read ten days later it was called worse on 14 and better on 4 ([pitfalls.txt](pitfalls.txt)).
- Rewards in nearly every row. The mean weight then moves the interval by IPS and hardly that by SNIPS, and by chance the two part. With a reward in 97% to 99.5% of the rows 100 of 2,000 logs with right probabilities were unreadable. Count the rows without a reward instead: pass `1 - reward`, and `target_worse` says that the new policy has fewer of them.
- Faults that leave the direction and move the numbers. A new policy was better in 200 logs for each. No fault turned the verdict, 3 logs in all were unreadable, and the third fault left 55 logs open ([pitfalls.txt](pitfalls.txt)):

  | Fault | The new policy seems to earn | The difference seems to be |
  |---|---|---|
  | half of the rows without a reward left out | 1.78 times what it does | 1.77 times |
  | users without any reward left out | 2.10 times | 2.09 times |
  | rewards joined by the user alone, so that all rows of a user have one | 2.85 times | 0.42 times |
  | 3 in 10 rewarded rows twice, the second at another time | 1.25 times | 1.25 times |

- A new policy that sells fewer and larger: in 16 worlds where it earns the same it got a direction on 187 of 6,400 logs of 2,000 users. The most were 66 of 400, with 0.4 orders for one of the current policy and a longer tail than the log shows. A cap on the orders makes it more in long logs, as shown above. With refunds in place of orders it is the other way round, and the new policy is called better.

## `block_interval`

`block_interval(log, *, minutes, reference=None, estimator="ips", start=None, end=None, level=0.95, n_replicates=10_000, seed=None)`

- IPS is the sum of weight times reward over the number of rows; SNIPS divides by the sum of the weights. With `reference`, an on-policy log, the estimate is divided by the reference's mean reward, as the IPS ratio of H3 in `obd`.
- The time from `start` to `end` is cut into blocks of `minutes`, empty blocks included. By default it runs from the first row of the two logs to just after the last. A row outside it stops the call. `start` and `end` are datetime64, seconds or datetimes, such as a pandas `Timestamp`, taken in UTC where they have a time zone.
- The rows of the log must lie in at least 12 blocks. With fewer, nominal 95% intervals covered less than 90% of the time on logs of independent rewards ([D001](DECISIONS.md)). From 12 to 48 blocks they still cover less than 95%: 0.910 at 12 blocks, 0.928 at 24 and 0.942 at 48 with about 20 rewards a block, and 0.888 at 12 with about two. Shorter blocks give more of them, and `coverage_check` measures how often the intervals of a block length cover on the log.
- The log must hold a reward that the target gives weight to, as in `coverage_check`; without one every replicate is 0, and the call stops.
- Replicate i draws as many blocks as there are, with replacement, from `numpy.random.default_rng([*seed, i])`, and recomputes the estimate from the sums over the blocks drawn. With `reference` both logs take the same blocks.
- The interval holds the percentiles (1 - `level`) / 2 and (1 + `level`) / 2 of the replicates.
- A replicate whose blocks hold no rows, with SNIPS no weight, or no reward of the reference has no value. It is left out of the interval and counted in `undefined`, as in `obd`; if more than 1% of the replicates have no value, the call stops.

With `minutes="impressions"` it resamples the impressions of the log in place of blocks of time ([D011](DECISIONS.md)): a replicate draws as many impressions as the log has, each with all its rows, and with `reference` then as many of that log as it has. This is the unit `"impressions"` of `coverage_check`, and where `impression` is a user's id it resamples users. The log needs at least 12 impressions, and `start` and `end` have no place in it. Its time grows with the number of impressions.

It returns `Interval(estimate, low, high, replicates, blocks, undefined, seed, ess, mean_weight, mean_weight_range, equal_rewards, notes)`, where `blocks` is the number of blocks, or of impressions, that a replicate draws. Without a seed one is drawn, and `seed` repeats the draws. `ess` is the effective sample size of the log's weights w, (Σw)² / Σw² ([D004](DECISIONS.md)): the number of rows when every weight is the same, and near the number of the largest weights when a few of them hold most of the weight, as when the target favours actions that the logging policy rarely took. The estimate then rests on those few rows.

`mean_weight` is the mean of the weights. It is about 1 when the propensities are right and the logging policy could take every action of the target, and `mean_weight_range` holds the two ends between which chance keeps it then ([D014](DECISIONS.md)). A mean outside them says that a column is wrong, that rows are missing, that the target takes a rare action of which the log holds no row, or that the logging policy kept an action for longer than the interval takes into account. Neither the estimate nor the interval can then be trusted. A range that runs far below 1 says that the log cannot tell a mean weight that is too low from chance: a mean of 0.77 in a range from 0.13 to 1.03 brings no note, and is a reason to look at the columns. The range takes the rows of an impression as drawn together, and where blocks of time are resampled those of a block too, as the range of `coverage_check` does with its longest block ([D019](DECISIONS.md)). Where a user keeps an action, pass the user's id as `impression`, whatever is resampled. Give each visitor without an account an id of their own: one id that holds most of the rows widens the range until a wrong column can stay inside it.

`equal_rewards` says on how many rewards of one size the estimate rests ([D015](DECISIONS.md)): (Σx²)² / Σx⁴, where x is what a user, or a row in a log without `impression`, adds to the estimate less what it would add at the mean. It is the number of users or rows where all add the same, and near 1 where one amount or one user holds most of the spread. It goes by the ids in `impression` also where blocks of time are resampled, and is nan where they cannot be sorted. See [Amounts](#amounts).

`notes` is a tuple of texts, empty where there is nothing to say. Each text is also given as a `UserWarning` at the line of the call, for those who read no more than the two ends. `coverage_check` gives no warning, but its notes hold such texts too. It goes by the longest block of its units, so its range can be wider, and it can be silent on the mean weight where `block_interval` is not.

The first text says that the mean weight lies outside its range, and which columns to look at ([D019](DECISIONS.md)). `warnings.filterwarnings("ignore", "the mean weight is")` turns its warning off. It can come with right probabilities where the logging policy drew an action once and kept it: for a user whose id is not in `impression`, or for a time longer than the blocks. The interval is then too narrow, and the text says what to resample; see [What the check cannot see](#what-the-check-cannot-see).

Another says that rewarded rows of the log, or of the reference, are in it more than once ([D017](DECISIONS.md)), as after a join with a table of order lines, which repeats the total of an order in every line. If each copy repeats the total, keep one: the estimate is too high where the copies are in the log, and too low where they are in the reference, whose mean reward divides it. Copies of amounts below 0 move it the other way, and the text says which. If each row holds the amount of its own line, sum them into one row; the note comes for such rows where their amounts are equal, and their estimate is off only by the rows added. `warnings.filterwarnings("ignore", ".*are exact copies of another")` turns its warning off. Without `impression` it never comes. Give `action` too: without it, items shown together with one weight look alike, and the note can stay silent. On synthetic logs with times to the minute or finer it came on none of 20,433 without a copy and on 300 of 304 whose interval missed the true value after such a join; it needs at least 5 copies. Where a join repeated rewarded rows up to 5 times, in logs with a reward on 3% to 50% of the rows before it, the note came on 11,200 of 11,200 logs with such times, and on 2 of 216,000 logs without a copy ([joined.txt](joined.txt)). With times cut to the day it came on none, and with times cut to the hour on few logs where few orders were repeated ([copies.py](copies.py), [copies.txt](copies.txt)).

## `coverage_check`

`coverage_check(log, *, units=("rows", 10, 60), reference=None, estimator="ips", intervals=None, n_data_sets=1_000, n_replicates=2_000, seed=None)`

It keeps the rows of the log and of the reference, with their times, actions, impressions and weights, and draws rewards for them. The value of the estimate is then known, and the check counts how many of the nominal 95% intervals hold it, for each resampling unit in `units`: `"rows"`, `"impressions"` (each log on its own) and blocks of whole minutes (the same blocks in both logs). Rewards must be 0 or 1.

- Each row is rewarded with probability q, the click rate of its action over both logs. The known value is the estimate at these rates, moved in each data set by a normal draw: the rows are themselves one draw of those the log could hold, and the spread of weight times q between them widens the interval as the rewards do ([D010](DECISIONS.md)). The draw has the variance of the estimate's expected value when the impressions of each log are drawn anew, a row each without `impression`. It matters where rewards are common: at a mean rate of 0.5 the intervals of independent rows covered 0.942 of 600 logs, and with independent rewards the check read 0.934 to 0.947 for them on five, and 0.980 to 0.987 without the draw ([rates.py](rates.py), [rates.txt](rates.txt)).
- Two scenarios are drawn. In the independent one each reward is drawn on its own. In the dependent one, scenario M of [`obd_coverage`](../obd_coverage/README.md), two rows are both rewarded with probability q<sub>i</sub> q<sub>j</sub> (1 + e): e is `e_impression` in one impression, the log's `e` in one synthetic session, and 0 otherwise. Synthetic sessions group impressions at random within spans of a few minutes: 5.5 to a session on average when the impressions come evenly over the period, more where they bunch (about 11 when they fill half of it, and 28 when they fill one day of a week).
- `e_impression` is solved so that the spread of the estimate when impressions are resampled, over its spread when rows are, is the one the observed rewards give. Each log's `e` is solved from the variance ratio of its rewards at 10 minutes (adjacent blocks compared, over what independent impressions would give), and the span, among 1, 2, 3, 5 and 10 minutes, is the one whose ratio at 1 minute comes closest to the log's. A strength outside what the model allows is cut back and listed in `notes`; an `e_impression` above 1 / (highest click rate) - 1 stops the call. Without `impression` each row is an impression, and `e_impression` is the largest `e` of the logs.
- If a session strength is cut back to its bound (`e_impression`, or 1 / (highest click rate) - 1 without impressions), the scenario has less dependence than the log shows, so its rows and impressions cover more than they would: a label "adequate" or "over-covers" for them reads "unresolved", with a note, and "under-covers" stands.
- Where more than half of a log's rows are in impressions that last more than 10 minutes, the longest session, as when an impression holds the rounds of one user over days, that log is drawn without sessions, and a note says so ([D009](DECISIONS.md)). The check then shows no dependence between its impressions.
- `intervals` checks intervals of your own beside the units ([D012](DECISIONS.md)): `intervals={"mine": f}` calls `f(log)`, or `f(log, reference)`, with the simulated rewards of every data set and reads how often the two ends it returns hold the known value, that of `estimator`. Its `predicted` is nan, and its label follows the rule of rows where a strength is cut back. `f` must take the rewards from the log it is given, keep nothing from one call to the next and draw from a fixed seed if it draws; the arrays it gets are read-only. The check stops at an end that is not finite and at a low end above the high one, and it calls `f` twice more on the first data set, once with the same rewards and once with every reward turned to its opposite: it stops where the first gives other ends or the second the same, to a relative 1e-9. An error that `f` raises on the turned rewards alone stops nothing. After that `f` runs twice for each data set, once a scenario.
- Where the mean weight lies further from 1 than chance explains, the first note says so, with the range and what to look at ([D014](DECISIONS.md)). It is judged by the impressions of the log and by the longest blocks in `units`, and no label changes. Where the check stops because it cannot solve the dependence, which wrong weights can cause, the error says the same.
- Where every unit under-covers, and would with independent rewards too, the last note says that the rewards are too few and how many the log holds ([D025](DECISIONS.md)). No other unit helps then, and a longer log does. How much longer it does not say: a number for that was right within a factor of two on 112 of 180 logs ([few.py](few.py), [few.txt](few.txt)).
- A block length needs rows of the log in at least two of its blocks, so the check also measures lengths that `block_interval` refuses.
- Every data set is resampled `n_replicates` times under each unit; its interval holds the percentiles 2.5 and 97.5. For IPS a replicate of rows draws only its rewarded rows, by weight where they share few weights and otherwise how many and then which; this has the distribution of a resample of every row ([D002](DECISIONS.md)). For SNIPS it resamples every row.

On All of the Open Bandit Dataset (1.37 million rows, and 12.4 million in the BTS log as the reference), the check with its defaults took about 20 seconds to calibrate and 0.2 seconds per data set, in one process with numpy on one thread: about 7 minutes in all. With IPS its time grows with the rewarded rows: on 1,000,000 rows with 6.4% of them rewarded it took about 3.7 seconds per data set in one process on a shared machine of 4 CPUs with a load average of 15 to 17 ([timing-1m.txt](timing-1m.txt)): about 19 minutes for 308 data sets, and about an hour at the default of 1,000. With blocks alone, `units=(10, 60)`, 1,000 data sets took 22.8 seconds on such a log, whose actions and impressions are strings and whose rewards depend on each other within impressions, and 11.7 seconds for 308 on that log, with integers and independent rewards. On 200,000 rows over one day, three to an impression and each with a propensity of its own, it took 1.2 minutes with 0.6% of the rows rewarded, 5.3 with 2.1% and 14.8 with 6.4%, in one process on a shared machine of 4 CPUs with a load average of 15 to 25; version 0.2.0 took 171 seconds for 2 data sets at 6.4%, about a day in all.

On a million rows the check takes 23 seconds to 12 minutes, or an hour if you add `"rows"`. Times for 1,000 data sets on a shared machine of 4 CPUs, with 6.4% of the rows rewarded ([timing-1m.txt](timing-1m.txt)):

| Rows | `units` | Time |
|---|---|---|
| 60,000 of 3,000 users | `("impressions", 10, 60)` | 14 seconds |
| 1,000,000 of 50,000 users | `("impressions", 10, 60)` | about 6 minutes, 1 GB of memory |
| 1,000,000 of 333,334 requests | `("impressions", 10, 60)` | about 12 minutes, 2 GB of memory |
| 1,000,000 | `(10, 60)` | 23 seconds |
| 1,000,000 | `("rows", 10, 60)` | about an hour |

The time of blocks grows with their number, empty ones included, and so with the span of the log over the length of a block. With `units=("impressions", 10, 60)` and 1,000 data sets, 60,000 rows of 3,000 users took 13.8 seconds over one week, 1,008 blocks of 10 minutes, and 25.8 seconds over eight weeks, 8,064 of them ([D018](DECISIONS.md), [timing-1m.txt](timing-1m.txt)). The check prints nothing meanwhile.

`block_interval` takes 24 seconds for the interval over the 50,000 users of the table. `compare_policies` takes as long as it does: 10.5 seconds each on 400,000 rows of 20,000 users.

The result maps each unit to `Coverage(coverage, wilson, label, mean_width, predicted)` in the dependent scenario; `.independent` holds the same for the independent one, `.calibration` the statistics measured, the strengths, the known value at the rows kept (`truth`), the spread of its draw (`truth_sd`), the mean weight (`mean_weight`) with its range (`mean_weight_range`) and the notes, and `.seed` the seed, which repeats the check under the same numpy version and version of `ope_checks`: numpy 2.0 and 2.5 draw other replicates of rows and impressions, and 0.2.0 drew other replicates of rows for IPS. `wilson` is the 95% Wilson interval of the coverage, and `label` reads it against 0.925 to 0.975: "adequate" if it lies inside, "under-covers" if it lies below, "over-covers" if above, and "unresolved" otherwise. With too few data sets no share has its Wilson interval inside that band, so no unit can read as adequate, and a note in `calibration` says so ([D005](DECISIONS.md)): below 274 data sets none can, and from 308 on every number can. At 1,000 data sets a unit whose intervals cover exactly 95% reads adequate in about 9 runs in 10; at 308, in about 1 in 10. A test that asserts `label != "under-covers"` catches intervals that cover 90% in 81% of runs at 1,000 data sets and in 36% at 308. Asserting `label == "adequate"` at 308 fails in 90% of runs for intervals that cover exactly 95%. `predicted` is the coverage that second moments and a normal approximation give, without a simulation. Over the 576 cells of `obd_coverage` the prediction lay outside the Wilson interval of the simulated coverage in 147; the simulated coverage was below it by 0.004 on average, by up to 0.029, and above it by up to 0.016 ([its README](../obd_coverage/README.md#the-prediction-against-the-simulation)). With few blocks the two part further: on a log of 30 minutes with blocks of 10 minutes, the prediction was 0.952 and the simulation 0.757.

## Amounts

`block_interval` takes amounts: revenue, minutes, a margin that can be negative. `coverage_check` takes 0 or 1 alone. It would have to draw amounts, and a log does not say how large those are that it has not seen. Of seven ways to draw them ([amounts_trial.py](amounts_trial.py), [amounts_trial.txt](amounts_trial.txt)), the four that keep the rows or redraw users read 0.914 to 0.932 on logs of 200,000 rows whose intervals held the true value in 0.807, and adequate on 7% to 27% of them.

Print on how many equal rewards the estimate rests:

```python
from ope_checks import Log, block_interval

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

Read `equal_rewards`. The table gives it for 1,000 logs of 2,000 and of 20,000 rows and 500 of 200,000, with 2% of the rows rewarded and 10 rows a user, and how often the 95% intervals over users held the target's value ([rewards.py](rewards.py), [rewards.txt](rewards.txt)):

| Amounts | Median, 2,000 rows | Held | 20,000 rows | Held | 200,000 rows | Held |
|---|---|---|---|---|---|---|
| all 1, clicks | 12.1 | 0.928 | 101.4 | 0.948 | 973.1 | 0.962 |
| exponential | 5.0 | 0.898 | 27.0 | 0.928 | 219.5 | 0.960 |
| lognormal, sigma 0.8, 8% of them refunds | 5.4 | 0.892 | 23.8 | 0.930 | 151.4 | 0.936 |
| lognormal, sigma 1.2 | 3.6 | 0.850 | 9.8 | 0.936 | 35.9 | 0.940 |
| Pareto, index 2 | 5.8 | 0.879 | 13.5 | 0.939 | 26.4 | 0.946 |
| 1 in 100 orders 50 times as large | 5.8 | 0.635 | 2.4 | 0.814 | 8.8 | 0.942 |

- Where the log has not seen the largest amounts, the estimate and its interval lie too low.
- No line parts the good logs from the bad. A line at 20 was registered and not met: it caught the cells below 0.90, and warned of 99% of the logs in the last cell of the table, whose intervals held ([D015](DECISIONS.md)).
- A large number vouches for nothing. Of the logs of 20,000 rows with Pareto amounts, those that had not seen a very large one gave 20 or more, and their intervals held on 0.875, against 0.973 of the others.
- One user with 30% of the rows brings the number to 1.9 at 20,000 rows and 1.1 at 200,000, where intervals of blocks of 60 minutes held on 0.470 and 0.154, and those over users on 0.925 and 0.922. Without the user's id the number shows nothing of it: pass the id.

Where the number is small, ask what the log can answer. `compare_policies` counts the rewards by size in its own way and gives no direction where they are too few:

- **Whether there was a purchase**: pass `reward != 0` as the reward to both functions.
- **The mean of amounts cut at a level fixed before the log.** Taken from the log itself, the level moves with the amounts it should tame. Cut at the 99th percentile of a purchase, the mean was 9% lower with lognormal amounts of sigma 1.5, 16% with Pareto amounts of index 1.5 and 22% with sigma 2. With 20,000 rows the intervals then held on 0.938, 0.945 and 0.917 of the logs, against 0.896, 0.806 and 0.838 without the cut; with 2,000 rows on 0.850, 0.874 and 0.775 ([amounts_trial.txt](amounts_trial.txt)).

## Users who come back

The id passed as `impression` tells the check which rewards depend on each other. Choose it by what your users do:

| Rewards depend on each other | Pass as `impression` |
|---|---|
| within one request | the request's id |
| within one visit of a user | the visit's id |
| over all rounds of a user, however far apart | the user's id |

With the user's id, add `"impressions"` to `units`: the check then also reads how intervals cover that resample users. Without an id it takes a user's rounds as independent wherever they lie more than minutes apart. Where they depend on each other it then reads as adequate intervals that are too narrow.

[`users.py`](users.py) draws weeks of 1,500 users with 20 rows each on average, at any time of the week, and a factor of each user's own on the click rate. The table gives how often the 95% intervals of 600 such weeks held the target's value, and the least and the largest coverage that `coverage_check` read on ten of them ([users.txt](users.txt)). Without the id no unit read under-covers on any of the ten; with it rows and both block lengths did on all ten.

| Resampled | Intervals cover | Read without the id | Read with the id |
|---|---|---|---|
| rows | 0.863 | 0.925 to 0.950 | 0.834 to 0.877 |
| blocks of 10 minutes | 0.862 | 0.936 to 0.952 | 0.831 to 0.877 |
| blocks of 60 minutes | 0.855 | 0.935 to 0.952 | 0.829 to 0.879 |
| users, `"impressions"` in `units` | 0.945 | not read | 0.929 to 0.952 |

**When every block length reads under-covers** with the user's id, resample users, whose intervals the check reads as `"impressions"`:

```python
ci = block_interval(log, minutes="impressions", seed=7)
```

These are the intervals of the table's last row. They take users as independent of each other, and so does the check with the id where users return over more than 10 minutes ([D009](DECISIONS.md)); the check without the id reads the dependence between rows within minutes of each other, whoever they belong to.

**A user's id says more than a visit's.** On logs of 200 users with ten independent visits each, blocks of 60 minutes hold a visit together, and their intervals covered 0.942 ([limits.py](limits.py), [limits.txt](limits.txt)). Without an id the check read them 0.932 to 0.955. With the user's id it read 0.865 to 0.906, under-covers on all ten logs, since it then takes a user's visits as dependent. With the visit's id it read 0.939 to 0.954, and stopped on six of the ten logs for too few impressions per minute, where it says to leave the id out. The interval that resamples users covered 0.937, so it serves in either case.

**When all of a user's rounds lie within a few minutes**, the check may stop with "too few impressions per minute", since its statistic needs several users to start in the same minute. Leave the id out: the synthetic sessions then hold the dependence. With each user's rows within five minutes, it read 0.799 to 0.924 for rows, whose intervals covered 0.863, 0.937 to 0.958 for blocks of 10 minutes, which covered 0.943, and 0.940 to 0.953 for blocks of 60 minutes, which covered 0.952.

## What the check cannot see

The check takes the weights of the log as right and draws the rewards itself. A label says how often such intervals hold the true value then. It can stay adequate where a column of the log is wrong. On 24 logs with propensities shifted by one row, with rewarded rows twice or without the last rewards, the check read adequate on 8, and the intervals of all 8 missed the true value.

One sign of wrong probabilities is in the weights: their mean lies away from 1. Where it lies further away than chance explains, `coverage_check` says so in its first note ([D014](DECISIONS.md), [weights.py](weights.py)). The note stays silent about a fault that moves the mean weight by less than its range is wide, and about every fault in the rewards, two of which have notes of their own, below. The range is wide on small logs and, below 1, on logs with a propensity near 0.

Each fault below was planted in 400 logs of 120,000 rows by 6,000 users over 336 hours, each with a world and policies of its own ([weights.txt](weights.txt)). The first figure is for a target that follows the reward rates, the second for one that goes against them.

| Fault in the log | Interval misses | Named by the mean weight, of those |
|---|---|---|
| none | 4% / 12% | 0% / 0% |
| propensities shifted by one row | 99% / 89% | 99% / 71% |
| propensities of another model | 100% / 100% | 100% / 100% |
| propensities and target swapped | 97% / 100% | 99% / 100% |
| propensities clipped at 0.10 | 86% / 94% | 97% / 93% |
| propensities the shares of the actions | 99% / 92% | 100% / 92% |
| propensities of a model slightly off | 71% / 33% | 85% / 79% |
| propensities clipped at 0.05 | 67% / 79% | 92% / 91% |
| target times 1.05 | 40% / 20% | 91% / 64% |
| target times 0.95 | 52% / 23% | 32% / 24% |
| an action never logged | 53% / 48% | 53% / 49% |
| half the rows of an action left out | 62% / 21% | 30% / 26% |
| 3 in 10 rewarded rows twice | 99% / 72% | 7% / 0% |
| rewards of the last 12 hours missing | 31% / 20% | 0% / 0% |
| rewards of the last 36 hours missing | 89% / 52% | 0% / 0% |

On 315,640 logs with right probabilities, of 12 to 6,000 users and with mild and heavy weights, the mean lay outside its range on 8. That holds for a log that gives the user's id where a user keeps an action; without the id each row counts as a draw of its own, and the note can come with right probabilities. So it can where an action is drawn for an hour or a day and kept: give `units` a block of at least that length. With few such draws it can still come.

`block_interval` says the same of the mean weight, in `notes` and as a warning ([D019](DECISIONS.md)). With right probabilities it said so on 14 of 270,202 intervals over users and over blocks of 10 and 60 minutes, on logs like those above. Where the logging policy draws one action and keeps it, the probabilities can be right and the interval too narrow, since rows that share a draw count as many. The table gives 1,000 logs of 1,000 users over 14 days for each case ([weights.txt](weights.txt)):

| One action for | Resampled | Noted | Interval holds |
|---|---|---|---|
| a user | users | 0.000 | 0.935 |
| a user | 60 minutes | 0.000 | 0.858 |
| a user, without the id | 60 minutes | 0.230 | 0.858 |
| an hour | users | 0.503 | 0.722 |
| an hour | 10 minutes | 0.040 | 0.788 |
| an hour | 60 minutes | 0.000 | 0.937 |
| a day | users | 0.899 | 0.238 |
| a day | 60 minutes | 0.382 | 0.351 |
| a day | 1440 minutes | 0.120 | 0.804 |

Resample users where a user keeps an action, and otherwise blocks at least as long as an action is kept, with `start` at a draw. The logs of the table begin with a draw. In a log that begins between two, blocks without that `start` hold parts of two draws, and their intervals are too narrow, mostly without a note. With fewer than 12 draws in the log neither users nor blocks will do. Where a user keeps an action and the log holds the id, no note comes for blocks of time, though their intervals are too narrow too: the labels of `coverage_check` show that. They do not show it for an action kept for an hour or a day, since the check takes the rows of two users as drawn apart.

**Two notes on the rewards** follow it ([D016](DECISIONS.md)). One says that rewarded rows are in the log twice: with the impression, action, time and weight of another rewarded row. `block_interval` gives this one too, in `notes`, and for amounts ([D017](DECISIONS.md)). The other says that the last rows hold no reward where at least 30 would come. With 3 in 10 rewarded rows twice, or the rewards of the last 12 or 36 of 336 hours missing, they came on every one of the 680 logs, of 1,200, whose interval missed, and on none of 21,000 logs without a fault, among them logs with a reward every few hours, logs that end at night and logs with times cut to the minute ([rewards.py](rewards.py), [rewards.txt](rewards.txt)). They stay silent on:

- copies in a log without `impression`, where rows of two users can look alike, or with times so coarse that rows without a reward are alike too;
- rewards that come in one by one and leave the last hours with fewer, but not without any.

No note comes on the third and fourth fault below on most logs, nor on the last where it is small. What to do about each:

- **Rewarded rows that are in the log twice**, as after a join with a table of clicks or of order lines. With 3 in 10 of them twice the estimate was 26% to 27% too high. In the reference such copies make the ratio too low. Give each row an id when the action is drawn, and remove the rows that share one. The check stopped on 14% and 67% of these logs, and its error then holds the note, because the dependence measured was more than the click rates allow, since a row and its copy look like strong dependence.
- **Rewards that are not in yet.** Without those of the last 36 of 336 hours the estimate was 11% to 12% too low. Where they are missing from the reference the ratio is too high. End the log before the first hour whose rewards are still coming in.
- **Rows left out because of their reward**, as when a tenth of the rows without a click is stored, or users who never clicked are dropped. The estimate is then too high. Log every row that was shown.
- **The shares of the actions as propensities, with a target that is the same for every row.** The mean weight is then 1 whatever the policy did. Log the probability that the policy gave the action in that row.
- **Probabilities that are slightly off**, as when a later version of the model computes them again. Log the probability at the moment of the draw, together with the action.

## Limits

- IPS and SNIPS only; the check takes rewards of 0 or 1 only.
- The dependent scenario gives all of the variance ratio at 10 minutes to dependence within sessions. If part of it comes from a reward rate that moves over time, the scenario overstates the short-range dependence, and rows and impressions cover more than it shows. It simulates no drift and no dependence beyond a session: on synthetic weeks whose click rate follows an hourly factor or drifts within the day, the check read 0.932 to 0.961 for rows and blocks of 10 to 180 minutes, while the intervals of those blocks covered the target's value with the factor at its mean, its value over many such weeks, in 0.705 to 0.785 of the weeks under the hourly factor and 0.907 for blocks of 10 minutes under the drift ([longdep.py](longdep.py), [longdep.txt](longdep.txt)).
- Where the users who return hold at most half of the rows, the check still solves sessions from the times of the users' first rows, which is noise where users are independent and can only lower the coverage it reads: on 200 logs of a day on which 40% of the users return, the coverage it predicts for rows lay within 0.001 of the one without sessions in half of the logs, and in one of 20 it lay at least 0.287 below it with 1,500 users and 0.069 with 6,000 ([users.txt](users.txt)). The reading of `"impressions"` falls too: on 17 of 40 logs of 1,500 users it lay below 0.925, down to 0.644, where the intervals over users covered 0.957 ([limits.txt](limits.txt)).
- With few users the reading of `"impressions"` is off, since the simulation switches the rewards of a whole user on or off. With 12 users whose click factors have a variance of 0.05 it read 0.753 to 0.902 where the intervals covered 0.915, and with 30 users 0.878 to 0.925 where they covered 0.945. With 12 users and a variance of 1 it read 0.909 to 0.933 where they covered 0.872. `predicted` is 0.950 in each ([limits.txt](limits.txt)).
- Users who are in both the log and the reference make the interval over users too wide, since each log draws its own: it covered 0.998 ([limits.txt](limits.txt)).
- At a low effective sample size "adequate" and "over-covers" cannot be trusted. The check knows only the weights that the log holds, and the heaviest are the ones most logs miss. With a median of 3.5% of the rows, blocks of 10 minutes covered 0.871 of 1,000 logs, and the check read them adequate, at 0.942 to 0.956, on 7 of 14 ([ess.py](ess.py), [ess.txt](ess.txt)). Below 10% a line in `calibration["notes"]` gives the size ([D013](DECISIONS.md)).
- A label describes the intervals under this model, for a log of rows like these. The known value moves with the draw of the rows alone, so the check cannot see what changes from week to week: where the target drew a new policy every hour, it read 0.940 to 0.948 for rows, whose intervals covered the target's value over many such weeks in 0.885 of 600 ([rates.txt](rates.txt)).
- The simulated blocks start at the first row and run over whole periods of the least common multiple of 20 and the block lengths, in minutes, so their last blocks can be empty where those of `block_interval` end with the last row.
- For IPS, resampling rows takes time in proportion to the number of rewarded rows, or to four times their distinct weights where that is fewer; for SNIPS, to the number of distinct weights in the log.

## The draws of the studies

With `minutes=10`, `seed=(20261110, 0)`, `n_replicates=10_000` and the week of the dataset as `start` and `end`, `block_interval` draws the registered replicates of `obd`; `seed=(20261110, 3, minutes)` draws those of the other lengths in `obd/posthoc/results/blocks.json`. The two agree within a relative 1e-12; they need not agree in every bit. The studies' own two paths already differ by up to 8.8e-16 relative (the IPS ratio of H3 on All is 0.9477070554245646 in `obd/results/all.json` and 0.9477070554245639 in `blocks.json`); a weight computed as the target over a propensity of 1/80 differs in the last bit from 80 times the target for 26% of values; and the order of the sums over blocks, a matrix product, depends on the CPU.

`obd/posthoc/tests/test_blocks.py` compares `block_interval` with the post hoc block code on a synthetic week at the six lengths, and `obd_coverage/tests/test_golden.py` holds the outputs of the coverage code on small logs from before it moved into `ope_checks`. On the dataset, `python -m obd_coverage.run check` compares `block_interval` with the stored intervals of H3 at every length.
