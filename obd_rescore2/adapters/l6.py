"""The adapter of C3, run in environment l6 (Section 5 of the registration).

    python -I l6.py targets OUT.npy [--runs N]
    python -I l6.py replicate SRC ROOT V_ON [--runs N] [--sample N]
    python -I l6.py runs SRC DATA PI.npy BLOCKS.npy SEEDS.npy OUT.jsonl [--arms rows blocks]
        [--targets published own] [--estimators ips mips_slope onehot finetune combined]
        [--first T] [--last T] [--sample N]
    python -I l6.py environment SRC

SRC is the clone of amazon-science/ope-learn-action-embeddings. ROOT holds the
open_bandit_dataset directory, as the bucket does for the SageMaker trial, and receives
experiments/experiment=c3/trial=SAMPLE/result_df.csv; DATA is that open_bandit_dataset
directory. PI holds the targets written by `targets`, BLOCKS the multiplicities of the
block arm (one row of 1008 per run) and SEEDS the seed of each run and arm (one row of two).
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import obp
import torch
from obp.ope import InverseProbabilityWeighting, OffPolicyEvaluation
from obp.ope import MarginalizedInverseProbabilityWeighting as MIPS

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

RANDOM_STATE = 12345  # RealOpeTrialConfig
ESTIMATORS = ("ips", "mips_slope", "onehot", "finetune", "combined")


def published_code(src):
    sys.path.insert(0, str(src))
    import entry_point  # noqa: PLC0415
    from experiments.utils.configs import LearnedEmbedParams, LearnEmbedConfig  # noqa: PLC0415
    from jobs.utils import learn_embed  # noqa: PLC0415
    from jobs.utils.dataset import ModifiedOpenBanditDataset  # noqa: PLC0415

    return entry_point, ModifiedOpenBanditDataset, learn_embed, LearnEmbedConfig, LearnedEmbedParams


def trial_config(root, sample, n_runs):
    """The parameters the SageMaker trial of RealDatasetExperiment passes (departure 1)."""
    s3_path = Path(root) / "experiments" / "experiment=c3" / f"trial={sample}"
    return {
        "name": str(sample),
        "embed_model_config": {"learned_embed_dim": 5},
        "learned_embed_params": {
            "epochs": 100,
            "batch_size": 64,
            "lr": 1e-4,
            "train_test_ratio": 1,
        },
        "n_seeds": n_runs,
        "sample_size": sample,
        "random_state": RANDOM_STATE,
        "s3_path": str(s3_path),
        "job_class_name": "RealDatasetJob",
    }


def replicate(args):
    """The published job through its entry point, with departures 1 to 3."""
    entry_point, dataset_class, *_ = published_code(args.src)
    torch.set_num_threads(1)
    config = trial_config(args.root, args.sample, args.runs)
    events = Path(config["s3_path"]) / "pauses.jsonl"
    Path(config["s3_path"]).mkdir(parents=True, exist_ok=True)
    wait_while_paused(events, "start")

    v_on = float(args.v_on)
    dataset_class.calc_on_policy_policy_value_estimate = classmethod(lambda cls, **_: v_on)
    sample = dataset_class.sample_bootstrap_bandit_feedback

    def paused_sample(self, *a, **kw):
        wait_while_paused(events, int(kw["random_state"]))
        return sample(self, *a, **kw)

    dataset_class.sample_bootstrap_bandit_feedback = paused_sample
    done = Path(config["s3_path"]) / "replication.json"
    if done.exists():
        done.unlink()
    sys.argv = ["entry_point.py", "--config", json.dumps(config)]
    with without_affinity():
        entry_point.init()
    # result_df.csv is rewritten after every run; this file marks a replication that ended
    log = Path(args.root) / "open_bandit_dataset" / "random" / "all" / "all.csv"
    inputs = record_inputs(args, {"random_log": log})
    done.write_text(json.dumps({"inputs": inputs, "runs": args.runs}))


def estimators(learn_embed, n_actions, names, embed_config, embed_params):
    """The estimators of C3 as run_real_dataset_ope builds them (jobs/utils/ope.py)."""
    learned = {
        "onehot": ("Learned MIPS OneHot", learn_embed.LearnEmbedLinear),
        "finetune": ("Learned MIPS FineTune", learn_embed.LearnEmbedLinearB),
        "combined": ("Learned MIPS Combined", learn_embed.LearnEmbedLinearC),
    }
    out = {}
    for name in ESTIMATORS:
        if name not in names:
            continue
        if name == "ips":
            out[name] = InverseProbabilityWeighting(estimator_name="IPS")
        elif name == "mips_slope":
            out[name] = MIPS(
                estimator_name="MIPS (w/ SLOPE)",
                n_actions=n_actions,
                embedding_selection_method="exact",
            )
        else:
            label, model = learned[name]
            out[name] = learn_embed.LearnedEmbedMIPS(
                estimator_name=label,
                n_actions=n_actions,
                embed_model=model,
                embed_model_config=embed_config,
                learned_embed_params=embed_params,
            )
    return out


def estimates(code, feedback, pi, target, names, seed):
    """The estimates of one run and target; each estimator starts torch's stream from `seed`,
    so that a learned variant's value depends on neither the others nor the run before."""
    _, _, learn_embed, embed_config, embed_params = code
    pi_e, pi_b = layouts(pi, feedback["n_rounds"], target)
    feedback["pi_b"] = pi_b
    chosen = estimators(learn_embed, feedback["n_actions"], names, embed_config(), embed_params())
    out = {}
    for name, estimator in chosen.items():
        ope = OffPolicyEvaluation(bandit_feedback=feedback, ope_estimators=[estimator])
        torch.manual_seed(seed)
        values = ope.estimate_policy_values(
            action_dist=pi_e, action_embed=feedback["action_context"], pi_b=pi_b
        )
        out[name] = float(values[estimator.estimator_name])
    return out


def runs(args):
    code = published_code(args.src)
    dataset_class = code[1]
    torch.set_num_threads(1)
    events = pause_events(args.out)
    wait_while_paused(events, "start")
    pis, multiplicities, seeds = np.load(args.pi), np.load(args.blocks), np.load(args.seeds)
    with without_affinity():
        dataset = dataset_class(behavior_policy="random", data_path=str(args.data), campaign="all")
    block = blocks(dataset.data["timestamp"])
    inputs = record_inputs(args, {"pi": args.pi, "blocks": args.blocks, "seeds": args.seeds})
    inputs.update({"log_rows": int(dataset.n_rounds), "n_actions": int(dataset.n_actions)})
    record = Record(args.out, inputs)

    def sample(t, arm):
        if arm == "rows":
            return dataset.sample_bootstrap_bandit_feedback(sample_size=args.sample, random_state=t)
        return block_feedback(dataset, block, multiplicities[t])[0]

    def line(t, arm, target, feedback):
        seed = int(seeds[t, ARMS.index(arm)])
        values = estimates(code, feedback, pis[t], target, args.estimators, seed)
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
            feedback = sample(t, arm)
            for target in args.targets:
                if (t, arm, target) not in done:
                    record.write(line(t, arm, target, feedback))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("targets")
    p.add_argument("out", type=Path)
    p.add_argument("--runs", type=int, default=500)
    p = sub.add_parser("replicate")
    for name in ("src", "root"):
        p.add_argument(name, type=Path)
    p.add_argument("v_on")
    p.add_argument("--runs", type=int, default=150)
    p.add_argument("--sample", type=int, default=10_000)
    p = sub.add_parser("runs")
    for name in ("src", "data", "pi", "blocks", "seeds", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--arms", nargs="+", default=list(ARMS))
    p.add_argument("--targets", nargs="+", default=list(TARGETS))
    p.add_argument("--estimators", nargs="+", default=list(ESTIMATORS))
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--last", type=int, default=499)
    p.add_argument("--sample", type=int, default=10_000)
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
        entry_point, dataset_class, learn_embed, *_ = published_code(args.src)
        src = Path(args.src)
        files = [Path(entry_point.__file__), *sorted((src / "jobs").rglob("*.py"))]
        files += sorted((src / "experiments" / "utils").glob("*.py"))
        print(json.dumps(environment([*files, *package_files(obp)])))


if __name__ == "__main__":
    main()
