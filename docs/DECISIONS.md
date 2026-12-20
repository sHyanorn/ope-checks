# Decisions

Decisions about the package `ope_checks`, newest last. The studies record theirs in their registrations, amendments and departures.

## D001 `block_interval` needs rows in at least 12 blocks
- Date: 2026-12-18
- Decision: `block_interval` raises `ValueError` when the rows of the log lie in fewer than 12 blocks; before, it refused only a log in one block. 12 is the fewest blocks, of 8, 10 and 12, at which a nominal 95% interval covered at least 90% of the time in the measurement below. The error names the count and points to shorter blocks and to `coverage_check`, which still takes any block length with rows in two blocks or more
- Rationale: with few blocks the percentile interval is too narrow even when rewards are independent. The measured coverage follows that of an interval of 1.96 plug-in standard errors around the mean of B normal values, P(|T| < 1.96 sqrt((B - 1) / B)) for T of a t distribution with B - 1 degrees of freedom (last column). Each of 20,000 logs per count has 500 rows per block of 10 minutes at uniform times, 10 actions drawn uniformly, rewards drawn independently at rates 0.02 to 0.06 by action, and a fixed target; its interval of 10,000 replicates covers if it holds the target's mean reward. With 50 rows per block, about two rewards, 12 blocks covered 0.888 (standard error 0.004, 5,000 logs)
- Alternatives: a warning (it passes unnoticed in a pipeline); a wider interval with a t factor (`block_interval` would no longer give the intervals of the studies)

| Blocks with rows | Coverage | Standard error | Normal theory |
|---|---|---|---|
| 3 | 0.750 | 0.003 | 0.749 |
| 6 | 0.858 | 0.002 | 0.866 |
| 8 | 0.883 | 0.002 | 0.891 |
| 10 | 0.897 | 0.002 | 0.904 |
| 12 | 0.910 | 0.002 | 0.913 |
| 24 | 0.928 | 0.002 | 0.932 |
| 48 | 0.942 | 0.002 | 0.942 |

## D002 `coverage_check` resamples rows for IPS from the rewarded rows alone
- Date: 2026-12-18
- Decision: with `estimator="ips"`, a replicate of rows draws only its rewarded rows. Where the m rewarded rows have fewer than a quarter as many distinct weights as rows, it draws a multinomial over those weights and one cell for every row without reward, since a cell costs about four draws; otherwise it draws K ~ Binomial(n, m / n), how many of its n rows are rewarded ones, and then K rewarded rows with replacement, each as likely. With SNIPS, and in the studies, rows are resampled as before, by a multinomial over the distinct weights with and without reward, so `golden.json` and the results of `obd_coverage` stay as they are. With the same seed the replicates of rows for IPS differ from those of 0.2.0, and so, with a reference, do those of impressions drawn after them
- Rationale: a resample of rows draws counts N ~ Multinomial(n; 1/n, ..., 1/n), and IPS is the sum of w<sub>i</sub> N<sub>i</sub> over the rewarded rows divided by n, which is fixed. Merging the cells of the rows without reward leaves the joint distribution of the other counts as it is; and the counts of the rewarded rows sum to K ~ Binomial(n, m / n) and, given K, are Multinomial(K; 1/m, ..., 1/m), the counts of K uniform draws among them. So IPS has the same distribution either way. The time of a replicate grows with m or with the distinct weights of the rewarded rows, where it grew with all distinct weights: on 200,000 rows with a propensity each, the check at its defaults took 14.8 minutes with 6.4% of rows rewarded, against about a day before (docs/intervals.md)
- Alternatives: the multinomial alone, which took 0.58 seconds for 2,000 replicates on 200,000 rows with a weight each and 2.1% rewards, against 0.15 seconds for the draws; the draws alone, which took 0.12 seconds on the log of `docs/example.py` (10 weights, 2,754 rewards), against under 0.01 seconds before

## D003 `block_interval` needs a reward that the target gives weight to
- Date: 2026-12-19
- Decision: `block_interval` raises `ValueError` when no row of the log has a reward that the target gives weight to, with the message of `coverage_check`. Before, it returned the estimate 0 with the interval from 0 to 0, since every replicate is 0
- Rationale: a log whose rewards are all 0, or whose rewarded rows the target never chooses, gives every replicate the value 0, and an interval of width 0 reads as a certainty that the log does not hold. `coverage_check` already refused such a log
- Alternatives: the interval from 0 to 0 with a warning (it passes unnoticed in a pipeline, as in D001)

## D004 `Interval` gives the effective sample size of the log's weights
- Date: 2026-12-19
- Decision: `block_interval` returns `ess`, (Σw)² / Σw² over the weights w of the log's rows (Kish's effective sample size), as the last field of `Interval`. It is the number of rows when the weights are equal and falls toward 1 as one weight outgrows the rest: 1.0005 on 120 rows with weights of 1 and one propensity of 1e-6, a weight of 500,000. It stops nothing
- Rationale: where the target favours actions that the logging policy rarely took, a few rows hold most of the weight, and the estimate rests on whether those rows were rewarded; nothing in the result showed it
- Alternatives: a `ValueError` or a warning below a threshold (no threshold suits logs of every size, and a warning passes unnoticed in a pipeline, as in D001)

## D005 `coverage_check` notes when no unit can read as adequate
- Date: 2026-12-19
- Decision: `coverage_check` adds a line to `calibration["notes"]` when no count of covering intervals among `n_data_sets` has its Wilson interval within 0.925 to 0.975, so that no unit can read as adequate. `reading.can_be_adequate(n)` decides it by trying every count from 0 to n. It changes no label
- Rationale: at coverages near 0.95 the Wilson interval of 200 data sets, the number in the README's example, is wider than the band, so a block length that covers well reads as unresolved at best, and nothing in the result said why. No number of data sets below 274 can give adequate; from 274 to 307 some numbers can, each at one count (300 only with 287 covering); every number from 308 can
- Alternatives: a `ValueError` below 274 (200 data sets still show that a unit under-covers, in a fifth of the time of the default 1,000); the example at 308 data sets (half as long again for a first run)

## D006 The README says what each label means for `minutes` and ranks no lengths
- Date: 2026-12-20
- Decision: the README tells the reader to pass `block_interval` a block length that `coverage_check` labels adequate, says that a length labelled under-covers gave intervals too narrow on the simulated rewards and that an unresolved one needs more data sets (D005), and gives the time of the example's 200 data sets on 1,000,000 rows from docs/timing-1m.txt. It names no rule for choosing among lengths that read adequate
- Rationale: docs/example.py, with 1,000 data sets, labels rows under-covers and blocks of 10 and 60 minutes unresolved, and nothing said which `minutes` to take. A label holds for rewards drawn at the log's own rates with dependence only within impressions and synthetic sessions of 1 to 10 minutes, and without drift (docs/intervals.md, Limits), so it shows how a length covers under that dependence and not under dependence over longer spans, which the check does not draw. Of several lengths that read adequate the shortest is the one whose blocks would cut most of such longer dependence, so the check gives no ground to prefer it
- Alternatives: the shortest length that reads adequate (the reason above); a block length estimated from the rewards, as arch's `optimal_block_length` (Politis and White) does (a method of its own, which the check does not measure)
- Amended 2026-12-20: the README gives each label as a line with what to do next. Adequate is adequate under the simulated dependence, within impressions and synthetic sessions of 1 to 10 minutes and without drift, the condition this decision gave only in its rationale; under-covers says that the intervals held the known value too rarely on the simulated rewards, which is what the label measures, where it said that they were too narrow; over-covers, which it left out, says that they held it too often and are wider than 95% intervals need to be; unresolved, and a run of fewer data sets in which no length reads adequate, tell the reader to run `coverage_check` again with 308 data sets or more, about 19 minutes on 1,000,000 rows from docs/timing-1m.txt, and that a length can still read unresolved, as blocks of 10 and 60 minutes do in docs/example.py at 1,000 (D005)
- Amended 2026-12-20, again: the example checks blocks of 10 and 60 minutes alone, `units=(10, 60)`, with 308 data sets, the fewest from which every number can read adequate, in 11.7 seconds on 1,000,000 rows (docs/timing-1m.txt); with rows and 200 data sets it took about 12 minutes and could not show a length adequate. The README says that adding rows to `units` checks them too at about 3.7 seconds a data set, and unresolved tells the reader to run again with more data sets than 308. It still names no rule for choosing among lengths that read adequate

## D007 `coverage_check` notes dependence longer than its sessions
- Date: 2026-12-20
- Decision, kept only if the run below meets its rule: `coverage_check` computes R, the variance of IPS when blocks of m minutes are resampled over its variance when rows are, to first order from the sums of w r / Σ w r - 1 / n over each block and over each row, for the log and for each data set of the dependent scenario. When the log's R is above the 99th percentile of the data sets' (`numpy.nanquantile`, linear), it adds a note to `calibration["notes"]` and every unit of the dependent scenario reads "unresolved"; `calibration["long_dependence"]` holds m, the log's R and that percentile. m is 360 minutes; where the log's rows span less than 12 times 360 minutes, m is the span in whole minutes over 12, rounded down, the longest length that still gives 12 blocks. Each log of the run spans 7 days, so the run takes 360. The note reads: "the variance of IPS over blocks of {m} minutes, over its variance over rows, is {R:.3g} in the log and at most {percentile:.3g} in 99% of the simulated data sets: the log has dependence longer than the simulated sessions, or drift, which the check does not draw, so every unit reads as unresolved"
- Rationale: the check draws dependence within impressions and synthetic sessions of 1 to 10 minutes. On synthetic weeks whose click rate follows an hourly factor or drifts within the day it read 0.932 to 0.961 while the intervals of blocks of 10 to 180 minutes covered 0.705 to 0.785 under the factor and those of 10 minutes 0.907 under the drift (docs/longdep.txt), and nothing in its result said so. Such dependence makes the variance over long blocks larger than over rows, by more than the data sets drawn without it show. 360 minutes spans the hours over which the hourly factor stays correlated and a quarter of a day of drift, and gives 28 blocks in a week; with fewer than 12 blocks R varies too much from log to log to tell anything, as intervals of fewer blocks cover too rarely (D001). Where the simulation matches a log without longer dependence, the 99th percentile flags about one log in 100; with fewer than 100 data sets it lies near their largest R, and the share flagged nears one in the number of data sets plus one
- Alternatives: drawing the longer dependence in the simulation (one log does not show its form); a fixed bound on R (it would not follow how much R varies on the log's own rows and short dependence)
- Rule for the run, fixed before it:
  - Fresh seeds, none used in OC7 or in step 5: 100 logs each of scenario C (impression dependence only), L (hourly factor) and D (daily drift), as defined in docs/longdep.py.
  - The note stays only if it fires on at most 3 of the 100 C logs and on at least 50 of the 100 D logs. Otherwise the code is reverted, D007's result says so, and only the README text of step 5 stands.
  - The rates for C, L and D are reported whatever they are; no other m, threshold or scenario is tried under D007.
- Run: `python docs/longnote.py X 100` for X of C, L and D: the rows from the seed 20261220, the clicks of log k from [20261220, 1, s, k] and `coverage_check` with units (10, 60), 308 data sets, 2,000 replicates and the seed [20261220, 2, s, k], where s is the code of the letter X. The seeds used before, in OC7 and in step 5 (docs/longdep.txt): rows 2026; clicks [7, s], [99, s, k] and [5, s]; intervals [i, m]; `coverage_check` 7
- Result: not yet run
