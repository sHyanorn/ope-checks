# Pre-registration: two later OBD claims that read the BTS target with the layout of C1, re-scored with the target on its own pairs and with time blocks

This study is the second re-scoring of this repository. It imports the modules of `obd_rescore` (C1 and C2, "C1's registration" below) unchanged and adds two claims, C3 and C4.

## 1. Question

C1 (`obd_rescore`) found that the published code of Saito and Joachims (2022) puts 238 of 240 (item, position) probabilities of the BTS target on other pairs, and that with each probability on its own pair the published comparison flips. Two later peer-reviewed papers use the same layout (`jobs/utils/dataset.py` line 81 and `jobs/real_dataset_job.py` lines 69 to 71 of L6; `chips/ope/legacy.py` line 425 and `chips/ope/evaluation.py` lines 352 to 356 of L9). This study asks whether each claim holds (a) with the own-pair target and against `R_IPS` as well as `V_on`, and (b) with ten-minute blocks in place of rows. It does not ask which estimator is better in general.

## 2. Claims

- C3, Cief, Golebiowski, Schmidt, Abedjan and Bekasov (2024), ECIR 2024, arXiv 2305.03954v2, Section 4.2: "Learned MIPS methods outperform IPS in about 75% of runs"; MIPS (w/ SLOPE) "outperforms IPS in about 65% of runs". Code L6: `amazon-science/ope-learn-action-embeddings` at `87296599f79071637003fea99c538e463718a19f`. Protocol: All; the random log; 150 runs with `RandomState(t)`, 10,000 rows; target `BernoulliTS(n_actions=80, len_list=3, random_state=12345, is_zozotown_prior=True, campaign="all")`, one action distribution per run, the same stream as C1's targets of All; error is squared distance from `V_on`, relative to IPS. Estimators: obp 0.5.5 IPS, MIPS and MIPS (w/ SLOPE) (logistic regression on context and one-hot embedding), and `LearnedEmbedMIPS` with `LearnEmbedLinear`, `LearnEmbedLinearB` and `LearnEmbedLinearC` (100 epochs, batch 64, learning rate 1e-4). Read as: each learned variant is closer to the reference than IPS in most runs. The 75% and 65% are sizes, checked in the replication only. "More often than any other baseline" is reported from the replication without a label: for each estimator of the published job, the share of runs in which its squared error is below IPS's.
- C4, Guzmán Olivares, Schmidt, Golebiowski and Bekasov (2025), AISTATS 2025, PMLR 258, Section 4.2 and Fig. 2: "the CHIPS estimator using the ML approximation is slightly better (+3%) than MIPS when few samples are available", "+11%" with more samples and "+7%" at 500,000. Code L9: `amazon-science/ope-cluster-context` at `2e533e9ba15546dd48e43df6dbd230812b903504`, whose repository PMLR's abstract page links as "Software". Protocol (`settings.yaml`, `generation.py`, `evaluation.py`): All; 100 runs per size; 50,000, 100,000 and 500,000 rows with 4, 8 and 40 MiniBatchKMeans clusters, Beta(20, 20) for MAP; target `BernoulliTS(..., random_state=0, campaign="all")`; squared error against `V_on`; Appendix F's ECDF of the error relative to IPS.
- Reading of "+3%": the paper names no metric. Fig. 2 prints, at x = 1, the share of runs in which each estimator's squared error is below IPS's: CHIPS ML 0.81 and MIPS (w/ SLOPE) 0.78 at 50,000; 0.90 and 0.79 at 100,000 (the 0.90 of CHIPS ML is inferred, because its label lies under MR's 0.90); 0.99 and 0.92 at 500,000. The three differences are 3, 11 and 7 points. The paper writes "MIPS"; it is read as MIPS (w/ SLOPE), because MIPS (w/o SLOPE)'s printed shares (0.40, 0.35 and 0.20) would give differences of 41, 55 and 79 points. "+3%" is therefore read as `p_C - p_M` in points, where `p_C` and `p_M` are the shares of runs in which CHIPS ML and MIPS (w/ SLOPE) are strictly closer to the reference than IPS. Its substance is `p_C > p_M`. The sizes 3, 11 and 7 are checked in the replication only. CHIPS MAP in place of CHIPS ML is a secondary comparison (the paper: MAP "provides a considerable advantage in all experiments"); printed 0.99, 1.00 and 1.00.

## 3. Data

The archive, files, stop checks, prior file and log reading are those of C1's registration, Section 3, restricted to `random/all` and `bts/all`.

## 4. Seen before this registration

- Everything C1 lists, and C1's results (among them `R_IPS,t / V_on` with the published target, mean 0.601 on All for stream 12345, and 0.948 with the own-pair target).
- The figures and text of both papers, including the shares above; the OBD paper's Table 1 (click rate 0.35% in the random log of All and 0.50% in the BTS log).
- From code and these published numbers, with no run: with a context-free target, CHIPS's weight for a row is IPS's weight (`p_a_c_e / p_a_c_b = 240 x pi*(a)/3`), and its reward is its cluster's mean click. Under uniform logging CHIPS ML is therefore near the sample click rate of the random log, about 0.0035 or 0.70 of `V_on`, whatever the target. MAP adds 19 clicks and 38 rows to each cluster. With 12,500 rows per cluster on average at every published size (50,000/4, 100,000/8, 500,000/40), that lifts about 0.0035 to about 0.0050, near `V_on` 0.004953. Expected then: with the published target, whose IPS centres near 0.60 of `V_on`, CHIPS ML is closer to `V_on` than IPS in most runs, as published; with the own-pair target, whose IPS centres near 0.95, it is not. No expectation is computed for C3's learned variants.
- In L6, lines 104 to 114 of `real_dataset_job.py` give action `i` the action and embedding of row `i` in the reward model of DM, DR and SwitchDR. Those estimators are not part of C3.
- Both published codes and the adapters were run on synthetic logs only (tests and timing, Sections 5 and 9). No code of either paper has been run on OBD. No estimate, reference or interval of this study has been computed from OBD.

## 5. Environments, adapters and departures

`obd_rescore2/setup.sh` fetches both repositories at the commits above, outside this repository, and builds two environments from hashed locks with `uv` (0.11.32 here and in CI):

- `l6`: Python 3.8 and torch 1.9.0 (CPU build), as the SageMaker estimator of L6 names them (`py_version="py38"`, `framework_version="1.9.0"`, `experiments/abstracts/abstract_experiments.py` lines 66 to 79), with 3.8.20, the last 3.8 release, as this study's choice of patch; the pins of L6's `requirements.txt` (obp 0.5.5, pandas 1.3.5, ...); obp 0.5.5 pins scikit-learn 1.0.2 and scipy 1.7.3, and scipy 1.7.3 caps numpy below 1.23, which gives numpy 1.22.4; the rest that L6 leaves unpinned is resolved as of the commit date (`--exclude-newer 2023-11-10`). Lock `locks/l6.txt`.
- `chips`: Python 3.9.25 and the pins of L9's `pyproject.toml` that its code imports (numpy 1.22.4, pandas 1.5.2, scikit-learn 1.0.2, scipy 1.7.3, obp 0.5.5, pyyaml 5.4.1, matplotlib 3.6.2, seaborn 0.11.2); L9 has no lock file, so the rest is resolved as of the commit date (`--exclude-newer 2025-02-27`). Lock `locks/chips.txt`.
- The study environment is C1's.

The adapters `adapters/l6.py` and `adapters/chips.py` call the published code and import C1's `adapters/common.py` (blocks, records, provenance) and the layouts of `adapters/mips.py`. Departures, each with its test (`tests/`, T1 to T10):

1. Torch is the CPU build: 1.9.0 in `l6`; 1.13.1 in `chips`, the last release below 2.0, because obp 0.5.5 requires torch below 2.0 and the cut-off date alone gives 2.6.0. The CHIPS path does not call torch. L6's AWS packages (boto3, sagemaker, sagemaker-experiments, s3fs) and four development packages of L9's `pyproject.toml` that its code does not import (pandas-flavor, pexpect, yalm, ipykernel) are left out. The trial `RealOpeTrialConfig(name="10000", sample_size=10000)` of `experiments/real_dataset_experiment.py`, with its defaults (`n_seeds` 150, `random_state` 12345, embedding dimension 5, 100 epochs, batch 64, learning rate 1e-4), and the data path are passed to `entry_point.py` as the SageMaker trial passes them. T1, T2.
2. `V_on` is the mean click of the BTS log (C1's departure 6); L6's job is given this value in place of its own computation of the same mean. T1, T2.
3. Logs are read without the 80 affinity columns. T4.
4. C4: `X`, `x_b_idx_` and the contexts come from the user-feature columns of both logs: the random log's as obp reads it, and the distinct user-feature tuples of the BTS log, read in chunks as strings. T3.
5. C4: the reward model, DM, DR, MRDR and MR are not run. T2.
6. Own-pair target: C1's departure 3. Block arm: C1's departure 5. T5, T6.
7. Grid runs (not replications) seed their randomness per run: C3 calls `torch.manual_seed(s)` before each estimator, so that each learned variant starts from `s`, and C4 calls `numpy.random.seed(s)` before the two CHIPS calls, with `s` drawn from `numpy.random.default_rng([20261207, study, size, arm, t]).integers(2**31)`, where `study` is 3 for C3 and 4 for C4, `size` the rows of a run (10,000, 50,000 or 100,000), `arm` 0 for rows and 1 for blocks, and `t` the run. MIPS (w/o SLOPE), DM, DR, SwitchDR and SNIPS are not run in C3's grid, and MIPS (w/ SLOPE) enters it only by the rule of Section 9. T10.
8. Replications run the published loops in their order. C3: L6's `entry_point.py` as it is, in one process for its 150 runs. C4: the adapter repeats the loop of L9's `run_real_experiment` call for call, so that it can add the own-pair target, in a fresh process per size, so that `utils.py`'s import-time `np.random.seed(42)` starts each size as `-real_4`, `-real_8` and `-real_40` do when run alone; T2 checks that its estimates equal the published loop's bit for bit. The own-pair target is computed on the same rows from the same state of numpy's global stream, and the stream then continues as after the published target. A stopped replication starts again from its first run. T1, T2.

## 6. References

`V_on`, and `R_IPS,t` for each run and target, by C1's Section 6 formulas; C4 with its own stream (seed 0). Both references are fixed at their full-data values. T7.

## 7. Resampling

The rows arm is the published draw. The blocks arm uses `b = round(1008 x n / 1,374,327)` ten-minute blocks: 7 at 10,000, 37 at 50,000 and 73 at 100,000. Multiplicities come from `default_rng([20261207, study, size, t]).multinomial(b, full(1008, 1/1008))`, with `study` and `size` as in departure 7. At 7 blocks a run covers at most 70 minutes of the week, and row counts vary widely; they are reported. CHIPS reads the context of each drawn row. T6.

## 8. Rules

- References `V` are `V_on` and `R_IPS,t` (Section 6). A comparison of an estimator `Y` with IPS against a reference `V` is that of C1's Section 8.1: a run in which `Y`, IPS or `V` is not finite is removed from this comparison only, and counted; `p` is the share of the kept runs in which `Y` is strictly closer to `V` than IPS, `|Y - V| < |IPS - V|`, and `q` the share in which IPS is strictly closer, a tie counting in the denominator of both; `[p_L, p_U]` and `[q_L, q_U]` are their 95% Wilson score intervals, z = 1.959964. Label: "not evaluable" if more than 1% of the runs are removed; otherwise "holds" if `p_L > 0.5`, "flips" if `q_L > 0.5`, and "undecided" if neither.
- C3 (one size, 10,000 rows): each learned variant (`LearnEmbedLinear`, `LearnEmbedLinearB`, `LearnEmbedLinearC`) against IPS is one comparison. The claim's label is "flips" if any variant flips, otherwise "not evaluable" if any variant is not evaluable, "holds" if all three hold, and "undecided" otherwise. MIPS (w/ SLOPE) is not in C3's grid (Section 9); its share against `V_on` is labelled in the replication alone.
- C4: a run is removed if CHIPS ML, MIPS (w/ SLOPE), IPS or `V` is not finite. In each kept run, event C is that CHIPS ML is strictly closer to `V` than IPS, and event M that MIPS (w/ SLOPE) is. `p_C` and `p_M` are the shares of kept runs with C and with M, and `d = p_C - p_M`. Its 95% interval is method 10 of Newcombe (1998) for paired proportions. With `e`, `f`, `g` and `h` the counts of kept runs with both events, C only, M only and neither, `n` their sum, `[l_C, u_C]` and `[l_M, u_M]` the 95% Wilson intervals of `p_C` and `p_M` (z = 1.959964), and `phi = A / sqrt((e+f)(g+h)(e+g)(f+h))` (0 if that product is 0), where `A = eh - fg`, reduced to `max(eh - fg - n/2, 0)` when `eh > fg`: the lower end is `d - sqrt((p_C - l_C)^2 - 2 phi (p_C - l_C)(u_M - p_M) + (u_M - p_M)^2)` and the upper end `d + sqrt((u_C - p_C)^2 - 2 phi (u_C - p_C)(p_M - l_M) + (p_M - l_M)^2)`. Label: "not evaluable" if more than 1% of the runs are removed; otherwise "holds" if the lower end of the interval is above 0, "flips" if its upper end is below 0, and "undecided" otherwise. The four counts and the head-to-head share (kept runs in which CHIPS ML is strictly closer to `V` than MIPS (w/ SLOPE)) are reported without a rule. CHIPS MAP in place of CHIPS ML, everywhere in this rule including the removal of runs, is the secondary comparison, labelled the same way.
- Primary cells: All, block arm, own-pair target, against `R_IPS`; C4 at 100,000 rows (the paper's reference configuration and C1's size). Every other cell is labelled and shown.
- Replication, computed first, reported as found, never stopping the run: shares against `V_on` with the published target on the published rows. Each share is labelled on its own; no label combines them. "Within" includes the ends. C3: a share is "reproduced" if it lies within two binomial standard errors at 150 runs of the published share: each learned variant's within 0.75 ± 0.071 (102 to 123 of 150 runs when none is removed), and MIPS (w/ SLOPE)'s within 0.65 ± 0.078 (86 to 109). C4: each printed share of CHIPS ML, MIPS (w/ SLOPE) and CHIPS MAP at each size is "reproduced" if the share lies within a tolerance of it: two binomial standard errors of the printed share at 100 runs, or 0.02 if that is larger. A share outside is "not reproduced"; a replication comparison that removes more than 1% of its runs is "not evaluable". MIPS and IPS do not read the global RNG, so MIPS (w/ SLOPE)'s count is also compared with the printed count (78, 79 and 92 of 100 runs), with a second label: "reproduced" if equal and no run is removed, "not reproduced" otherwise. C3's shares are not compared exactly, because its MIPS (w/ SLOPE) share is printed only as "about 65%".

## 9. Run

- Run counts are fixed here from the timing below, before any OBD run: C3 uses N = 500 if its grid measures at most 60 CPU hours, otherwise N = 150; MIPS (w/ SLOPE) enters C3's grid only if it adds at most 20 CPU hours, and otherwise it appears in the replication alone; C4 uses N = 500.
- Each call was timed before this commit on synthetic logs with the random log of All's size (1,374,327 rows; `tests/timing.py`), one process, one thread, `nice -n 19`, on a laptop whose other work held a load average of 4.0 to 7.9 on 8 CPUs (each figure's load is in the record of the run). A run's cost is a call of one run less the call that only loads the log (C3 14.6 CPU seconds, C4 18.7).

| Call, one run, both targets | CPU seconds | Peak GB |
|---|---|---|
| C3, IPS and the three learned variants, rows arm | 91.1 | 0.81 |
| C3, the same, block arm | 71.7 | 0.82 |
| C3, MIPS (w/ SLOPE), rows arm | 170.7 | 0.82 |
| C3, MIPS (w/ SLOPE), block arm | 167.3 | 0.81 |
| C3, the published job, one run (published target) | 161.9 | 0.87 |
| C4, all five estimators, rows arm, 50,000 | 76.0 | 1.30 |
| C4, the same, block arm, 50,000 | 59.9 | 1.32 |
| C4, the same, rows arm, 100,000 | 162.4 | 1.86 |
| C4, the same, block arm, 100,000 | 131.8 | 1.87 |

- Hence C3's grid (IPS and the learned variants, two arms, two targets) costs 134 CPU seconds a run: 18.6 CPU hours at N = 500, so C3 uses N = 500. MIPS (w/ SLOPE) would add 309 seconds a run, 42.9 CPU hours at N = 500, so it stays out of C3's grid and appears in the replication alone. C3's replication costs 6.1 CPU hours. C4's grid at N = 500 costs 13.7 CPU hours at 50,000 and 35.7 at 100,000; its replication (rows, both targets, 100 runs) 1.6 and 4.0. With the stop checks and references (under 0.5), the run needs about 80 CPU hours. C4's replication at 500,000 is not timed here, because its arrays exceed the 3 GiB that runs may hold without a release; scaled linearly from 100,000 it needs about 20 CPU hours, and it runs only in a window with up to 8 GiB for one process, or is left out.
- Run t of a grid uses the t-th target of its stream, so C3's first 150 targets are those of its replication.
- Order: stop checks; replications; references; grid. Records are written run by run, and resumes are checked as in C1.
- Each process uses one thread (OMP, OPENBLAS and MKL set to 1, `torch.set_num_threads(1)`). Before each job and each run the process waits while the file named by `OPE_PAUSE_FILE` exists. That variable is set at run time and never committed. Results record commits, versions, packages, file hashes and pause events. T9.

## 10. Limits

C1's limits apply. In addition: the published environments of both papers are reconstructed from pins and dates; the learned variants and CHIPS are not bit-reproducible, so their replications rest on tolerances; C4 at 500,000 is a replication only, or is left out; the reading of "+3%" rests on the figure's printed labels, one of them inferred; the run counts rest on timings of synthetic logs, whose user features have fewer categories than OBD's.

## 11. Amendments

A change after this commit is written to `AMENDMENTS.md` before the outcome it touches is seen, with its reason; nothing else in this file changes.
