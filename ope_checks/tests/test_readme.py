import inspect
import math
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ope_checks import Log, block_interval, coverage_check, reading

README = Path(__file__).parents[2] / "README.md"
DOCS = README.parent / "docs"
RECORD = DOCS / "timing-1m.txt"


def example(text):
    """The units of the example's `coverage_check`, as written, such as "10, 60"."""
    (units,) = re.findall(r"coverage_check\(log, units=\(([^)]*)\), seed=7\)", text)
    return units


def share(n, coverage, wanted):
    """How often a check of `n` data sets gives a label that is `wanted`, where each
    interval covers with probability `coverage`: from the binomial, without a simulation."""
    log_p, log_not = math.log(coverage), math.log(1 - coverage)
    return sum(
        math.exp(
            math.lgamma(n + 1)
            - math.lgamma(k + 1)
            - math.lgamma(n - k + 1)
            + k * log_p
            + (n - k) * log_not
        )
        for k in range(n + 1)
        if wanted(reading.label(reading.wilson(k, n)))
    )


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


def test_the_data_sets_that_adequate_needs_are_those_the_texts_say():
    text = README.read_text(encoding="utf-8")
    band = re.search(r"Wilson interval of that share lies within (\d\.\d+) to (\d\.\d+)", text)
    assert band and tuple(map(float, band.groups())) == reading.BAND
    said = re.search(
        r"below (\d+) data sets none can, and from (\d+) on every number can",
        (DOCS / "intervals.md").read_text(encoding="utf-8"),
    )
    assert said
    fewest, every = map(int, said.groups())
    assert reading.can_be_adequate(fewest)
    assert not any(reading.can_be_adequate(m) for m in range(2, fewest))
    # checked up to the default of 1,000; with more data sets the Wilson interval narrows
    assert not reading.can_be_adequate(every - 1)
    assert all(reading.can_be_adequate(m) for m in range(every, 1_001))


def test_the_readme_says_how_often_a_label_comes_out_as_the_binomial_does():
    text = README.read_text(encoding="utf-8")
    default = inspect.signature(coverage_check).parameters["n_data_sets"].default
    said = re.search(
        r"At the default of ([\d,]+) data sets a unit whose intervals cover exactly 95% reads "
        r"adequate in about (\d) runs in 10, at `n_data_sets=(\d+)` in about (\d) in 10\. In your "
        r'own CI, assert `label != "under-covers"`: at ([\d,]+) data sets it catches intervals '
        r'that cover 90% in (\d+)% of runs and at (\d+) in (\d+)%, while `label == "adequate"` at '
        r"(\d+) fails for intervals that cover exactly 95% in (\d+)% of runs",
        text,
    )
    assert said
    many, few = int(said[1].replace(",", "")), int(said[3])
    assert many == default and int(said[5].replace(",", "")) == many
    assert int(said[7]) == int(said[9]) == few

    def adequate(label):
        return label == "adequate"

    assert [int(said[2]), int(said[4])] == [
        round(10 * share(n, 0.95, adequate)) for n in (many, few)
    ]
    assert [int(said[6]), int(said[8])] == [
        round(100 * share(n, 0.90, lambda label: label == "under-covers")) for n in (many, few)
    ]
    assert int(said[10]) == round(100 * share(few, 0.95, lambda label: not adequate(label)))


def test_the_readme_gives_the_time_of_the_example_from_the_timing_record():
    text = README.read_text(encoding="utf-8")
    record = RECORD.read_text(encoding="utf-8")
    default = inspect.signature(coverage_check).parameters["n_data_sets"].default
    runs = {
        (rows, share, options, units, int(n)): (seconds, peak)
        for rows, share, options, units, n, seconds, peak in re.findall(
            r"^rows ([\d,]+), rewarded [\d,]+ \((0\.\d+)\), ([a-z, ]*)units \(([^)]*)\), data sets "
            r"(\d+): (\d+\.\d) seconds, peak (\d+) MiB",
            record,
            re.M,
        )
    }
    said = re.search(
        r"On a log of ([\d,]+) rows with ([\d.]+)% of them rewarded, the example's ([\d,]+) data "
        r"sets took (\d+\.\d) seconds and (\d+) MiB on a shared machine of (\d+) CPUs, and on one "
        r"of ([\d,]+) rows (\d+\.\d) seconds",
        text,
    )
    assert said
    rows, percent, n, seconds, peak, cpu, fewer, seconds_fewer = said.groups()
    assert int(n.replace(",", "")) == default
    options = f"{float(percent) / 100:.3f}", "strings, dependent, ", example(text), default
    assert runs[(rows,) + options] == (seconds, peak)
    assert runs[(fewer,) + options][0] == seconds_fewer
    assert set(re.findall(r"^(\d+) CPUs, ", record, re.M)) == {cpu}
    # rows as well: the time of a data set with the default units, on as many rows
    (per,) = re.findall(r"^Per data set: .* = (\d+\.\d+) seconds", record, re.M)
    with_rows = re.search(
        r'Adding `"rows"` to `units` checks rows too, at about (\d+\.\d) seconds a data set on '
        r"([\d,]+) rows, about an hour for ([\d,]+)\.",
        text,
    )
    assert with_rows and with_rows.groups() == (f"{float(per):.1f}", rows, n)
    assert round(float(per) * default / 3_600) == 1


def test_the_coverage_under_longer_dependence_is_that_of_its_record():
    record = (DOCS / "longdep.txt").read_text(encoding="utf-8")
    held: dict = {}
    read: dict = {"C": [], "L": [], "D": []}
    scenario = ""
    for line in record.splitlines():
        if starts := re.match(r"([CLD]): ", line):
            scenario = starts[1]
        if block := re.match(r"  blocks of (\d+) minutes: (0\.\d+) ", line):
            held[scenario, int(block[1])] = block[2]
        if line.startswith("  log "):
            read[scenario] += re.findall(r" (rows|\d+) (0\.\d+) [a-z-]+", line)
    said = re.search(
        r"the check read (0\.\d+) to (0\.\d+) for rows and blocks of 10 to 180 minutes, "
        r"while the intervals of those blocks covered the target's value with the factor at its "
        r"mean, its value over many such weeks, in (0\.\d+) to (0\.\d+) of the weeks under the "
        r"hourly factor and (0\.\d+) for blocks of 10 minutes under the drift",
        (DOCS / "intervals.md").read_text(encoding="utf-8"),
    )
    assert said and len(read["L"] + read["D"]) == 24
    hourly = [held["L", m] for m in (10, 60, 180)]
    long = [value for _, value in read["L"] + read["D"]]
    assert said.groups() == (min(long), max(long), min(hourly), max(hourly), held["D", 10])
    said = re.search(
        r"follows an hourly factor it read (0\.\d+) to (0\.\d+) for blocks of 10 to 180 minutes, "
        r"whose intervals covered the target's value over many such weeks in (0\.\d+) to (0\.\d+)",
        README.read_text(encoding="utf-8"),
    )
    blocks = [value for unit, value in read["L"] if unit != "rows"]
    assert said and said.groups() == (min(blocks), max(blocks), min(hourly), max(hourly))


def users_record():
    """From docs/users.txt, by scenario: how often the intervals of each unit covered; what
    the check read by unit without and with the id, as pairs of coverage and label; and by
    commit what it predicted with the id for each unit, from the least to the largest."""
    held: dict = {"R": {}, "V": {}}
    read: dict = {(s, w): {} for s in "RV" for w in ("without", "with")}
    predicted: dict = {}
    names = {"blocks of 10 minutes": "10", "blocks of 60 minutes": "60", "users": "impressions"}
    now, commit = ("", ""), ""
    for line in (DOCS / "users.txt").read_text(encoding="utf-8").splitlines():
        if starts := re.match(r"([RV]): .*?( without| with|) the (?:id|known)", line):
            now = (starts[1], starts[2].strip())
        if starts := re.match(r"ope_checks of commit (\w{7})", line):
            commit = starts[1]
        if unit := re.match(r"  (.+): (0\.\d+) \(", line):
            held[now[0]][names.get(unit[1], unit[1])] = unit[2]
        if line.startswith("  log "):
            for u, c, label in re.findall(r"(\w+) (0\.\d+) ([a-z-]+)", line):
                read[now].setdefault(u, []).append((c, label))
        if three := re.match(r"  (\w+): (0\.\d+), 0\.\d+, (0\.\d+)$", line):
            predicted[(commit,) + now + (three[1],)] = f"{three[2]} to {three[3]}"
    return held, read, predicted


def span(*lists):
    values = [c for x in lists for c, _ in x]
    return f"{min(values)} to {max(values)}"


def test_the_figures_on_users_who_come_back_are_those_of_their_record():
    held, read, predicted = users_record()
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    table = re.findall(r"^\| (.+) \| (0\.\d+) \| (.*) \| (.*) \|$", text, re.M)
    without, with_id = read["R", "without"], read["R", "with"]
    assert [row[1:] for row in table] == [
        (held["R"][u], span(without[u]) if u in without else "not read", span(with_id[u]))
        for u in ("rows", "10", "60", "impressions")
    ]
    units = ("rows", "10", "60")
    assert all(len(without[u]) == len(with_id[u]) == 10 for u in units)
    assert not any(label == "under-covers" for u in units for _, label in without[u])
    assert all(label == "under-covers" for u in units for _, label in with_id[u])
    said = re.search(
        r"it read (.{14}) for rows, whose intervals covered (\S+), (.{14}) for blocks of 10 "
        r"minutes, which covered (\S+), and (.{14}) for blocks of 60 minutes, which covered "
        r"(\S+)\.\n",
        text,
    )
    visits = read["V", "without"]
    assert said and said.groups() == tuple(
        x for u in units for x in (span(visits[u]), held["V"][u])
    )
    said = re.search(
        r"at any time, the check read (.{14}) for rows and blocks of 10 and 60 minutes, whose "
        r"intervals covered (.{14}); with it (.{14}) ",
        README.read_text(encoding="utf-8"),
    )
    covered = [held["R"][u] for u in units]
    assert said and said.groups() == (
        span(*(without[u] for u in units)),
        f"{min(covered)} to {max(covered)}",
        span(*(with_id[u] for u in units)),
    )
    # before and after the rule on sessions, in the decision and the changelog
    before, after = (
        [predicted[commit, "R", "with", u] for u in ("rows", "impressions")]
        for commit in ("992a5e7", "c0258c5")
    )
    for name, says in (
        (
            "docs/DECISIONS.md",
            "the check predicted {} for rows and {} for impressions; without "
            "sessions it predicts {} and {}.",
        ),
        (
            "CHANGELOG.md",
            "it predicted {} for rows and {} for impressions, and now predicts {} and {}.",
        ),
    ):
        assert says.format(*before, *after) in (README.parent / name).read_text(encoding="utf-8")


def test_the_limit_on_logs_where_some_users_return_is_that_of_the_record():
    record = (DOCS / "users.txt").read_text(encoding="utf-8")
    runs = {
        users: (n, *re.findall(r"^  40% return: (\S+), (\S+), (\S+);", rows, re.M)[0])
        for users, n, rows in re.findall(
            r"^(\d+) users: .* on (\d+) logs: .*\n((?:  .*\n)+)", record, re.M
        )
    }
    said = re.search(
        r"can only lower the coverage it reads: on (\d+) logs of a day on which 40% of the users "
        r"return, the coverage it predicts for rows lay within (\S+) of the one without sessions "
        r"in half of the logs, and in one of 20 it lay at least (\S+) below it with 1,500 users "
        r"and (\S+) with 6,000",
        (DOCS / "intervals.md").read_text(encoding="utf-8"),
    )
    assert said and set(runs) == {"1500", "6000"}
    for low, (n, lowest, median, largest) in zip(said.groups()[2:], runs.values(), strict=True):
        assert n == said[1] and float(lowest) == -float(low)
        assert abs(float(median)) < float(said[2]) and float(largest) <= 0


def test_the_block_for_users_who_come_back_resamples_users():
    rng = np.random.default_rng(3)
    n, n_users = 2_000, 90
    # ids that are not whole numbers from 0, and users with unequal numbers of rows
    user = np.minimum(rng.integers(n_users, size=n), rng.integers(n_users, size=n))
    df = SimpleNamespace(
        user_id=np.array([f"u{7 * i}" for i in range(n_users)])[user],
        click=(rng.random(n) < 0.2).astype(int),
        pscore=np.full(n, 0.5),
        new_policy_prob=rng.random(n),
    )
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    section = text.split("## Users who come back\n")[1].split("\n## ")[0]
    (block,) = re.findall(r"```python\n(.*?)```", section, re.S)
    names: dict = {"np": np, "Log": Log, "block_interval": block_interval, "df": df}
    exec(block, names)
    ids, code = np.unique(df.user_id, return_inverse=True)
    weighted = np.bincount(code, df.new_policy_prob / df.pscore * df.click)
    rows, ci = np.bincount(code), names["ci"]
    assert ci.blocks == len(ids)
    for i in range(50):
        drawn = np.random.default_rng([7, i]).multinomial(len(ids), np.full(len(ids), 1 / len(ids)))
        assert ci.replicates[i] == pytest.approx(drawn @ weighted / (drawn @ rows))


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
