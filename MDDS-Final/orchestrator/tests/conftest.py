import sys

sys.dont_write_bytecode = True  # no __pycache__ folders

import pytest

from orchestrator.tests.helpers import Recorder


@pytest.fixture
def recorder():
    return Recorder()
