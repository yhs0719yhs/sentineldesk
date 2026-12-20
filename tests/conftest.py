from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sentineldesk.engine import SentinelEngine  # noqa: E402


@pytest.fixture()
def engine(tmp_path):
    return SentinelEngine(
        memory_path=tmp_path / "memory" / "learned_policies.json",
        traces_dir=tmp_path / "traces",
        environ={},
    )


@pytest.fixture()
def client(engine):
    from fastapi.testclient import TestClient
    from sentineldesk.server import create_app

    return TestClient(create_app(engine))
