# ope-checks

[![CI](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sHyanorn/ope-checks/actions/workflows/ci.yml?query=branch%3Amain)

## Intervals for your own log

The package `ope_checks` computes block-bootstrap intervals for off-policy estimates (IPS and SNIPS) from a log of your own, as the studies below do, and checks how often they cover on simulated rewards for its rows. It needs only numpy; the example below also reads its log with pandas and pyarrow (`pip install pandas pyarrow`).

```
pip install "ope-checks @ git+https://github.com/sHyanorn/ope-checks"
```

The package is not on PyPI yet, so this installs main.

```python
import pandas as pd
from ope_checks import Log, block_interval, coverage_check

df = pd.read_parquet("bandit_log.parquet")
log = Log(
    reward=df.click,
    time=df.timestamp,
    propensity=df.pscore,
    target=df.new_policy_prob,
    action=df.item_id,
    impression=df.request_id,  # df.user_id where a user can have several rounds
)
ci = block_interval(log, minutes=10, seed=7)
print(f"IPS {ci.estimate:.5f}, 95% interval {ci.low:.5f} to {ci.high:.5f}")
print(f"{ci.blocks:,} blocks of 10 minutes, ess {ci.ess:,.0f} of {len(log):,} rows")
for unit, c in coverage_check(log, units=(10, 60), seed=7, n_data_sets=308).items():
    print(unit, round(c.coverage, 3), c.wilson, c.label)
```

[docs/example.py](https://github.com/sHyanorn/ope-checks/blob/main/docs/example.py) runs `block_interval` and `coverage_check` on a synthetic log of two days, so it needs no log of your own.

`block_interval` needs the rows of the log in at least 12 blocks: with fewer, nominal 95% intervals covered less than 90% of the time ([decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md#d001-block_interval-needs-rows-in-at-least-12-blocks)). From 12 to 48 blocks they still cover less than 95% on logs of independent rewards: 0.910 at 12 blocks, 0.928 at 24 and 0.942 at 48 with about 20 rewards a block, and 0.888 at 12 with about two.

`ess` is the effective sample size of the log's weights, (Σw)² / Σw², which is the number of rows when the weights are all equal; `block_interval` sets no threshold on it ([decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md#d004-interval-gives-the-effective-sample-size-of-the-logs-weights)). When `ess` is well below the number of rows, the estimate rests on the few rows with the largest weights, so run `coverage_check` to see whether the intervals still cover.

`coverage_check` keeps the rows, draws rewards of 0 or 1 at each action's rate, with the dependence that the log's rewards show, and labels each unit, here blocks of 10 and 60 minutes, by how often its 95% intervals hold the known value: adequate when the 95% Wilson interval of that share lies within 0.925 to 0.975. The 308 data sets of the example can show that a unit is adequate: no number of data sets below 274 can show that, and every number from 308 can. At 308 only a count of 294 reads adequate, so a unit whose intervals cover exactly 95% reads adequate in about 1 run in 10, and at 1,000 data sets in about 9 in 10. The model, its limits and the study's draws are in [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md).

On a log of 1,000,000 rows with 6.4% of them rewarded, the 308 data sets of the example took 11.7 seconds on a shared machine of 4 CPUs ([timing-1m.txt](https://github.com/sHyanorn/ope-checks/blob/main/docs/timing-1m.txt)). Adding `"rows"` to `units` checks the resampling of rows too, at about 3.7 seconds a data set on that log, about 19 minutes for 308. What each label tells you to do ([decision log](https://github.com/sHyanorn/ope-checks/blob/main/docs/DECISIONS.md#d006-the-readme-says-what-each-label-means-for-minutes-and-ranks-no-lengths)):

- adequate: its intervals covered as 95% intervals should under the simulated dependence, within impressions and synthetic sessions of 1 to 10 minutes and without drift ([Limits](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#limits)); pass this length to `block_interval`.
- under-covers: its intervals held the known value too rarely on the simulated rewards; pass another length.
- over-covers: its intervals held the known value too often on the simulated rewards, so they are wider than 95% intervals need to be.
- unresolved: run `coverage_check` again with more data sets than the example's 308. More data sets can still leave a length unresolved: at 1,000, [docs/example.py](https://github.com/sHyanorn/ope-checks/blob/main/docs/example.py) reads blocks of 10 and 60 minutes unresolved.

When one user can have several rounds in the log, pass the user's id as `impression` and add `"impressions"` to `units`. Without the id the check takes rounds of one user on different days as independent: on ten synthetic weeks of users who return at any time it read 0.933 to 0.956 for rows and blocks of 10 and 60 minutes, whose intervals covered 0.855 to 0.863 of 600 such weeks, and with the id 0.832 to 0.887. What to do when every length reads under-covers is in [docs/intervals.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#users-who-come-back).

The check draws no drift and no dependence between impressions more than 10 minutes apart. On synthetic weeks whose click rate follows an hourly factor it read 0.932 to 0.951 for blocks of 10 to 180 minutes, whose intervals covered the target's value over many such weeks in 0.705 to 0.785 of them ([Limits](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md#limits)).

## The studies

Pre-registered checks of published off-policy evaluation results on the [Open Bandit Dataset](https://research.zozo.com/data.html). Off-policy evaluation estimates the click rate of one recommendation policy, the target, from the logs of another; IPS (inverse propensity scoring) does it by weighting each logged click by the target's probability of the shown item over the logging policy's. In this dataset ZOZOTOWN served the same week, 24 to 30 November 2019, in three campaigns (All, Men's, Women's), with a uniform random policy and with Bernoulli Thompson sampling (BTS). An estimate of BTS made from the random log can therefore be checked against `V_on`, the click rate of the BTS log. Published comparisons evaluate a target built from BTS's published Beta prior, which is not the policy deployed that week (H1 below); `R_IPS`, the IPS of that target on the whole random log, is an unbiased estimate of the target's own value.

Three results:

1. **A published MIPS result does not hold with the target on its own pairs.** Saito and Joachims (ICML 2022) report that "MIPS (w/ SLOPE) outperforms IPS in about 80% of the simulation runs" on All. Their code reproduces it: MIPS (w/ SLOPE) is closer to `V_on` in 120 of 150 runs (0.80, 95% interval 0.73 to 0.86). That code applies the target's probability of one (item, position) pair to another pair for 238 of the 240 pairs ([registration](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/PREREGISTRATION.md), Section 2.1). With each probability on its own pair, rows and `V_on` as published, MIPS (w/ SLOPE) is closer to `V_on` in 16 of 500 runs. In the registered primary cell (ten-minute blocks in place of rows, scored against `R_IPS`) it is closer in 91 of 500 (IPS share 0.818, 0.782 to 0.849): label "flips". With the own-pair target the label is "flips" on all 3 campaigns, with rows or blocks, against both references ([`c1.json`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/results/c1.json), [`labels.json`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/results/labels.json)). The code of two later papers builds the target the same way; in the same primary cell a reproduced CHIPS result (AISTATS 2025) also flips, and learned MIPS (ECIR 2024) stays closer than IPS in most runs ([`obd_rescore2`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/README.md)).
2. **A published BLUE claim is contradicted at the full size of the data.** Jeunen (RecSys 2025) reports on Men's that "BLUE remains unbiased". The published notebook reproduces to within 1.9e-15. On the full data BLUE is 0.00669, IPS 0.00601 and `V_on` 0.00674. IPS is unbiased for the target's value, which `V_on` is not, so an unbiased BLUE would leave BLUE minus IPS centred on 0; over 2,000 replicates of ten-minute blocks it lies between 0.000107 and 0.000898 (2.5th to 97.5th percentile), away from 0: label "contradicted", with the reward model and the target fixed ([`c2.json`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/results/c2.json), [`replication.json`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/results/replication.json)).
3. **Under the dependence the logs imply, intervals that resample rows cover less than 95%.** A semi-synthetic study keeps the logged rows and draws clicks with known dependence. With the dependence solved from published statistics of the real logs (scenario M, an upper reading), nominal 95% intervals of the IPS ratio (IPS over `V_on`) that resample rows, as the Open Bandit Pipeline does, cover 0.866 (0.855 to 0.876) on All and 0.846 (0.834 to 0.856) on Women's; ten-minute blocks cover 0.951 on both ([`cells.md`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/results/cells.md), lines 71, 74, 263, 266). With a scenario fitted to direct measurements of the real clicks, rows cover 0.905 on All (under-covers) and 0.922 on Women's (unresolved), which the extension's registration counts against the row result on Women's ([extension](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/results/extension/cells.md), lines 7, 327).

Main limit: every result comes from one week of one site's logs, and the labels describe resampling or simulation within that week, not how the comparisons would come out on other data.

## Results

`obd_rescore` (results 1 and 2): registration [`78c077a`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/PREREGISTRATION.md), committed before any code of the published comparisons ran on the dataset; results from one run of `d30353f`; every cell, on all three campaigns, in [its README](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/README.md).

`obd_coverage` (result 3): registration [`f507c89`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/PREREGISTRATION.md), committed before any code; 576 cells of 4,000 simulated data sets each; extension registered later ([`af7e615`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/EXTENSION.md)). Both were written with the results of `obd` known, so with respect to `obd` they are post hoc ([README](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/README.md)).

`obd_rescore2`: registration [`f5218e2`](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/PREREGISTRATION.md), committed before any code of either paper ran on the dataset; results from one run of `08b2af3`. It re-scores two later claims whose code builds the target of All as in result 1. The published code reproduces each share it was checked against: in Cief et al. (ECIR 2024), C3, the three learned MIPS variants are closer to `V_on` than IPS in 104 to 110 of 150 runs ("about 75%"); in Guzmán Olivares et al. (AISTATS 2025), C4, CHIPS ML is closer in 81 and 90 of 100 runs and MIPS (w/ SLOPE) in 78 and 79 at 50,000 and 100,000 rows, the shares read from the paper's figure. In the primary cells (ten-minute blocks, own-pair target, against `R_IPS`), C3 "holds" in the registered reading "most runs" (each variant closer than IPS in 312 to 329 of 500 runs) and C4 at 100,000 rows "flips" (CHIPS ML closer than IPS in 61 of 500 runs, MIPS (w/ SLOPE) in 88; difference -0.054, 95% interval -0.076 to -0.034). The replication at 500,000 rows was not run, so the published "+7%" is not checked. Every cell is in [its README](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore2/README.md).

Write-up of `obd_rescore` and `obd_rescore2`: the technical report [A Pre-Registered Re-Scoring of Published Off-Policy Evaluation Results on the Open Bandit Dataset](https://github.com/sHyanorn/ope-checks/blob/main/obd_rescore/report.pdf), not peer-reviewed.

### `obd`: how much of a gap comes from the evaluation target

On Men's the standard benchmark's IPS estimate of BTS is about 0.89 of `V_on`. The study asks how much of that gap comes from the target. On the two confirmatory campaigns it found no gap to explain. Registration [`08ab8da`](https://github.com/sHyanorn/ope-checks/blob/main/obd/PREREGISTRATION.md); confirmatory results from one run of `11e9340`, Men's from `581b29d`, in [`obd/results/`](https://github.com/sHyanorn/ope-checks/tree/main/obd/results/), with intervals (2.5th to 97.5th percentile) from 10,000 replicates of ten-minute blocks.

| | All | Women's | Pooled | Label |
|---|---|---|---|---|
| H1: distance of the published prior from the BTS log's hourly choices, against its noise floor | 0.526 against 0.136 | 0.527 against 0.115 | | inconsistent (the prior is not the deployed policy) |
| H3: IPS ratio under the published prior | 0.948 (0.867 to 1.033) | 1.004 (0.917 to 1.099) | 0.974 (0.915 to 1.036) | no shortfall shown |
| H4: `rho`, BTS shares times random-log click rates by item, position and 3-hour period, over `V_on` | 1.031 (0.932 to 1.128) | 1.062 (0.974 to 1.158) | 1.045 (0.978 to 1.114) | not distinguishable from the on-policy value |
| H4: `d` = `rho` minus the IPS ratio | 0.083 (-0.019 to 0.182) | 0.058 (-0.031 to 0.147) | 0.072 (0.002 to 0.139) | no change shown; pooled: raises the estimate |

H4, the primary proposition, measures the gap only where H3 finds one. Men's, where the gap was seen, is the development campaign and enters no verdict: IPS ratio 0.891 (0.790 to 1.005) ([`men.json`](https://github.com/sHyanorn/ope-checks/blob/main/obd/results/men.json)). H2, H5 to H7, the SNIPS rows, every width of H4 and the post hoc analyses are in [docs/obd-results.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md) and [`obd/posthoc/`](https://github.com/sHyanorn/ope-checks/blob/main/obd/posthoc/README.md).

## Method

Each study has a registration; readings fixed later are in amendments files (`obd`, `obd_rescore`), and departures of the code in [`obd_coverage/DEPARTURES.md`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/DEPARTURES.md). Post hoc analyses are labelled and change no registered label; neither later study changes a registered file, result or label of `obd`.

Clicks cluster in time, so `obd` and `obd_rescore` resample ten-minute clock blocks in place of rows. `obd_rescore` runs the published code through adapters, each in its own locked environment. `obd_coverage` compares rows, impressions and blocks of 5 to 180 minutes as resampling units on simulated clicks.

Code layout: [`obd`, `obd_rescore`](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md#layout), [`obd_coverage`](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/README.md#reproduce), [`ope_checks`](https://github.com/sHyanorn/ope-checks/blob/main/docs/intervals.md). Write-up: the [technical report](https://github.com/sHyanorn/ope-checks/blob/main/obd/report.pdf). MIT licence.

## Reproduce

```
pip install -e ".[study]"
python -m obd.run men                 # development campaign, about 4 minutes
python -m obd.run all women           # confirmatory campaigns and the pooled unit
python -m obd.posthoc.run             # post hoc analyses
python -m obd.run --check all women   # only the stop checks, which read no click

obd_rescore/setup.sh ~/.cache/ope-checks/rescore
~/.cache/ope-checks/rescore/envs/study/bin/python -m obd_rescore.run   # 13 h 25 min with 4 processes
```

The coverage study's commands (about 4 CPU hours, and 8 for the extension) are in [its README](https://github.com/sHyanorn/ope-checks/blob/main/obd_coverage/README.md#reproduce). The first run of `obd` downloads the dataset archive (413 MB) and the prior file to `~/.cache/ope-checks/obd` (`--data-dir` to change) and verifies their SHA-256. In a reproduction made outside the repository, the committed results of `obd` reproduce byte for byte with numpy 2.5.3 and pandas 3.0.5 ([other versions](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md#reproducing-with-other-pandas-versions)). `pip install -e ".[study,dev]"` adds `pytest`, `ruff` and `mypy`; the tests use synthetic logs only. The studies run from the root of the checkout, and the `study` extra needs Python 3.12 or later; the package that is installed holds only `ope_checks`.

## Limits

- One week of one site's logs; the labels describe resampling or simulation within it.
- `obd_rescore`: the references are fixed at their full-data values and the reward model is fitted once; "contradicted" is not an asymptotic statement. No label shows that MIPS (w/ SLOPE) is worse in general. `R_IPS` is itself an estimate from the random log, with its own sampling error. On Men's BLUE is still closer to `V_on` than each of the five other estimates on the full data, as published; "contradicted" concerns its gap to IPS, the unbiased estimate of the target's value.
- `obd_coverage`: the simulated dependence is not shown to be the real one; M gives all of the variance ratio to dependence, and several strengths were cut back. On Women's the ten-minute intervals of `obd` are not shown to cover.
- `obd`: All is not a clean hold-out from Men's, since all 34 Beta parameter pairs of Men's occur among the 80 of All (post hoc). Before the registration, three public repositories had already estimated BTS against targets built from the BTS logs ([details](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md#earlier-public-work-on-the-evaluation-target)).
- The technical report is not peer-reviewed.

Every limit of `obd` is in [docs/obd-results.md](https://github.com/sHyanorn/ope-checks/blob/main/docs/obd-results.md#limits); the other studies list theirs in their READMEs.
