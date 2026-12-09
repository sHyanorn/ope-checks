# obd_rescore2: two later OBD claims re-scored with the target on its own pairs and with time blocks

[`obd_rescore`](../obd_rescore/README.md) (C1) found that the published code of Saito and Joachims (2022) puts the BTS target's probability of one (item, position) pair on another pair for 238 of 240 pairs, and that with each probability on its own pair their comparison flips. Two later peer-reviewed papers build the target of All the same way. This study scores their claims with the own-pair target, against `R_IPS` (the IPS of the target on the whole random log) as well as `V_on` (the click rate of the BTS log), and with ten-minute blocks in place of rows.

- C3, Cief, Golebiowski, Schmidt, Abedjan and Bekasov (ECIR 2024): "Learned MIPS methods outperform IPS in about 75% of runs", at 10,000 rows. Read as: each learned variant (`LearnEmbedLinear`, `LearnEmbedLinearB`, `LearnEmbedLinearC`) is closer to the reference than IPS in most runs.
- C4, Guzmán Olivares, Schmidt, Golebiowski and Bekasov (AISTATS 2025): CHIPS with the ML approximation "is slightly better (+3%) than MIPS" at 50,000 rows, "+11%" at 100,000 and "+7%" at 500,000. Read as `d = p_C - p_M` > 0, where `p_C` and `p_M` are the shares of runs in which CHIPS ML and MIPS (w/ SLOPE) are closer to the reference than IPS.

Every replication that ran is "reproduced". Primary labels: on All, ten-minute blocks, the own-pair target, against `R_IPS`, C3 "holds" (each learned variant closer than IPS in 312 to 329 of 500 runs) and C4 at 100,000 rows "flips" (`d` = -0.054, 95% interval -0.076 to -0.034). The labels describe the resampling of each protocol within one week of logs, with the references fixed at their full-data values. The replication at 500,000 rows was not run, so "+7%" is not checked.

[`PREREGISTRATION.md`](PREREGISTRATION.md) fixes the claims, references, resampling, rules and run counts. It was committed (`f5218e2`) before any code of either paper ran on the dataset; its Section 4 lists what was seen before. It has no amendment.

## Results

Registered results from one run of commit `08b2af3` (`python -m obd_rescore2.run`, numpy 2.5.4, pandas 3.1.1), stored in [`results/`](results/) by commits `5c419e9` to `f841c84`. The run went block by block from 06:44 UTC on 2026-12-07 to 12:45 UTC on 2026-12-09 ([`results/provenance.json`](results/provenance.json), `events`). Grids have 500 runs per arm, target and size. No run was removed from any comparison, and no comparison has a tie. The numbers below are copied from the records each section names; no code in the repository generates this file.

### Replication

Computed first, with the published target, rows and `V_on` ([`results/replication.json`](results/replication.json)).

- C3, the published job's 150 runs: `LearnEmbedLinear` and `LearnEmbedLinearB` are closer to `V_on` than IPS in 110 runs each and `LearnEmbedLinearC` in 104, within the registered 0.75 ± 0.071 (102 to 123 runs); MIPS (w/ SLOPE) in 98, within 0.65 ± 0.078 (86 to 109). All four "reproduced". Without a label: MIPS 86, SNIPS 83, SwitchDR 74, DM 66, DR 63, so the learned variants have the three largest counts.
- C4, the published loop's 100 runs at each size: each share equals the one read from the paper's Fig. 2 (registration, Section 2; tolerance two binomial standard errors at 100 runs, or 0.02). All "reproduced", and the count of MIPS (w/ SLOPE) equals the printed count ("reproduced").

| Rows | CHIPS ML | MIPS (w/ SLOPE) | CHIPS MAP | `p_C - p_M` |
|---|---|---|---|---|
| 50,000 | 81 of 100 (0.81 ± 0.078) | 78 (0.78 ± 0.083) | 99 (0.99 ± 0.02) | 0.03 |
| 100,000 | 90 (0.90 ± 0.060) | 79 (0.79 ± 0.081) | 100 (1.00 ± 0.02) | 0.11 |

The own-pair target on the same rows is reported without a rule (`c4_own_target`).

### Primary labels

| Claim | Cell | Statistic | Label |
|---|---|---|---|
| C3 | All, 10,000 rows, block arm, own-pair target, against `R_IPS` | `LearnEmbedLinear`, `LearnEmbedLinearB` and `LearnEmbedLinearC` closer than IPS in 312, 329 and 328 of 500 runs; lower ends of the 95% Wilson intervals 0.581, 0.615 and 0.613 | holds |
| C4 | All, 100,000 rows, block arm, own-pair target, against `R_IPS` | CHIPS ML closer than IPS in 61 of 500 runs (`p_C` = 0.122), MIPS (w/ SLOPE) in 88 (`p_M` = 0.176); `d` = -0.054 (-0.076 to -0.034) | flips |

In C4's cell, 61 runs have both closer than IPS, 0 CHIPS ML only, 27 MIPS (w/ SLOPE) only and 412 neither; CHIPS ML is closer than MIPS (w/ SLOPE) in 0.098 of runs ([`results/c4.json`](results/c4.json)).

### C3, every cell

Runs of 500 in which each learned variant is closer to the reference than IPS (IPS is closer in the others), and the labels. The claim "flips" if any variant flips, "holds" if all three hold, and is "undecided" otherwise ([`results/c3.json`](results/c3.json), [`results/labels.json`](results/labels.json)).

| Arm | Target | Reference | `LearnEmbedLinear` | `LearnEmbedLinearB` | `LearnEmbedLinearC` | Label |
|---|---|---|---|---|---|---|
| rows | published | `V_on` | 366, holds | 364, holds | 367, holds | holds |
| rows | published | `R_IPS` | 334, holds | 332, holds | 340, holds | holds |
| blocks | published | `V_on` | 392, holds | 376, holds | 373, holds | holds |
| blocks | published | `R_IPS` | 352, holds | 347, holds | 356, holds | holds |
| rows | own-pair | `V_on` | 215, flips | 226, flips | 243, undecided | flips |
| rows | own-pair | `R_IPS` | 258, undecided | 270, undecided | 273, holds | undecided |
| blocks | own-pair | `V_on` | 298, holds | 311, holds | 311, holds | holds |
| blocks | own-pair | `R_IPS` | 312, holds | 329, holds | 328, holds | holds |

Mean over runs of `(estimate - V_on) / V_on`, rows arm: IPS -0.396 and the learned variants -0.327 to -0.305 with the published target; -0.068 and -0.278 to -0.251 with the own-pair target (`c3.json`, `mean_error_over_v_on`, with every other mean error). Block runs hold 4,768 to 15,651 rows.

### C4, every cell

`d = p_C - p_M` over 500 runs, with the 95% interval of Newcombe's method 10 for paired proportions: "holds" if it lies above 0, "flips" if below, "undecided" otherwise. CHIPS MAP in place of CHIPS ML is the secondary comparison ([`results/c4.json`](results/c4.json), [`results/labels.json`](results/labels.json)).

| Rows | Arm | Target | Reference | `p_C` | `p_M` | `d` (95% interval) | Label | MAP: `p_C` | MAP: `d` (95% interval) | MAP: label |
|---|---|---|---|---|---|---|---|---|---|---|
| 50,000 | rows | published | `V_on` | 0.816 | 0.760 | 0.056 (0.031 to 0.081) | holds | 0.992 | 0.232 (0.195 to 0.271) | holds |
| 50,000 | rows | published | `R_IPS` | 0.398 | 0.524 | -0.126 (-0.160 to -0.092) | flips | 0.000 | -0.524 (-0.567 to -0.480) | flips |
| 50,000 | blocks | published | `V_on` | 0.778 | 0.718 | 0.060 (0.030 to 0.090) | holds | 0.970 | 0.252 (0.212 to 0.293) | holds |
| 50,000 | blocks | published | `R_IPS` | 0.518 | 0.610 | -0.092 (-0.129 to -0.055) | flips | 0.014 | -0.596 (-0.638 to -0.551) | flips |
| 50,000 | rows | own-pair | `V_on` | 0.076 | 0.122 | -0.046 (-0.067 to -0.028) | flips | 0.798 | 0.676 (0.632 to 0.714) | holds |
| 50,000 | rows | own-pair | `R_IPS` | 0.144 | 0.206 | -0.062 (-0.085 to -0.041) | flips | 0.698 | 0.492 (0.444 to 0.536) | holds |
| 50,000 | blocks | own-pair | `V_on` | 0.196 | 0.236 | -0.040 (-0.063 to -0.018) | flips | 0.804 | 0.568 (0.519 to 0.611) | holds |
| 50,000 | blocks | own-pair | `R_IPS` | 0.262 | 0.296 | -0.034 (-0.057 to -0.011) | flips | 0.716 | 0.420 (0.369 to 0.467) | holds |
| 100,000 | rows | published | `V_on` | 0.902 | 0.796 | 0.106 (0.078 to 0.136) | holds | 1.000 | 0.204 (0.170 to 0.242) | holds |
| 100,000 | rows | published | `R_IPS` | 0.254 | 0.424 | -0.170 (-0.205 to -0.135) | flips | 0.000 | -0.424 (-0.468 to -0.381) | flips |
| 100,000 | blocks | published | `V_on` | 0.842 | 0.758 | 0.084 (0.057 to 0.112) | holds | 0.994 | 0.236 (0.200 to 0.275) | holds |
| 100,000 | blocks | published | `R_IPS` | 0.384 | 0.516 | -0.132 (-0.167 to -0.096) | flips | 0.000 | -0.516 (-0.560 to -0.472) | flips |
| 100,000 | rows | own-pair | `V_on` | 0.016 | 0.030 | -0.014 (-0.029 to -0.003) | flips | 0.828 | 0.798 (0.759 to 0.830) | holds |
| 100,000 | rows | own-pair | `R_IPS` | 0.060 | 0.104 | -0.044 (-0.065 to -0.026) | flips | 0.648 | 0.544 (0.498 to 0.586) | holds |
| 100,000 | blocks | own-pair | `V_on` | 0.066 | 0.096 | -0.030 (-0.048 to -0.015) | flips | 0.772 | 0.676 (0.630 to 0.715) | holds |
| 100,000 | blocks | own-pair | `R_IPS` | 0.122 | 0.176 | -0.054 (-0.076 to -0.034) | flips | 0.642 | 0.466 (0.416 to 0.512) | holds |

- The counts behind each `d` and the head-to-head share are in `c4.json` (`both`, `chips_only`, `mips_only`, `neither`, `chips_closer_than_mips`).
- Mean over runs of `(estimate - V_on) / V_on`: CHIPS ML -0.302 to -0.294 and CHIPS MAP -0.003 to 0.010 in every cell; IPS -0.399 to -0.391 with the published target and -0.059 to -0.052 with the own-pair target (`mean_error_over_v_on`).
- Block runs hold 39,451 to 65,387 rows at 50,000 and 79,115 to 122,634 at 100,000.

### References

The mean of `R_IPS,t / V_on` over the 500 runs of each stream and target, with the 2.5th and 97.5th percentiles, for the stream's mean target, over 10,000 replicates of ten-minute blocks drawn jointly in both logs ([`results/references.json`](results/references.json)).

| | Published target | Own-pair target |
|---|---|---|
| C3 (stream 12345) | 0.601 (0.546 to 0.661) | 0.948 (0.866 to 1.033) |
| C4 (stream 0) | 0.601 (0.547 to 0.661) | 0.948 (0.866 to 1.033) |

`V_on` is 0.004953 (0.004876 to 0.005032). C3's stream is C1's, and its intervals equal C1's on All.

### Checks

- The stop checks ([`results/checks.json`](results/checks.json)) found the registered row counts (1,374,327 random, 12,357,200 BTS), items, positions and week, and stopped nothing.
- The run stops unless both papers' code is at the registered commits and each environment reads the registered prior file. Before any label of the grids it checks that obp read every row of the random log, that each grid holds every run, arm and target once with the number of rows drawn for it, and that the grids repeat the replications' IPS (C3, runs 0 to 149) and IPS, MIPS and MIPS (w/ SLOPE) (C4, runs 0 to 99) (`run.py`).
- As in C1, no value among 2.1 million decimal strings parses differently from Python's `float()` in any of three `float_precision` modes (`provenance.json`, `study.float_parsing`). No job was paused.

## Reading

- C3 holds in every cell but the rows arm with the own-pair target, where it flips against `V_on` and is undecided against `R_IPS`. The primary label reads the claim as "most runs"; 75% is a size, checked in the replication only.
- Section 4 of the registration expected, from the code and published numbers with no run, CHIPS ML near 0.70 of `V_on` whatever the target, and so ahead of IPS against `V_on` with the published target (IPS near 0.60 of `V_on`) and not with the own-pair target (near 0.95). The run gives CHIPS ML mean errors of -0.302 to -0.294 and that pattern of labels.
- With the published target, C4 also flips against `R_IPS` at both sizes and in both arms, and CHIPS MAP is closer to `R_IPS` than IPS in at most 7 of 500 runs. With the own-pair target, CHIPS MAP holds in every cell.
- "Flips" shows that the published comparison depends on the target and the reference, not that CHIPS is worse than MIPS (w/ SLOPE) in general.
- "+3%" and "+11%" as sizes are checked in the replication only (3 and 11 points, as printed); "+7%" has no result.

## Run it

```
obd_rescore2/setup.sh ~/.cache/ope-checks/rescore2    # both papers' code and the three environments
~/.cache/ope-checks/rescore2/envs/study/bin/python -m obd_rescore2.run
```

The run downloads the dataset archive (413 MB) and verifies its SHA-256. It runs one adapter process at a time, up to 3 GiB each; the registered run took 49.4 CPU hours. The same command resumes a stopped run; `--through BLOCK` stops after a block, and `--through replication_c4_500000` adds the replication at 500,000 rows, with up to 8 GiB, which then runs after the grids and labels. `results/provenance.json` records the commits, versions, packages and file hashes used. The tests (`pytest obd_rescore2`, `RESCORE2_DIR` set to the directory given to `setup.sh`) use synthetic logs only.

## Limits

- The labels describe the resampling of each protocol within one week of logs, with the references fixed at their full-data values; how they would change with another week is not estimated.
- `R_IPS` differs from the value of the target by its sampling error. It is computed on the random log from which every run draws its rows, so each run's IPS is centred on it; how far this favours IPS against `R_IPS` is not estimated.
- Intervals and block runs rest on ten-minute blocks. A block run of C3 draws 7 blocks, at most 70 minutes of the week.
- Both papers' environments are reconstructed from pins and commit dates.
- The learned variants and CHIPS are not bit-reproducible, so their replications rest on tolerances.
- The replication of C4 at 500,000 rows was not run (Sections 9 and 10 of the registration allow this), so "+7%" is not checked.
- The reading of "+3%" rests on the labels of the paper's Fig. 2, one of them (CHIPS ML's 0.90 at 100,000) inferred.
- The run counts rest on timings on synthetic logs, whose user features have fewer categories than OBD's.
- A resumed adapter checks only the last line it had written (C1's last limit). Each grid ran as one job from a single start (`provenance.json`, `events`), so no grid record was resumed.
