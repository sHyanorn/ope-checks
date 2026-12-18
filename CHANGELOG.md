# Changelog

Notable changes to the package `ope_checks`, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- `block_interval` raises `ValueError` when the rows of the log lie in fewer than 12 blocks, where nominal 95% intervals covered less than 90% of the time; it refused only one block before ([D001](docs/DECISIONS.md)).

[Unreleased]: https://github.com/sHyanorn/ope-checks/compare/v0.2.0...HEAD
