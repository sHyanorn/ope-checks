"""The adapter of C3 on synthetic logs: T1, T4 to T7, T9 and T10."""

import json
import subprocess
import time

import numpy as np
import pandas as pd
import pytest

from obd_rescore import logs, references
from obd_rescore.tests.test_logs import frame
from obd_rescore2 import envs, inputs
from obd_rescore2.tests import synthetic
from obd_rescore2.tests.conftest import DIR, SOURCES, adapter, records, run

SIZE, N_RUNS = 10_000, 2
T1_SAMPLE, SAMPLE = 2000, 1000
LEARNED = ("onehot", "finetune", "combined")


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Targets drawn by the adapter; multiplicities and seeds drawn on this study's side."""
    path = tmp_path_factory.mktemp("l6")
    pi, blocks, seeds = path / "pi.npy", path / "blocks.npy", path / "seeds.npy"
    adapter("l6", "targets", pi, "--runs", 3)
    np.save(blocks, [inputs.multiplicities("c3", SIZE, t) for t in range(3)])
    np.save(seeds, inputs.seeds("c3", SIZE, 3))
    return pi, blocks, seeds


def runs(extracted, files, out, *options, **environ):
    adapter("l6", "runs", SOURCES["l6"], extracted, *files, out, *options, **environ)
    return records(out)


DIRECT = """
import json, sys
import numpy as np
import torch
torch.set_num_threads(1)
sys.path.insert(0, sys.argv[1])
from experiments.utils.configs import LearnedEmbedParams, LearnEmbedConfig
from jobs.utils import learn_embed
from jobs.utils.dataset import ModifiedOpenBanditDataset

data, sample = sys.argv[2], int(sys.argv[3])
pis, seeds = np.load(sys.argv[4]), np.load(sys.argv[5])
models = {"onehot": learn_embed.LearnEmbedLinear, "finetune": learn_embed.LearnEmbedLinearB,
          "combined": learn_embed.LearnEmbedLinearC}
dataset = ModifiedOpenBanditDataset(behavior_policy="random", data_path=data, campaign="all")
out = {"v_on": float(ModifiedOpenBanditDataset.calc_on_policy_policy_value_estimate(
    behavior_policy="bts", campaign="all", data_path=data))}
for t in range(int(sys.argv[6])):
    f = dataset.sample_bootstrap_bandit_feedback(sample_size=sample, random_state=t)
    # as RealDatasetJob.main builds them
    pi_e = np.tile(pis[t], (sample, 1, 1)).reshape(sample, 240, 1) / 3
    pi_b = (np.ones((sample, 80, 3)) * (1 / 80)).reshape(sample, 240, 1) / 3
    for name, model in models.items():
        estimator = learn_embed.LearnedEmbedMIPS(
            estimator_name=name, n_actions=f["n_actions"], embed_model=model,
            embed_model_config=LearnEmbedConfig(), learned_embed_params=LearnedEmbedParams())
        torch.manual_seed(int(seeds[t, 0]))
        out[f"{t} {name}"] = float(estimator.estimate_policy_value(
            context=f["context"], reward=f["reward"], action=f["action"],
            action_embed=f["action_context"], pi_b=pi_b, action_dist=pi_e,
            position=f["position"]))
print(json.dumps(out))
"""


def test_t1_the_row_arm_repeats_the_published_job(tmp_path, extracted, files, v_on):
    root = tmp_path / "bucket"
    root.mkdir()
    (root / logs.ROOT).symlink_to(extracted)
    options = ["--runs", N_RUNS, "--sample", T1_SAMPLE]
    adapter("l6", "replicate", SOURCES["l6"], root, repr(v_on), *options)
    trial = root / "experiments" / "experiment=c3" / f"trial={T1_SAMPLE}"
    published = pd.read_csv(trial / "result_df.csv", index_col=0, float_precision="round_trip")
    published["t"] = (published["est"] == "IPS").cumsum() - 1  # run-major
    assert published["t"].max() == N_RUNS - 1

    options = ["--arms", "rows", "--targets", "published", "--last", N_RUNS - 1]
    header, *lines = runs(
        extracted, files, tmp_path / "runs.jsonl", *options, "--sample", T1_SAMPLE
    )
    assert header["inputs"]["n_actions"] == 240
    direct = json.loads(
        run("l6", DIRECT, SOURCES["l6"], extracted, T1_SAMPLE, files[0], files[2], N_RUNS)
    )
    assert direct["v_on"] == v_on  # departure 2
    assert [line["t"] for line in lines] == list(range(N_RUNS))
    for line in lines:
        se = published[published["t"] == line["t"]].set_index("est")["se"]
        assert (v_on - np.float64(line["ips"])) ** 2 == se["IPS"]
        assert (v_on - np.float64(line["mips_slope"])) ** 2 == se["MIPS (w/ SLOPE)"]
        for name in LEARNED:
            assert line[name] == direct[f"{line['t']} {name}"], name


AFFINITY = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import l6, shared
_, dataset_class, *_ = l6.published_code(sys.argv[2])
full = dataset_class(behavior_policy="random", data_path=sys.argv[3], campaign="all")
with shared.without_affinity():
    lean = dataset_class(behavior_policy="random", data_path=sys.argv[3], campaign="all")
a, b = full.obtain_batch_bandit_feedback(), lean.obtain_batch_bandit_feedback()
print(json.dumps({
    "columns": [full.data.shape[1], lean.data.shape[1]],
    "same": {k: bool(np.array_equal(a[k], b[k])) for k in a if isinstance(a[k], np.ndarray)},
}))
"""


def test_t4_the_affinity_columns_change_no_feedback_array(extracted):
    out = json.loads(run("l6", AFFINITY, envs.ADAPTERS, SOURCES["l6"], extracted))
    assert out["columns"][0] - out["columns"][1] == synthetic.N_ITEMS
    assert out["same"] and all(out["same"].values()), out["same"]


WEIGHTS = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import l6
code = l6.published_code(sys.argv[2])
dataset = code[1](behavior_policy="random", data_path=sys.argv[3], campaign="all")
feedback = dataset.obtain_batch_bandit_feedback()
pi = np.load(sys.argv[4])[0]
seen = {}
estimate = l6.OffPolicyEvaluation.estimate_policy_values
def capture(self, action_dist, pi_b, **kwargs):
    i, a = np.arange(len(action_dist)), self.bandit_feedback["action"]
    seen["pscore"] = action_dist[i, a, 0] / self.bandit_feedback["pscore"]
    seen["pi_b"] = action_dist[i, a, 0] / pi_b[i, a, 0]
    return estimate(self, action_dist=action_dist, pi_b=pi_b, **kwargs)
l6.OffPolicyEvaluation.estimate_policy_values = capture
out = {"action": feedback["action"].tolist()}
for target in ("published", "own"):
    l6.estimates(code, dict(feedback), pi, target, ["ips"], 0)
    out[target] = {k: v.tolist() for k, v in seen.items()}
print(json.dumps(out))
"""


def test_t5_every_estimator_weights_a_row_by_its_layout(extracted, files):
    out = json.loads(run("l6", WEIGHTS, envs.ADAPTERS, SOURCES["l6"], extracted, files[0]))
    pi = np.load(files[0])[0]
    j = np.array(out["action"])  # k n_A + a, as pre_process numbers it
    expected = {"published": 80 * pi[j // 3, j % 3], "own": 80 * pi[j % 80, j // 80]}
    for target, weights in expected.items():
        for name in ("pscore", "pi_b"):
            np.testing.assert_allclose(out[target][name], weights, rtol=1e-12)


def test_t6_the_block_arm_uses_the_multiplicities_drawn_here(tmp_path, archive, extracted, files):
    options = ["--arms", "blocks", "--targets", "own", "--estimators", "ips", "--last", 1]
    _, *lines = runs(extracted, files, tmp_path / "blocks.jsonl", *options)
    log = frame(archive, "random", "all")
    block = logs.blocks(log["timestamp"])
    pis = np.load(files[0])
    for line in lines:
        m = inputs.multiplicities("c3", SIZE, line["t"])
        drawn = log.iloc[np.repeat(np.arange(len(log)), m[block])]
        pi_star = pis[line["t"]][drawn["item_id"], drawn["position"] - 1]
        ips = (drawn["click"] * pi_star / drawn["propensity_score"]).mean()
        assert line["rows"] == len(drawn)
        np.testing.assert_allclose(line["ips"], ips, rtol=1e-12)


WHOLE_LOG = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import l6
code = l6.published_code(sys.argv[2])
dataset = code[1](behavior_policy="random", data_path=sys.argv[3], campaign="all")
feedback = dataset.obtain_batch_bandit_feedback()
pi = np.load(sys.argv[4])[0]
print(json.dumps({target: l6.estimates(code, dict(feedback), pi, target, ["ips"], 0)["ips"]
                  for target in ("published", "own")}))
"""


def test_t7_the_reference_is_the_adapters_ips_on_the_whole_random_log(archive, extracted, files):
    ips = json.loads(run("l6", WHOLE_LOG, envs.ADAPTERS, SOURCES["l6"], extracted, files[0]))
    tables = logs.tables(archive, "random", "all", synthetic.N_ITEMS)
    for target, value in ips.items():
        r_ips = references.values(tables, references.applied(np.load(files[0])[0], target))["r_ips"]
        np.testing.assert_allclose(r_ips, value, rtol=1e-12)


OPTIONS = ["--arms", "rows", "--targets", "own", "--estimators", "ips", "onehot"]
OPTIONS += ["--sample", SAMPLE]


def test_t9_no_run_starts_while_the_pause_file_exists(tmp_path, extracted, files):
    whole = runs(extracted, files, tmp_path / "whole.jsonl", *OPTIONS, "--last", 1)
    pause, out = tmp_path / "pause", tmp_path / "paused.jsonl"
    pause.touch()
    command = envs.adapter(DIR, "l6", "runs", SOURCES["l6"], extracted, *files, out)
    environ = envs.environ() | {"OPE_PAUSE_FILE": str(pause)}
    process = subprocess.Popen([*command, *map(str, OPTIONS), "--last", "1"], env=environ)
    time.sleep(15)
    assert process.poll() is None and not out.exists()
    pause.unlink()
    assert process.wait(timeout=900) == 0
    assert records(out) == whole
    events = records(out.with_suffix(".pauses.jsonl"))
    assert [event["before"] for event in events] == ["start"]


def test_t10_a_resumed_process_repeats_its_last_line_and_each_run_its_own_seed(
    tmp_path, extracted, files
):
    whole = runs(extracted, files, tmp_path / "whole.jsonl", *OPTIONS, "--last", 2)
    alone = runs(extracted, files, tmp_path / "alone.jsonl", *OPTIONS, "--first", 2, "--last", 2)
    assert alone[1:] == whole[3:]  # run 2 is the same after runs 0 and 1 as alone
    part = tmp_path / "part.jsonl"
    runs(extracted, files, part, *OPTIONS, "--last", 0)
    part.write_text(part.read_text() + '{"t": 1, "arm"')  # a line cut off by a stop
    assert runs(extracted, files, part, *OPTIONS, "--last", 2) == whole

    lines = part.read_text().splitlines()
    last = json.loads(lines[-1]) | {"onehot": 0.5}
    part.write_text("\n".join([*lines[:-1], json.dumps(last)]) + "\n")
    with pytest.raises(AssertionError, match="does not repeat its last line"):
        runs(extracted, files, part, *OPTIONS, "--last", 2)
