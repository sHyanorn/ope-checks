"""The time of `coverage_check` on a synthetic log.

python docs/timing.py ROWS RATE DATA_SETS [UNIT | OPTION ...], from the root of the checkout.
Three rows to an impression over one day, each with a propensity of its own and one
of 80 actions, and a share RATE of them rewarded. Each UNIT is rows, impressions or
a block length in minutes; without them the check takes its default units. Two runs
that differ only in DATA_SETS give the time of one data set, without the
calibration. Four options make the log more like one of a real site: with `strings` its
actions and impressions are strings, and integers without; with `dependent` two rows of
an impression are both rewarded twice as often as independent ones, and as often without;
with `users` an impression is a user with 20 rows at any time of a week, and with `long` as
well at any time of eight weeks. With `interval` in place of DATA_SETS it times
`block_interval` for the one UNIT given, and with `comparison` `compare_policies`. Peak memory
as Linux reports it.
"""

import os
import platform
import resource
import subprocess
import sys
import time

import numpy as np

from ope_checks import Log, block_interval, compare_policies, coverage_check


def cpu():
    """The model of the CPU, from /proc/cpuinfo where there is one."""
    try:
        with open("/proc/cpuinfo") as f:
            return next(line.split(":")[1].strip() for line in f if line.startswith("model name"))
    except OSError:
        return platform.processor()


n, rate = int(sys.argv[1]), float(sys.argv[2])
timed = {"interval": block_interval, "comparison": compare_policies}.get(sys.argv[3])
n_data_sets = 0 if timed else int(sys.argv[3])
options = [x for x in ("strings", "dependent", "users", "long") if x in sys.argv[4:]]
named = [u for u in sys.argv[4:] if u not in options]
units = tuple(u if u in ("rows", "impressions") else int(u) for u in named)
commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout
print(f"commit {commit.strip()}, Python {platform.python_version()}, numpy {np.__version__}")
print(f"{os.cpu_count()} CPUs, {cpu()}; load average at the start {os.getloadavg()[0]:.1f}")

rng = np.random.default_rng(0)
impression = np.arange(n) // 3
start = 1.7e9 + np.sort(rng.uniform(0, 86_400, n // 3 + 1))
when = start[impression]
if "users" in options:
    days = 56 if "long" in options else 7
    impression, when = np.arange(n) // 20, 1.7e9 + rng.uniform(0, days * 86_400, n)
propensity = rng.uniform(0.01, 0.5, n)
action = rng.integers(0, 80, n)
reward = (rng.random(n) < rate).astype(float)
target = rng.uniform(0, 0.5, n)
if "dependent" in options:
    reward = (rng.random(n) < 2 * rate * (rng.random(impression.max() + 1) < 0.5)[impression]) * 1.0
ids = {"action": action, "impression": impression}
if "strings" in options:
    ids = {name: np.array([f"{name}-{i}" for i in x], dtype=object) for name, x in ids.items()}
log = Log(
    reward=reward,
    time=when,
    propensity=propensity,
    target=target,
    **ids,
)
began = time.perf_counter()
if not timed:
    given = {"units": units} if units else {}
    check = coverage_check(log, seed=1, n_data_sets=n_data_sets, **given)
else:
    timed(log, minutes=units[0], seed=1)
seconds = time.perf_counter() - began
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
print(
    f"rows {n:,}, rewarded {int(reward.sum()):,} ({rate}), "
    f"{''.join(x + ', ' for x in options)}units {units or tuple(check)}, "
    f"{f'data sets {n_data_sets}' if n_data_sets else sys.argv[3]}: "
    f"{seconds:.1f} seconds, peak {peak} MiB; "
    f"load average at the end {os.getloadavg()[0]:.1f}"
)
for unit, c in check.items() if n_data_sets else ():
    print(f"  {unit}: coverage {c.coverage:.3f}, {c.label}")
