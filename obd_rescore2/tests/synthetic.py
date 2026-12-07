"""Synthetic archives of the All campaign for the adapters of C3 and C4. No real data."""

import zipfile

import numpy as np

from obd import data
from obd.tests import synthetic as obd_synthetic
from obd_rescore import logs
from obd_rescore.tests import synthetic as c1_synthetic

N_ITEMS = 80
BTS_ONLY = "t" + "0" * 31  # sorts before every value of user_feature_2 in the random log


def with_letters(log, policy):
    """User features as strings with letters, as the released hashes are; in the BTS log
    every seventh impression gets a value of user_feature_2 that the random log lacks."""
    for i, name in enumerate(data.FEATURES):
        log[name] = f"u{i}" + log[name].str[2:]
    if policy == "bts":
        log.loc[(log.index // 3) % 7 == 0, data.FEATURES[2]] = BTS_ONLY
    return log


def write(data_dir, rows, rng):
    """An archive with the two logs of All, `rows` by policy, in the released layout."""
    click_rate = rng.uniform(0.003, 0.007, N_ITEMS)
    policies = {
        "random": obd_synthetic.uniform(N_ITEMS),
        "bts": rng.dirichlet(np.full(N_ITEMS, 5.0), 3),
    }
    affinity = [f"user-item_affinity_{i}" for i in range(N_ITEMS)]
    with zipfile.ZipFile(data_dir / data.ARCHIVE, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for policy, n_rows in rows.items():
            with z.open(logs.member(policy, "all"), "w", force_zip64=True) as f:
                for start in range(0, n_rows, 999_999):
                    size = min(999_999, n_rows - start)
                    chunk = obd_synthetic.raw_log(rng, size, policies[policy], click_rate)
                    chunk.index += start
                    chunk = with_letters(chunk, policy)
                    if start == 0:
                        f.write((",".join(["", *chunk.columns, *affinity]) + "\n").encode())
                    text = chunk.to_csv(header=False, lineterminator="\n")
                    f.write(text.replace("\n", ",0.0" * N_ITEMS + "\n").encode())
            text = c1_synthetic.item_context(rng, N_ITEMS).to_csv()
            z.writestr(logs.member(policy, "all", "item_context.csv"), text)
