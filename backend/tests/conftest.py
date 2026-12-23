"""Run the API against a temporary database, with Cognee replaced by a recorder."""

import sys
import types

import pytest


class FakeCognee(types.ModuleType):
    def __init__(self):
        super().__init__("cognee")
        self.SearchType = types.SimpleNamespace(GRAPH_COMPLETION="graph")
        self.calls = []

    def __getattr__(self, name):
        if name not in {"remember", "recall", "improve", "forget"}:
            raise AttributeError(name)

        async def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))

        return record


fake_cognee = FakeCognee()
sys.modules["cognee"] = fake_cognee


@pytest.fixture
def cognee_calls():
    fake_cognee.calls.clear()
    return fake_cognee.calls


@pytest.fixture
def client(tmp_path, monkeypatch, cognee_calls):
    from fastapi.testclient import TestClient

    from app.db import sqlite
    from app.main import app

    monkeypatch.setattr(sqlite, "DB_PATH", str(tmp_path / "test.db"))
    with TestClient(app) as client:
        yield client
