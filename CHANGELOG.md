# Changelog

Notable changes to the package `ope_checks`, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `block_interval(log, minutes="impressions")` resamples the impressions of a log, each with all its rows, in place of blocks of time: users, where `impression` holds the user's id. It gives an interval for a log whose users come back, on which `coverage_check` reads every block length as under-covering ([D011](docs/DECISIONS.md)).
- `coverage_check(log, intervals={"mine": f})` reads how often intervals of one's own cover: `f` takes a `Log` with the simulated rewards and returns two ends, and the check stops where they do not follow from those rewards ([D012](docs/DECISIONS.md)).
- A note in `coverage_check`'s `calibration` when the effective sample size of the weights is below 10% of the rows, where a label of adequate cannot be trusted ([D013](docs/DECISIONS.md)).
- Python 3.14 among the versions the package declares and is tested on, with numpy 2.3.2, the oldest that has wheels for it.
- Python 3.11 and 3.12 among the versions the package declares, which it allowed already.

### Changed

- `block_interval` and `coverage_check` raise `ValueError` naming the argument when `n_replicates` or `n_data_sets` is not an integer, such as `n_replicates=1e4`, and `coverage_check` raises one when the labels of `action` or `impression` cannot be sorted against each other, such as None among strings, naming the column and the first row whose label is of another type than most; they raised `TypeError` before. A numpy integer or a 0-d array of one, such as `np.array(100)`, is still taken as a count.
- `coverage_check` keeps how often each block is drawn as integers of the fewest bytes that hold the number of blocks, where it kept 8-byte floats, and turns about 4 million of them into floats at a time. On 1,000,000 rows over a year with `units=(10, 60)` ([docs/span-1m.txt](docs/span-1m.txt)), its peak memory was 509 to 551 MiB, against 1,768 to 1,774 MiB, and a data set took 0.43 seconds of CPU on one thread, against 0.46; with OpenBLAS's default threads, on a machine of 4 CPUs at a load average of 26 to 42, it took 3.1 to 3.9 seconds, against 1.0 to 1.1, a difference that `OPENBLAS_NUM_THREADS=1` removes. Logs of up to about 11 days with these units and 2,000 replicates hold their counts in one part and run as before. With the same seed and threads its results are those of before.
- The README's example checks blocks of 10 and 60 minutes with the default of 1,000 data sets, at which a length whose intervals cover 95% reads adequate in about 9 runs in 10. It took 22.8 seconds on 1,000,000 rows and 3.8 on 60,000 in runs of docs/timing.py, which now takes the units to time, ids as strings and dependent rewards ([docs/timing-1m.txt](docs/timing-1m.txt)); adding rows to `units` checks them too, at about 3.7 seconds a data set on 1,000,000 rows. The README says what to assert in one's own CI, and how often that catches intervals that cover 90%. Its tests check these figures against the record. The README says what each label tells the reader to do: pass `block_interval` a block length that reads adequate under the simulated dependence, and run `coverage_check` again with more data sets where a length reads unresolved ([D006](docs/DECISIONS.md)). It points from its example to docs/example.py, which needs no log of one's own.
- The README and docs/intervals.md say what `coverage_check` read on synthetic weeks whose click rate follows an hourly factor or drifts within the day, and how often the intervals covered there, from docs/longdep.py and its output in docs/longdep.txt.
- The README, docs/intervals.md and `Log` say to pass the user's id as `impression`, with "impressions" in `units`, where one user can have several rounds in the log, what `coverage_check` reads without it, and that `block_interval` can resample users, with figures from docs/users.py and its output in docs/users.txt. The README gives of the check under longer dependence the figures of the hourly factor; docs/intervals.md keeps them all.
- `Log` says that numbers of seconds above 1e11 look like milliseconds, microseconds or nanoseconds, where it named milliseconds alone, and the README's example prints the number of blocks of its interval, which shows at once times in another unit than seconds below 1e11, such as milliseconds from the start of the log.
- `coverage_check` moves the known value of each data set with the draw of the rows, so that it reads right where rewards are common: at a mean rate of 0.5 it read 0.980 to 0.987 for rows of independent rewards, whose intervals covered 0.942, and now reads 0.934 to 0.947; at rates of a few percent little changes ([D010](docs/DECISIONS.md)). `calibration["truth_sd"]` holds the spread. With the same seed coverages, labels and `predicted` can differ from those of before; rewards, replicates and widths do not.
- `coverage_check` draws no synthetic sessions, and says so in a note, where more than half of a log's rows are in impressions that last more than 10 minutes, as when `impression` holds the id of users who return over days ([D009](docs/DECISIONS.md)). It solved a session strength from the times of the users' first rows: over 40 synthetic logs of returning users it predicted 0.589 to 0.894 for rows and 0.718 to 0.953 for impressions, and without them 0.847 to 0.894 and 0.951 to 0.953. Logs whose impressions hold the rows of one request read as before.
- The message "too few impressions per minute" of `coverage_check` says what to do when `impression` was given: leave it out where the rows of an impression lie within a few minutes of each other, and the check measures from their times how they depend on each other.

### Fixed

- `coverage_check` refuses nan among the labels of `action` or `impression` in a column of objects, such as whole numbers with one missing, and names its row; it took one user's rows for several before. `block_interval` with `minutes="impressions"` does the same.
- `block_interval` takes `start` and `end` as datetimes, such as a pandas `Timestamp`, in UTC where they have a time zone, as it takes the same times as datetime64; it raised `ValueError` ("got dtype object") before.

## [0.4.0] - DATE

### Added

- `Interval.ess`, the effective sample size (Σw)² / Σw² of the log's weights, which falls toward the number of the largest weights where a few of them hold most of the weight ([D004](docs/DECISIONS.md)).
- Type annotations on `Log`, `block_interval`, `coverage_check` and the classes they return, with a `py.typed` marker, so that type checkers such as mypy read them from the installed package. `Log` takes any array-like column and holds numpy arrays.
- A note in `coverage_check`'s `calibration` when no unit can read as adequate with the number of data sets given, as with the 200 of the README's example ([D005](docs/DECISIONS.md)).

### Changed

- `block_interval` raises `ValueError` when the log holds no reward that the target gives weight to, as `coverage_check` does; it returned the interval from 0 to 0 before ([D003](docs/DECISIONS.md)).
- `block_interval` draws its replicates in parts of at most about 40 million counts of blocks, where it drew 1,000 at a time whatever the blocks: on 1,000,000 rows over a year of one-minute blocks its peak memory was 433 MiB, against 8,147 MiB in 0.3.0. With the same seed its replicates are the same.
- The example of the README runs `coverage_check` with 200 data sets, where it ran the default of 1,000: on 1,000,000 rows with 6.4% of them rewarded that is about 12 minutes in place of an hour.

### Fixed

- `Log` takes a pandas column of pyarrow timestamps with a time zone, such as `timestamp[ns, tz=UTC][pyarrow]`, in UTC as it takes a column of numpy times with a time zone; it raised `ValueError` ("got dtype object") before.

## [0.3.0] - 2026-12-19

### Added

- The package is on PyPI: `pip install ope-checks`.

### Changed

- `block_interval` raises `ValueError` when the rows of the log lie in fewer than 12 blocks, where nominal 95% intervals covered less than 90% of the time; it refused only one block before ([D001](docs/DECISIONS.md)).
- `coverage_check` with IPS resamples rows in time that grows with the rewarded rows or their distinct weights; in 0.2.0 it grew with the distinct weights, which on 200,000 rows with a propensity each took about a day at the defaults and now takes 14.8 minutes with 6.4% of rows rewarded. With the same seed its replicates of rows for IPS differ from those of 0.2.0, and so, with a reference, do those of impressions drawn after them; their distribution does not ([D002](docs/DECISIONS.md)).

[Unreleased]: https://github.com/sHyanorn/ope-checks/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/sHyanorn/ope-checks/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/sHyanorn/ope-checks/compare/v0.2.0...v0.3.0
