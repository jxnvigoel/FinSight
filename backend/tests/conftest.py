"""Tests run against a throwaway data folder with AI switched off, so nothing leaves the machine."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="finsight-test-")
os.environ.update(DATA_DIR=_tmp, AI_ENABLED="false", GEMINI_API_KEY="", GROQ_API_KEY="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:  # background processing finishes before each call returns
        yield c
