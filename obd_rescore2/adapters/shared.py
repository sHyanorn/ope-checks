"""What the adapters of C3 and C4 share, beside the modules of obd_rescore/adapters."""

import json
import os
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from obp.policy import BernoulliTS

C1_ADAPTERS = Path(__file__).resolve().parents[2] / "obd_rescore" / "adapters"
sys.path.insert(0, str(C1_ADAPTERS))
from common import Record, block_rows, blocks, environment, package_files, sha256  # noqa: E402,F401
from mips import KEYS, layouts  # noqa: E402,F401

ARMS = ("rows", "blocks")
TARGETS = ("published", "own")
AFFINITY = "user-item_affinity_"
PAUSE_POLL_SECONDS = 5


def targets(random_state, n_runs):
    """pi_t[a, k] of runs 0 to n_runs - 1, drawn in order from one BTS policy of All."""
    policy = BernoulliTS(
        n_actions=80,
        len_list=3,
        random_state=random_state,
        is_zozotown_prior=True,
        campaign="all",
    )
    return np.array([policy.compute_batch_action_dist(n_rounds=1)[0] for _ in range(n_runs)])


@contextmanager
def without_affinity():
    """Logs read by pandas.read_csv leave out the 80 affinity columns (departure 3).

    The published loaders call pandas.read_csv; only the columns they are given change.
    """
    read_csv = pd.read_csv

    def read(path, *args, **kwargs):
        if Path(path).name != "item_context.csv":
            kwargs["usecols"] = lambda column: not column.startswith(AFFINITY)
        return read_csv(path, *args, **kwargs)

    pd.read_csv = read
    try:
        yield
    finally:
        pd.read_csv = read_csv


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def wait_while_paused(events, before):
    """Wait while the file named by OPE_PAUSE_FILE exists, and record the pause (Section 9)."""
    path = os.environ.get("OPE_PAUSE_FILE")
    if not path or not os.path.exists(path):
        return
    paused = utc_now()
    while os.path.exists(path):
        time.sleep(PAUSE_POLL_SECONDS)
    with open(events, "a") as f:
        f.write(json.dumps({"paused": paused, "resumed": utc_now(), "before": before}) + "\n")


def pause_events(out):
    """The file beside a record that holds its pauses."""
    return Path(out).with_suffix(".pauses.jsonl")


def block_feedback(dataset, block, m):
    """The run's data from the rows of the drawn blocks (departure 6), and those rows."""
    feedback = dataset.obtain_batch_bandit_feedback()
    rows = block_rows(block, m)
    for key in KEYS:
        feedback[key] = feedback[key][rows]
    feedback["n_rounds"] = len(rows)
    return feedback, rows


def record_inputs(args, files):
    """The inputs that decide a record: the arguments and the sha256 of each input file."""
    skip = {"command", "out", "first", "last"}
    inputs = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    inputs = {k: v for k, v in inputs.items() if k not in skip}
    inputs.update({f"{name}_sha256": sha256(path) for name, path in files.items()})
    return inputs
