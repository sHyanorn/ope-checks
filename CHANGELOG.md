# Changelog

Notable changes to the package `ope_checks`, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.7.0] - 2027-01-08

Code that ran with 0.6.0 needs no change, but for two cases under Changed:

- A `Log` of pandas columns with the same index labels in different orders now raises `ValueError`. Take all columns from one data frame. Where a merge, `reset_index` or an array gave one of them new labels and the rows match as they stand, pass `.to_numpy()`.
- `block_interval` now gives a `UserWarning` where a label in `action` is missing, and with blocks of time where an id in `impression` is. So it does where rewarded rows are in the log more than once and more than a fifth of the rows have a reward, which it did not look at. A pipeline that turns warnings into errors stops there. Give each visitor without an account an id of their own, and every row its own action: one label for all that are lost can hide copies of orders.

With the same seed every estimate, interval, coverage and label is that of 0.6.0.

### Added

- `compare_policies` says whether the new policy beats the current one, by how much and why, or why the log cannot tell. It takes over the verdict of push-lab-ope 0.5.0, so one package is enough. The current policy is the one that made the log, or with `current` another one. `cost` takes the cost of each action off the reward, and `segment` names the groups by which the logging policy chose its probabilities. `looks` says how often at most you will ask, as when the log grows and you read it again, so that all looks together give a wrong direction about as rarely as one ([D038](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). If several items are shown at one time and the log gives no `action`, the verdict can be "cannot_tell" though the policies differ, since rewarded items then look like copies. With `action` the direction comes back ([D030](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). The rules are in the decision log ([D021, D023, D024, D027 and D030 to D049](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). [docs/from-push-lab-ope.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/from-push-lab-ope.md) says what each column and field of push-lab-ope is called here.
- `compare_policies` calls a log unreadable that shows an action more often than its propensities allow, as where the rows of users who got nothing are missing, or where `propensity` is the probability of sending in every row ([D047](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). So it does where most rows with a `cost` have a reward of minus that cost, which is then taken off twice ([D046](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `coverage_check` says when the rewards are too few for every unit, so that no other unit helps, and how many the log holds ([D025](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).

### Changed

- `Log` refuses two pandas columns whose indexes hold the same labels in different orders, and so does `compare_policies` for `current`, `cost` and `segment`. Rows are read by position, so in a column that was sorted on its own every value belonged to another row, and nothing said so. Code that was right stops where a frame that was sorted or shuffled meets columns numbered from 0, as those of a merge or an array of predictions are. Do not align these by the index, since their labels do not name the rows: pass them with `.to_numpy()`. Columns with other labels, lists and arrays are read by position as before ([D028](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `block_interval` says in `notes`, and as a `UserWarning`, when it cannot use the labels in `action`, or for blocks of time the ids in `impression`, because some are missing or they are of several types, and what it leaves out then. No number changes ([D029](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md), [D030](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `block_interval` and `coverage_check` name rewarded rows that are in the log more than once also where more than a fifth of the rows have a reward, as opens often have, and `compare_policies` calls such a log unreadable. They said nothing there, and the copies themselves can take a log over that line ([D049](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `block_interval` still refuses a log with rows in fewer than 12 blocks. Where they come at a few times only, the error says what helps: to resample users if all rows of a time come at once, as with a mailing every Monday, and shorter blocks if they are spread over hours or days ([D041](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- Two errors say what to do. `Log` says of an id or an action that is nan that a label must not be missing, where it said "not a finite number". Where `coverage_check` stops on a log in which every row has a reward, it says that it needs the rows without one too ([D045](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).

## [0.6.0] - 2026-12-30

Changes since 0.5.0. Code that ran with 0.5.0 needs no change, unless it turns warnings into errors: `block_interval` now gives a `UserWarning` where the log looks wrong, the first and the third entry. With the same seed every estimate, interval, coverage and label is that of 0.5.0.

### Added

- `block_interval` says when the mean weight lies further from 1 than right probabilities and chance explain. With a propensity column at half its true value the IPS estimate and both ends double, and it said nothing. The text is the first in `Interval.notes`, comes as a `UserWarning` too, and is the one that `coverage_check` gives: it names the columns to look at, and what to resample where the logging policy drew an action once and kept it for a user or for hours. With right probabilities it came on 14 of 270,202 intervals on synthetic logs. Look at the log before you turn the warning off with `warnings.filterwarnings("ignore", "the mean weight is")` ([D019](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `Interval.equal_rewards`, on how many rewards of one size the estimate rests, for logs of revenue, minutes or other amounts: near 1 where one amount or one user decides it. It goes by the ids in `impression`, and by rows without them. No line says how many are enough: the one registered, 20, did not meet its rule ([D015](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). The README and [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#amounts) say what to do where the number is small.
- `Interval.notes` says when orders or other rewarded rows are in the log more than once, as after a join with a table of order lines, which can double the estimate while the mean weight stays in its range. It says what to do where each copy repeats the total and where each holds the amount of its own line, and whether the estimate is too high, as with copies in the log, or too low, as with copies in the reference. It is the note that `coverage_check` gives for rewards of 0 and 1, now for amounts too, and an empty tuple where there is nothing to say. `block_interval` gives it as a `UserWarning` too, so a pipeline that turns warnings into errors stops there. It needs `impression`, and finds more with `action`. It came on none of 20,433 synthetic logs without a copy, and on 300 of 304 joined ones with times to the minute or finer whose interval missed the true value. It needs at least 5 copies, and with times cut to the day it stays silent ([D017](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `coverage_check` says when rewarded rows are in the log twice, as after a join with a table of clicks, and when the last rows hold no reward although many would come, as when late rewards are missing. Each says whether the estimate is then too high or too low, which differs between the log and the reference. The notes follow that on the mean weight in `calibration["notes"]`, and where the check stops, the error holds them. They came on none of 21,000 synthetic logs without a fault, and on every one of 680 with 3 in 10 rewarded rows twice or without the rewards of the last 12 or 36 hours whose interval missed the true value ([D016](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- The README says how this package and push-lab-ope differ: one looks at the interval of one policy, the other at the difference between two.

### Changed

- `Interval.mean_weight_range` takes the spread by `impression` too where blocks of time are resampled and the log holds the ids, as the range of `coverage_check` does. It is never narrower than in 0.5.0, and users who keep an action no longer lie outside it with right probabilities ([D019](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- The note of `coverage_check` on the mean weight also says in which case the probabilities can be right.
- `coverage_check` still refuses rewards other than 0 and 1. Its error now says what to do with amounts: check whether each row was rewarded, look at `equal_rewards`, or cut them at a level fixed before the log.
- `coverage_check` takes less time on logs of a long span, with the same results to the last bit: 60,000 rows over eight weeks take 25.8 seconds where they took 58.8, and over one week 13.8 where they took 16.9 ([D018](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). The README says that the time grows with the number of blocks, empty ones included.
- `Log` still refuses times as text. Its error now names `pandas.to_datetime`, which turns them into datetime64.

## [0.5.0] - 2026-12-23

Changes since 0.4.0. Code that ran with 0.4.0 needs no change, unless its `time` holds numbers that span more than ten years, the first entry. With the same seed every estimate, interval, coverage and label is that of 0.4.0.

### Changed

- `Log` raises `ValueError` where `time` holds numbers that span more than ten years. Milliseconds counted from 0 were taken for seconds, and `coverage_check` then ran on decades of empty blocks. Give a log that does span decades as datetime64.
- The README's example passes the user's id as `impression` and resamples users, as the README advises when in doubt, and [docs/example.py](https://github.com/sHyanorn/ope-checks/blob/main/docs/example.py) runs on users who come back.

### Added

- `coverage_check` says when the mean weight lies further from 1 than right probabilities and chance explain, as with propensities of another row or another model. The note is the first in `calibration["notes"]` and names the columns to look at; where the check stops on such a log, the error says the same. On synthetic logs it came with right probabilities on 8 of 315,640. Of the logs whose interval missed the true value, it came on 86% with propensities shifted by one row and on 95% to 100% with those of another model, swapped with the target, clipped at 0.10 or the shares of the actions. No label changes ([D014](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `Interval.mean_weight` and `Interval.mean_weight_range`, the mean of the log's weights and the range that right probabilities keep it in. `calibration` holds both too.
- [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#what-the-check-cannot-see) says what the check cannot see, and what to do about rows that are in the log twice or left out because of their reward, rewards that are not in yet, and probabilities that are the shares of the actions or slightly off. The README says that a label takes the probabilities of the log as right, and that `time` as numbers is in seconds.

## [0.4.0] - 2026-12-23

Changes since 0.2.0. The first four entries can stop code that ran with 0.2.0 or give it other numbers.

### Changed

- `block_interval` raises `ValueError` on two kinds of logs for which 0.2.0 returned an interval. The rows of the log must lie in at least 12 blocks, where it refused only one block, since with fewer its 95% intervals covered less than 90% of the time: take shorter blocks ([D001](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). The log must hold a reward that the target gives weight to, where it returned the interval from 0 to 0 ([D003](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `coverage_check` moves the known value of each data set with the draw of the rows, so that it reads right where rewards are common: at a mean rate of 0.5 it read 0.980 to 0.987 for rows of independent rewards, whose intervals covered 0.942, and now reads 0.934 to 0.947; at rates of a few percent little changes ([D010](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). `calibration["truth_sd"]` holds the spread. With the same seed coverages, labels and `predicted` can differ from those of 0.2.0.
- `coverage_check` draws no synthetic sessions, and says so in a note, where more than half of a log's rows are in impressions that last more than 10 minutes, as when `impression` holds the id of users who return over days ([D009](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)). It solved a session strength from the times of the users' first rows: over 40 synthetic logs of returning users it predicted 0.589 to 0.894 for rows and 0.718 to 0.953 for impressions, and without them 0.847 to 0.894 and 0.951 to 0.953.
- `block_interval` and `coverage_check` raise `ValueError` naming the argument when `n_replicates` or `n_data_sets` is not an integer, such as `n_replicates=1e4`, and `coverage_check` raises one naming the column and the row when the labels of `action` or `impression` cannot be sorted against each other, such as None among strings. They raised `TypeError`, so code that catches it must catch `ValueError`.
- `coverage_check` with IPS resamples rows in time that grows with the rewarded rows or their distinct weights, where it grew with the distinct weights of all rows: on 200,000 rows with a propensity each, 6.4% of them rewarded, it takes 14.8 minutes at the defaults, where it took about a day. With the same seed its replicates of rows for IPS differ from those of 0.2.0, and so, with a reference, do those of impressions drawn after them; their distribution does not ([D002](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- Both functions take less memory. On 1,000,000 rows over a year, `block_interval` with blocks of one minute peaked at 433 MiB, against 8,147 MiB, and `coverage_check` with `units=(10, 60)` at 509 to 551 MiB, against 1,768 to 1,774 MiB ([docs/span-1m.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/span-1m.txt)). On such a span a data set of `coverage_check` took 3.1 to 3.9 seconds with OpenBLAS's default threads on 4 busy CPUs, against 1.0 to 1.1; with `OPENBLAS_NUM_THREADS=1` it took 0.43 seconds of CPU, against 0.46.
- The message "too few impressions per minute" of `coverage_check` says what to do when `impression` was given: leave it out where the rows of an impression lie within a few minutes of each other, and the check measures from their times how they depend on each other.

### Added

- The package is on PyPI as `ope-checks`, as a wheel and a source archive.
- `block_interval(log, minutes="impressions")` resamples the impressions of a log, each with all its rows, in place of blocks of time: users, where `impression` holds the user's id. It gives an interval for a log whose users come back, on which `coverage_check` can read every block length as under-covering ([D011](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `coverage_check(log, intervals={"mine": f})` reads how often intervals of one's own cover: `f` takes a `Log` with the simulated rewards and returns two ends, and the check stops where they do not follow from those rewards ([D012](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- `Interval.ess`, the effective sample size (Σw)² / Σw² of the log's weights, which falls toward the number of the largest weights where a few of them hold most of the weight ([D004](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- Two notes in `coverage_check`'s `calibration`: one when the effective sample size is below 10% of the rows, where a label of adequate cannot be trusted ([D013](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)), and one when no unit can read as adequate with the number of data sets given, such as 200 ([D005](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md)).
- Type annotations on `Log`, `block_interval`, `coverage_check` and the classes they return, with a `py.typed` marker, so that type checkers such as mypy read them from the installed package.
- Python 3.14 among the versions the package is tested on, with numpy 2.3.2, the oldest that has wheels for it.
- [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md) says which id to pass as `impression` where users come back, and what the check read, and the intervals covered, where rewards depend on each other for hours.

### Fixed

- `coverage_check` refuses nan among the labels of `action` or `impression` in a column of objects, such as whole numbers with one missing, and names its row; it took one user's rows for several before.
- `Log` takes a pandas column of pyarrow timestamps with a time zone, and `block_interval` takes `start` and `end` as datetimes, such as a pandas `Timestamp`, both in UTC; they raised `ValueError` ("got dtype object") before.

[0.7.0]: https://github.com/sHyanorn/ope-checks/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/sHyanorn/ope-checks/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/sHyanorn/ope-checks/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/sHyanorn/ope-checks/compare/v0.2.0...v0.4.0
