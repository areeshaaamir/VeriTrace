"""The first photo after a restart must not wait for the pHash library to load."""
import subprocess
import sys

CODE = """
import sys
from fastapi.testclient import TestClient
from app.main import create_app
with TestClient(create_app()):
    print("scipy.fftpack" in sys.modules)
"""


def test_phash_library_is_loaded_at_startup():
    result = subprocess.run([sys.executable, "-B", "-c", CODE], capture_output=True, text=True)
    assert result.stdout.strip() == "True", result.stderr
