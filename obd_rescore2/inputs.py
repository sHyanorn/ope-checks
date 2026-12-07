"""The inputs of the adapters drawn or read on this study's side (Sections 5 and 7)."""

import zipfile

import numpy as np
import pandas as pd

from obd import data
from obd_rescore import logs

SEED = 20261207
STUDY = {"c3": 3, "c4": 4}
ARMS = ("rows", "blocks")


def blocks_per_run(size):
    """b of Section 7: the blocks a run of the block arm draws for a run of `size` rows."""
    return round(data.N_BLOCKS * size / data.ROWS["random", "all"])


def multiplicities(study, size, t):
    """How often each block is drawn in run t of the block arm (Section 7)."""
    rng = np.random.default_rng([SEED, STUDY[study], size, t])
    return rng.multinomial(blocks_per_run(size), np.full(data.N_BLOCKS, 1 / data.N_BLOCKS))


def seeds(study, size, n_runs):
    """The seed s of each run and arm (departure 7): one row per run, one column per arm."""
    return np.array(
        [
            [
                np.random.default_rng([SEED, STUDY[study], size, arm, t]).integers(2**31)
                for arm in range(len(ARMS))
            ]
            for t in range(n_runs)
        ]
    )


def bts_contexts(data_dir, chunksize=2_000_000):
    """The distinct tuples of the four user features in the BTS log of All, as strings,
    read in chunks (departure 4)."""
    distinct = set()
    with (
        zipfile.ZipFile(data_dir / data.ARCHIVE) as archive,
        archive.open(logs.member("bts", "all")) as f,
    ):
        for chunk in pd.read_csv(f, usecols=data.FEATURES, dtype=str, chunksize=chunksize):
            distinct.update(chunk[data.FEATURES].itertuples(index=False, name=None))
    return sorted(list(row) for row in distinct)
