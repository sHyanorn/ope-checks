import json
import math

from obd_coverage.tests import golden


def close(a, b):
    """Equal, but floats only to 1e-12 relative."""
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float):
        return math.isclose(a, b, rel_tol=1e-12) or (math.isnan(a) and math.isnan(b))
    return a == b


def test_the_coverage_code_gives_the_numbers_it_gave_before_it_moved():
    stored = json.loads(golden.PATH.read_text())
    got = golden.outputs()
    assert got.keys() == stored.keys()
    for key in stored:
        if key in golden.BLAS:
            assert close(got[key], stored[key]), key
        else:
            assert got[key] == stored[key], key  # floats compared exactly
