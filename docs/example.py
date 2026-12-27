"""Is the new policy better, by how much, and how far to trust it, on a synthetic log.

A shop shows each visitor one of ten items, drawn at random, over a week. Each user has a factor
of their own on the click rate, so the rewards of one user depend on each other however far apart
they are, and intervals of blocks of time are too narrow.
"""

import numpy as np

from ope_checks import Log, compare_policies, coverage_check

rng = np.random.default_rng(0)
n, n_users, n_items = 60_000, 3_000, 10
user = rng.integers(n_users, size=n)
item = rng.integers(n_items, size=n)  # the current policy draws items uniformly
rate = np.linspace(0.02, 0.06, n_items)[item] * rng.gamma(1, 1, n_users)[user]
new_policy = np.linspace(0.05, 0.15, n_items)  # its probability of each item

log = Log(
    reward=rng.random(n) < rate,
    time=rng.uniform(0, 7 * 86_400, n),  # seconds
    propensity=np.full(n, 1 / n_items),
    target=new_policy[item],
    action=item,
    impression=user,
)
result = compare_policies(log, minutes="impressions", seed=7)
print(f"{result.verdict}: {result.reason}")
d = result.ips
print(f"{d.current:.4f} clicks a row now, {d.target:.4f} with the new policy")
print(f"difference {d.difference:+.4f}, 95% interval {d.low:+.4f} to {d.high:+.4f}")

check = coverage_check(log, units=("impressions", 10, 60), seed=7)
for unit, c in check.items():
    print(unit, round(c.coverage, 3), c.label)
print(*check.calibration["notes"], sep="\n")
