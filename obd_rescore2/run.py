"""The registered run (Section 9 of the registration).

    python -m obd_rescore2.run [--work-dir DIR] [--through BLOCK]

DIR (default ~/.cache/ope-checks/rescore2) holds the environments and the code that
setup.sh writes; the run adds the data and its state there. The blocks run in the order of
Section 9 (stop checks; replications; references; grid) up to BLOCK, by default the last
grid, and each writes its results to obd_rescore2/results/. The same command resumes a
stopped run. The replication at 500,000 rows runs only when BLOCK names it, in a window
that allows one process up to 8 GiB.

One adapter process runs at a time. Before each job the run waits while the file named by
OPE_PAUSE_FILE exists, and it records each job's CPU seconds and peak memory. A job that
holds more memory than its limit is stopped, and no job starts once the CPU hours of the
run reach the cap.
"""

import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow

from obd import data
from obd_rescore import logs, references
from obd_rescore.rules import compare
from obd_rescore2 import envs, inputs, rules

REGISTRATION = "f5218e2379346bbb7456b713b2a74abba2b65c41"
COMMITS = {
    "l6": "87296599f79071637003fea99c538e463718a19f",
    "chips": "2e533e9ba15546dd48e43df6dbd230812b903504",
}
RESULTS = Path(__file__).parent / "results"
WORK_DIR = Path.home() / ".cache" / "ope-checks" / "rescore2"
COMMAND = "python -m obd_rescore2.run"
N_ITEMS = 80
ARMS, TARGETS = inputs.ARMS, ("published", "own")
SIZES = {
    "c3_sample": 10_000,
    "c3_runs": 500,
    "c3_replication_runs": 150,
    "c4_sizes": (50_000, 100_000),
    "c4_runs": 500,
    "c4_replication_runs": 100,
    "c4_late_size": 500_000,
}
LEARNED = ("onehot", "finetune", "combined")
C3_GRID = ("ips", *LEARNED)
C3_PUBLISHED = {  # the names of jobs/utils/ope.py
    "Learned MIPS OneHot": "onehot",
    "Learned MIPS FineTune": "finetune",
    "Learned MIPS Combined": "combined",
    "MIPS (w/ SLOPE)": "mips_slope",
}
C4_ESTIMATORS = ("ips", "mips", "mips_slope", "chips_map", "chips_ml")
CHIPS = {"chips_ml": "primary", "chips_map": "secondary"}
GIB = 2**30
MEMORY = 3 * GIB  # the standing allowance of one process
LATE_MEMORY = 8 * GIB  # the window of the replication at 500,000 rows
CPU_CAP_HOURS = 120
POLL_SECONDS = 5


def now():
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def private(value):
    """The value with the home directory written as ~, so that no result names it."""
    return json.loads(json.dumps(value).replace(str(Path.home()), "~"))


def dump(path, value):
    path.write_text(json.dumps(private(value), indent=1) + "\n")


# A child forked from the run carries the run's own peak in ru_maxrss, since the peak
# survives exec; a small launcher between them reports the job's own peak.
LAUNCHER = """
import resource, subprocess, sys
code = subprocess.call(sys.argv[2:])
with open(sys.argv[1], "w") as f:
    f.write(str(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss))
sys.exit(code if code >= 0 else 128 - code)
"""


def session_peak(session):
    """The largest peak resident memory of the running processes of a session, in bytes."""
    peak = 0
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            if int(stat.read_text().rsplit(")", 1)[1].split()[3]) != session:
                continue
            status = stat.with_name("status").read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue
        for line in status.splitlines():
            if line.startswith("VmHWM:"):
                peak = max(peak, int(line.split()[1]) * 1024)
    return peak


def block_names(sizes):
    """The blocks of Section 9 in order; the replication at the late size comes only on
    request, after them."""
    c4 = sizes["c4_sizes"]
    return [
        "checks",
        "replication_c3",
        *[f"replication_c4_{s}" for s in c4],
        "references",
        "grid_c3",
        *[f"grid_c4_{s}" for s in c4],
    ]


class Run:
    """The state of a run in DIR/run, and its jobs in the published environments."""

    def __init__(self, work_dir, sizes):
        self.work, self.sizes = work_dir, sizes
        self.data, self.state = work_dir / "data", work_dir / "run"
        self.obp_data = self.data / logs.ROOT
        self.contexts = self.state / "contexts.json"
        self.src = envs.sources(work_dir)
        for sub in ("tables", "c3", "c4", "logs"):
            (self.state / sub).mkdir(parents=True, exist_ok=True)

    def event(self, **line):
        with open(self.state / "events.jsonl", "a") as f:
            f.write(json.dumps({"time": now()} | line) + "\n")

    def events(self):
        path = self.state / "events.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def cpu_hours(self):
        """CPU hours of every job and block written so far."""
        return sum(x.get("cpu_seconds", 0) for x in self.events()) / 3600

    def wait_while_paused(self, before):
        path = os.environ.get("OPE_PAUSE_FILE")
        if not path or not os.path.exists(path):
            return
        paused = now()
        while os.path.exists(path):
            time.sleep(POLL_SECONDS)
        self.event(event="paused", paused=paused, resumed=now(), before=before)

    def job(self, name, command, memory=MEMORY):
        """One command, alone; stops the run if it fails or holds more than `memory`."""
        used = self.cpu_hours()
        if used >= CPU_CAP_HOURS:
            raise SystemExit(f"{used:.1f} CPU hours used, the cap is {CPU_CAP_HOURS}")
        self.wait_while_paused(name)
        start, peak = time.time(), 0
        usage_file = self.state / "logs" / f"{name}.maxrss"
        usage_file.unlink(missing_ok=True)
        launch = [sys.executable, "-I", "-c", LAUNCHER, usage_file, *command]
        with open(self.state / "logs" / f"{name}.log", "a") as log:
            process = subprocess.Popen(
                [str(x) for x in launch],
                stdout=log,
                stderr=subprocess.STDOUT,
                env=envs.environ(),
                start_new_session=True,
            )
            while True:
                pid, status, usage = os.wait4(process.pid, os.WNOHANG)
                if pid:
                    break
                peak = max(peak, session_peak(process.pid))
                if peak > memory:
                    os.killpg(process.pid, signal.SIGKILL)
                    _, status, usage = os.wait4(process.pid, 0)
                    break
                time.sleep(POLL_SECONDS)
        process.returncode = os.waitstatus_to_exitcode(status)
        if usage_file.exists():
            peak = max(peak, int(usage_file.read_text()) * 1024)
        self.event(
            event="job",
            name=name,
            seconds=round(time.time() - start),
            cpu_seconds=round(usage.ru_utime + usage.ru_stime, 1),
            peak_gib=round(peak / GIB, 2),
            returncode=process.returncode,
        )
        if peak > memory:
            raise SystemExit(f"{name} held {peak / GIB:.2f} GiB, over its {memory / GIB:.2f} GiB")
        if process.returncode:
            raise SystemExit(f"{name} failed; see {self.state}/logs/{name}.log")

    def adapter(self, name, env, *args, memory=MEMORY):
        self.job(name, envs.adapter(self.work, env, *args), memory)

    def tables(self, policy):
        path = self.state / "tables" / f"{policy}_all.npz"
        if not path.exists():
            part = path.with_suffix(".part.npz")
            np.savez(part, **logs.tables(self.data, policy, "all", N_ITEMS))
            part.replace(path)
        with np.load(path) as saved:
            return dict(saved)

    def v_on(self):
        return logs.on_policy_value(self.tables("bts"))

    def pi(self, study):
        """The targets of a study's stream, drawn by its adapter once (Section 9)."""
        path = self.state / study / "pi.npy"
        if not path.exists():
            env = {"c3": "l6", "c4": "chips"}[study]
            runs = self.sizes[f"{study}_runs"]
            self.adapter(f"pi_{study}", env, "targets", path, "--runs", runs)
        return np.load(path)

    def record(self, path):
        """The header and the lines of an adapter's record."""
        header, *lines = [json.loads(x) for x in Path(path).read_text().splitlines()]
        rows = header["inputs"]["log_rows"]
        if rows != data.ROWS["random", "all"]:  # obp read every row
            raise SystemExit(f"{path}: obp read {rows} rows of the random log")
        return header, lines


def provenance(r, commit):
    """Versions, commits and the files used; stops if the code or a prior is not registered."""
    out = {
        "registration_commit": REGISTRATION,
        "code_commit": commit,
        "command": COMMAND,
        "archive_sha256": data.ARCHIVE_SHA256,
        "study": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "pyarrow": pyarrow.__version__,
            "float_parsing": logs.float_parsing(),
        },
        "third_party_commits": {},
    }
    for name, path in r.src.items():
        git = ["git", "-C", path, "rev-parse", "HEAD"]
        out["third_party_commits"][name] = subprocess.run(
            git, capture_output=True, text=True, check=True
        ).stdout.strip()
    if out["third_party_commits"] != COMMITS:
        raise SystemExit("the third-party code is not at the registered commits")
    for env in ("l6", "chips"):
        done = subprocess.run(
            envs.adapter(r.work, env, "environment", r.src[env]),
            capture_output=True,
            text=True,
            check=True,
            env=envs.environ(),
        )
        out[env] = json.loads(done.stdout)
        priors = [h for path, h in out[env]["files"].items() if path.endswith(data.PRIOR)]
        if priors != [data.PRIOR_SHA256]:
            raise SystemExit(f"the prior of environment {env} is not the registered file")
    return out


def checks(r):
    """Section 3: the archive and the stop checks of both logs of All, before any click."""
    data.fetch(r.data)
    path = r.state / "checks.json"
    if not path.exists():
        dump(path, data.check(r.data, ["all"]))
    found = json.loads(path.read_text())
    stops = {name: report["stops"] for name, report in found.items() if report["stops"]}
    dump(RESULTS / "checks.json", found)
    if stops:
        raise SystemExit(f"stopped by the checks of Section 3: {json.dumps(stops, indent=1)}")
    logs.extract(r.data, r.data, [("random", "all")])
    if not r.contexts.exists():
        part = r.contexts.with_suffix(".part")
        part.write_text(json.dumps(inputs.bts_contexts(r.data)))
        part.replace(r.contexts)


def replication_c3(r):
    """The published job of C3 through its entry point (departure 8); shares against V_on."""
    v_on, n, sample = r.v_on(), r.sizes["c3_replication_runs"], r.sizes["c3_sample"]
    trial = r.data / "experiments" / "experiment=c3" / f"trial={sample}"
    if not (trial / "replication.json").exists():
        args = [r.src["l6"], r.data, repr(v_on), "--runs", n, "--sample", sample]
        r.adapter("replication_c3", "l6", "replicate", *args)
    ended = json.loads((trial / "replication.json").read_text())
    if ended["runs"] != n or float(ended["inputs"]["v_on"]) != v_on:
        raise SystemExit(f"{trial}/replication.json is not of this run")
    published = pd.read_csv(trial / "result_df.csv", index_col=0, float_precision="round_trip")
    published["t"] = (published["est"] == "IPS").cumsum() - 1  # run-major, IPS first
    se = published.pivot(index="t", columns="est", values="se").reindex(range(n))
    # each estimator's squared error against IPS's: |Y - V_on| < |IPS - V_on|
    shares = {name: compare(se[name], se["IPS"], 0.0) for name in se.columns if name != "IPS"}
    labels = {}
    for name, key in C3_PUBLISHED.items():
        published_share = rules.C3_SHARES["mips_slope" if key == "mips_slope" else "learned"]
        labels[key] = rules.replication_c3(shares[name], published_share)
    lines = [{"t": t} | {name: float(x) for name, x in row.items()} for t, row in se.iterrows()]
    return {"v_on": v_on, "runs": n, "labels": labels, "shares_below_ips": shares}, se, lines


def replication_c4(r, size, memory=MEMORY):
    """The loop of run_real_experiment at one size in a fresh process (departure 8), the
    own-pair target on the same rows; shares of the published target against V_on."""
    v_on, n = r.v_on(), r.sizes["c4_replication_runs"]
    out = r.state / "c4" / f"replication_{size}.jsonl"
    if not out.exists():
        args = [r.src["chips"], r.obp_data, r.contexts, out, "--size", size, "--runs", n]
        r.adapter(
            f"replication_c4_{size}",
            "chips",
            "replicate",
            *args,
            "--targets",
            *TARGETS,
            memory=memory,
        )
    _, lines = r.record(out)
    if [(x["t"], x["target"]) for x in lines] != [(t, g) for t in range(n) for g in TARGETS]:
        raise SystemExit(f"{out} does not hold every run and target")
    published = [x for x in lines if x["target"] == "published"]
    shares = {
        name: compare([x[name] for x in published], [x["ips"] for x in published], v_on)
        for name in ("chips_ml", "mips_slope", "chips_map")
    }
    printed = rules.C4_SHARES[size]
    labels = {name: rules.replication_c4(x, printed[name]) for name, x in shares.items()}
    labels["mips_slope_count"] = rules.replication_c4(
        shares["mips_slope"], printed["mips_slope"], exact=True
    )
    rows = {x["rows"] for x in lines}
    if rows != {size}:
        raise SystemExit(f"{out}: runs of {sorted(rows)} rows, expected {size}")
    return {"v_on": v_on, "runs": n, "labels": labels, "shares": shares}, lines


def reference_values(r):
    """Section 6: V_on, and R_IPS,t of every run and target of each stream, with the
    intervals of C1's Section 6 for the mean target of each stream."""
    random, bts = r.tables("random"), r.tables("bts")
    v_on = logs.on_policy_value(bts)
    out = {"v_on": v_on}
    for study in ("c3", "c4"):
        pis = r.pi(study)[: r.sizes[f"{study}_runs"]]
        out[study] = {}
        for target in TARGETS:
            r_ips = references.values(random, references.applied(pis, target))["r_ips"]
            mean_target = references.applied(pis.mean(axis=0), target)
            out[study][target] = {
                "r_ips": [float(x) for x in r_ips],
                "mean_r_ips_over_v_on": float(np.mean(r_ips / v_on)),
                "intervals": references.intervals(random, bts, mean_target),
            }
    return out


def grid_inputs(r, study, size):
    """The multiplicities and seeds of a grid (Sections 5 and 7), drawn on this side."""
    n = r.sizes[f"{study}_runs"]
    paths = {name: r.state / study / f"{name}_{size}.npy" for name in ("blocks", "seeds")}
    if not paths["blocks"].exists():
        np.save(paths["blocks"], [inputs.multiplicities(study, size, t) for t in range(n)])
    if not paths["seeds"].exists():
        np.save(paths["seeds"], inputs.seeds(study, size, n))
    return paths["blocks"], paths["seeds"]


def grid_lines(r, study, size, out, estimators):
    """The lines of a grid record, checked: every run, arm and target once; the rows of
    each run as drawn on this side."""
    n = r.sizes[f"{study}_runs"]
    _, lines = r.record(out)
    keyed = {(x["t"], x["arm"], x["target"]): x for x in lines}
    if len(keyed) != len(lines) or sorted(keyed) != sorted(
        (t, a, g) for t in range(n) for a in ARMS for g in TARGETS
    ):
        raise SystemExit(f"{out} does not hold every run, arm and target once")
    per_block = r.tables("random")["rows"].sum(axis=(1, 2))
    drawn = np.load(r.state / study / f"blocks_{size}.npy")[:n] @ per_block
    for (t, arm, _), x in keyed.items():
        if x["rows"] != (size if arm == "rows" else drawn[t]):
            raise SystemExit(f"{out}: run {t} of the {arm} arm has {x['rows']} rows")
        if set(estimators) - set(x):
            raise SystemExit(f"{out}: run {t} lacks an estimator")
    return keyed


def summary(runs, estimators, refs, v_on):
    """Rows and mean errors over V_on of one cell, reported without a rule."""
    rows = [x["rows"] for x in runs]
    return {
        "rows": {"min": min(rows), "mean": float(np.mean(rows)), "max": max(rows)},
        "mean_error_over_v_on": {
            ref: {
                k: float(np.mean((np.array([x[k] for x in runs]) - v) / v_on)) for k in estimators
            }
            for ref, v in refs.items()
        },
    }


def c3_results(r, keyed, refs, replication_se):
    """Section 8 for C3: each cell's label over the three learned variants."""
    v_on, n = refs["v_on"], r.sizes["c3_runs"]
    for t in range(r.sizes["c3_replication_runs"]):  # IPS is deterministic
        ips = keyed[t, "rows", "published"]["ips"]
        if (v_on - np.float64(ips)) ** 2 != replication_se.loc[t, "IPS"]:
            raise SystemExit(f"run {t} of C3 does not repeat the IPS of the replication")
    cells = {}
    for arm in ARMS:
        for target in TARGETS:
            runs = [keyed[t, arm, target] for t in range(n)]
            r_ips = np.array(refs["c3"][target]["r_ips"][:n])
            for x, v in zip(runs, r_ips, strict=True):
                x["r_ips"] = float(v)
            ips = [x["ips"] for x in runs]
            learned = {k: [x[k] for x in runs] for k in LEARNED}
            cell = {ref: rules.c3(learned, ips, v) for ref, v in (("v_on", v_on), ("r_ips", r_ips))}
            cells[f"{arm}/{target}"] = cell | summary(
                runs, C3_GRID, {"v_on": v_on, "r_ips": r_ips}, v_on
            )
    return cells


def c4_cell(runs, v):
    """CHIPS ML (primary) and CHIPS MAP (secondary) against MIPS (w/ SLOPE) and IPS."""
    mips, ips = [x["mips_slope"] for x in runs], [x["ips"] for x in runs]
    return {name: rules.c4([x[name] for x in runs], mips, ips, v) for name in CHIPS}


def c4_results(r, size, keyed, refs, replication):
    """Section 8 for C4 at one size."""
    v_on, n = refs["v_on"], r.sizes["c4_runs"]
    for x in replication or []:  # IPS and MIPS do not read the global stream
        if x["target"] != "published":
            continue
        line = keyed[x["t"], "rows", "published"]
        if any(x[k] != line[k] for k in ("ips", "mips", "mips_slope")):
            raise SystemExit(f"run {x['t']} of C4 at {size} does not repeat the replication")
    cells = {}
    for arm in ARMS:
        for target in TARGETS:
            runs = [keyed[t, arm, target] for t in range(n)]
            r_ips = np.array(refs["c4"][target]["r_ips"][:n])
            for x, v in zip(runs, r_ips, strict=True):
                x["r_ips"] = float(v)
            cell = {"v_on": c4_cell(runs, v_on), "r_ips": c4_cell(runs, r_ips)}
            cells[f"{arm}/{target}"] = cell | summary(
                runs, C4_ESTIMATORS, {"v_on": v_on, "r_ips": r_ips}, v_on
            )
    return cells


def without_labels(comparison):
    return {k: x for k, x in comparison.items() if k != "label"}


def replication_own(lines, refs):
    """The own-pair target on the rows of a replication, reported without a rule."""
    own = [x for x in lines if x["target"] == "own"]
    r_ips = np.array(refs["c4"]["own"]["r_ips"])[[x["t"] for x in own]]
    return {
        ref: {name: without_labels(x) for name, x in c4_cell(own, v).items()}
        for ref, v in (("v_on", refs["v_on"]), ("r_ips", r_ips))
    }


def labels(c3, c4):
    """Every label, the primary labels of Section 8 first."""
    c3_labels = {
        cell: {ref: x[ref]["label"] for ref in ("v_on", "r_ips")} for cell, x in c3.items()
    }
    c4_labels = {
        size: {
            cell: {
                ref: {name: x[ref][name]["label"] for name in CHIPS} for ref in ("v_on", "r_ips")
            }
            for cell, x in cells.items()
        }
        for size, cells in c4.items()
    }
    primary = {"c3_blocks_own_against_r_ips": c3_labels["blocks/own"]["r_ips"]}
    if "100000" in c4_labels:
        primary["c4_100000_blocks_own_against_r_ips"] = c4_labels["100000"]["blocks/own"]["r_ips"][
            "chips_ml"
        ]
    return {"primary": primary, "c3": c3_labels, "c4": c4_labels}


def write_lines(name, lines):
    path = RESULTS / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(private(x)) + "\n" for x in lines))


def run(work_dir=WORK_DIR, sizes=SIZES, through=None, commit=None):
    """Section 9: the blocks in order up to `through`, each writing its results."""
    if not np.__version__.startswith("2.5."):
        raise SystemExit("the registered random streams are those of numpy 2.5")
    names = block_names(sizes)
    late = f"replication_c4_{sizes['c4_late_size']}"
    through = through or names[-1]
    if through not in [*names, late]:
        raise SystemExit(f"no block {through}; the blocks are {[*names, late]}")
    todo = names if through == late else names[: names.index(through) + 1]
    RESULTS.mkdir(exist_ok=True)
    r = Run(work_dir, sizes)
    r.event(event="start", commit=commit, through=through)
    about = provenance(r, commit)

    import resource  # noqa: PLC0415  (Unix only; the tests are also collected on Windows)

    def done(block):
        cpu = resource.getrusage(resource.RUSAGE_SELF)
        r.event(
            event="block done",
            block=block,
            cpu_seconds=round(cpu.ru_utime + cpu.ru_stime - done.cpu, 1),
            study_peak_gib=round(cpu.ru_maxrss * 1024 / GIB, 2),
        )
        done.cpu = cpu.ru_utime + cpu.ru_stime
        if cpu.ru_maxrss * 1024 > MEMORY:
            raise SystemExit(f"the study process held {cpu.ru_maxrss * 1024 / GIB:.2f} GiB")
        files = [*r.state.rglob("*pauses.jsonl"), *r.data.glob("experiments/*/*/pauses.jsonl")]
        pauses = {
            str(p.relative_to(r.work)): [json.loads(x) for x in p.read_text().splitlines()]
            for p in sorted(files)
        }
        dump(
            RESULTS / "provenance.json",
            about | {"sizes": sizes, "events": r.events(), "adapter_pauses": pauses},
        )

    done.cpu = 0.0
    replication, refs, c3, c4, out = {"c4": {}}, None, None, {}, {}
    for block in todo:
        if block == "checks":
            checks(r)
        elif block == "replication_c3":
            replication["c3"], out["c3_se"], lines = replication_c3(r)
            write_lines("replication/c3", lines)
        elif block.startswith("replication_c4_"):
            size = int(block.rsplit("_", 1)[1])
            replication["c4"][str(size)], out[size] = replication_c4(r, size)
            write_lines(f"replication/c4_{size}", out[size])
        elif block == "references":
            refs = reference_values(r)
            dump(RESULTS / "references.json", refs)
        elif block == "grid_c3":
            size = sizes["c3_sample"]
            path = r.state / "c3" / "grid.jsonl"
            args = [r.src["l6"], r.obp_data, r.state / "c3" / "pi.npy", *grid_inputs(r, "c3", size)]
            options = ["--estimators", *C3_GRID, "--last", sizes["c3_runs"] - 1, "--sample", size]
            if not complete(path, sizes["c3_runs"]):
                r.adapter("grid_c3", "l6", "runs", *args, path, *options)
            keyed = grid_lines(r, "c3", size, path, C3_GRID)
            c3 = c3_results(r, keyed, refs, out["c3_se"])
            dump(RESULTS / "c3.json", c3)
            write_lines("c3/grid", [keyed[k] for k in sorted(keyed)])
        else:
            size = int(block.rsplit("_", 1)[1])
            path = r.state / "c4" / f"grid_{size}.jsonl"
            args = [r.src["chips"], r.obp_data, r.contexts, r.state / "c4" / "pi.npy"]
            args += [*grid_inputs(r, "c4", size), path, "--size", size]
            if not complete(path, sizes["c4_runs"]):
                r.adapter(block, "chips", "runs", *args, "--last", sizes["c4_runs"] - 1)
            keyed = grid_lines(r, "c4", size, path, C4_ESTIMATORS)
            c4[str(size)] = c4_results(r, size, keyed, refs, out.get(size))
            dump(RESULTS / "c4.json", c4)
            write_lines(f"c4/grid_{size}", [keyed[k] for k in sorted(keyed)])
        if block.startswith("replication"):
            dump(RESULTS / "replication.json", replication)
        done(block)
    if through == late:
        size = sizes["c4_late_size"]
        replication["c4"][str(size)], out[size] = replication_c4(r, size, LATE_MEMORY)
        write_lines(f"replication/c4_{size}", out[size])
    if refs is not None:
        replication["c4_own_target"] = {
            str(size): replication_own(out[size], refs)
            for size in [*sizes["c4_sizes"], sizes["c4_late_size"]]
            if size in out
        }
        dump(RESULTS / "replication.json", replication)
    if c3 is not None and len(c4) == len(sizes["c4_sizes"]):
        dump(RESULTS / "labels.json", labels(c3, c4))
    if through == late:
        done(late)
    r.event(event="through", block=through)
    return {"replication": replication, "references": refs, "c3": c3, "c4": c4}


def complete(path, n):
    """Whether a grid record holds its 4 n whole lines (each run, arm and target)."""
    if not path.exists():
        return False
    text = path.read_text()
    return text.endswith("\n") and len(text.splitlines()) == 1 + 4 * n


def code_commit():
    """The commit of the code; the run refuses code that differs from it."""

    def git(*args):
        done = subprocess.run(
            ["git", *args], cwd=RESULTS.parent, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    paths = [".", "../obd", "../obd_rescore", ":(exclude)results"]
    if git("status", "--porcelain", "--", *paths):
        raise SystemExit("obd_rescore2, obd_rescore or obd differs from its commit")
    return git("rev-parse", "HEAD")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work-dir", type=Path, default=WORK_DIR)
    parser.add_argument("--through")
    args = parser.parse_args()
    commit = code_commit()
    events = args.work_dir / "run" / "events.jsonl"
    if events.exists():
        lines = [json.loads(x) for x in events.read_text().splitlines()]
        started = {x["commit"] for x in lines if x["event"] == "start"}
        if started - {commit}:
            raise SystemExit(f"the run was started at {started}, not at {commit}")
    try:
        run(args.work_dir, through=args.through, commit=commit)
    except SystemExit as stop:
        events.parent.mkdir(parents=True, exist_ok=True)
        with open(events, "a") as f:
            f.write(json.dumps({"time": now(), "event": "stopped", "reason": str(stop)}) + "\n")
        raise


if __name__ == "__main__":
    main()
