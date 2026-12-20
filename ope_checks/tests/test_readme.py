import re
from pathlib import Path

import numpy as np
import pytest

from ope_checks import reading

README = Path(__file__).parents[2] / "README.md"


def test_the_python_blocks_of_the_readme_run_on_a_log_of_their_columns(tmp_path, monkeypatch):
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
    for block in blocks:
        # padded so that an error names the line of README.md
        exec(compile("\n" * text.count("\n", 0, block.start(1)) + block[1], README, "exec"), {})


def test_the_readme_says_how_many_data_sets_adequate_needs():
    text = README.read_text(encoding="utf-8")
    band = re.search(r"Wilson interval of that share lies within (\d\.\d+) to (\d\.\d+)", text)
    assert band and tuple(map(float, band.groups())) == reading.BAND
    (example,) = re.findall(r"coverage_check\(log, .*n_data_sets=(\d+)\)", text)
    said = re.search(
        r"The (\d+) data sets of the example can show that a unit under-covers but not that it "
        r"is adequate: no number of data sets below (\d+) can show that, and every number from "
        r"(\d+) can",
        text,
    )
    assert said
    n, fewest, every = map(int, said.groups())
    assert n == int(example) and not reading.can_be_adequate(n)
    assert reading.can_be_adequate(fewest)
    assert not any(reading.can_be_adequate(m) for m in range(2, fewest))
    # checked up to the default of 1,000; with more data sets the Wilson interval narrows
    assert not reading.can_be_adequate(every - 1)
    assert all(reading.can_be_adequate(m) for m in range(every, 1_001))


def test_the_readme_gives_the_time_of_the_example_from_the_timing_record():
    text = README.read_text(encoding="utf-8")
    record = (README.parent / "docs" / "timing-1m.txt").read_text(encoding="utf-8")
    (per,) = re.findall(r"^Per data set: .* = (\d+\.\d+) seconds", record, re.M)
    logs = set(re.findall(r"^rows ([\d,]+), rewarded [\d,]+ \((0\.\d+)\)", record, re.M))
    cpus = set(re.findall(r"^(\d+) CPUs, ", record, re.M))
    said = re.search(
        r"On a log of ([\d,]+) rows with ([\d.]+)% of them rewarded, `coverage_check` took "
        r"(\d+\.\d+) seconds a data set on a shared machine of (\d+) CPUs .*?, so the (\d+) "
        r"data sets of the example take about (\d+) minutes",
        text,
    )
    assert said
    rows, percent, seconds, cpu, n, minutes = said.groups()
    assert logs == {(rows, f"{float(percent) / 100:.3f}")} and seconds == per
    assert cpus == {cpu}
    (example,) = re.findall(r"coverage_check\(log, .*n_data_sets=(\d+)\)", text)
    assert int(n) == int(example) and int(minutes) == round(float(per) * int(n) / 60)
    # the data sets from which every number can read adequate, and their time
    (least,) = re.findall(r"every number from (\d+) can", text)
    again = re.search(r"`n_data_sets=(\d+)` or more, about (\d+) minutes on such a log", text)
    assert again and again[1] == least
    assert int(again[2]) == round(float(per) * int(least) / 60)


def test_the_readme_gives_the_time_of_block_lengths_alone_from_the_timing_record():
    text = README.read_text(encoding="utf-8")
    record = (README.parent / "docs" / "timing-1m.txt").read_text(encoding="utf-8")
    runs = re.findall(
        r"^rows [\d,]+, rewarded [\d,]+ \(0\.\d+\), units \((\d+), (\d+)\), data sets (\d+): "
        r"(\d+\.\d) seconds",
        record,
        re.M,
    )
    said = re.search(
        r"leave rows out of `units`, as with `units=\((\d+), (\d+)\)`: on such a log (\d+) data "
        r"sets then took (\d+\.\d) seconds",
        text,
    )
    assert said and said.groups() in runs
    (least,) = re.findall(r"every number from (\d+) can", text)
    assert said[3] == least


def test_after_its_example_the_readme_points_to_one_that_needs_no_log_of_ones_own():
    text = README.read_text(encoding="utf-8")
    after = text.split("```python\n", 1)[1].split("```\n", 1)[1].lstrip("\n")
    link = re.match(
        r"\[docs/example\.py\]\(https://github\.com/sHyanorn/ope-checks/blob/main/(\S+)\) runs ",
        after,
    )
    assert link and link[1] == "docs/example.py" and (README.parent / link[1]).is_file()
