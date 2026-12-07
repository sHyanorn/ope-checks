"""The adapter of C4, run in environment chips (Section 5 of the registration).

    python -I chips.py targets OUT.npy [--runs N]
    python -I chips.py replicate SRC DATA CONTEXTS OUT.jsonl --size N [--runs N]
        [--targets published own]
    python -I chips.py runs SRC DATA CONTEXTS PI.npy BLOCKS.npy SEEDS.npy OUT.jsonl --size N
        [--arms rows blocks] [--targets published own]
        [--estimators ips mips mips_slope chips_map chips_ml] [--first T] [--last T]
    python -I chips.py environment SRC

SRC is the clone of amazon-science/ope-cluster-context; DATA the open_bandit_dataset
directory that obp reads; CONTEXTS a JSON list of the distinct user-feature tuples of the BTS
log of All (departure 4). PI holds the targets written by `targets`, BLOCKS the
multiplicities of the block arm (one row of 1008 per run) and SEEDS the seed of each run and
arm (one row of two).
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import obp
from obp.policy import BernoulliTS

sys.path.insert(0, str(Path(__file__).parent))
from shared import (  # noqa: E402
    ARMS,
    TARGETS,
    Record,
    block_feedback,
    blocks,
    environment,
    layouts,
    package_files,
    pause_events,
    record_inputs,
    targets,
    wait_while_paused,
    without_affinity,
)

RANDOM_STATE = 0  # generate_real
N_ACTIONS, ALPHA = 240, 20  # settings.yaml
CLUSTERS = {50_000: 4, 100_000: 8, 500_000: 40}  # settings.yaml, real_4, real_8 and real_40
FEATURES = [f"user_feature_{i}" for i in range(4)]
ESTIMATORS = ("ips", "mips", "mips_slope", "chips_map", "chips_ml")
RUN_OPE = {"ips": "IPS", "mips": "MIPS (w/o SLOPE)", "mips_slope": "MIPS (w/ SLOPE)"}


def published_code(src):
    """The modules of the published code; importing utils seeds numpy as the job does."""
    sys.path.insert(0, str(Path(src) / "chips"))
    import utils  # noqa: F401,PLC0415
    from ope import estimators, legacy  # noqa: PLC0415

    return legacy, estimators


def joint_contexts(features, bts_contexts):
    """X, x_b_idx_ and the random log's contexts as generate_real computes them, from the
    random log's user features and the distinct user-feature tuples of the BTS log.

    generate_real one-hot encodes the user features of both logs together
    (pandas.get_dummies, drop_first, uint8) and numbers the distinct rows with numpy.unique.
    The distinct tuples of the BTS log give the same categories and the same distinct rows.
    """
    random_values = features.to_numpy()
    if not all(isinstance(v, str) for v in random_values.ravel()):
        raise SystemExit("a user feature of the random log is not a string")
    bts_values = np.array(bts_contexts, dtype=object).reshape(-1, len(FEATURES))
    categories = [
        np.unique(np.concatenate([random_values[:, i], bts_values[:, i]]))
        for i in range(len(FEATURES))
    ]

    def dummies(values):
        parts = []
        for i, category in enumerate(categories):
            code = np.searchsorted(category, values[:, i])
            part = np.zeros((len(values), len(category) - 1), dtype=np.uint8)
            rows = np.nonzero(code > 0)[0]
            part[rows, code[rows] - 1] = 1
            parts.append(part)
        return np.hstack(parts)

    context = dummies(random_values)
    X, inverse = np.unique(np.vstack([context, dummies(bts_values)]), return_inverse=True, axis=0)
    return X, inverse[: len(context)], context


def load(code, data, bts_contexts):
    """The random log as generate_real leaves it: obp's data with the joint contexts."""
    legacy, _ = code
    with without_affinity():
        dataset = legacy.ModifiedOpenBanditDataset(
            behavior_policy="random", data_path=str(data), campaign="all"
        )
    columns = [c for c in dataset.data.columns if "user_feature" in c]
    if columns != FEATURES:  # generate_real takes them in the order of the file
        raise SystemExit(f"user features {columns}, expected {FEATURES}")
    X, x_b_idx_, dataset.context = joint_contexts(dataset.data[FEATURES], bts_contexts)
    return dataset, X, x_b_idx_


def draw(dataset, x_b_idx_, block, m, size, t, arm):
    """The rows of run t of an arm, and the index in X of each row's context."""
    if arm == "rows":
        feedback = dataset.sample_bootstrap_bandit_feedback(sample_size=size, random_state=t)
        return feedback, x_b_idx_[dataset.idx]
    feedback, rows = block_feedback(dataset, block, m)
    return feedback, x_b_idx_[rows]


def estimates(code, feedback, x_b_idx, X, pi, target, names, n_clusters, seed=None):
    """The estimates of one run and target as run_real_experiment computes them, without the
    reward model, DM, DR, MRDR and MR (departure 5). With a seed, numpy's global stream is
    seeded before the two CHIPS calls."""
    legacy, chips = code
    n = feedback["n_rounds"]
    p_e, p_b = layouts(pi, n, target)
    feedback["pi_b"] = p_b
    zeros = np.zeros((n, N_ACTIONS, 1))
    values = legacy.run_ope(
        feedback,
        p_e,
        estimated_rewards=zeros,
        estimated_rewards_mrdr=zeros,
        estimators=["IPS"] + [RUN_OPE[name] for name in ("mips", "mips_slope") if name in names],
    )
    out = {name: float(values[RUN_OPE[name]]) for name in RUN_OPE if name in names}
    config = chips.BanditsConfig(
        X,
        x_b_idx,
        feedback["action"],
        feedback["reward"],
        p_e.squeeze()[: X.shape[0]],
        p_b.squeeze()[: X.shape[0]],
        N_ACTIONS,
        n,
        n_clusters,
        [],
        alpha_bayes=ALPHA,
        beta_bayes=ALPHA,
        clustering_method="kmeans",
    )
    if seed is not None:
        np.random.seed(seed)
    for name, use_bayes in (("chips_map", True), ("chips_ml", False)):
        value = chips.CHIPS(use_bayes=use_bayes, alpha=ALPHA, beta=ALPHA).run_ope(config)
        if name in names:
            out[name] = float(value)
    return out


def replicate(args):
    """The loop of run_real_experiment at one size, its global stream as published
    (departure 8).

    A second target on the same rows starts from the same state of the stream, and the
    stream continues after it as after the published target.
    """
    if args.targets[0] != "published":
        raise SystemExit("the published target comes first, so that the stream runs as published")
    code = published_code(args.src)
    out = Path(args.out)
    events = pause_events(out)
    wait_while_paused(events, "start")
    dataset, X, x_b_idx_ = load(code, args.data, json.loads(Path(args.contexts).read_text()))
    policy_ts = BernoulliTS(
        n_actions=80, len_list=3, random_state=RANDOM_STATE, is_zozotown_prior=True, campaign="all"
    )
    part = out.with_suffix(".part")
    header = record_inputs(args, {"contexts": args.contexts})
    header.update({"log_rows": int(dataset.n_rounds), "n_contexts": int(X.shape[0])})
    with open(part, "w") as f:
        f.write(json.dumps({"inputs": header}) + "\n")
        for t in range(args.runs):
            wait_while_paused(events, t)
            feedback, x_b_idx = draw(dataset, x_b_idx_, None, None, args.size, t, "rows")
            pi = policy_ts.compute_batch_action_dist(n_rounds=1)[0]
            start = np.random.get_state()
            for i, target in enumerate(args.targets):
                if i == 1:
                    published_end = np.random.get_state()
                if i:
                    np.random.set_state(start)
                values = estimates(
                    code, feedback, x_b_idx, X, pi, target, ESTIMATORS, CLUSTERS[args.size]
                )
                line = {"t": t, "target": target, "rows": int(feedback["n_rounds"])}
                line.update(values)
                f.write(json.dumps(line) + "\n")
                f.flush()
            if len(args.targets) > 1:
                np.random.set_state(published_end)
    part.replace(out)


def runs(args):
    code = published_code(args.src)
    events = pause_events(args.out)
    wait_while_paused(events, "start")
    dataset, X, x_b_idx_ = load(code, args.data, json.loads(Path(args.contexts).read_text()))
    pis, multiplicities, seeds = np.load(args.pi), np.load(args.blocks), np.load(args.seeds)
    block = blocks(dataset.data["timestamp"])
    files = {"contexts": args.contexts, "pi": args.pi, "blocks": args.blocks, "seeds": args.seeds}
    inputs = record_inputs(args, files)
    inputs.update({"log_rows": int(dataset.n_rounds), "n_contexts": int(X.shape[0])})
    record = Record(args.out, inputs)

    def sample(t, arm):
        return draw(dataset, x_b_idx_, block, multiplicities[t], args.size, t, arm)

    def line(t, arm, target, drawn):
        feedback, x_b_idx = drawn
        seed = int(seeds[t, ARMS.index(arm)])
        values = estimates(
            code, feedback, x_b_idx, X, pis[t], target, args.estimators, CLUSTERS[args.size], seed
        )
        keys = {"t": t, "arm": arm, "target": target, "rows": int(feedback["n_rounds"])}
        keys.update(values)
        return keys

    wait_while_paused(events, "check")
    record.check(
        lambda last: line(last["t"], last["arm"], last["target"], sample(last["t"], last["arm"]))
    )
    done = {(x["t"], x["arm"], x["target"]) for x in record.lines}
    for t in range(args.first, args.last + 1):
        for arm in args.arms:
            if all((t, arm, target) in done for target in args.targets):
                continue
            wait_while_paused(events, t)
            drawn = sample(t, arm)
            for target in args.targets:
                if (t, arm, target) not in done:
                    record.write(line(t, arm, target, drawn))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("targets")
    p.add_argument("out", type=Path)
    p.add_argument("--runs", type=int, default=500)
    p = sub.add_parser("replicate")
    for name in ("src", "data", "contexts", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--size", type=int, choices=CLUSTERS, required=True)
    p.add_argument("--runs", type=int, default=100)
    p.add_argument("--targets", nargs="+", default=["published"])
    p = sub.add_parser("runs")
    for name in ("src", "data", "contexts", "pi", "blocks", "seeds", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--size", type=int, choices=CLUSTERS, required=True)
    p.add_argument("--arms", nargs="+", default=list(ARMS))
    p.add_argument("--targets", nargs="+", default=list(TARGETS))
    p.add_argument("--estimators", nargs="+", default=list(ESTIMATORS))
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--last", type=int, default=499)
    p = sub.add_parser("environment")
    p.add_argument("src", type=Path)
    args = parser.parse_args()

    if args.command == "targets":
        part = args.out.with_suffix(".part.npy")
        np.save(part, targets(RANDOM_STATE, args.runs))
        part.replace(args.out)
    elif args.command == "replicate":
        replicate(args)
    elif args.command == "runs":
        runs(args)
    else:
        legacy, chips = published_code(args.src)
        ope = Path(legacy.__file__).parent
        files = [
            ope / f"{name}.py" for name in ("legacy", "estimators", "evaluation", "generation")
        ]
        files += [Path(args.src) / "chips" / name for name in ("utils.py", "config/settings.yaml")]
        print(json.dumps(environment([*files, *package_files(obp)])))


if __name__ == "__main__":
    main()
