import os
from pathlib import Path

# Unique file-backed database so threaded API handlers and the event stream share state.
os.environ["RELAY_DATABASE_URL"] = "sqlite:///./.relay-data/tests.db"
os.environ["RELAY_CREDENTIAL_KEY_FILE"] = "./.relay-data/test-key"
os.environ["RELAY_ACCESS_TOKEN"] = ""
os.environ["RELAY_MCP_SERVERS"] = "{}"
Path(".relay-data").mkdir(exist_ok=True)

import pytest
from relay.db import Base, engine, initialize


@pytest.fixture(autouse=True)
def fresh_database():
    Base.metadata.drop_all(engine)
    initialize()
    yield
    engine.dispose()
