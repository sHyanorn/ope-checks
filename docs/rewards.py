"""What a log says of its own rewards: `equal_rewards` on logs of amounts (D015), and the notes
of `coverage_check` on rewards that are in the log twice or not in yet (D016).

python docs/rewards.py amounts LOGS LOGS_AT_200000, from the root of the checkout, and
python docs/rewards.py notes SOUND FAULTY

`amounts` draws logs of 2,000, 20,000 and 200,000 rows over a week, 10 rows a user on average at
any time, each row one of 10 actions logged uniformly, and a target that gives each action a
probability of its own. In every world but `minutes` a row is rewarded on 0.8% to 3.2% of the
rows by action, times a factor of each user's own (gamma, mean 1, variance 0.5):

- click: a reward of 1.
- minutes: an amount in every row, exponential times a user factor (lognormal, sigma 0.5).
- exponential, ln1.2, pareto2: amounts from an exponential distribution, a lognormal one with
  sigma 1.2 and a Pareto one of index 2.
- bulk: lognormal amounts, sigma 0.5, and one in 100 of them 50 times as large.
- refunds: lognormal amounts, sigma 0.8, and 8% of them below 0.
- big user: lognormal amounts, sigma 0.4, and one user with 30% of the rows.

It gives the share of the logs whose 95% intervals of `block_interval` (1,000 replicates) hold
the target's mean reward, with users and with blocks of 60 minutes resampled, and the share whose
`equal_rewards` is below 20, with the user's id in the log and without.

`notes` draws SOUND logs of clicks of each of seven kinds and counts those that get either note:

- even: rows spread evenly over 1, 7 or 30 days.
- visits: rows in visits of ten minutes.
- hours: a factor of each hour on the click rate (gamma, mean 1, variance 0.5).
- sparse: a reward every 2 to 8 hours on average, over 14 to 60 days.
- dawn: fewer rows and rewards by night, in a log that ends between 3 and 6 at night.
- alike: times cut to the minute, 2 to 20 actions and two levels of the weight.
- no id: as even, without the user's id.

Times are as they are or cut to the second, minute, hour or day, and the rows are stored in any
order, by time, by user or with the rewarded ones first. The number of rows (2,000 to 100,000),
users and actions, the click rate and how much the users differ are drawn for each log. Then it
plants faults in FAULTY logs of docs/weights.py (`faulted`) with a target that follows the reward
rates and as many with one that goes against them, and gives the share that gets the note, of all
and of those whose 95% interval over users misses the target's mean reward.

Every draw comes from a fixed seed.
"""

import copy
import itertools
import os
import platform
import subprocess
import sys
import time
import warnings
from multiprocessing import Pool

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np
from weights import faulted

from ope_checks import Log, block_interval, coverage_check

warnings.filterwarnings("ignore", ".*are exact copies of another")  # here they are planted
SEED = 20261229
WEEK, DAY, A = 7 * 86_400, 86_400, 10
FEW = 20
WORLDS = ("click", "minutes", "exponential", "ln1.2", "pareto2", "bulk", "refunds", "big user")
RATE = 0.02 * np.linspace(0.4, 1.6, A)
TARGET = np.random.default_rng([SEED, 0]).dirichlet(np.full(A, 2.0))
KINDS = ("even", "visits", "hours", "sparse", "dawn", "alike", "no id")
FAULTS = {
    "none": None,
    "3 in 10 rewarded rows twice": "twice",
    "1 in 20 rewarded rows twice": "twice",
    "rewards of the last 12 hours missing": "late",
    "rewards of the last 36 hours missing": "late",
    "rewards of the last 3 hours missing": "late",
}
SAYS = {"twice": "are exact copies of another", "late": "hold no reward"}


def drawn(world, n, i):
    """Log i of a world, and the target's mean reward."""
    rng = np.random.default_rng([SEED, 1, i, n, *world.encode()])
    users = n // 10
    if world == "big user":
        user = np.where(rng.random(n) < 0.3, 0, rng.integers(1, users, n))
    else:
        user = rng.integers(users, size=n)
    action = rng.integers(A, size=n)
    rewarded = rng.random(n) < RATE[action] * rng.gamma(2, 0.5, users)[user]
    known = TARGET @ RATE

    def lognormal(sigma):
        return np.exp(sigma * rng.standard_normal(n) - sigma**2 / 2)

    if world == "click":
        amount = np.ones(n)
    elif world == "minutes":
        factor = np.exp(0.5 * rng.standard_normal(users) - 0.125)[user]
        amount, known = 50 * RATE[action] * rng.exponential(size=n) * factor, 50 * known
        rewarded = np.ones(n, bool)
    elif world == "exponential":
        amount = rng.exponential(size=n)
    elif world == "ln1.2":
        amount = lognormal(1.2)
    elif world == "pareto2":
        amount, known = (1 - rng.random(n)) ** -0.5, 2 * known
    elif world == "bulk":
        amount = lognormal(0.5) * np.where(rng.random(n) < 0.01, 50, 1)
        known = 1.49 * known
    elif world == "refunds":
        amount, known = lognormal(0.8) * np.where(rng.random(n) < 0.08, -1, 1), 0.84 * known
    else:
        amount = lognormal(0.4)
    log = Log(
        reward=np.where(rewarded, amount, 0.0),
        time=rng.uniform(0, WEEK, n),
        propensity=np.full(n, 1 / A),
        target=TARGET[action],
        action=action,
        impression=user,
    )
    return log, float(known)


def read(job):
    """Whether the interval of each unit holds the known value, and `equal_rewards` with the
    user's id and without."""
    log, known = drawn(*job)
    ci = [
        block_interval(log, minutes=unit, n_replicates=1_000, seed=[SEED, 2, job[2]])
        for unit in ("impressions", 60)
    ]
    no_id = copy.copy(log)
    object.__setattr__(no_id, "impression", None)
    by_row = block_interval(no_id, minutes=60, n_replicates=1, seed=0).equal_rewards
    return job, [c.low <= known <= c.high for c in ci], (ci[0].equal_rewards, by_row)


def print_amounts(pool, n_logs, n_long):
    jobs = [
        (world, n, i)
        for n, logs in ((2_000, n_logs), (20_000, n_logs), (200_000, n_long))
        for world in WORLDS
        for i in range(logs)
    ]
    cells: dict = {}
    for (world, n, _), held, equal in pool.imap(read, jobs, chunksize=4):
        cells.setdefault((n, world), []).append((*held, *equal))
    print("rows, world: the true value is held over users, over blocks of 60 minutes;")
    print(f"equal_rewards below {FEW}, its median, below {FEW} without the user's id;")
    print("held over users by the logs below and by the others; below of those that blocks miss")
    for (n, world), logs in cells.items():
        users, blocks, equal, by_row = map(np.array, zip(*logs, strict=True))
        few = equal < FEW
        parts = [f"{users[x].mean():.3f}" if x.any() else "-" for x in (few, ~few)]
        shares = f"{few.mean():.1%}, {np.median(equal):.1f}, {(by_row < FEW).mean():.1%}"
        of_missed = f"{few[~blocks].mean():.1%} of {(~blocks).sum()}" if not blocks.all() else "-"
        print(
            f"  {n:,}, {world}: {users.mean():.3f}, {blocks.mean():.3f}; "
            f"{shares}; {parts[0]}, {parts[1]}; {of_missed}",
            flush=True,
        )


def notes(log, seed):
    """Which of the two notes `coverage_check` gives, in a note or in the error it stops with."""
    try:
        check = coverage_check(log, units=(60,), n_data_sets=2, n_replicates=2, seed=seed)
        text = " ".join(check.calibration["notes"])
    except ValueError as error:
        text = str(error)
    return {kind for kind, words in SAYS.items() if words in text}


def sound(kind, i):
    """Log i of a kind without a fault, or None where no row is rewarded."""
    rng = np.random.default_rng([SEED, 3, i, *kind.encode()])
    n, n_actions = int(rng.choice([2_000, 20_000, 100_000])), int(rng.choice([2, 5, 20]))
    days = int(rng.choice([1, 7, 30]))
    if kind == "sparse":
        n, days = int(rng.choice([20_000, 100_000])), int(rng.choice([14, 30, 60]))
    users = max(12, n // int(rng.choice([2, 10, 50, 500])))
    active = rng.gamma(0.5, 1, users) + 1e-9
    user = rng.choice(users, n, p=active / active.sum())
    action, moment = rng.integers(n_actions, size=n), rng.uniform(0, days * DAY, n)
    end = days * DAY
    if kind == "dawn":  # rows and rewards are fewest at 4 at night, and the log ends about then
        end += rng.uniform(3, 6) * 3_600
        moment = np.empty(0)
        while len(moment) < n:
            x = rng.uniform(0, end, 2 * n)
            moment = np.r_[moment, x[rng.random(2 * n) < 0.5 + 0.45 * by_day(x)]]
        moment = moment[:n]
    if kind == "visits":
        starts = rng.uniform(0, end, (users, 5))
        moment = starts[user, rng.integers(5, size=n)] + rng.uniform(0, 600, n)
    rate = rng.choice([0.005, 0.02, 0.1, 0.4]) * np.exp(0.3 * rng.standard_normal(n_actions))
    rate = rate[action] * (rng.gamma(1, 1, users) * (active / active.mean()) ** 0.5)[user]
    if kind == "hours":
        rate = rate * rng.gamma(2, 0.5, 24 * days)[(moment // 3_600).astype(int)]
    if kind == "dawn":
        rate = rate * (1 + rng.uniform(0.3, 0.95) * by_day(moment))
    if kind == "sparse":  # a reward every 2 to 8 hours on average
        rate = rate / rate.mean() * 24 * days / rng.uniform(2, 8) / n
    reward = rng.random(n) < rate
    if not reward.any():
        return None
    cut = 60 if kind == "alike" else int(rng.choice([0, 1, 60, 3_600, DAY]))
    moment = moment // cut * cut if cut else moment
    first = {
        "any order": np.zeros(n),
        "by time": moment,
        "by user": user,
        "rewarded first": ~reward,
    }
    x = np.argsort(first[str(rng.choice(list(first)))], kind="stable")
    # weights of two levels where rows are alike, and otherwise one for each action
    target = rng.choice([0.25, 0.75], n) if kind == "alike" else rng.random(n_actions)[action]
    ids = None if kind == "no id" else user[x]
    return Log(reward[x], moment[x], np.full(n, 1 / n_actions), target[x], action[x], ids)


def by_day(moment):
    """From -1 at 4 at night to 1 at 16."""
    return -np.cos(2 * np.pi * (moment / DAY - 1 / 6))


def judged(job):
    log = sound(*job)
    return job, None if log is None else notes(log, job[1])


def faulty(job):
    """Of each fault in one log: whether the interval over users misses, and the notes."""
    better, i = job
    logs, known = faulted(better, 100_000 + i)
    right = logs["none"]
    rng = np.random.default_rng([SEED, 4, better, i])
    again = np.flatnonzero(right["reward"] & (rng.random(len(right["reward"])) < 0.05))
    rows = np.r_[np.arange(len(right["reward"])), again]
    logs["1 in 20 rewarded rows twice"] = {name: x[rows] for name, x in right.items()}
    in_time = right["time"] < right["time"].max() - 3 * 3_600
    logs["rewards of the last 3 hours missing"] = right | {"reward": right["reward"] & in_time}
    out = {}
    for name in FAULTS:
        log = Log(**logs[name])
        ci = block_interval(log, minutes="impressions", n_replicates=1_000, seed=i)
        out[name] = not ci.low <= known <= ci.high, notes(log, i)
    return better, out


def print_notes(pool, n_sound, n_faulty):
    said: dict = {}
    for (kind, i), x in pool.imap(judged, itertools.product(KINDS, range(n_sound)), chunksize=8):
        said.setdefault(kind, []).extend([] if x is None else [(i, x)])
    print("logs without a fault: how many, and how many say twice and late")
    for kind, logs in said.items():
        counts = [[i for i, x in logs if note in x] for note in SAYS]
        print(f"  {kind}: {len(logs):,}, {len(counts[0])} and {len(counts[1])}", *counts)
    results = list(pool.imap(faulty, itertools.product((1, 0), range(n_faulty))))
    print("faults: the interval over users misses, the note is given, it is given of those missed")
    for better in (1, 0):
        print(f"target that {'follows' if better else 'goes against'} the reward rates")
        for name, kind in FAULTS.items():
            logs = [out[name] for b, out in results if b == better]
            missed = np.array([miss for miss, _ in logs])
            noted = np.array([kind in x if kind else bool(x) for _, x in logs])
            of = f"{noted[missed].mean():.3f} ({missed.sum()})" if missed.any() else "-"
            print(f"  {name}: {missed.mean():.3f}, {noted.mean():.3f}, {of}")


def main():
    part, *counts = sys.argv[1], *map(int, sys.argv[2:])
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    print(f"$ python docs/rewards.py {' '.join(sys.argv[1:])}")
    print(f"commit {commit.strip()}, Python {platform.python_version()}, numpy {np.__version__}")
    began = time.perf_counter()
    with Pool() as pool:
        {"amounts": print_amounts, "notes": print_notes}[part](pool, *counts)
    print(f"{time.perf_counter() - began:.0f} seconds")


if __name__ == "__main__":
    main()
