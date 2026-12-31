"""What a cap on the orders does to the verdict, on the orders of a real shop.

python docs/retail.py ZIP, from the root of the checkout

ZIP is "Online Retail II" (Daqing Chen, UCI Machine Learning Repository, 2019,
https://doi.org/10.24432/C5CG6D, licence CC BY 4.0): the order lines of a wholesaler of gifts from
December 2009 to December 2011. Lines without a customer, returns, copies of a line, and postage,
fees and corrections are left out.

Each week the shop sends one of seven groups of goods to every customer who bought in the 13 weeks
before. A row is a customer in such a week, and its reward is what the customer spent on the group
that was sent, mostly 0. A user of a log is a customer drawn at random, with replacement, and up to
eight of the customer's rows one after the other, from a random one on. The policy that made the
log sends bags with a probability of 2% and each of the six other groups with one of 16.3%. The new
policy always sends bags. What was spent on bags is multiplied by a constant, so that the new
policy earns as much as the other one, 20% more, 20% less or half. With a cap no reward is above
the 99th percentile of what a customer spent in one of the first 13 weeks on one of the six other
groups, where that is not 0. The constant is then another, and the policies earn as much, 20% more,
20% less or half in capped income.

A direction counts where users and blocks of an hour both give it, as README asks. Every interval
takes 1,000 resamples, and every draw comes from a fixed seed.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import platform
import re
import subprocess
import sys
import time
import zipfile
from collections import Counter
from multiprocessing import Pool

import numpy as np
from pitfalls import judged

import ope_checks

SEED = int(os.environ.get("RETAIL_SEED", 20270116))  # another one for a trial
BEFORE, ROWS, RARE = 13, 8, 0.02
FACTORS = {1: "as much", 1.2: "20% more", 0.8: "20% less", 0.5: "half"}
LOGS = {2_000: dict.fromkeys(FACTORS, 400), 10_000: dict.fromkeys(FACTORS, 400) | {1: 1_000}}
LOGS |= {50_000: {1: 400}}
SIDES = ("target_better", "target_worse")
GROUPS = (  # words in the names of the goods: a line is of the first group that has one of its
    "BAGS?",
    "CAKES?|CAKESTAND|TEA|MUGS?|CUPS?|TEACUPS?|LUNCH|BOWLS?|PLATES?|CUTLERY|BOTTLES?|JUGS?|BAKING",
    "LIGHTS?|CANDLES?|LANTERNS?|LAMPS?|INCENSE",
    "SIGNS?|FRAMES?|CLOCKS?|DOORMATS?|HOOKS?|HANGERS?|MIRRORS?|WALL",
    "BOX|BOXES|TINS?|BASKETS?|JARS?|STORAGE|CABINETS?|DRAWERS?",
    "CARDS?|WRAP|PAPER|BUNTING|PARTY|RIBBONS?|NAPKINS?|TISSUES|CHALKBOARDS?",
    "",
)


def spent(path):
    """What each customer spent in each week on each group."""
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(z.open("online_retail_II.xlsx")) as book:
        texts, *sheets = (
            book.read(f"xl/{name}.xml").decode()
            for name in ("sharedStrings", "worksheets/sheet1", "worksheets/sheet2")
        )
    names = ["".join(re.findall(r"<t[^>]*>([^<]*)", x)) for x in texts.split("<si>")[1:]]
    cell, lines = re.compile(r'<c r="([A-G])\d+"([^>]*)><v>([^<]*)'), set()
    for sheet in sheets:
        for row in sheet.split("<row ")[2:]:
            # invoice, code, name, number of pieces, day, price and customer
            line = [names[int(v)] if 't="s"' in kind else v for _, kind, v in cell.findall(row)]
            goods = len(line) == 7 and re.match(r"\d{5}", line[1])
            if goods and float(line[3]) > 0 and float(line[5]) > 0:
                lines.add(tuple(line))
    words = [re.compile(rf"\b({x})\b" if x else "") for x in GROUPS]
    group = {x: next(g for g, w in enumerate(words) if w.search(x.upper())) for x in names}
    who = {x: i for i, x in enumerate(sorted({line[6] for line in lines}))}
    out = np.zeros((len(who), 106, len(GROUPS)))
    for _, _, name, pieces, day, price, customer in sorted(lines):
        week = int(float(day) - 40_147) // 7  # from Monday, 30 November 2009, on
        out[who[customer], week, group[name]] += float(pieces) * float(price)
    return out[:, :-1]  # the last week is cut short


def shop(path, shares=(0.99,)):
    """The rows of all customers, one after the other: what each brings by group. Then where the
    rows of each customer begin, how many there are, and by the cap, `np.inf` for none, and by what
    the new policy earns the constant for bags. The caps are these percentiles, as shares of 1."""
    bought = spent(path)
    weeks = bought.shape[1]
    active = np.stack(
        [bought[:, max(w - BEFORE, 0) : w].any(axis=(1, 2)) for w in range(BEFORE, weeks)], axis=1
    )
    active = active[active.any(axis=1)], bought[active.any(axis=1), BEFORE:]
    rows, many = active[1][active[0]], active[0].sum(axis=1)
    begin = np.append(0, many.cumsum()[:-1])
    # how often a row is in a user's part, were every start drawn once
    taken, starts = np.minimum(many, ROWS), np.maximum(many - ROWS, 0) + 1
    k = np.arange(len(rows)) - begin.repeat(many)
    last, length = (starts - 1).repeat(many), taken.repeat(many)
    share = (np.minimum(k, last) - np.maximum(k - length + 1, 0) + 1) / starts.repeat(many)
    early = bought[:, :BEFORE, 1:]
    constants = {}
    for cap in (np.inf, *np.quantile(early[early > 0], shares)):
        others = share @ np.minimum(rows[:, 1:], cap).mean(axis=1)
        for factor in FACTORS:
            low, high = 0.0, 1e3
            for _ in range(60):
                middle = (low + high) / 2
                bags = share @ np.minimum(middle * rows[:, 0], cap)
                less = bags < factor * (RARE * bags + (1 - RARE) * others)
                low, high = (middle, high) if less else (low, middle)
            constants[cap, factor] = low
    return rows, begin, many, constants


def take(given):
    """What `shop` found, for the logs of this process."""
    global SHOP
    SHOP = given


def log(rng, users, factor):
    """Each cap, and the columns of the log with it."""
    rows, begin, many, constants = SHOP
    customer = rng.integers(len(many), size=users)
    first = begin[customer] + rng.integers(np.maximum(many[customer] - ROWS, 0) + 1)
    taken = np.minimum(many[customer], ROWS)
    user = np.arange(users).repeat(taken)
    week = np.arange(len(user)) - np.append(0, taken.cumsum()[:-1]).repeat(taken)
    chance = np.append(RARE, np.full(6, (1 - RARE) / 6))
    sent = rng.choice(7, len(user), p=chance)
    brings, when = rows[first.repeat(taken) + week, sent], (week + rng.random(len(user))) * 604_800
    for cap in dict.fromkeys(cap for cap, _ in constants):
        reward = np.minimum(brings * np.where(sent == 0, constants[cap, factor], 1), cap)
        yield (
            cap,
            {
                "reward": reward,
                "time": when,
                "propensity": chance[sent],
                "target": (sent == 0).astype(float),
                "action": sent,
                "impression": user,
            },
        )


def read(task):
    """The verdict that users and hours share, or `cannot_tell`, without the cap and with it."""
    users, factor, r = task
    verdicts = []
    for _, columns in log(np.random.default_rng([SEED, users, round(10 * factor), r]), *task[:2]):
        by_users = judged(columns, r).verdict
        by_hours = judged(columns, r, 60).verdict if by_users in SIDES else by_users
        verdicts.append(by_users if by_users == by_hours else "cannot_tell")
    return users, factor, *verdicts


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    folder = os.path.dirname(ope_checks.__file__)
    commit = subprocess.run(
        ["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    print(
        f"ope_checks of commit {commit}, Python {platform.python_version()}, numpy "
        f"{np.__version__}; {os.cpu_count()} CPUs"
    )
    began = time.perf_counter()
    given = shop(sys.argv[1])
    rows, _, many, constants = given
    cap = max(cap for cap, _ in constants if cap < np.inf)
    print(
        f"{len(many):,} customers with {len(rows):,} rows; the six other groups bring something in "
        f"{(rows[:, 1:] > 0).mean():.1%} of them and bags in {(rows[:, 0] > 0).mean():.1%}; the "
        f"cap is {cap:,.1f}"
    )
    found = Counter()
    tasks = [(n, x, r) for n, logs in LOGS.items() for x, k in logs.items() for r in range(k)]
    with Pool(initializer=take, initargs=[given]) as pool:
        for users, factor, *verdicts in pool.imap_unordered(read, tasks, chunksize=2):
            for how, verdict in zip(("as they are", "capped"), verdicts, strict=True):
                found[users, factor, how, verdict] += 1
    for users, logs in LOGS.items():
        for factor, k in logs.items():
            text = "; ".join(
                f"{how} " + ", ".join(f"{x} {found[users, factor, how, x]}" for x in SIDES)
                for how in ("as they are", "capped")
            )
            print(f"{users:,} users, the new policy earns {FACTORS[factor]}: {text}; {k:,} logs")
    print(f"{time.perf_counter() - began:,.0f} seconds")
