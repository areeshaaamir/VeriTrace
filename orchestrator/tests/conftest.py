import pytest

from orchestrator.tests.helpers import Recorder


@pytest.fixture
def recorder():
    return Recorder()
