"""The environments of Section A5 and the calls of the adapters in them."""

from pathlib import Path

from obd_rescore.envs import environ, python  # noqa: F401

ADAPTERS = Path(__file__).parent / "adapters"


def sources(work_dir):
    """The published codes of C3 and C4, at the commits setup.sh fetches."""
    src = work_dir / "src"
    return {"l6": src / "ope-learn-action-embeddings", "chips": src / "ope-cluster-context"}


def adapter(work_dir, env, *args):
    """The command that runs an adapter in its environment."""
    return [str(python(work_dir, env)), "-I", str(ADAPTERS / f"{env}.py"), *map(str, args)]
