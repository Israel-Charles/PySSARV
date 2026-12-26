import pytest

from pyssarv import compute
from pyssarv.core import ConfigStore


@pytest.fixture(params=["numpy", "numba"])
def backend(request):
    """Run the test once per backend."""
    if request.param == "numba" and compute.numba_problem():
        pytest.skip(f"numba: {compute.numba_problem()}")
    yield compute.use_backend(request.param)
    compute.use_backend("auto")


@pytest.fixture
def store(tmp_path):
    return ConfigStore(tmp_path / "config")
