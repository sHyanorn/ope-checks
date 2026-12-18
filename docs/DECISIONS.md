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
