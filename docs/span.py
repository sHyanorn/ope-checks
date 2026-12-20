"""Peak memory and the time of a data set of `coverage_check` on a log of a long span.

python docs/span.py DAYS DATA_SETS, from the root of the checkout. The log of
docs/timing.py, 1,000,000 rows with 6.4% of them rewarded, over DAYS days in place of
one, checked with units (10, 60). The check runs with 2 and with DATA_SETS data sets,
and their difference gives the time of one data set, on the clock and of the CPU.
OpenBLAS takes the number of threads in OPENBLAS_NUM_THREADS, one per CPU without it.
Peak memory as Linux reports it.
"""

import os
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import ope_checks
from ope_checks import Log, coverage_check

days, n_data_sets = float(sys.argv[1]), int(sys.argv[2])
package = Path(ope_checks.__file__).parent
commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=package, capture_output=True, text=True)
threads = os.environ.get("OPENBLAS_NUM_THREADS", "unset")
print(f"ope_checks of commit {commit.stdout.strip()}, Python {platform.python_version()}, ", end="")
print(f"numpy {np.__version__}")
print(f"{os.cpu_count()} CPUs, OPENBLAS_NUM_THREADS {threads}; ", end="")
print(f"load average at the start {os.getloadavg()[0]:.1f}")

n, rate = 1_000_000, 0.064
rng = np.random.default_rng(0)
impression = np.arange(n) // 3
start = 1.7e9 + np.sort(rng.uniform(0, days * 86_400, n // 3 + 1))
propensity = rng.uniform(0.01, 0.5, n)
action = rng.integers(0, 80, n)
reward = (rng.random(n) < rate).astype(float)
log = Log(
    reward=reward,
    time=start[impression],
    propensity=propensity,
    target=rng.uniform(0, 0.5, n),
    action=action,
    impression=impression,
)
runs = []
for k in (2, n_data_sets):
    wall, cpu = time.perf_counter(), time.process_time()
    coverage_check(log, units=(10, 60), seed=1, n_data_sets=k)
    runs.append((time.perf_counter() - wall, time.process_time() - cpu))
(wall_2, cpu_2), (wall_n, cpu_n) = runs
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
print(
    f"days {days:g}, data sets 2 and {n_data_sets}: {wall_2:.1f} and {wall_n:.1f} seconds; "
    f"a data set {(wall_n - wall_2) / (n_data_sets - 2):.2f} seconds, "
    f"{(cpu_n - cpu_2) / (n_data_sets - 2):.2f} of CPU; peak {peak} MiB; "
    f"load average at the end {os.getloadavg()[0]:.1f}"
)
