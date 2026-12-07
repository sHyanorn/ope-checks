"""The adapter of C4 on synthetic logs: T2 to T7, T9 and T10."""

import json
import subprocess

import numpy as np
import pytest

from obd_rescore import logs, references
from obd_rescore.tests.test_logs import frame
from obd_rescore2 import envs, inputs
from obd_rescore2.tests import synthetic
from obd_rescore2.tests.conftest import (
    DIR,
    SOURCES,
    adapter,
    call,
    paused,
    python,
    records,
    run,
)

SIZE, N_RUNS = 50_000, 2
PUBLISHED_NAMES = {
    "ips": "IPS",
    "mips": "MIPS (w/o SLOPE)",
    "mips_slope": "MIPS (w/ SLOPE)",
    "chips_map": "CHIPS_bayes",
    "chips_ml": "CHIPS_mean",
}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Targets drawn by the adapter; multiplicities and seeds drawn on this study's side."""
    path = tmp_path_factory.mktemp("chips")
    pi, blocks, seeds = path / "pi.npy", path / "blocks.npy", path / "seeds.npy"
    adapter("chips", "targets", pi, "--runs", 3)
    np.save(blocks, [inputs.multiplicities("c4", SIZE, t) for t in range(3)])
    np.save(seeds, inputs.seeds("c4", SIZE, 3))
    return pi, blocks, seeds


def runs(extracted, contexts, files, out, *options, **environ):
    args = ["runs", SOURCES["chips"], extracted, contexts, *files, out, "--size", SIZE, *options]
    adapter("chips", *args, **environ)
    return records(out)


PUBLISHED = """
import json, sys
sys.path.insert(0, ".")
import utils  # seeds numpy's global stream, as on import in the published job
from ope.evaluation import run_real_experiment
from ope.generation import generate_real

data = generate_real({"ope_path": sys.argv[1]})
se = run_real_experiment(
    sample_size=int(sys.argv[2]), n_clusters=4, n_seeds=int(sys.argv[3]), n_actions=240,
    X=data["X"], V_e=data["V_e"], dataset_b=data["dataset_b"], policy_ts=data["policy_ts"],
    policy_ur=data["policy_ur"], x_b_idx_=data["x_b_idx_"], estimators=[], bayes_alpha=20,
    clustering_method="kmeans")
se = {k: list(map(float, v)) for k, v in se.items()}
print(json.dumps({"v_e": float(data["V_e"]), "se": se}))
"""


def test_t2_the_replication_repeats_the_published_loop_bit_for_bit(
    tmp_path, extracted, contexts, v_on
):
    published = json.loads(
        call(
            [python("chips"), "-I", "-c", PUBLISHED, extracted, str(SIZE), str(N_RUNS)],
            SOURCES["chips"] / "chips",
        )
    )
    assert published["v_e"] == v_on  # departure 2
    out = tmp_path / "replication.jsonl"
    options = ["--size", SIZE, "--runs", N_RUNS, "--targets", "published", "own"]
    adapter("chips", "replicate", SOURCES["chips"], extracted, contexts, out, *options)
    header, *lines = records(out)
    assert header["inputs"]["log_rows"] == 60_000
    assert [(x["t"], x["target"]) for x in lines] == [
        (t, target) for t in range(N_RUNS) for target in ("published", "own")
    ]
    for line in lines:
        if line["target"] == "published":
            for name, published_name in PUBLISHED_NAMES.items():
                se = (np.float64(line[name]) - v_on) ** 2
                assert se == published["se"][published_name][line["t"]], name


STREAM = """
import argparse, hashlib, json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, sys.argv[1])
import chips
code = chips.published_code(sys.argv[2])
states, run_ope = [], code[1].CHIPS.run_ope
def capture(self, config):
    keys, pos = np.random.get_state()[1:3]
    states.append(hashlib.sha256(keys.tobytes() + str(pos).encode()).hexdigest())
    return run_ope(self, config)
code[1].CHIPS.run_ope = capture
args = argparse.Namespace(
    src=Path(sys.argv[2]), data=Path(sys.argv[3]), contexts=Path(sys.argv[4]),
    out=Path(sys.argv[5]), size=int(sys.argv[6]), runs=1, targets=["published", "own"])
chips.replicate(args)
print(json.dumps(states))
"""


def test_t2_the_own_target_starts_from_the_state_of_the_published_target(
    tmp_path, extracted, contexts
):
    args = [envs.ADAPTERS, SOURCES["chips"], extracted, contexts, tmp_path / "r.jsonl", SIZE]
    states = json.loads(run("chips", STREAM, *args))
    published_map, published_ml, own_map, own_ml = states
    assert (own_map, own_ml) == (published_map, published_ml)
    assert published_ml != published_map


CONTEXTS = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import chips
code = chips.published_code(sys.argv[2])
from ope.generation import generate_real
data = generate_real({"ope_path": sys.argv[3]})
dataset, X, x_b_idx_ = chips.load(code, sys.argv[3], json.loads(open(sys.argv[4]).read()))
published = data["dataset_b"].context
print(json.dumps({
    "X": X.dtype == data["X"].dtype and np.array_equal(X, data["X"]),
    "x_b_idx_": np.array_equal(x_b_idx_, data["x_b_idx_"]),
    "context": bool(dataset.context.dtype == published.dtype)
    and np.array_equal(dataset.context, published),
    "columns": X.shape[1],
}))
"""


def test_t3_the_contexts_from_chunks_equal_those_of_generate_real(extracted, contexts):
    out = json.loads(run("chips", CONTEXTS, envs.ADAPTERS, SOURCES["chips"], extracted, contexts))
    assert out["X"] and out["x_b_idx_"] and out["context"], out
    assert out["columns"] == 3 * 3 + 4  # four values per feature, five of user_feature_2


AFFINITY = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import chips, shared
legacy, _ = chips.published_code(sys.argv[2])
log = {"behavior_policy": "random", "data_path": sys.argv[3], "campaign": "all"}
full = legacy.ModifiedOpenBanditDataset(**log)
with shared.without_affinity():
    lean = legacy.ModifiedOpenBanditDataset(**log)
a, b = full.obtain_batch_bandit_feedback(), lean.obtain_batch_bandit_feedback()
print(json.dumps({
    "columns": [full.data.shape[1], lean.data.shape[1]],
    "same": {k: bool(np.array_equal(a[k], b[k])) for k in a if isinstance(a[k], np.ndarray)},
}))
"""


def test_t4_the_affinity_columns_change_no_feedback_array(extracted):
    out = json.loads(run("chips", AFFINITY, envs.ADAPTERS, SOURCES["chips"], extracted))
    assert out["columns"][0] - out["columns"][1] == synthetic.N_ITEMS
    assert out["same"] and all(out["same"].values()), out["same"]


WEIGHTS = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import chips
code = chips.published_code(sys.argv[2])
legacy, estimators = code
dataset, X, x_b_idx_ = chips.load(code, sys.argv[3], json.loads(open(sys.argv[4]).read()))
pi = np.load(sys.argv[5])[0]
feedback = dataset.obtain_batch_bandit_feedback()
seen = {}
run_ope, config = legacy.run_ope, estimators.BanditsConfig
def capture_run_ope(bandit_data, p_e, **kwargs):
    seen["run_ope"] = p_e[np.arange(len(p_e)), bandit_data["action"], 0] / bandit_data["pscore"]
    return run_ope(bandit_data, p_e, **kwargs)
def capture_config(X, x_idx, action, reward, pi_e, pi_b, *args, **kwargs):
    seen["chips"] = pi_e[x_idx, action] / pi_b[x_idx, action]
    return config(X, x_idx, action, reward, pi_e, pi_b, *args, **kwargs)
legacy.run_ope, estimators.BanditsConfig = capture_run_ope, capture_config
out = {}
for target in ("published", "own"):
    chips.estimates(code, dict(feedback), x_b_idx_, X, pi, target, ["ips"], 4, seed=0)
    out[target] = {k: v.tolist() for k, v in seen.items()}
out["action"] = feedback["action"].tolist()
print(json.dumps(out))
"""


def test_t5_every_estimator_weights_a_row_by_its_layout(extracted, contexts, files):
    args = [envs.ADAPTERS, SOURCES["chips"], extracted, contexts, files[0]]
    out = json.loads(run("chips", WEIGHTS, *args))
    pi = np.load(files[0])[0]
    j = np.array(out["action"])  # k n_A + a, as pre_process numbers it
    expected = {"published": 80 * pi[j // 3, j % 3], "own": 80 * pi[j % 80, j // 80]}
    for target, weights in expected.items():
        assert sorted(out[target]) == ["chips", "run_ope"]
        for name in ("run_ope", "chips"):
            np.testing.assert_allclose(out[target][name], weights, rtol=1e-12)


DRAWS = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import chips, shared
code = chips.published_code(sys.argv[2])
dataset, X, x_b_idx_ = chips.load(code, sys.argv[3], json.loads(open(sys.argv[4]).read()))
block = shared.blocks(dataset.data["timestamp"])
m = np.load(sys.argv[5])[0]
out = {}
for arm in ("rows", "blocks"):
    feedback, x_b_idx = chips.draw(dataset, x_b_idx_, block, m, int(sys.argv[6]), 0, arm)
    out[arm] = {"rows": int(feedback["n_rounds"]),
                "context": bool(np.array_equal(X[x_b_idx], feedback["context"]))}
print(json.dumps(out))
"""


def test_t6_chips_reads_the_context_of_each_drawn_row(extracted, contexts, files):
    args = [envs.ADAPTERS, SOURCES["chips"], extracted, contexts, files[1], SIZE]
    out = json.loads(run("chips", DRAWS, *args))
    assert out["rows"] == {"rows": SIZE, "context": True}
    assert out["blocks"]["context"] and out["blocks"]["rows"] > 0


def test_t6_the_block_arm_uses_the_multiplicities_drawn_here(
    tmp_path, archive, extracted, contexts, files
):
    options = ["--arms", "blocks", "--targets", "own", "--estimators", "ips", "--last", 1]
    _, *lines = runs(extracted, contexts, files, tmp_path / "blocks.jsonl", *options)
    log = frame(archive, "random", "all")
    block = logs.blocks(log["timestamp"])
    pis = np.load(files[0])
    for line in lines:
        m = inputs.multiplicities("c4", SIZE, line["t"])
        drawn = log.iloc[np.repeat(np.arange(len(log)), m[block])]
        pi_star = pis[line["t"]][drawn["item_id"], drawn["position"] - 1]
        ips = (drawn["click"] * pi_star / drawn["propensity_score"]).mean()
        assert line["rows"] == len(drawn)
        np.testing.assert_allclose(line["ips"], ips, rtol=1e-12)


WHOLE_LOG = """
import json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import chips
code = chips.published_code(sys.argv[2])
dataset, X, x_b_idx_ = chips.load(code, sys.argv[3], json.loads(open(sys.argv[4]).read()))
feedback = dataset.obtain_batch_bandit_feedback()
pi = np.load(sys.argv[5])[0]
print(json.dumps({target: chips.estimates(
    code, dict(feedback), x_b_idx_, X, pi, target, ["ips"], 4, seed=0)["ips"]
    for target in ("published", "own")}))
"""


def test_t7_the_reference_is_the_adapters_ips_on_the_whole_random_log(
    archive, extracted, contexts, files
):
    args = [envs.ADAPTERS, SOURCES["chips"], extracted, contexts, files[0]]
    ips = json.loads(run("chips", WHOLE_LOG, *args))
    tables = logs.tables(archive, "random", "all", synthetic.N_ITEMS)
    for target, value in ips.items():
        r_ips = references.values(tables, references.applied(np.load(files[0])[0], target))["r_ips"]
        np.testing.assert_allclose(r_ips, value, rtol=1e-12)


OPTIONS = ["--arms", "rows", "--targets", "own", "--estimators", "ips", "chips_ml"]


def test_t9_no_run_starts_while_the_pause_file_exists(tmp_path, extracted, contexts, files):
    whole = runs(extracted, contexts, files, tmp_path / "whole.jsonl", *OPTIONS, "--last", 2)
    out = tmp_path / "paused.jsonl"
    args = ["runs", SOURCES["chips"], extracted, contexts, *files, out, "--size", SIZE]
    held = paused("chips", [*args, *OPTIONS, "--last", 2], out, tmp_path / "pause")
    assert [json.loads(line) for line in held] == whole[:2]
    assert records(out) == whole
    events = [event["before"] for event in records(out.with_suffix(".pauses.jsonl"))]
    assert events == ["start", 1]


def test_t10_a_resumed_process_repeats_its_last_line_and_each_run_its_own_seed(
    tmp_path, extracted, contexts, files
):
    whole = runs(extracted, contexts, files, tmp_path / "whole.jsonl", *OPTIONS, "--last", 2)
    alone = runs(
        extracted, contexts, files, tmp_path / "alone.jsonl", *OPTIONS, "--first", 2, "--last", 2
    )
    assert alone[1:] == whole[3:]  # run 2 is the same after runs 0 and 1 as alone
    part = tmp_path / "part.jsonl"
    runs(extracted, contexts, files, part, *OPTIONS, "--last", 0)
    part.write_text(part.read_text() + '{"t": 1, "arm"')  # a line cut off by a stop
    assert runs(extracted, contexts, files, part, *OPTIONS, "--last", 2) == whole

    lines = part.read_text().splitlines()
    last = json.loads(lines[-1]) | {"chips_ml": 0.5}
    part.write_text("\n".join([*lines[:-1], json.dumps(last)]) + "\n")
    with pytest.raises(AssertionError, match="does not repeat its last line"):
        runs(extracted, contexts, files, part, *OPTIONS, "--last", 2)


def test_the_replication_puts_the_published_target_first(tmp_path, extracted, contexts):
    python("chips")
    command = envs.adapter(
        DIR, "chips", "replicate", SOURCES["chips"], extracted, contexts, tmp_path / "r.jsonl"
    )
    done = subprocess.run(
        [*command, "--size", str(SIZE), "--targets", "own"], capture_output=True, text=True
    )
    assert done.returncode != 0 and "published target comes first" in done.stderr
