import re
from pathlib import Path

import numpy as np
import pytest

README = Path(__file__).parents[2] / "README.md"


def test_the_python_blocks_of_the_readme_run_on_a_log_of_their_columns(tmp_path, monkeypatch):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    # three rows to a request over twelve hours, as a parquet file of one's own would hold them
    rng = np.random.default_rng(0)
    n = 6_000
    request = np.arange(n) // 3
    start = np.sort(rng.uniform(0, 12 * 3_600, n // 3))
    item = rng.integers(20, size=n)
    pd.DataFrame(
        {
            "click": (rng.random(n) < 0.05).astype(int),
            "timestamp": pd.Timestamp("2026-11-01", tz="UTC")
            + pd.to_timedelta(start[request], unit="s"),
            "pscore": np.full(n, 1 / 20),
            "new_policy_prob": rng.dirichlet(np.ones(20))[item],
            "item_id": [f"item-{i}" for i in item],
            "request_id": [f"r{r}" for r in request],
        }
    ).to_parquet(tmp_path / "bandit_log.parquet")
    monkeypatch.chdir(tmp_path)
    text = README.read_text(encoding="utf-8")
    blocks = list(re.finditer(r"```python\n(.*?)```", text, re.S))
    assert blocks
    for block in blocks:
        # padded so that an error names the line of README.md
        exec(compile("\n" * text.count("\n", 0, block.start(1)) + block[1], README, "exec"), {})
