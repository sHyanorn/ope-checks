"""An interval and its coverage on a synthetic log of two days.

Clicks come in bursts: the click rate of every action moves with a factor drawn
for each ten minutes, so rows near in time are not independent.
"""

import numpy as np

from ope_checks import Log, block_interval, coverage_check

rng = np.random.default_rng(0)
n, n_actions = 60_000, 10
time = np.sort(rng.uniform(0, 2 * 86_400, n))  # seconds
action = rng.integers(n_actions, size=n)  # the logging policy draws actions uniformly
burst = rng.lognormal(0, 0.5, 2 * 144)[(time // 600).astype(int)]
click = rng.random(n) < np.linspace(0.02, 0.06, n_actions)[action] * burst
new_policy = rng.dirichlet(np.ones(n_actions))  # its probability of each action

log = Log(
    reward=click,
    time=time,
    propensity=np.full(n, 1 / n_actions),
    target=new_policy[action],
    action=action,
)
ci = block_interval(log, minutes=10, seed=7)
print(f"IPS {ci.estimate:.5f}, 95% interval {ci.low:.5f} to {ci.high:.5f}")
for unit, c in coverage_check(log, seed=7).items():
    print(unit, round(c.coverage, 3), c.wilson, c.label)
