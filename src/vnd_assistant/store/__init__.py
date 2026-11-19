from vnd_assistant.config import Settings
from vnd_assistant.store.base import Hit, Store, index_text
from vnd_assistant.store.memory import MemoryStore

__all__ = ["Hit", "Store", "MemoryStore", "index_text", "make_store"]


def make_store(settings: Settings) -> Store:
    if settings.store == "postgres":
        from vnd_assistant.store.postgres import PostgresStore

        return PostgresStore(settings.database_url)
    return MemoryStore(settings.memory_index_path)
