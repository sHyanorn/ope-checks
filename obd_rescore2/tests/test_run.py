"""The run end to end on a synthetic archive of All, its resumption and its stops."""

import json
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import yaml

from obd import data
from obd_rescore import logs, references
from obd_rescore2 import rules
from obd_rescore2 import run as registered
from obd_rescore2.tests import synthetic
from obd_rescore2.tests.conftest import DIR, ROWS, python

SIZES = {
    "c3_sample": 1000,
    "c3_runs": 3,
    "c3_replication_runs": 2,
    "c4_sizes": (50_000,),
    "c4_runs": 2,
    "c4_replication_runs": 2,
    "c4_late_size": 500_000,
}
JOBS = ["replication_c3", "replication_c4_50000", "pi_c3", "pi_c4", "grid_c3", "grid_c4_50000"]
COMMITTED = Path(registered.__file__).parent / "results"
# An absolute path into a home directory on Linux, macOS, Windows (also as JSON escapes it)
# or WSL, whichever machine wrote it
HOME_PATH = re.compile(r'/home/[^/\s"]+/|/Users/[^/\s"]+/|[A-Za-z]:(\\{1,2}|/)Users(\\{1,2}|/)')


def home_paths(directory):
    """The files under `directory` that name an absolute home path, with the first one."""
    found = ((p, HOME_PATH.search(p.read_text())) for p in sorted(directory.rglob("*.json*")))
    return [(str(p.relative_to(directory)), m.group()) for p, m in found if m]


@pytest.fixture(scope="module")
def obd(tmp_path_factory):
    """A synthetic archive of All and a prior file, as `obd.data` reads them."""
    path = tmp_path_factory.mktemp("obd")
    rng = np.random.default_rng(5)
    synthetic.write(path, ROWS, rng)
    prior = {"alpha": rng.uniform(1, 50, 80).tolist(), "beta": rng.uniform(1000, 5000, 80).tolist()}
    (path / data.PRIOR).write_text(yaml.safe_dump({"all": prior}))
    return path


@pytest.fixture
def small(tmp_path, monkeypatch, obd):
    """A work directory with the synthetic archive and the environments of C3 and C4."""
    python("l6"), python("chips")
    work = tmp_path / "work"
    (work / "data").mkdir(parents=True)
    for name in ("envs", "src"):
        (work / name).symlink_to(DIR / name)
    for name in (data.ARCHIVE, data.PRIOR):
        (work / "data" / name).symlink_to(obd / name)
    monkeypatch.setattr(data, "fetch", lambda data_dir: None)
    monkeypatch.setattr(data, "ROWS", {(p, "all"): n for p, n in ROWS.items()})
    monkeypatch.setattr(registered, "RESULTS", tmp_path / "results")
    return work


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


def changed(path, number, **values):
    """Change the values of one line of a record; returns the text it held."""
    text = path.read_text()
    rows = text.splitlines()
    rows[number] = json.dumps(json.loads(rows[number]) | values)
    path.write_text("\n".join(rows) + "\n")
    return text


def test_the_run_goes_block_by_block_and_resumes(small):
    first = registered.run(small, SIZES, commit="c")
    results, state = registered.RESULTS, small / "run"
    events = lines(state / "events.jsonl")
    blocks = [x["block"] for x in events if x["event"] == "block done"]
    assert blocks == registered.block_names(SIZES)
    jobs = [x for x in events if x["event"] == "job"]
    assert [x["name"] for x in jobs] == JOBS  # replications before references and grid
    assert all(x["cpu_seconds"] > 0 and 0 < x["peak_gib"] < 3 for x in jobs)

    replication = json.loads((results / "replication.json").read_text())
    assert set(replication["c3"]["labels"]) == {"onehot", "finetune", "combined", "mips_slope"}
    assert replication["c3"]["shares_below_ips"]["MIPS (w/ SLOPE)"]["runs"] == 2
    assert set(replication["c4"]["50000"]["labels"]) == {
        "chips_ml",
        "mips_slope",
        "chips_map",
        "mips_slope_count",
    }
    assert set(replication["c4_own_target"]["50000"]["r_ips"]["chips_ml"]) >= {"d", "both"}
    assert "label" not in replication["c4_own_target"]["50000"]["v_on"]["chips_ml"]

    # each run is scored against the reference of its own target
    tables = logs.tables(small / "data", "random", "all", synthetic.N_ITEMS)
    for study, name in (("c3", "c3/grid"), ("c4", "c4/grid_50000")):
        pis = np.load(state / study / "pi.npy")
        values = {
            target: references.values(tables, references.applied(pis, target))["r_ips"]
            for target in registered.TARGETS
        }
        grid = lines(results / f"{name}.jsonl")
        assert len(grid) == 4 * SIZES[f"{study}_runs"]
        for x in grid:
            assert x["r_ips"] == values[x["target"]][x["t"]]
    grid = lines(results / "c3" / "grid.jsonl")
    runs = [x for x in grid if (x["arm"], x["target"]) == ("blocks", "own")]
    runs.sort(key=lambda x: x["t"])
    again = rules.c3(
        {k: [x[k] for x in runs] for k in registered.LEARNED},
        [x["ips"] for x in runs],
        [x["r_ips"] for x in runs],
    )
    assert again == first["c3"]["blocks/own"]["r_ips"]
    labels = json.loads((results / "labels.json").read_text())
    assert labels["primary"]["c3_blocks_own_against_r_ips"] == again["label"]
    assert set(first["c4"]["50000"]["rows/own"]["r_ips"]) == {"chips_ml", "chips_map"}
    for path in results.rglob("*.json*"):
        assert str(Path.home()) not in path.read_text(), path
    assert home_paths(results) == []

    # a stopped grid resumes; a finished grid is not run again
    c4 = (results / "c4.json").read_text()
    record = state / "c4" / "grid_50000.jsonl"
    record.write_text("".join(record.read_text().splitlines(keepends=True)[:-3]) + '{"t": 1')
    assert registered.run(small, SIZES, commit="c") == first
    assert (results / "c4.json").read_text() == c4
    events = lines(state / "events.jsonl")
    second = events[[x["event"] for x in events].index("start", 1) :]
    assert [x["name"] for x in second if x["event"] == "job"] == ["grid_c4_50000"]

    # lines that the checks before the labels read, changed in the state
    for path, number, values, stop in [
        (state / "c4" / "replication_50000.jsonl", 1, {"ips": 0.5}, "does not repeat the repl"),
        (state / "c3" / "grid.jsonl", 2, {"rows": 7}, "has 7 rows"),
        (state / "c3" / "grid.jsonl", 0, {"inputs": {"log_rows": 7}}, "obp read 7 rows"),
    ]:
        kept = changed(path, number, **values)
        with pytest.raises(SystemExit, match=stop):
            registered.run(small, SIZES, commit="c")
        path.write_text(kept)
    trial = small / "data" / "experiments" / "experiment=c3" / "trial=1000" / "result_df.csv"
    kept = trial.read_text()
    trial.write_text(kept.replace(",IPS,", ",IPS,1", 1))
    with pytest.raises(SystemExit, match="run 0 of C3 does not repeat the IPS"):
        registered.run(small, SIZES, commit="c")
    trial.write_text(kept)


def test_a_stop_check_ends_the_run_before_any_click_is_read(small, monkeypatch):
    rows = dict(data.ROWS) | {("bts", "all"): ROWS["bts"] + 1}
    monkeypatch.setattr(data, "ROWS", rows)
    with pytest.raises(SystemExit, match="stopped by the checks"):
        registered.run(small, SIZES, commit="c")
    state = sorted(p.name for p in (small / "run").rglob("*.*"))
    assert state == ["checks.json", "events.jsonl"]
    found = json.loads((registered.RESULTS / "checks.json").read_text())
    assert found["bts/all"]["stops"] == [f"{ROWS['bts']} rows, expected {ROWS['bts'] + 1}"]


def test_the_run_stops_on_other_commits_and_on_another_prior(small, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(registered, "COMMITS", registered.COMMITS | {"chips": "0" * 40})
        with pytest.raises(SystemExit, match="not at the registered commits"):
            registered.run(small, SIZES, commit="c")
    monkeypatch.setattr(data, "PRIOR_SHA256", "0" * 64)
    with pytest.raises(SystemExit, match="the prior of environment l6 is not the registered"):
        registered.run(small, SIZES, commit="c")
    assert [p.name for p in (small / "run").rglob("*.*")] == ["events.jsonl"]


def test_the_run_names_its_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(registered, "RESULTS", tmp_path / "results")
    with pytest.raises(SystemExit, match="no block grid_c4_1"):
        registered.run(tmp_path / "work", SIZES, through="grid_c4_1")
    assert not (tmp_path / "work").exists()
    assert registered.block_names(registered.SIZES)[-3:] == [
        "grid_c3",
        "grid_c4_50000",
        "grid_c4_100000",
    ]


@pytest.fixture
def bare(tmp_path, monkeypatch):
    monkeypatch.setattr(registered, "POLL_SECONDS", 0.1)
    return registered.Run(tmp_path, SIZES)


def test_a_job_over_its_memory_is_stopped_and_recorded(bare):
    hold = "import time; x = bytearray(200 * 2**20); x[::4096] = b'1' * (len(x) // 4096); "
    hold += "time.sleep(5)"
    start = time.time()
    with pytest.raises(SystemExit, match=r"held 0\.\d+ GiB, over its 0\.05 GiB"):
        bare.job("big", [sys.executable, "-c", hold], memory=50 * 2**20)
    assert time.time() - start < 4  # stopped while it ran
    (event,) = bare.events()
    assert (event["name"], event["returncode"]) == ("big", -9)
    # the job's own peak, not that of the process that started it
    bare.job("ok", [sys.executable, "-c", hold.replace("200", "100")], memory=2**30)
    assert 0.09 < bare.events()[-1]["peak_gib"] < 0.15
    with pytest.raises(SystemExit, match="small failed"):
        bare.job("small", [sys.executable, "-c", "raise SystemExit(3)"])


def test_no_job_starts_once_the_cpu_hours_reach_the_cap(bare):
    bare.event(event="job", name="a", cpu_seconds=100 * 3600)
    bare.event(event="block done", block="b", cpu_seconds=20 * 3600)
    with pytest.raises(SystemExit, match="120.0 CPU hours used"):
        bare.job("c", [sys.executable, "-c", ""])
    assert not (bare.state / "logs" / "c.log").exists()


def test_a_job_waits_while_the_pause_file_exists(bare, tmp_path, monkeypatch):
    pause = tmp_path / "pause"
    pause.touch()
    monkeypatch.setenv("OPE_PAUSE_FILE", str(pause))
    threading.Timer(1, pause.unlink).start()
    out = tmp_path / "started"
    bare.job("j", [sys.executable, "-c", f"open({str(out)!r}, 'w')"])
    paused, job = bare.events()  # the pause is recorded before the job ran
    assert (paused["event"], paused["before"], job["name"]) == ("paused", "j", "j")
    assert out.exists() and paused["paused"] < paused["resumed"] <= job["time"]


def test_main_refuses_another_commit_and_records_a_stop(tmp_path, monkeypatch):
    events = tmp_path / "run" / "events.jsonl"
    events.parent.mkdir()
    events.write_text(json.dumps({"event": "start", "commit": "a"}) + "\n")
    monkeypatch.setattr(sys, "argv", ["run", "--work-dir", str(tmp_path)])
    monkeypatch.setattr(registered, "code_commit", lambda: "b")
    with pytest.raises(SystemExit, match="not at b"):
        registered.main()

    def stopped(work_dir, through, commit):
        raise SystemExit("a reason")

    monkeypatch.setattr(registered, "code_commit", lambda: "a")
    monkeypatch.setattr(registered, "run", stopped)
    with pytest.raises(SystemExit, match="a reason"):
        registered.main()
    last = json.loads(events.read_text().splitlines()[-1])
    assert (last["event"], last["reason"]) == ("stopped", "a reason")


def test_no_committed_record_names_a_home_directory():
    assert len(list(COMMITTED.rglob("*.json*"))) > 10
    assert home_paths(COMMITTED) == []


@pytest.mark.parametrize(
    "planted",
    ["/home/someone/work", "/Users/someone/work", "C:\\Users\\someone", "/mnt/c/Users/someone/"],
)
def test_a_home_path_written_on_another_machine_is_found(tmp_path, planted):
    copy = tmp_path / "checks.json"
    found = json.loads((COMMITTED / "checks.json").read_text())
    found["random/all"]["path"] = planted
    copy.write_text(json.dumps(found, indent=1))
    ((name, match),) = home_paths(tmp_path)
    assert name == "checks.json" and match in json.dumps(planted)
