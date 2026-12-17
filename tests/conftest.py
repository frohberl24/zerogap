import pytest

from ogb.assets import Assets
from ogb.config import RunConfig


@pytest.fixture(scope="session")
def assets():
    return Assets()


@pytest.fixture
def cfg():
    return RunConfig(run_name="test", models=["echo"], n_samples=2)
