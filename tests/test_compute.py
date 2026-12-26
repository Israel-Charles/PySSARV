import importlib
import sys

import numpy as np
import pytest

from pyssarv import compute


@compute.kernel
def total(values):
    return float(values.sum())


@total.loop
def _total_loop(values):
    result = 0.0
    for value in values:
        result += value
    return result


@pytest.fixture
def numba_backend():
    if compute.numba_problem():
        pytest.skip(f"numba: {compute.numba_problem()}")
    yield compute.use_backend("numba")
    compute.use_backend("auto")


@pytest.fixture
def no_numba(monkeypatch):
    monkeypatch.setitem(sys.modules, "numba", None)
    compute.numba_problem.cache_clear()
    yield
    monkeypatch.undo()
    compute.numba_problem.cache_clear()
    compute.use_backend("auto")


def test_a_kernel_gives_the_same_answer_on_each_backend(backend):
    assert compute.active_backend() == backend
    assert total(np.arange(100.0)) == pytest.approx(4950.0)


def test_the_backend_decides_which_version_runs(backend):
    @compute.kernel
    def which(values):
        return 1.0

    @which.loop
    def _which_loop(values):
        return 2.0

    assert which(np.zeros(1)) == {"numpy": 1.0, "numba": 2.0}[backend]


def test_a_kernel_without_a_loop_always_uses_numpy(backend):
    assert compute.kernel(lambda values: values.max())(np.arange(5.0)) == 4.0


KERNEL = """
from pyssarv.compute import kernel

@kernel
def last(values):
    return values[-1]

@last.loop
def _last_loop(values):
    return values[len(values) - 1]
"""


def test_an_imported_kernel_is_compiled_once_and_kept(tmp_path, monkeypatch, numba_backend):
    (tmp_path / "kept_kernel.py").write_text(KERNEL)
    monkeypatch.syspath_prepend(tmp_path)
    assert importlib.import_module("kept_kernel").last(np.arange(5.0)) == 4.0
    assert list(tmp_path.rglob("*.nbi"))


@pytest.mark.parametrize("module", ["__main__", "not_importable"])
@pytest.mark.parametrize("typed_in", [True, False])
def test_a_kernel_works_without_a_module_to_import(tmp_path, numba_backend, module, typed_in):
    file = tmp_path / "loose_kernel.py"
    file.write_text(KERNEL)
    names = {"__name__": module}
    exec(compile(KERNEL, "<stdin>" if typed_in else str(file), "exec"), names)
    assert names["last"](np.arange(5.0)) == 4.0
    if module == "not_importable":  # a saved copy would crash the next run
        assert not list(tmp_path.rglob("*.nbi"))


def test_auto_falls_back_to_numpy(no_numba):
    assert compute.use_backend("auto") == "numpy"
    assert total(np.arange(4.0)) == 6.0


@pytest.mark.parametrize(
    ("system", "machine", "version", "advice"),
    [
        ("linux", "x86_64", (3, 15), r'pip install "pyssarv\[fast\]"'),
        ("darwin", "arm64", (3, 15), r'pip install "pyssarv\[fast\]"'),
        ("darwin", "x86_64", (3, 13), r'pip install "pyssarv\[fast\]"'),
        ("darwin", "x86_64", (3, 14), "need Python 3.13 or older"),
    ],
)
def test_a_missing_numba_explains_what_to_do(
    no_numba, monkeypatch, system, machine, version, advice
):
    monkeypatch.setattr("sys.platform", system)
    monkeypatch.setattr("platform.machine", lambda: machine)
    monkeypatch.setattr("sys.version_info", version)
    with pytest.raises(compute.BackendError, match=advice):
        compute.use_backend("numba")


def test_unknown_backends_are_refused():
    with pytest.raises(compute.BackendError, match="unknown backend 'gpu'"):
        compute.use_backend("gpu")
