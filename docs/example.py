"""An interval and its coverage on a synthetic log of users who come back over a week.

Each user has a factor of their own on the click rate, so the rewards of one user depend on
each other however far apart they are, and intervals of blocks of time are too narrow.
"""

import numpy as np

from ope_checks import Log, block_interval, coverage_check

rng = np.random.default_rng(0)
n, n_users, n_actions = 60_000, 3_000, 10
user = rng.integers(n_users, size=n)
action = rng.integers(n_actions, size=n)  # the logging policy draws actions uniformly
rate = np.linspace(0.02, 0.06, n_actions)[action] * rng.gamma(1, 1, n_users)[user]
new_policy = rng.dirichlet(np.ones(n_actions))  # its probability of each action

log = Log(
    reward=rng.random(n) < rate,
    time=rng.uniform(0, 7 * 86_400, n),  # seconds
    propensity=np.full(n, 1 / n_actions),
    target=new_policy[action],
    action=action,
    impression=user,
)
check = coverage_check(log, units=("impressions", 10, 60), seed=7)
for unit, c in check.items():
    print(unit, round(c.coverage, 3), c.wilson, c.label)
print(*check.calibration["notes"], sep="\n")
ci = block_interval(log, minutes="impressions", seed=7)
print(f"IPS {ci.estimate:.5f}, 95% interval {ci.low:.5f} to {ci.high:.5f}")
low, high = ci.mean_weight_range
print(f"mean weight {ci.mean_weight:.3f}, expected within {low:.3f} to {high:.3f}")
