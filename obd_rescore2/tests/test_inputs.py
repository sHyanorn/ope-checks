"""The inputs drawn or read on this study's side."""

import numpy as np

from obd import data
from obd_rescore2 import inputs
from obd_rescore2.tests import synthetic
from obd_rescore2.tests.conftest import ROWS


def test_a_block_run_draws_the_registered_number_of_blocks():
    assert [inputs.blocks_per_run(n) for n in (10_000, 50_000, 100_000)] == [7, 37, 73]
    m = inputs.multiplicities("c4", 50_000, 3)
    assert m.shape == (data.N_BLOCKS,) and m.sum() == 37
    assert (m == inputs.multiplicities("c4", 50_000, 3)).all()
    assert not (m == inputs.multiplicities("c3", 50_000, 3)).all()


def test_each_run_and_arm_has_its_own_seed():
    s = inputs.seeds("c3", 10_000, 4)
    assert s.shape == (4, 2) and len(np.unique(s)) == 8
    assert ((s >= 0) & (s < 2**31)).all()
    expected = np.random.default_rng([20261207, 3, 10_000, 1, 2]).integers(2**31)
    assert s[2, 1] == expected


def test_the_bts_contexts_are_the_distinct_feature_tuples_as_strings(archive):
    contexts = inputs.bts_contexts(archive, chunksize=1000)
    assert contexts == sorted(contexts) and len(contexts) == len(set(map(tuple, contexts)))
    assert all(isinstance(v, str) and len(v) == 32 for row in contexts for v in row)
    assert synthetic.BTS_ONLY in {row[2] for row in contexts}
    assert len(contexts) <= ROWS["bts"]
