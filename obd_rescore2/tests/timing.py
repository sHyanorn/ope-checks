"""Time and memory of the adapters' calls on synthetic logs of All's size (Section 9).

    python -m obd_rescore2.tests.timing DIR NAME [NAME ...] [--work-dir W]

DIR receives the synthetic archive, written once, and the outputs; W holds the
environments that setup.sh writes. Each NAME is one call in its own process, one thread,
under nice 19; prints its wall and CPU seconds, peak resident memory and the load average
before it. A call of one run of the grid less the call that only loads the log is the cost
of a run.
"""

import argparse
import json
import os
import subprocess
from pathlib import Path

import numpy as np

from obd import data
from obd_rescore import logs
from obd_rescore2 import envs, inputs
from obd_rescore2.tests import synthetic

ROWS = {"random": data.ROWS["random", "all"], "bts": 10_000}
LOAD = {
    "l6": """
import sys
sys.path.insert(0, sys.argv[1])
import l6, shared
code = l6.published_code(sys.argv[2])
with shared.without_affinity():
    dataset = code[1](behavior_policy="random", data_path=sys.argv[3], campaign="all")
shared.blocks(dataset.data["timestamp"])
""",
    "chips": """
import json, sys
sys.path.insert(0, sys.argv[1])
import chips, shared
code = chips.published_code(sys.argv[2])
dataset, X, x_b_idx_ = chips.load(code, sys.argv[3], json.loads(open(sys.argv[4]).read()))
shared.blocks(dataset.data["timestamp"])
""",
}
LEARNED = ["ips", "onehot", "finetune", "combined"]
ALL_C4 = ["ips", "mips", "mips_slope", "chips_map", "chips_ml"]


def prepare(out, work_dir):
    """The archive, the extracted logs and the inputs of one run of each study."""
    if not (out / data.ARCHIVE).exists():
        synthetic.write(out, ROWS, np.random.default_rng(0))
    extracted = out / logs.ROOT
    if not extracted.exists():
        logs.extract(out, out, [("random", "all"), ("bts", "all")])
    contexts = out / "contexts.json"
    if not contexts.exists():
        contexts.write_text(json.dumps(inputs.bts_contexts(out)))
    v_on = logs.on_policy_value(logs.tables(out, "bts", "all", synthetic.N_ITEMS))
    files = {}
    for study, env, size in (
        ("c3", "l6", 10_000),
        ("c4", "chips", 50_000),
        ("c4", "chips", 100_000),
    ):
        pi = out / f"{study}_pi.npy"
        if not pi.exists():
            subprocess.run(envs.adapter(work_dir, env, "targets", pi, "--runs", 1), check=True)
        blocks, seeds = out / f"{study}_{size}_blocks.npy", out / f"{study}_{size}_seeds.npy"
        np.save(blocks, [inputs.multiplicities(study, size, 0)])
        np.save(seeds, inputs.seeds(study, size, 1))
        files[size] = [pi, blocks, seeds]
    return extracted, contexts, v_on, files


def calls(out, work_dir):
    extracted, contexts, v_on, files = prepare(out, work_dir)
    src = envs.sources(work_dir)
    python = {env: str(envs.python(work_dir, env)) for env in ("l6", "chips")}

    def l6_runs(name, arm, estimators):
        args = ["runs", src["l6"], extracted, *files[10_000], out / f"{name}.jsonl", "--arms", arm]
        return envs.adapter(work_dir, "l6", *args, "--last", 0, "--estimators", *estimators)

    def chips_runs(name, size, arm):
        args = ["runs", src["chips"], extracted, contexts, *files[size], out / f"{name}.jsonl"]
        return envs.adapter(work_dir, "chips", *args, "--size", size, "--arms", arm, "--last", 0)

    out_calls = {
        "c3_load": [python["l6"], "-I", "-c", LOAD["l6"], envs.ADAPTERS, src["l6"], extracted],
        "c3_learned_rows": l6_runs("c3_learned_rows", "rows", LEARNED),
        "c3_learned_blocks": l6_runs("c3_learned_blocks", "blocks", LEARNED),
        "c3_slope_rows": l6_runs("c3_slope_rows", "rows", ["mips_slope"]),
        "c3_slope_blocks": l6_runs("c3_slope_blocks", "blocks", ["mips_slope"]),
        "c3_replication": envs.adapter(
            work_dir, "l6", "replicate", src["l6"], out, repr(v_on), "--runs", 1
        ),
        "c4_load": [
            python["chips"],
            "-I",
            "-c",
            LOAD["chips"],
            envs.ADAPTERS,
            src["chips"],
            extracted,
            contexts,
        ],
    }
    for size in (50_000, 100_000):
        for arm in ("rows", "blocks"):
            name = f"c4_{arm}_{size}"
            out_calls[name] = chips_runs(name, size, arm)
    return {name: [str(x) for x in command] for name, command in out_calls.items()}


def measure(command, log):
    """Wall and CPU seconds and peak GB of one process, with the load average before it.

    GNU time reports them: a child forked from this process would count this process's
    memory in its own peak, since the peak survives exec.
    """
    load = os.getloadavg()
    usage = log.with_name("usage.txt")
    with open(log, "a") as f:
        done = subprocess.run(
            ["/usr/bin/time", "-f", "%e %U %S %M", "-o", usage, "nice", "-n", "19", *command],
            stdout=f,
            stderr=f,
            env=envs.environ(),
        )
    if done.returncode:
        raise SystemExit(f"{' '.join(command[:4])} failed; see {log}")
    seconds, user, system, peak_kb = usage.read_text().split()
    return {
        "seconds": float(seconds),
        "cpu_seconds": round(float(user) + float(system), 1),
        "peak_gb": round(int(peak_kb) / 1e6, 2),
        "load_before": [round(x, 2) for x in load],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    commands = calls(args.out, args.work_dir)
    for name in args.names:
        for old in args.out.glob(f"{name}.*"):
            old.unlink()
        result = measure(commands[name], args.out / "timing.log")
        print(json.dumps({"name": name, **result}), flush=True)


if __name__ == "__main__":
    main()
