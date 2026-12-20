import re
from pathlib import Path

import numpy as np
import pytest

from ope_checks import reading

README = Path(__file__).parents[2] / "README.md"
RECORD = README.parent / "docs" / "timing-1m.txt"


def example(text):
    """The units and the number of data sets of the example's `coverage_check`.

    The units as written, such as "10, 60", or "" for the default ones."""
    (call,) = re.findall(
        r"coverage_check\(log, (?:units=\(([^)]*)\), )?seed=7, n_data_sets=(\d+)\)", text
    )
    return call[0], int(call[1])


def test_the_python_blocks_of_the_readme_run_on_a_log_of_their_columns(
    tmp_path, monkeypatch, capsys
):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    # three rows to a request over twelve hours, as a parquet file of one's own would hold them
    rng = np.random.default_rng(0)
    n = 6_000
    request = np.arange(n) // 3
    start = np.sort(rng.uniform(0, 12 * 3_600, n // 3))
    item = rng.integers(20, size=n)
    pd.DataFrame(
        {
            "click": (rng.random(n) < 0.05).astype(int),
            "timestamp": pd.Timestamp("2026-11-01", tz="UTC")
            + pd.to_timedelta(start[request], unit="s"),
            "pscore": np.full(n, 1 / 20),
            "new_policy_prob": rng.dirichlet(np.ones(20))[item],
            "item_id": [f"item-{i}" for i in item],
            "request_id": [f"r{r}" for r in request],
        }
    ).to_parquet(tmp_path / "bandit_log.parquet")
    monkeypatch.chdir(tmp_path)
    text = README.read_text(encoding="utf-8")
    blocks = list(re.finditer(r"```python\n(.*?)```", text, re.S))
    assert blocks
    names: dict = {}
    for block in blocks:
        # padded so that an error names the line of README.md
        exec(compile("\n" * text.count("\n", 0, block.start(1)) + block[1], README, "exec"), names)
    # the interval as printed runs from its low end to its high end
    ci = names["ci"]
    printed = re.findall(r"95% interval (\S+) to (\S+)$", capsys.readouterr().out, re.M)
    assert ci.low < ci.high and printed == [(f"{ci.low:.5f}", f"{ci.high:.5f}")]


def test_the_readme_says_how_many_data_sets_adequate_needs():
    text = README.read_text(encoding="utf-8")
    band = re.search(r"Wilson interval of that share lies within (\d\.\d+) to (\d\.\d+)", text)
    assert band and tuple(map(float, band.groups())) == reading.BAND
    _, n_example = example(text)
    assert reading.can_be_adequate(n_example)
    said = re.search(
        r"The (\d+) data sets of the example can show that a unit is adequate: no number of "
        r"data sets below (\d+) can show that, and every number from (\d+) can",
        text,
    )
    assert said
    n, fewest, every = map(int, said.groups())
    assert n == n_example and n >= every
    assert reading.can_be_adequate(fewest)
    assert not any(reading.can_be_adequate(m) for m in range(2, fewest))
    # checked up to the default of 1,000; with more data sets the Wilson interval narrows
    assert not reading.can_be_adequate(every - 1)
    assert all(reading.can_be_adequate(m) for m in range(every, 1_001))
    again = re.search(
        r"unresolved: run `coverage_check` again with more data sets than the "
        r"example's (\d+)\.",
        text,
    )
    assert again and int(again[1]) == n_example


def test_the_readme_gives_the_time_of_the_example_from_the_timing_record():
    text = README.read_text(encoding="utf-8")
    record = RECORD.read_text(encoding="utf-8")
    units, n = example(text)
    runs = {
        ((rows, share), units, int(n)): seconds
        for rows, share, units, n, seconds in re.findall(
            r"^rows ([\d,]+), rewarded [\d,]+ \((0\.\d+)\), units \(([^)]*)\), data sets "
            r"(\d+): (\d+\.\d) seconds",
            record,
            re.M,
        )
    }
    logs = set(re.findall(r"^rows ([\d,]+), rewarded [\d,]+ \((0\.\d+)\)", record, re.M))
    (log,) = logs  # every run of the record is on one log
    assert (log, units, n) in runs
    said = re.search(
        r"On a log of ([\d,]+) rows with ([\d.]+)% of them rewarded, the (\d+) data sets of the "
        r"example took (\d+\.\d) seconds on a shared machine of (\d+) CPUs",
        text,
    )
    assert said
    rows, percent, n_said, seconds, cpu = said.groups()
    assert (rows, f"{float(percent) / 100:.3f}") == log and int(n_said) == n
    assert seconds == runs[log, units, n]
    assert set(re.findall(r"^(\d+) CPUs, ", record, re.M)) == {cpu}
    # rows as well: the time of a data set with the default units, on the same log
    (per,) = re.findall(r"^Per data set: .* = (\d+\.\d+) seconds", record, re.M)
    with_rows = re.search(
        r'Adding `"rows"` to `units` checks the resampling of rows too, at about (\d+\.\d) '
        r"seconds a data set on that log, about (\d+) minutes for (\d+)\.",
        text,
    )
    assert with_rows and float(with_rows[1]) == round(float(per), 1)
    assert int(with_rows[3]) == n and int(with_rows[2]) == round(float(per) * n / 60)


def test_the_readme_gives_the_coverage_under_longer_dependence_from_its_record():
    text = README.read_text(encoding="utf-8")
    record = (README.parent / "docs" / "longdep.txt").read_text(encoding="utf-8")
    held: dict = {}
    read: dict = {"C": [], "L": [], "D": []}
    scenario = ""
    for line in record.splitlines():
        if starts := re.match(r"([CLD]): ", line):
            scenario = starts[1]
        if block := re.match(r"  blocks of (\d+) minutes: (0\.\d+) ", line):
            held[scenario, int(block[1])] = block[2]
        if line.startswith("  log "):
            read[scenario] += re.findall(r" (0\.\d+) [a-z-]+", line)
    said = re.search(
        r"`coverage_check` read (0\.\d+) to (0\.\d+) for rows and blocks of 10 to 180 minutes, "
        r"while the intervals of those blocks covered the target's value with the factor at its "
        r"mean, its value over many such weeks, in (0\.\d+) to (0\.\d+) of the weeks under the "
        r"hourly factor and (0\.\d+) for blocks of 10 minutes under the drift",
        text,
    )
    assert said and len(read["L"] + read["D"]) == 24
    hourly = [held["L", m] for m in (10, 60, 180)]
    long = read["L"] + read["D"]
    assert said.groups() == (min(long), max(long), min(hourly), max(hourly), held["D", 10])


def test_only_a_length_that_reads_adequate_is_passed_to_block_interval():
    text = README.read_text(encoding="utf-8")
    lines = dict(re.findall(r"^- ([a-z-]+): (.*)$", text, re.M))
    # one line for each label the check gives
    given = {reading.label(w) for w in [(0.93, 0.97), (0.8, 0.9), (0.98, 0.99), (0.9, 0.96)]}
    assert set(lines) == given
    passed = [
        label for label, line in lines.items() if re.search("this length|block_interval", line)
    ]
    assert passed == ["adequate"]


def test_after_its_example_the_readme_points_to_one_that_needs_no_log_of_ones_own():
    text = README.read_text(encoding="utf-8")
    after = text.split("```python\n", 1)[1].split("```\n", 1)[1].lstrip("\n")
    link = re.match(
        r"\[docs/example\.py\]\(https://github\.com/sHyanorn/ope-checks/blob/main/(\S+)\) runs ",
        after,
    )
    assert link and link[1] == "docs/example.py" and (README.parent / link[1]).is_file()
