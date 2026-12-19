# Changelog

Notable changes to the package `ope_checks`, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- `block_interval` raises `ValueError` when the log holds no reward that the target gives weight to, as `coverage_check` does; it returned the interval from 0 to 0 before ([D003](docs/DECISIONS.md)).

## [0.3.0] - 2026-12-19

### Added

- The package is on PyPI: `pip install ope-checks`.

### Changed

- `block_interval` raises `ValueError` when the rows of the log lie in fewer than 12 blocks, where nominal 95% intervals covered less than 90% of the time; it refused only one block before ([D001](docs/DECISIONS.md)).
- `coverage_check` with IPS resamples rows in time that grows with the rewarded rows or their distinct weights; in 0.2.0 it grew with the distinct weights, which on 200,000 rows with a propensity each took about a day at the defaults and now takes 14.8 minutes with 6.4% of rows rewarded. With the same seed its replicates of rows for IPS differ from those of 0.2.0, and so, with a reference, do those of impressions drawn after them; their distribution does not ([D002](docs/DECISIONS.md)).

[Unreleased]: https://github.com/sHyanorn/ope-checks/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/sHyanorn/ope-checks/compare/v0.2.0...v0.3.0
