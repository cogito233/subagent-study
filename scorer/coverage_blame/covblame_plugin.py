"""pytest plugin: give every test its own Go coverage directory.

Loaded through ``PYTEST_PLUGINS=covblame_plugin`` (with this directory on
``PYTHONPATH``) so the ProgramBench test blobs run unmodified. Around each
test's full protocol (setup/call/teardown) it points ``COVBLAME_DIR`` and
``GOCOVERDIR`` at ``$COVBLAME_ROOT/<sha1(junit name)[:16]>`` and records the
junit-style name (``classname.name``, exactly what ``programbench_evaluator``
keys its verdicts on) next to it in ``<hash>.name``.

The agent's ``executable`` is replaced by a wrapper that exports
``GOCOVERDIR=$COVBLAME_DIR`` before exec'ing the instrumented binary, so tests
that override ``GOCOVERDIR`` themselves (several ProgramBench blobs do) still
land in the per-test directory.
"""

import hashlib
import os

import pytest
from _pytest.junitxml import mangle_test_address

ROOT = os.environ.get("COVBLAME_ROOT", "/covblame_out/cov/_unknown")


def junit_name(nodeid: str) -> str:
    names = mangle_test_address(nodeid)
    classname = ".".join(names[:-1])
    return f"{classname}.{names[-1]}" if classname else names[-1]


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    key = junit_name(item.nodeid)
    digest = hashlib.sha1(key.encode()).hexdigest()[:16]
    directory = os.path.join(ROOT, digest)
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(ROOT, digest + ".name"), "w", encoding="utf-8") as handle:
        handle.write(key)
    os.environ["COVBLAME_DIR"] = directory
    os.environ["GOCOVERDIR"] = directory
    try:
        yield
    finally:
        os.environ.pop("COVBLAME_DIR", None)
        os.environ.pop("GOCOVERDIR", None)
