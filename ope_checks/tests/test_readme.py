import inspect
import math
import re
from pathlib import Path

import numpy as np
import pytest

from ope_checks import coverage_check, reading

README = Path(__file__).parents[2] / "README.md"
DOCS = README.parent / "docs"
RECORD = DOCS / "timing-1m.txt"


def limits(name):
    """The section Limits of a text."""
    text = (README.parent / name).read_text(encoding="utf-8")
    return text.split("\n## Limits\n")[1].split("\n## ")[0]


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


def run_blocks(path, names):
    """Runs the Python blocks of a text that use a log of one's own, in the namespace `names`."""
    text = path.read_text(encoding="utf-8")
    blocks = [x for x in re.finditer(r"```python\n(.*?)```", text, re.S) if "df" in x[1]]
    assert blocks
    for block in blocks:
        # padded so that an error names the line of the text
        exec(compile("\n" * text.count("\n", 0, block.start(1)) + block[1], path, "exec"), names)


def test_the_python_blocks_run_on_a_log_of_their_columns(tmp_path, monkeypatch, capsys):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    # users who come back over two days, as a parquet file of one's own would hold them
    rng = np.random.default_rng(0)
    n = 6_000
    item = rng.integers(20, size=n)
    df = pd.DataFrame(
        {
            "click": (rng.random(n) < 0.05).astype(int),
            "timestamp": pd.Timestamp("2026-11-01", tz="UTC")
            + pd.to_timedelta(rng.uniform(0, 172_800, n), unit="s"),
            "pscore": np.full(n, 1 / 20),
            "new_policy_prob": rng.dirichlet(np.ones(20))[item],
            "item_id": [f"item-{i}" for i in item],
            "user_id": [f"u{u}" for u in rng.integers(300, size=n)],
            "revenue": np.where(rng.random(n) < 0.05, rng.exponential(size=n), 0),
        }
    )
    df.to_parquet(tmp_path / "log.parquet")
    monkeypatch.chdir(tmp_path)
    names: dict = {}
    run_blocks(README, names)
    out = capsys.readouterr().out
    result, d = names["result"], names["d"]
    # each of the 20 items could be taken in every row: 1 / pscore sums to about the rows
    shares = [float(x) for x in re.findall(r"^item-\d+ +([\d.]+)$", out, re.M)]
    assert len(shares) == 20 and 0.7 < min(shares) < max(shares) < 1.3
    assert out.endswith(
        f"{result.verdict}\n{result.reason}\n"
        f"difference {d.difference:+.5f}, interval {d.low:+.5f} to {d.high:+.5f}\n"
    )
    assert d.low < d.difference < d.high and result.verdict == "cannot_tell"
    # for amounts, the count that says how far to trust the interval
    run_blocks(DOCS / "intervals.md", names)
    makes, judges = (set(df.user_id[x]) for x in (names["makes"], ~names["makes"]))
    assert len(makes) == len(judges) == 150 and not makes & judges
    money = names["money"]
    assert money.low < money.estimate < money.high
    said = f"{money.high:.4f}, on about {money.equal_rewards:,.0f} equal rewards\n"
    assert said in capsys.readouterr().out
    # and a file of push-lab-ope
    names_there = {"click": "reward", "timestamp": "time", "pscore": "propensity"}
    names_there |= {"new_policy_prob": "target_prob", "user_id": "cluster"}
    there = df.rename(columns=names_there)
    there.assign(current_prob=there.propensity).to_csv(tmp_path / "logs.csv", index=False)
    run_blocks(DOCS / "from-push-lab-ope.md", names)
    assert names["result"].ips.difference == pytest.approx(result.ips.difference)


def test_the_code_for_a_policy_that_does_not_pick_at_random_takes_every_kind_of_text():
    pd, pa = (pytest.importorskip(name) for name in ("pandas", "pyarrow"))
    code = re.search(r"`(\(df\.item_id == [^`]*)`", README.read_text(encoding="utf-8"))
    assert code and f"`{code[1]}`" in (DOCS / "intervals.md").read_text(encoding="utf-8")
    for kind in ("object", "string", pd.ArrowDtype(pa.string())):
        df = pd.DataFrame({"item_id": ["mail", "none"], "new_item": "mail"}, dtype=kind)
        assert eval(code[1], {"df": df}).tolist() == [1.0, 0.0]


def test_the_data_sets_that_adequate_needs_are_those_the_texts_say():
    text = README.read_text(encoding="utf-8")
    band = re.search(r"adequate: in (\d+\.\d)% to (\d+\.\d)%", text)
    assert band and tuple(float(x) / 100 for x in band.groups()) == reading.BAND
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


def test_the_texts_say_how_often_a_label_comes_out_as_the_binomial_does():
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    default = inspect.signature(coverage_check).parameters["n_data_sets"].default
    said = re.search(
        r"At ([\d,]+) data sets a unit whose intervals cover exactly 95% reads adequate in about "
        r"(\d) runs in 10; at (\d+), in about (\d) in 10\. A test that asserts "
        r"`label != .under-covers.` catches intervals that cover 90% in (\d+)% of runs at ([\d,]+) "
        r"data sets and in (\d+)% at (\d+)\. Asserting `label == .adequate.` at (\d+) fails in "
        r"(\d+)% of runs for intervals that cover exactly 95%\.",
        text,
    )
    assert said
    counts = [int(x.replace(",", "")) for x in said.groups()]
    many, few = default, counts[2]
    assert counts[0] == counts[5] == many and counts[7] == counts[8] == few

    def adequate(label):
        return label == "adequate"

    assert [counts[1], counts[3]] == [round(10 * share(n, 0.95, adequate)) for n in (many, few)]
    assert [counts[4], counts[6]] == [
        round(100 * share(n, 0.90, lambda label: label == "under-covers")) for n in (many, few)
    ]
    assert counts[9] == round(100 * share(few, 0.95, lambda label: not adequate(label)))


def test_the_times_of_the_reference_are_those_of_the_timing_record():
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    record = RECORD.read_text(encoding="utf-8")
    default = inspect.signature(coverage_check).parameters["n_data_sets"].default
    runs: dict = {
        (rows, bool(users), units.replace("'", '"').rstrip(","), read): (float(seconds), int(peak))
        for rows, users, units, read, seconds, peak in re.findall(
            r"^rows ([\d,]+), rewarded [\d,]+ \(0\.064\), strings, dependent, (users, )?units "
            r"\(([^)]*)\), (data sets \d+|interval): (\d+\.\d) seconds, peak (\d+) MiB",
            record,
            re.M,
        )
    }
    assert f"Times for {default:,} data sets on a shared machine of 4 CPUs, with 6.4%" in text
    assert set(re.findall(r"^(\d+) CPUs, ", record, re.M)) == {"4"}
    table = {
        (rows, units): time
        for rows, units, time in re.findall(r"^\| ([\d,].*) \| `\((.*)\)` \| (.*) \|$", text, re.M)
    }
    many, units = "1,000,000", '"impressions", 10, 60'
    of = {"users": f"{many} of 50,000 users", "impressions": f"{many} of 333,334 requests"}
    few = "60,000 of 3,000 users"  # 20 rows each, and three to a request
    assert set(table) == {(few, units), (many, "10, 60"), (many, '"rows", 10, 60'),
                          *((rows, units) for rows in of.values())}  # fmt: skip
    data_sets = f"data sets {default}"
    assert table[few, units] == f"{runs['60,000', True, units, data_sets][0]:.0f} seconds"
    assert table[many, "10, 60"] == f"{runs[many, False, '10, 60', data_sets][0]:.0f} seconds"
    # the same rows over eight weeks, before and after D018
    spans = {
        long: [float(x) for x in re.findall(
            rf"^rows 60,000, .* users, {long}units \S.*: (\S+) seconds, peak", record, re.M
        )[-2:]]
        for long in ("", "long, ")
    }  # fmt: skip
    (_, week), (before, weeks) = spans.values()
    assert f"took {week} seconds over one week" in text
    assert f"and {weeks} seconds over eight weeks" in text
    changes = (README.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"over eight weeks take {weeks} seconds where they took {before}" in changes
    # from the time of a data set, beside what the calibration takes
    for name, rows in of.items():
        (seconds,) = re.findall(rf"^Per data set with {name}: .* = (\S+) seconds", record, re.M)
        peak = runs[many, name == "users", units, "data sets 13"][1]
        assert table[rows, units] == (
            f"about {float(seconds) * default / 60:.0f} minutes, {peak / 1024:.0f} GB of memory"
        )
    seconds = runs[many, True, '"impressions"', "interval"][0]
    assert f"takes {seconds:.0f} seconds for the interval over the 50,000 users" in text
    (seconds,) = re.findall(r"^Per data set: .* = (\S+) seconds", record, re.M)
    assert table[many, '"rows", 10, 60'] == "about an hour"
    assert round(float(seconds) * default / 3_600) == 1


def test_the_coverage_under_longer_dependence_is_that_of_its_record():
    record = (DOCS / "longdep.txt").read_text(encoding="utf-8")
    held: dict = {}
    read: dict = {"C": [], "L": [], "D": []}
    scenario = ""
    for line in record.splitlines():
        if starts := re.match(r"([CLD]): ", line):
            scenario = starts[1]
        if "what coverage_check reads" in line:
            read[scenario] = []  # of the last runs, on the check as it is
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
    section = text.split("\n## Users who come back\n")[1].split("\n## ")[0]
    table = re.findall(r"^\| (.+) \| (0\.\d+) \| (.*) \| (.*) \|$", section, re.M)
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
    # before and after the rule on sessions, in the decision and the changelog
    before, after = (
        [predicted[commit, "R", "with", u] for u in ("rows", "impressions")]
        for commit in ("992a5e7", "c0258c5")
    )
    for name, says in (
        (
            "docs/DECISIONS.md",
            "the check predicted {} for rows and {} for impressions; without "
            "sessions, at c0258c5, {} and {}.",
        ),
        (
            "CHANGELOG.md",
            "it predicted {} for rows and {} for impressions, and without them {} and {}.",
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


def rates_record():
    """From docs/rates.txt: how often the intervals of rows covered, by world, and what the
    check read for rows, from the least to the largest, by commit, world and scenario."""
    held: dict = {}
    read: dict = {}
    world = commit = ""
    for line in (DOCS / "rates.txt").read_text(encoding="utf-8").splitlines():
        if starts := re.match(r"ope_checks of commit (\w{7})", line):
            commit = starts[1]
        if starts := re.match(r"(\S+): (?:of|what) ", line):
            world = starts[1]
        if rows := re.match(r"  rows: (0\.\d+) \(", line):
            held[world] = rows[1]
        if rows := re.match(r"  log \d, (\w+): rows (0\.\d+) ([a-z-]+)", line):
            read.setdefault((commit, world, rows[1]), []).append((rows[2], rows[3]))
    return held, {key: span(values) for key, values in read.items()}


def test_the_figures_at_high_rates_are_those_of_their_record():
    held, read = rates_record()
    before, after = read["ee75b25", "0.5", "independent"], read["fc9a645", "0.5", "independent"]
    users, hour, weeks = (read["fc9a645", w, "dependent"] for w in ("users", "hour", "weeks"))
    for name, sentences in {
        "docs/intervals.md": (
            f"covered {held['0.5']} of 600 logs, and with independent rewards the check read "
            f"{after} for them on five, and {before} without the draw",
            f"it read {weeks} for rows, whose intervals covered the target's value over many such "
            f"weeks in {held['weeks']} of 600",
        ),
        "docs/DECISIONS.md": (
            f"covered {held['0.5']}, and with independent rewards the check read {before} on five "
            f"of them, over-covers for some; it now reads {after}",
            f"rows covered {held['users']} and read {users}",
            f"rows covered {held['hour']} and read {hour}",
        ),
        "CHANGELOG.md": (
            f"it read {before} for rows of independent rewards, whose intervals covered "
            f"{held['0.5']}, and now reads {after}",
        ),
    }.items():
        text = (README.parent / name).read_text(encoding="utf-8")
        assert all(sentence in text for sentence in sentences)


def test_the_figures_on_wrong_probabilities_are_those_of_their_record():
    record = (DOCS / "weights.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    clean = [
        [int(x) for x in row]
        for row in re.findall(r"^  .*: (\d+) and (\d+) of (\d+)$", record, re.M)
    ]
    outside, logs = sum(low + high for low, high, _ in clean), sum(n for *_, n in clean)
    assert len(clean) == 32 and max(low + high for low, high, _ in clean) == 2
    assert f"On {logs:,} logs with right probabilities" in text
    assert f"the mean lay outside its range on {outside}." in text
    # by fault, for the two targets: missed, noted, of those missed, stopped, the estimate
    shares: dict = {}
    for name, *row in re.findall(
        r"^  (.+): (\S+), (\S+), (\S+), (0\.\d\d), (\d+\.\d{3})$", record, re.M
    ):
        shares.setdefault(name, []).append([float(x) for x in row])
    table = re.findall(r"^\| (.+) \| (\d+)% / (\d+)% \| (\d+)% / (\d+)% \|$", text, re.M)
    assert [name for name, *_ in table] == list(shares) and len(table) == 15
    for name, *figures in table:
        first, second = shares[name]
        shown = (first[0], second[0], first[2], second[2])
        assert [int(x) for x in figures] == [round(100 * x) for x in shown], name

    def off(name):
        """How far the estimate lay from the known value, in %, and how often the check stopped."""
        over, stopped = ([row[i] for row in shares[name]] for i in (4, 3))
        return sorted(round(100 * abs(x - 1)) for x in over), [round(100 * x) for x in stopped]

    (low, high), stopped = off("3 in 10 rewarded rows twice")
    assert f"the estimate was {low}% to {high}% too high" in text
    assert f"The check stopped on {stopped[0]}% and {stopped[1]}% of these logs" in text
    (low, high), _ = off("rewards of the last 36 hours missing")
    assert f"the estimate was {low}% to {high}% too low" in text
    read = re.findall(r"^  (?!none)(.+): \S+ (adequate|\S+), interval (\w+), ", record, re.M)
    stops = re.findall(r"^  (?!none)(.+): stops, interval (\w+), ", record, re.M)
    adequate = [holds for _, label, holds in read if label == "adequate"]
    assert len(read) + len(stops) == 24 and set(adequate) == {"misses"}
    assert f"the check read adequate on {len(adequate)}, and the intervals of all" in text
    # the counts that decide, in the decision and the changelog
    counts = {
        name: (int(k), int(n))
        for name, k, n in re.findall(r"^  (.+): .* of 200; (\d+) of (\d+), ", record, re.M)
    }
    decision = (DOCS / "DECISIONS.md").read_text(encoding="utf-8")
    assert len(counts) == 5 and all(k >= 0.85 * n for k, n in counts.values())
    assert all(f"on {k} of {n}" in decision for k, n in counts.values())
    named = sorted(round(100 * k / n) for k, n in counts.values())
    changes = (README.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"with right probabilities on {outside} of {logs:,}." in changes
    assert f"it came on {named[0]}% with propensities shifted by one row" in changes
    assert f"and on {named[1]}% to {named[-1]}% with those of another model" in changes


def test_the_figures_on_the_mean_weight_of_block_interval_are_those_of_their_record():
    record = (DOCS / "weights.txt").read_text(encoding="utf-8")
    counts = [(int(k), int(n)) for k, n in re.findall(r"by \w+, (\d+) of (\d+)", record)]
    assert len(counts) == 92 and max(k for k, _ in counts) <= 3  # the rule of D019
    noted, intervals = (sum(x) for x in zip(*counts, strict=True))
    for name in ("intervals.md", "DECISIONS.md", "../CHANGELOG.md"):
        text = (DOCS / name).read_text(encoding="utf-8")
        assert f"on {noted} of {intervals:,} intervals" in text, name
    kept = {
        (span, way): (float(said), float(held))
        for span, way, said, held in re.findall(
            r"^  for (.+), by (.+): (\S+) noted; (\S+) held$", record, re.M
        )
    }
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    table = re.findall(r"^\| (a user.*|an hour|a day) \| (\w+).* \| (\S+) \| (\S+) \|$", text, re.M)
    assert len(table) == 9
    for span, way, said, held in table:
        way = {"users": "impressions"}.get(way, way) + " without the id" * (", " in span)
        assert kept[span.split(",")[0], way] == (float(said), float(held)), (span, way)


def test_the_figures_on_amounts_are_those_of_their_records():
    record = (DOCS / "rewards.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    decision = (DOCS / "DECISIONS.md").read_text(encoding="utf-8")
    # rows and world: held over users, over blocks, below 20 in %, the median, held of the others
    cells = {
        (int(n.replace(",", "")), world): (held, blocks, float(few), median, below, others)
        for n, world, held, blocks, few, median, below, others in re.findall(
            r"^  ([\d,]+), (\w+(?:\.\d| user)?): (\S+), (\S+); (\S+)%, (\S+), \S+; (\S+), (\S+); ",
            record,
            re.M,
        )
    }
    sizes = (2_000, 20_000, 200_000)
    assert len(cells) == 24
    rows = re.findall(r"^\| (.+) \|((?: [\d.]+ \|){6})$", text, re.M)
    worlds = ("click", "exponential", "refunds", "ln1.2", "pareto2", "bulk")
    assert len(rows) == len(worlds)
    for world, (_, figures) in zip(worlds, rows, strict=True):
        shown = [x for n in sizes for x in (cells[n, world][3], cells[n, world][0])]
        assert re.findall(r"[\d.]+", figures) == shown, world
    below, others = cells[20_000, "pareto2"][4:]
    assert f"their intervals held on {others}, against {below} of the others" in text
    few, many = cells[20_000, "big user"], cells[200_000, "big user"]
    assert f"brings the number to {few[3]} at 20,000 rows and {many[3]} at 200,000" in text
    assert f"held on {few[1]} and {many[1]}, and those over users on {few[0]} and {many[0]}" in text
    # why no line is named: the rule of D015 on the cells it reads
    amounts = ("exponential", "ln1.2", "bulk", "refunds")
    low = [cells[n, w] for n in sizes for w in amounts if float(cells[n, w][0]) < 0.9]
    assert len(low) == 5 and all(x[2] >= 90 for x in low)
    good = [cells[200_000, w] for w in amounts if float(cells[200_000, w][0]) >= 0.94]
    assert sorted(x[2] for x in good) == [0, 22.8, 99.2]
    assert "N was below 20 on 99.2% of the logs, and with `ln1.2`, at 0.940, on 22.8%" in decision
    # amounts cut at a level fixed before the log
    trial = (DOCS / "amounts_trial.txt").read_text(encoding="utf-8")
    part = trial.split("alone real.jsonl largest.jsonl\n")[1]
    covered = dict(re.findall(r"^ *(\d+ \S+(?: capped)?) *(0\.\d+) \| user", part, re.M))
    left = re.findall(r"^(\S+) capped: (\S+) of the mean is left$", trial, re.M)
    lost = {world: f"{100 * (1 - float(x)):.0f}%" for world, x in left}
    names = ("ln1.5", "pareto", "ln2")
    first, second, third = (lost[w] for w in names)
    assert (
        f"{first} lower with lognormal amounts of sigma 1.5, {second} with Pareto amounts of "
        f"index 1.5 and {third} with sigma 2"
    ) in text
    cut, uncut, few_rows = (
        "{}, {} and {}".format(*(covered[f"{n} {w}{x}"] for w in names))
        for n, x in ((20_000, " capped"), (20_000, ""), (2_000, " capped"))
    )
    assert f"then held on {cut} of the logs, against {uncut} without the cut" in text
    assert f"with 2,000 rows on {few_rows} " in text


def test_the_figures_on_rewards_twice_or_missing_are_those_of_their_record():
    record = (DOCS / "rewards.txt").read_text(encoding="utf-8")
    clean = re.findall(r"^  [a-z ]+: ([\d,]+), (\d+) and (\d+) \[", record, re.M)
    assert len(clean) == 7 and all(k == "0" for _, *said in clean for k in said)
    logs = sum(int(n.replace(",", "")) for n, *_ in clean)
    missed: dict = {}
    for name, share, k in re.findall(r"^  (.*): \S+, \S+, (1\.000) \((\d+)\)$", record, re.M):
        assert float(share) == 1
        missed.setdefault(name, []).append(int(k))
    judged = [
        sum(missed[name])
        for name in (
            "3 in 10 rewarded rows twice",
            "rewards of the last 12 hours missing",
            "rewards of the last 36 hours missing",
        )
    ]
    said = "{} with 3 in 10 rewarded rows twice, {} with the rewards of the last 12 hours missing "
    decision = (DOCS / "DECISIONS.md").read_text(encoding="utf-8")
    assert said.format(*judged) + f"and {judged[2]} with those of the last 36" in decision
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    assert f"on every one of the {sum(judged)} logs, of 1,200, whose interval missed" in text
    assert f"on none of {logs:,} logs without a fault" in text
    changes = (README.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert (
        f"none of {logs:,} synthetic logs" in changes and f"every one of {sum(judged)}" in changes
    )


def test_the_figures_on_orders_a_join_repeats_are_those_of_their_record():
    record = (DOCS / "copies.txt").read_text(encoding="utf-8")
    clean = re.findall(r"^  [a-z]+: ([\d,]{4,}), (\d+) and (\d+) \[", record, re.M)
    assert len(clean) == 7 and all(k == "0" for _, *said in clean for k in said)
    logs = sum(int(n.replace(",", "")) for n, *_ in clean)
    cells = re.findall(
        r"^  ([\d,]+), (few|many), minute: .*; (\S+), (\S+) \((\d+)\)$", record, re.M
    )
    assert len(cells) == 6
    # the cell of about 4 copies, where the note needs 5, is not read
    read = [cell for cell in cells if cell[:2] != ("2,000", "few")]
    assert all(with_action == without == "1.000" for *_, with_action, without, _ in read)
    decision = (DOCS / "DECISIONS.md").read_text(encoding="utf-8")
    assert f"none of {logs:,} logs without a copy" in decision
    assert f"all {sum(int(k) for *_, k in read)} joined logs whose interval missed" in decision
    missed = sum(int(k) for *_, k in cells)
    noted = sum(round(float(without) * int(k)) for *_, without, k in cells)
    for name in ("intervals.md", "../CHANGELOG.md"):
        text = (DOCS / name).read_text(encoding="utf-8")
        assert f"none of {logs:,} " in text and f"on {noted} of {missed} " in text, name


def test_the_figures_on_copies_among_many_rewards_are_those_of_their_record():
    record = (DOCS / "joined.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    # the lines of the runs with the rule of D049, whose limits they name
    joined = re.findall(r"^joined, .* named (\d+) met \(at least 198\) of 200$", record, re.M)
    right = re.findall(r"^right, .* named on (\d+) met \(at most 3\), .* of 3,000$", record, re.M)
    assert len(joined) == 56 and len(right) == 72 and "NOT MET" not in record
    found, wrong = (sum(map(int, x)) for x in (joined, right))
    assert (
        f"on {found:,} of {200 * 56:,} logs with such times, and on {wrong} of {3_000 * 72:,} logs "
        "without a copy"
    ) in text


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


def test_the_readme_opens_with_an_example_that_needs_no_log_of_ones_own():
    text = README.read_text(encoding="utf-8")
    first = text.split("```\n", 2)[1]
    link = re.search(
        r"^curl -O \"https://raw\.githubusercontent\.com/sHyanorn/ope-checks/main/(\S+)\"$",
        first,
        re.M,
    )
    assert link and link[1] == "docs/example.py" and (README.parent / link[1]).is_file()


def test_the_links_of_the_readme_lead_to_files_and_headings():
    text = README.read_text(encoding="utf-8")
    links = re.findall(
        r"\]\(https://github\.com/sHyanorn/ope-checks/(?:blob|tree)/main/([^)#]+)(?:#([^)]*))?\)",
        text,
    )
    assert len(links) >= 4
    for name, heading in links:
        path = README.parent / name
        assert path.exists(), name
        if heading:
            headings = re.findall(r"^#+ (.*)$", path.read_text(encoding="utf-8"), re.M)
            slugs = [re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings]
            assert heading in slugs, f"{name}#{heading}"


def test_the_limits_on_users_and_weights_are_those_of_their_records():
    said = limits("docs/intervals.md")
    record = (DOCS / "limits.txt").read_text(encoding="utf-8")
    held: dict = {}
    read: dict = {}
    world = name = ""
    for line in record.splitlines():
        if starts := re.match(
            r"(\S+): (?:of|what) .*?(no|the visit's|the user's)? ?(?:id|value)$", line
        ):
            world, name = starts[1], starts[2]
        if unit := re.match(r"  (\S+): (0\.\d+) \(", line):
            held[world, unit[1]] = unit[2]
        if line.startswith("  log "):
            for u, c, label in re.findall(r"(\w+) (0\.\d+) ([a-z-]+) /", line):
                read.setdefault((world, name, u), []).append((c, label))
    by_users = {
        w: x for (w, id, unit), x in read.items() if (id, unit) == ("the user's", "impressions")
    }
    mixed = [float(c) for c, _ in by_users["mixed"]]
    low = sum(c < 0.925 for c in mixed)
    for sentence in (
        f"on {low} of {len(mixed)} logs of 1,500 users it lay below 0.925, down to "
        f"{min(mixed):.3f}, where the intervals over users covered {held['mixed', 'impressions']}",
        f"variance of 0.05 it read {span(by_users['12/0.05'])} where the intervals covered "
        f"{held['12/0.05', 'impressions']}, and with 30 users {span(by_users['30/0.05'])} "
        f"where they covered {held['30/0.05', 'impressions']}",
        f"variance of 1 it read {span(by_users['12/1'])} where they covered "
        f"{held['12/1', 'impressions']}",
        f"since each log draws its own: it covered {held['both', 'impressions']}",
    ):
        assert sentence in said
    by_visit, by_user = (read["visits", f"the {who}'s", "60"] for who in ("visit", "user"))
    assert all(label == "under-covers" for _, label in by_user)
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    for sentence in (
        f"their intervals covered {held['visits', '60']} (",
        f"Without an id the check read them {span(read['visits', 'no', '60'])}. With the user's "
        f"id it read {span(by_user)}, under-covers on all ten logs",
        f"With the visit's id it read {span(by_visit)}, and stopped on six of the ten logs",
        f"The interval that resamples users covered {held['visits', 'impressions']},",
    ):
        assert sentence in text
    assert len(by_visit) == 4 and record.count("stops: too few") == 6

    record = (DOCS / "ess.txt").read_text(encoding="utf-8")
    (n, covered) = re.findall(r"^of (\d+) logs.*\n  blocks of 10 minutes: (\S+) ", record, re.M)[0]
    (ess,) = re.findall(r"median effective sample size: (\S+) of the rows", record)
    ten = re.findall(r"^  log \d+, ess \S+ 10 (0\.\d+) ([a-z-]+),", record, re.M)
    fine = [x for x in ten if x[1] == "adequate"]
    assert (
        f"With a median of {ess} of the rows, blocks of 10 minutes covered {covered} of "
        f"{int(n):,} logs, and the check read them adequate, at {span(fine)}, on {len(fine)} of "
        f"{len(ten)} "
    ) in said


def compared():
    """From docs/compare.txt, by cell: the logs with a wrong direction, the right one,
    `cannot_tell` and `unreadable`, by the form that was judged. Where docs/rule.txt has other
    counts since D031 and D032, those, and with what D033 changed in docs/losses.txt, D034 to
    D036 in docs/sizes.txt and D037 in docs/orders.txt."""
    cells: dict = {}
    for line in (DOCS / "compare.txt").read_text(encoding="utf-8").splitlines():
        if cell := re.match(r"(.+), ([\d,]+) users, ([\d,]+) logs: (.*)", line):
            for form, *counts in re.findall(
                r"(?:^|; )([a-z, ]+) (\d+) / (\d+) / (\d+) / (\d+)", cell[4]
            ):
                cells[cell[1], int(cell[2].replace(",", "")), form] = [int(x) for x in counts]
    for name, users, form, before, now in re.findall(
        r"^  (.+), ([\d,]+) users, ([a-z, ]+): ([\d /]+) before, ([\d /]+) now$",
        (DOCS / "rule.txt").read_text(encoding="utf-8"),
        re.M,
    ):
        key = name, int(users.replace(",", "")), form
        assert cells[key] == [int(x) for x in before.split(" / ")]
        cells[key] = [int(x) for x in now.split(" / ")]
    # a direction where both earn the same is a wrong one
    names = {"wrong": 0, "target_better": 0, "target_worse": 0, "right": 1}
    names |= {"cannot_tell": 2, "unreadable": 3}
    for record in ("losses.txt", "sizes.txt", "orders.txt"):
        for name, users, form, changes in re.findall(
            r"^  (.+), ([\d,]+) users, ([a-z, ]+), rewards [a-z ]+: (.*)$",
            (DOCS / record).read_text(encoding="utf-8"),
            re.M,
        ):
            row = cells[name, int(users.replace(",", "")), form]
            for old, new, k in re.findall(r"'(\w+) to (\w+)': (\d+)", changes):
                row[names[old]] -= int(k)
                row[names[new]] += int(k)
    return cells


def test_the_figures_on_wrong_directions_are_those_of_their_record():
    cells = compared()
    readme = README.read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    few, many = 2_000, 10_000
    shares = "segments, (ii) shares of the log"
    assert cells[f"{shares}, no groups", few, "ours"][0] == 200
    assert cells[shares, few, "ours"][3] == 200
    assert (
        "a wrong verdict on 200 of 200 logs" in readme
        and "on 200 of 200 logs of 2,000 users" in text
    )
    right = [
        cells[f"factors, {fault}, 20 rows a user", 6_000, "ours"][1]
        for fault in ("target_prob times 0.95", "none")
    ]
    assert f"on {right[0]} of 1,200 logs, and with right probabilities on {right[1]}." in text
    rare = "segments, (iii) never sent, second world, an action at 1%"
    wrong = cells[rare, few, "ours"][0]
    assert f"wrong on {wrong} of 200 logs" in text
    larger = [
        row
        for (cell, _, form), row in cells.items()
        if cell.startswith("rewards, 11: ") and form == "ours"
    ]
    most = max(larger)
    assert (
        f"in {len(larger)} worlds where it earns the same it got a direction on "
        f"{sum(row[0] for row in larger)} of {sum(map(sum, larger)):,} logs of 2,000 users. "
        f"The most were {most[0]} of {sum(most)}, with 0.4"
    ) in text
    nearly = [
        row
        for (cell, _, form), row in cells.items()
        if cell.startswith("rewards, 3: few, 97% to 99.5%") and form == "ours"
    ]
    assert (
        f"in 97% to 99.5% of the rows {sum(row[3] for row in nearly)} of "
        f"{sum(map(sum, nearly)):,} logs with right probabilities were unreadable"
    ) in text
    by_users = [cells["units, equal, moves", n, "by users"][0] for n in (few, many)]
    moves, ids, none = (
        [cells[f"blocks, equal, {kind}", n, form][0] for n in (few, many)]
        for kind, form in (
            ("moves", "by blocks"),
            ("user", "by blocks"),
            ("user", "by blocks, no ids"),
        )
    )
    assert (
        f"on {by_users[0]} of 1,000 logs of 2,000 users and on {by_users[1]} of 1,000 of "
        f"10,000 users. With blocks of 60 minutes it was {moves[0]} and {moves[1]}"
    ) in text
    assert (
        f"on {none[0]} and {none[1]} of 1,000 logs without the users' id, and on {ids[0]} and "
        f"{ids[1]} with it"
    ) in text


def test_the_figures_on_rare_actions_are_those_of_their_record():
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    unseen = (DOCS / "unseen.txt").read_text(encoding="utf-8")
    sizes = (DOCS / "sizes.txt").read_text(encoding="utf-8")
    orders = (DOCS / "orders.txt").read_text(encoding="utf-8")
    worlds = [
        int(a) + int(b)
        for a, b in re.findall(r"^equal, .+: (\d+) / (\d+) / .* of 1,000$", orders, re.M)
    ]
    assert f"on {min(worlds)} to {max(worlds)} of 1,000 logs in each of {len(worlds)} " in text
    fewer = dict(
        re.findall(
            r"^  rare, (.+), rewards [a-z ]+: \{'target_\w+ to cannot_tell': (\d+)\}$", sizes, re.M
        )
    )
    assert len(fewer) == sizes.count("\n  rare, ")
    form = r"^rare, (.+): target_better (\d+) .*; target_worse (\d+) "
    rare = {
        name: int(a) + int(b) - int(fewer.get(name, 0))
        for name, a, b in re.findall(form, unseen, re.M)
    }
    rare |= {name: int(a) + int(b) for name, a, b in re.findall(form, orders, re.M)}
    assert f"In {len(rare)} more, " in text
    most = {"amounts": 0, "clicks": 0}
    for name, given in rare.items():
        kind = "amounts" if name.startswith("amounts") else "clicks"
        most[kind] = max(most[kind], given)
    assert f"up to {most['clicks']} of 1,000 with clicks and on up to {most['amounts']} " in text
    lost = re.findall(
        r"'D031, \w+ \((right|wrong)\), [^']+': (\d+)",
        (DOCS / "rule.txt").read_text(encoding="utf-8"),
    )
    assert (
        f"{sum(int(n) for _, n in lost)} lost a direction by this, and "
        f"{sum(int(n) for what, n in lost if what == 'wrong')} of these were wrong"
    ) in (DOCS / "from-push-lab-ope.md").read_text(encoding="utf-8")
    held = {
        (part, factor, users): f"{int(k):,} of {int(n):,}"
        for part, factor, users, k, n in re.findall(
            r"^(kept|own), .* earns ([\d.]+) times as much, ([\d,]+) users: (\d+) of (\d+) ",
            unseen + sizes,  # the later run decides
            re.M,
        )
    }
    table = re.findall(r"^  \| (half|20% less) \| ([\d,]+) \| (.*) \| (.*) \|$", text, re.M)
    assert len(table) == 4 and all(
        row == [held[part, {"half": "0.5"}.get(less, "0.8"), users] for part in ("kept", "own")]
        for less, users, *row in table
    )
    assert held["own", "0.5", "50,000"] == held["own", "0.8", "50,000"] == "200 of 200"


def test_the_figures_on_losses_are_those_of_their_record():
    record = (DOCS / "losses.txt").read_text(encoding="utf-8")
    later = (DOCS / "orders.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    both: dict = {"clicks": [], "amounts": []}
    for name, a, b in re.findall(
        r"^mixed, (.+): target_better (\d+) .*; target_worse (\d+) .* without the rule;",
        later,
        re.M,
    ):
        both["amounts" if name.startswith("purchases") else "clicks"].append(int(a) + int(b))
    assert (
        f"In {sum(map(len, both.values()))} with clicks and complaints, or purchases and "
        f"refunds, in one log it was on up to {max(both['clicks'])} and on up to "
        f"{max(both['amounts'])} "
    ) in text
    stay = re.findall(
        r"^price, .*: ([\d.]+) times the complaints, [\d,]+ users: (\d+) of (\d+) ", record, re.M
    )
    for factor, less in (("0.5", "half"), ("0.8", "20% fewer")):
        few, many = (f"{k} of {n}" for x, k, n in stay if x == factor)
        assert f"  | {less} | {few} | {many} |\n" in text
    changes: dict = {}
    for change, k in re.findall(r"'(\w+ to \w+)': (\d+)", record):
        changes[change] = changes.get(change, 0) + int(k)
    lost, wrong = changes.pop("right to cannot_tell"), changes["cannot_tell to wrong"]
    assert (
        f"{sum(changes.values())} gained a direction by this, {wrong} of them wrong, and {lost} "
        "lost a right one"
    ) in (DOCS / "from-push-lab-ope.md").read_text(encoding="utf-8")


def test_the_figures_on_what_the_counts_by_users_and_by_size_changed_are_those_of_their_record():
    counts = []
    for record in ("sizes.txt", "orders.txt"):
        changes = re.findall(
            r"^  (?:rewards|factors|verdict|segments|faults|blocks|units), .*, rewards [a-z ]+: "
            r"(.*)$",
            (DOCS / record).read_text(encoding="utf-8"),
            re.M,
        )
        counts += [
            sum(int(k) for row in changes for k in re.findall(rf"'{change}': (\d+)", row))
            for change in (r"\w+ to cannot_tell", r"cannot_tell to \w+")
        ]
    taken, given, by_orders, none = counts
    text = (DOCS / "from-push-lab-ope.md").read_text(encoding="utf-8")
    assert f"took one from {taken} more and gave one to {given}." in text
    assert f"([D037](DECISIONS.md)) took one from {by_orders} more." in text and none == 0


def test_the_figures_on_rewards_of_few_users_are_those_of_their_record():
    record = (DOCS / "clumped.txt").read_text(encoding="utf-8")
    stay: dict = {}
    for users, k, n in re.findall(
        r"^right, .* of 5% (?:of the users )?in every row, ([\d,]+) users, .*: (\d+) of (\d+) ",
        record,
        re.M,
    ):
        kept, given = stay.get(users, (0, 0))
        stay[users] = kept + int(k), given + int(n)
    (few, some), (many, most) = stay["2,000"], stay["10,000"]
    assert (
        f"{many:,} of {most:,} right directions stayed with 10,000 users and {few} of {some:,} "
        "with 2,000 "
    ) in (DOCS / "intervals.md").read_text(encoding="utf-8")


def test_the_figures_on_two_sizes_and_on_refunds_are_those_of_their_record():
    record = (DOCS / "orders.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    judged, rare = [], []
    for better, bound, worse in re.findall(
        r"^(?:mixed|refunds), .*: target_better (\d+)( met)?.*; target_worse (\d+).* of D031;",
        record,
        re.M,
    ):
        if bound:
            judged.append(int(better) + int(worse))
        else:
            rare.append(int(better))
    assert (
        f"In {len(judged)} with a cost left in `reward`, clicks and orders in one log, or refunds "
        f"of different sizes, it was on up to {max(judged)} of 2,000 ([orders.txt]"
    ) in text
    assert f"on {min(rare)} to {max(rare)} of 2,000 logs in {len(rare)} kinds" in text
    (rarer,) = re.findall(r"in 0.02% of 100 more, .*, 5,000 users: target_better (\d+) ", record)
    assert f"each of 100 purchases, it was {rarer} of 2,000 logs of 5,000 users" in text
    counts = r"^right, (.*): (\d+) .*right directions, .* and (\d+) with neither"
    before, right = (
        {name: (int(now), int(neither)) for name, now, neither in re.findall(counts, x, re.M)}
        for x in ((DOCS / "sizes.txt").read_text(encoding="utf-8"), record)
    )
    clicks = "0.5 times the rewards, clicks in 30%, orders of 20 in 1%, a rare action at 5%"
    now, neither = right[f"{clicks}, 10,000 users"]
    assert (
        f"worse on {now} of 1,000 logs. It was {neither} without this rule, and "
        f"{before[f'{clicks}, 10,000 users'][1]} without that of "
    ) in text
    ends = []
    for factor in ("2", "1.5"):
        some = [
            x
            for name, x in right.items()
            if name.startswith(f"{factor} times the purchases") and name.endswith(" 10,000 users")
        ]
        ends += [f"{min(x)} to {max(x)}" for x in zip(*some, strict=True)]
    assert len(some) == 4
    assert (
        f"{ends[0]} of 1,000 logs got the right direction in 4 kinds of logs, and {ends[1]} "
        "without the count of 20 equal refunds. With half as many purchases more it was "
        f"{ends[2]}, and {ends[3]} ([orders.txt]"
    ) in text


def test_the_figures_on_orders_of_different_sizes_are_those_of_their_record():
    record = (DOCS / "orders.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    few: dict = {}  # by shop: better, worse, worse before the rule, logs
    many: dict = {}
    for shop, better, bound, *counts in re.findall(
        r"^equal, (orders in .*), \d+ orders of the rare action: target_better (\d+) (met)?.*; "
        r"target_worse (\d+) .*, (\d+) before; ([\d,]+) logs$",
        record,
        re.M,
    ):
        (few if bound else many)[shop] = [int(x.replace(",", "")) for x in (better, *counts)]
    assert f"In {len(few) + len(many)} shops" in text and f"In the {len(few)} where" in text
    most = max((row[0] + row[1]) / row[3] for row in few.values())
    _, worse, before, logs = max(few.values(), key=lambda row: row[1] / row[3])
    assert (
        f'a direction came on up to {most:.1%} of the logs. "target_worse" alone came on up to '
        f"{worse} of {logs:,}, and on {before} before"
    ) in text
    shop, (better, worse, _, logs) = max(many.items(), key=lambda x: sum(x[1][:2]) / x[1][3])
    assert shop == "orders in 5%, sigma 1, an action at 5%, 10,000 users"
    assert f"a direction came on up to {better + worse} of {logs:,} logs, with 10,000 " in text

    capped: dict = {}  # by shop and factor: better and worse as they are, the same capped, logs
    for shop, factor, *counts, logs in re.findall(
        r"^capped, (.*), ([\d.]+) times the orders: as they are target_better (\d+), target_worse "
        r"(\d+); capped target_better (\d+), target_worse (\d+); ([\d,]+) logs$",
        record,
        re.M,
    ):
        capped[shop, factor] = [int(x) for x in counts], logs
    wide, users = "orders in 5%, sigma 1.5, an action at", ("10,000", "20,000", "50,000", "100,000")
    grown = [
        [f"{(few | many)[f'{wide} {p}%, {n} users'][1]} of 2,000" for n in users[:3]]
        for p in (1, 2)
    ]
    (better, worse, *_), logs = capped[f"{wide} 2%, {users[3]} users", "1"]
    grown[0].append("not run")
    grown[1].append(f"{worse} of {logs}")
    for p, row in enumerate(grown, 1):
        assert f"  | {p}% | {' | '.join(row)} |\n" in text
    assert f"it had a direction on {better + worse} of {logs} logs" in text
    rows = re.findall(
        r"^  \| ([\d,]+), ([\d.]+), (\d+)% \| (\d+) of 1,000, capped (\d+) \| (\d+) of 500, "
        r"capped (\d+) \|$",
        text,
        re.M,
    )
    assert len(rows) == 5 and len(capped) == 15
    for n, sigma, p, *shown in rows:
        shop = f"orders in 5%, sigma {sigma}, an action at {p}%, {n} users"
        (a, b, c, d), _ = capped[shop, "1"]
        (_, less, _, less_capped), _ = capped[shop, "0.5"]
        assert [int(x) for x in shown] == [a + b, c + d, less, less_capped]
        assert capped[shop, "2"] == ([500, 0, 500, 0], "500")
    tail = math.exp(2.326 * 1.5 - 1.5**2 / 2)  # the 99th percentile where the mean is 1
    assert 10 < tail < 11 and "where one order in a hundred is above 10 times the mean" in text

    held = {
        (what, users): f"{now} of {before}"
        for what, users, now, before in re.findall(
            r"^right, (.*), ([\d,]+) users: (\d+) .*, (\d+) before; 1,000 logs$", record, re.M
        )
    }
    rare = "times the orders, sigma 1, a rare action at 2% for half of the users"
    for name, factor in (("half", "0.5"), ("20% less", "0.8")):
        shown = [held[f"{factor} {rare}", n] for n in ("2,000", "5,000", "10,000")]
        assert f"  | {name} | {' | '.join(shown)} |\n" in text
    often = held["0.5 times the orders, sigma 1, actions that all users got often", "2,000"]
    assert f"it was {often} with 2,000 users where" in text


def test_how_far_chance_moves_the_sum_of_an_action_is_what_the_binomial_says():
    def reaches(rows, n):  # the sum is 1.2 or more, where this many rows are expected at 1%
        return 1 - sum(
            math.exp(
                math.lgamma(n + 1)
                - math.lgamma(k + 1)
                - math.lgamma(n - k + 1)
                + k * math.log(0.01)
                + (n - k) * math.log(0.99)
            )
            for k in range(round(1.2 * rows))
        )

    assert reaches(400, 40_000) < 1e-4
    assert (
        f"1.2 or more in {reaches(40, 4_000):.0%} of the logs whose probabilities are right, and "
        "with 400 rows in fewer than 1 in 10,000"
    ) in (DOCS / "intervals.md").read_text(encoding="utf-8")


def test_the_figures_on_pitfalls_are_those_of_their_record():
    record = (DOCS / "orders.txt").read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    ends, later = (
        dict(re.findall(r"'(\w+)': (\d+)", x)) for x in re.findall(r"^late, .*$", record, re.M)
    )
    assert f"was `target_worse` on {ends['target_worse']} of 500 logs" in readme
    assert f"was called worse on {ends['target_worse']} of 500 logs" in text
    assert (
        f"it was called worse on {later['target_worse']} and better on {later['target_better']}"
    ) in text
    units = re.findall(
        r"^units, effects that move with ([a-z ]+), ([\d,]+) users: a direction on (\d+) of 500 by "
        r"users, (\d+) by blocks of 60 minutes, (\d+) by both; labels on 20: .*?(?:users adequate "
        r"(\d+))",
        record,
        re.M,
    )
    table = re.findall(r"^  \| ([a-z ]+) \| ([\d,]+) \| (\d+) \| (\d+) \| (\d+) \|$", text, re.M)
    assert table == [x[:-1] for x in units] and len(table) == 6
    assert units[1][-1] == "20" and "as under-covers on none of 20 such logs" in text
    alone, both = ([int(x[i]) / 500 for x in units] for i in (2, 4))
    assert (
        f"on {min(alone):.0%} to {max(alone):.0%} of the logs by users alone and {min(both):.0%} "
        f"to {max(both):.0%} by both"
    ) in readme
    off = re.findall(
        r"; the new policy ([\d.]+) times .*, the difference ([\d.]+) times$", record, re.M
    )
    shown = re.findall(r"^  \| .* \| ([\d.]+) times.* \| ([\d.]+) times \|$", text, re.M)
    assert shown == off[1:] and len(shown) == 4 and off[0] == ("1.00", "1.00")
    assert f"seemed to earn {float(off[1][0]):.1f} times what it does" in readme


def test_the_figures_on_a_cap_on_real_orders_are_those_of_their_record():
    wrong, worse, logs = {}, {}, {}  # each as the orders are, and capped
    for users, earns, *counts, k in re.findall(
        r"^([\d,]+) users, the new policy earns (.*): as they are target_better (\d+), "
        r"target_worse (\d+); capped target_better (\d+), target_worse (\d+); ([\d,]+) logs$",
        (DOCS / "retail.txt").read_text(encoding="utf-8"),
        re.M,
    ):
        a, b, c, d = map(int, counts)
        logs[users, earns] = k
        wrong[users, earns], worse[users, earns] = (a + b, c + d), (b, d)
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    for users in ("2,000", "10,000", "50,000"):
        row = [wrong[users, "as much"], *(worse.get((users, x)) for x in ("20% less", "half"))]
        kinds = ("as much", "20% less", "half")
        shown = [
            f"{x[0]} of {logs[users, kind]}, capped {x[1]}" if x else "not run"
            for x, kind in zip(row, kinds, strict=True)
        ]
        assert f"  | {users} | {' | '.join(shown)} |\n" in text


def test_the_figures_on_actions_shown_too_often_are_those_of_their_record():
    record = (DOCS / "columns.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    cells = re.findall(r"^lacking, .*: unreadable (\d+) met \(at least 95\) of 100, ", record, re.M)
    assert len(cells) == 16
    assert f"It found {sum(map(int, cells)):,} of 1,600 logs without the rows" in text

    def spoke(part):
        """In each cell with a limit, and in each without one, and of how many logs."""
        found = re.findall(rf"^{part}, .* speaks on (\d+)( met .*?)? of ([\d,]+)", record, re.M)
        return [
            [(int(k), int(n.replace(",", ""))) for k, met, n in found if bool(met) is limit]
            for limit in (True, False)
        ]

    (right, _), (blocks, users) = spoke("right"), spoke("draws")
    k, n = map(sum, zip(*right, strict=True))
    assert f"on {k} of {n:,} logs with right probabilities, in {len(right)} kinds" in text
    k, n = map(sum, zip(*blocks, strict=True))
    assert f"on up to {max(users)[0]} of 1,000 logs, and on {k} of {n:,} by blocks as long" in text


def test_the_figures_on_when_to_cap_are_those_of_their_record():
    rows = re.findall(
        r"^counted, (.*), (\d+) orders or more of the rare action: as they are (\d+) / (\d+); at "
        r"the 99th percentile (\d+) / (\d+); at the 95th (\d+) / (\d+); (\d+) logs$",
        (DOCS / "caps.txt").read_text(encoding="utf-8"),
        re.M,
    )
    shops = list(dict.fromkeys(row[0] for row in rows))
    assert len(shops) == 8 and sum(int(row[-1]) for row in rows) == 16_800

    def pooled(shop, least, below=math.inf):
        """As they are, at the 99th and at the 95th, better and worse for each, and the logs."""
        found = [
            [*map(int, row[2:])] for row in rows if row[0] == shop and least <= int(row[1]) < below
        ]
        return [sum(x) for x in zip(*found, strict=True)]

    def helps(least, i, among=5):  # the rule of D039, for its five shops
        for counts in (pooled(shop, least) for shop in shops[:among]):
            if not counts or sum(counts[i : i + 2]) > sum(counts[:2]):
                return False
            if max(counts[i : i + 2]) > 0.06 * counts[-1]:
                return False
        return True

    steps = sorted({int(row[1]) for row in rows})
    assert next(n for n in steps if helps(n, 4)) == 50 and not any(helps(n, 2) for n in steps)
    assert not any(helps(n, 4, 8) for n in steps)  # as D044 says
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    shown = text.split("| Fewer than 50 orders of the action |")[1].split("\n\n")[0].splitlines()
    moved, after = [], []  # how many more wrong directions with the cap, and their share
    for shop, line in zip(shops, shown[2:], strict=True):
        few, many = pooled(shop, 0, 50), pooled(shop, 50)
        a, b, c, d = (sum(x) for x in (few[:2], few[4:6], many[:2], many[4:6]))
        assert a < b and line.endswith(
            f" | {a} of {few[-1]:,}, capped {b} | {c} of {many[-1]:,}, capped {d} |"
        )
        moved.append(d - c)
        after.append(d / many[-1])
    assert max(moved[:6]) < 0 == moved[6] < moved[7] and after[7] < 0.05
    plain = [pooled(shop, 50, 200) for shop in shops[2:5]]  # those without bulk orders
    a, b, *_, c, d, k = (sum(x) for x in zip(*plain, strict=True))
    assert f"{a + b} of {k:,} logs as they are and {c + d} with it. With fewer" in text
    a, b, *_, c, d, k = pooled(shops[1], 25, 50)
    assert f"it was {a + b} of {k} logs as they are and {c + d} with it between 25" in text
    a, b, *_, c, d, k = pooled(shops[6], 50, 100)
    assert f"from 50 to 100 orders {a + b} of {k} as they are and {c + d} with it." in text
    _, _, a, b, *_, k = pooled(shops[1], 50)
    assert f"with a cap at that one it was still {a + b} of {k:,}." in text
    capped = f"Capped: {min(after):.0%} to {max(after):.0%} in all eight.\n"
    assert capped in README.read_text(encoding="utf-8")


def test_the_figures_on_bulk_orders_are_those_of_their_record():
    found = re.findall(
        r"^bulk, orders in (\d+%), (1 in \d+ of them \d+ times as large), (?:([\d,]+) users, )?"
        r"the new policy earns (as much|half): as they are (\d+) / (\d+); at the 99th percentile "
        r"(\d+) / (\d+); at the 95th (\d+) / (\d+); ([\d,]+) logs$",
        (DOCS / "caps.txt").read_text(encoding="utf-8"),
        re.M,
    )
    rows, most = {}, []
    for rate, sizes, users, earns, *counts, logs in found:
        better, worse = ([int(x) for x in counts[i::2]] for i in (0, 1))
        if earns == "as much":  # a direction of either kind is wrong
            worse = [a + b for a, b in zip(better, worse, strict=True)]
            most.append(worse[0] / int(logs.replace(",", "")))
        rows[rate, sizes, users or "20,000", earns] = "{} of {}, capped {} or {}".format(
            worse[0], logs, *worse[1:]
        )
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    shops = {key[:3] for key in rows}
    assert len(shops) == 3 and len(rows) == 6
    for rate, sizes, users in shops:
        equal, half = (rows[rate, sizes, users, earns] for earns in ("as much", "half"))
        assert f"  | {rate}, {sizes} | {users} | {equal} | {half} |\n" in text
    assert most[-1] == max(most)  # "is worse than both"
    assert (
        f"got a direction on up to {max(most):.0%} of logs in three shops with a few bulk "
        "orders, and"
    ) in README.read_text(encoding="utf-8")


def test_the_figures_on_fewer_and_larger_orders_are_those_of_their_record():
    found = re.findall(
        r"^fewer, .*, ([\d,]+) users: as they are (\d+) / (\d+); at the 95th (\d+) / (\d+); (\d+) "
        r"logs with .*; ([\d.]+%) of these reach the cap and ([\d.]+%) of the others; .* brings "
        r"([\d.]+) times the",
        (DOCS / "caps.txt").read_text(encoding="utf-8"),
        re.M,
    )
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    shown = text.split("| Users | As the orders are | With the cap |")[1].split("\n\n")[0]
    assert shown.splitlines()[2:] == [
        f"  | {users} | {a} / {b} of {k} | {c} / {d} of {k} |" for users, a, b, c, d, k, *_ in found
    ]
    assert len(found) == 5
    # the largest log holds the most orders, so its shares are the surest
    users, *_, worse, k, ours, others, times = found[-1]
    assert (
        f"Of its orders {ours} reached the cap, of the others {others}, and up to the cap it "
        f"earned {times} times as much"
    ) in text
    a, b = (f"{float(x[:-1]):.0f}%" for x in (ours, others))
    assert (
        f"at {a} of that action's against {b} of others, a policy that earned as much in all "
        f"got `target_worse` on {worse} of {k} logs of {users} users."
    ) in README.read_text(encoding="utf-8")


def test_the_figures_on_several_looks_are_those_of_their_record():
    record = (DOCS / "looks.txt").read_text(encoding="utf-8")
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    rows = re.findall(
        r"^(?:equal|bulk), .*: (\d+) / (\d+) .* with looks=5; (\d+) / (\d+) without; "
        r"(\d+) / (\d+) at ",
        record,
        re.M,
    )
    found = [[str(int(a) + int(b)) for a, b in zip(x[::2], x[1::2], strict=True)] for x in rows]
    shown = text.split("| Five looks, `looks=5` |")[1].split("\n\n")[0]
    assert re.findall(r"\| (\d+) \| (\d+) \| (\d+) \|$", shown, re.M) == [*map(tuple, found)]
    assert len(found) == 9
    # a policy that earns 20% less, at each size
    late = re.findall(
        r"^right, .*, 0\.8 times: \[(.*)\] with looks=5, \[(.*)\] without$", record, re.M
    )
    cells = [
        [f"{a} of {b}" for a, b in zip(*(x.split(", ") for x in row), strict=True)] for row in late
    ]
    shown = text.split("| The world | 2,000 users | 4,000 |")[1].split("\n\n")[0]
    assert [re.findall(r"\d+ of \d+", x) for x in shown.splitlines()[2:]] == cells
    assert len(cells) == 3
    widths = re.findall(
        r"^width, (.*): ([\d.]+) in the median, .* to ([\d.]+) in 8 of 10$", record, re.M
    )
    clicks, orders = (
        sorted({x[1] for x in widths if x[0].startswith(kind)}) for kind in ("clicks", "orders")
    )
    most = min(float(x[2]) for x in widths if x[0].startswith("orders") and "at 2%" in x[0])
    assert (
        f"went to {clicks[0]} times its width in the median with clicks and to {orders[0]} to "
        f"{orders[-1]} times with orders. With orders and an action at 2% it was {most} times as"
    ) in text
    assert len(widths) == 7 and len(clicks) == 1


def test_the_figures_on_a_few_mailings_are_those_of_their_record():
    found = re.findall(
        r"^mailings, (\d+), (effects|the same).*, ([\d,]+) users: a direction on (\d+) of 500 by "
        r"users(?:, \d+ by days, (\d+) by both)?$",
        (DOCS / "mailings.txt").read_text(encoding="utf-8"),
        re.M,
    )
    moved = {(sends, users): x for sends, what, users, *x in found if what == "effects"}
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    for users in ("2,000", "10,000"):
        few, (alone, both) = moved["8", users][0], moved["56", users]
        assert f"  | {users} | {few} | {alone} | {both} |\n" in text


def test_the_figures_on_policies_picked_from_their_log_are_those_of_their_record():
    found = {}
    for what, groups, users, looks, better, worse, gain in re.findall(
        r"^\w+, (.*), groups=(\d+), ([\d,]+) users, looks=(\d+): (\d+) / (\d+) by users, .* by "
        r"both; gain \+?(-?[\d.]+)%$",
        (DOCS / "picked.txt").read_text(encoding="utf-8"),
        re.M,
    ):
        found[what, groups, users, looks] = int(better), int(worse), gain
    assert len(found) == 24
    text = (DOCS / "intervals.md").read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    same, half = "the same log", "the other half of the users"
    sizes = ("5,000", "20,000")
    for groups in ("10", "1"):
        for users in sizes:
            cells = [found[what, groups, users, looks] for what in (same, half) for looks in "15"]
            shown = " | ".join(f"{better:,} / {worse}" for better, worse, _ in cells)
            assert f"\n| {users} | {groups} | {shown} |\n" in text
    gains = [found[same, "10", users, "1"][2] for users in sizes]
    assert (
        f"seemed to earn {gains[0]}% more in the median with 5,000 users and {gains[1]}% with "
        "20,000. More"
    ) in text
    halves = [sum(found[half, "10", users, "1"][:2]) for users in sizes]
    assert (
        f"got `target_better` on {found[same, '10', '5,000', '1'][0]} of 1,000 logs that it was "
        f"made from, and `reason` cannot see it. By halves a direction came on up to {max(halves)}."
    ) in readme
    anew, stays = (
        [found[f"an action {how}", "10", users, "1"][:2] for users in sizes]
        for how in ("for every row", "that stays")
    )
    assert (
        f"on {sum(anew[0])} of 1,000 logs with 5,000 users and on {sum(anew[1])} with 20,000. Where"
    ) in text
    assert (
        f"`target_better` came on {stays[0][0]} and {stays[1][0]}, and `target_worse` on "
        f"{stays[0][1]} and {stays[1][1]}: those who"
    ) in text
    once, ten = (
        [found["the best of ten", "10", users, looks] for users in sizes] for looks in ("1", "10")
    )
    assert (
        f"on {once[0][0]} of 1,000 logs with 5,000 users and on {once[1][0]} with 20,000, and with "
        f"`looks=10` on {ten[0][0]} and {ten[1][0]}. Its gain still looks larger than it is, by "
        f"{once[0][2]}% and {once[1][2]}% in the median"
    ) in text
