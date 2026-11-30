from pathlib import Path

import pytest

from vnd_assistant.config import Settings
from vnd_assistant.dialog import NoRewriter, NoRouter
from vnd_assistant.embeddings import HashEmbeddings
from vnd_assistant.llm import FakeLLM
from vnd_assistant.pipeline import Assistant, ingest
from vnd_assistant.store import SqliteStore

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CATALOG = ROOT / "data" / "sample" / "catalog.csv"
SAMPLE_GOLDEN = ROOT / "data" / "golden" / "sample.jsonl"


def make_assistant(store) -> Assistant:
    return Assistant(Settings(_env_file=None), store, HashEmbeddings(), FakeLLM(), NoRouter(), NoRewriter())


@pytest.fixture(scope="session")
def sample_store() -> SqliteStore:
    store = SqliteStore(":memory:")
    ingest(store, HashEmbeddings(), SAMPLE_CATALOG)
    return store


@pytest.fixture()
def assistant(sample_store) -> Assistant:
    return make_assistant(sample_store)
