"""How often the note of D007 fires on the logs of docs/longdep.py.

It runs at commit 0047b5e, where `coverage_check` holds the note; D007 reverted it.

python docs/longnote.py SCENARIO LOGS, from the root of the checkout, prints one line of
JSON for each of LOGS logs of SCENARIO (C, L or D, as docs/longdep.py defines them) on
rows drawn from the seed 20261220. Log k takes its clicks from the seed
[20261220, 1, s, k] and is checked by `coverage_check` with units (10, 60), 308 data
sets and the seed [20261220, 2, s, k], where s is the code of the scenario's letter.
python docs/longnote.py summary RECORDS counts the logs on which the note fired.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from longdep import log, structure  # noqa: E402

from ope_checks import coverage_check  # noqa: E402

SEED = 20261220


def run(scenario, n_logs):
    rows = structure(SEED)
    s = ord(scenario)
    for k in range(n_logs):
        began = time.perf_counter()
        x = log(rows, scenario, np.random.default_rng([SEED, 1, s, k]))
        check = coverage_check(x, units=(10, 60), n_data_sets=308, seed=[SEED, 2, s, k])
        record = {
            "scenario": scenario,
            "log": k,
            "clicks": int(x.reward.sum()),
            "long_dependence": check.calibration["long_dependence"],
            "fired": any("dependence longer" in n for n in check.calibration["notes"]),
            "labels": {str(u): [round(c.coverage, 3), c.label] for u, c in check.items()},
            "notes": check.calibration["notes"],
            "seconds": round(time.perf_counter() - began, 1),
        }
        print(json.dumps(record), flush=True)


def summary(path):
    records = [json.loads(line) for line in Path(path).read_text().splitlines()]
    fired = {}
    for scenario in "CLD":
        of = [r for r in records if r["scenario"] == scenario]
        fired[scenario] = sum(r["fired"] for r in of)
        print(f"{scenario}: the note fired on {fired[scenario]} of {len(of)} logs")
    kept = fired["C"] <= 3 and fired["D"] >= 50
    print(f"at most 3 C logs and at least 50 D logs: {'met' if kept else 'not met'}")


if __name__ == "__main__":
    if sys.argv[1] == "summary":
        summary(sys.argv[2])
    else:
        run(sys.argv[1], int(sys.argv[2]))
