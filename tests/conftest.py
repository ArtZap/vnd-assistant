from pathlib import Path

import pytest

from vnd_assistant.config import Settings
from vnd_assistant.dialog import NoRewriter, NoRouter
from vnd_assistant.embeddings import HashEmbeddings
from vnd_assistant.llm import FakeLLM
from vnd_assistant.pipeline import Assistant, ingest
from vnd_assistant.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CATALOG = ROOT / "data" / "sample" / "catalog.csv"
SAMPLE_GOLDEN = ROOT / "data" / "golden" / "sample.jsonl"


@pytest.fixture(scope="session")
def sample_store() -> MemoryStore:
    store = MemoryStore()
    ingest(store, HashEmbeddings(), SAMPLE_CATALOG)
    return store


@pytest.fixture()
def assistant(sample_store) -> Assistant:
    return Assistant(
        Settings(_env_file=None), sample_store, HashEmbeddings(), FakeLLM(), NoRouter(), NoRewriter()
    )
