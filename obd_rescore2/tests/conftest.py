"""The environments of C3 and C4, built by obd_rescore2/setup.sh, and a synthetic archive.

Tests that need an environment run when RESCORE2_DIR (default ~/.cache/ope-checks/rescore2)
holds it and are skipped otherwise, unless RESCORE2_REQUIRE names it.
"""

import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from obd_rescore import logs
from obd_rescore2 import envs, inputs
from obd_rescore2.tests import synthetic

DIR = Path(os.environ.get("RESCORE2_DIR", Path.home() / ".cache" / "ope-checks" / "rescore2"))
SOURCES = envs.sources(DIR)
ROWS = {"random": 60_000, "bts": 6000}  # at least the 50,000 rows of a run of C4


def python(env):
    path = envs.python(DIR, env)
    if path.exists():
        return path
    if env in os.environ.get("RESCORE2_REQUIRE", "").split(","):
        pytest.fail(f"{path} is required")
    pytest.skip(f"no environment {env} in {DIR}")


def call(command, cwd=None, **environ):
    env = envs.environ() | environ
    done = subprocess.run(command, capture_output=True, text=True, cwd=cwd, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stdout


def run(env, code, *args, cwd=None):
    """Run `code` in an environment; returns its standard output."""
    return call([python(env), "-I", "-c", code, *map(str, args)], cwd)


def adapter(env, *args, **environ):
    """Run an adapter in its environment; returns its standard output."""
    python(env)
    return call(envs.adapter(DIR, env, *args), **environ)


def records(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


# The adapter, with the pause file created as its first line is written, so that the
# pause falls between its first run and the next whatever the speed of a run.
PAUSER = """
import importlib, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
adapter = importlib.import_module(sys.argv[2])
class Record(adapter.Record):
    def write(self, line):
        super().write(line)
        if len(self.lines) == 1:
            Path(os.environ["OPE_PAUSE_FILE"]).touch()
adapter.Record = Record
sys.argv = sys.argv[2:]
adapter.main()
"""


def paused(env, args, out, pause):
    """Run an adapter with the pause file present at its start and again after its first
    line; returns the lines written while the second pause held."""
    pause.touch()
    command = [python(env), "-I", "-c", PAUSER, envs.ADAPTERS, env, *map(str, args)]
    process = subprocess.Popen(command, env=envs.environ() | {"OPE_PAUSE_FILE": str(pause)})
    time.sleep(15)
    assert process.poll() is None and not out.exists()
    pause.unlink()
    while not pause.exists():
        assert process.poll() is None
        time.sleep(0.2)
    time.sleep(15)
    held = out.read_text().splitlines()
    assert process.poll() is None and len(held) == 2
    pause.unlink()
    assert process.wait(timeout=900) == 0
    return held


@pytest.fixture(scope="session")
def archive(tmp_path_factory):
    path = tmp_path_factory.mktemp("obd")
    synthetic.write(path, ROWS, np.random.default_rng(0))
    return path


@pytest.fixture(scope="session")
def extracted(archive):
    """The files the published codes read, as `logs.extract` writes them."""
    return logs.extract(archive, archive / "extracted", [("random", "all"), ("bts", "all")])


@pytest.fixture(scope="session")
def contexts(archive):
    path = archive / "contexts.json"
    path.write_text(json.dumps(inputs.bts_contexts(archive)))
    return path


@pytest.fixture(scope="session")
def v_on(archive):
    return logs.on_policy_value(logs.tables(archive, "bts", "all", synthetic.N_ITEMS))
