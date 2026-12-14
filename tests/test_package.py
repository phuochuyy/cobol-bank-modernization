import importlib

import bankmod


def test_version():
    assert bankmod.__version__ == "0.1.0"


def test_subpackages_import():
    for name in ("copybook", "api", "parallel_run"):
        importlib.import_module(f"bankmod.{name}")
