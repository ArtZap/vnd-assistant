from vnd_assistant.config import Settings
from vnd_assistant.store.base import Hit, Store, index_text
from vnd_assistant.store.sqlite import SqliteStore

__all__ = ["Hit", "Store", "SqliteStore", "index_text", "make_store"]


def make_store(settings: Settings) -> Store:
    if settings.store == "postgres":
        from vnd_assistant.store.postgres import PostgresStore

        return PostgresStore(settings.database_url)
    return SqliteStore(settings.sqlite_path)
