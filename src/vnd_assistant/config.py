from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Все настройки берутся из переменных окружения или .env.

    Каждый механизм (роутер, переписывание вопроса и т.д.) включается отдельным флагом,
    чтобы его вклад можно было замерить на корзине относительно baseline.
    """

    model_config = SettingsConfigDict(env_file=".env", env_prefix="VND_", extra="ignore")

    # sqlite — один файл, ничего не нужно устанавливать (по умолчанию);
    # postgres — когда появится сервер (например, VM в cloud.ru)
    store: Literal["sqlite", "postgres"] = "sqlite"
    sqlite_path: str = "var/vnd.sqlite3"
    database_url: str = "postgresql://vnd:vnd@localhost:5432/vnd"

    embeddings: Literal["hash", "gigachat", "sentence-transformers"] = "hash"
    embeddings_model: str = "intfloat/multilingual-e5-small"

    llm: Literal["fake", "gigachat", "openai"] = "fake"
    llm_model: str = "GigaChat-2-Max"
    llm_temperature: float = 0.0
    openai_base_url: str | None = None

    # GigaChat: два способа авторизации.
    # 1) Ключ авторизации (Basic) — VND_GIGACHAT_CREDENTIALS.
    # 2) Клиентский сертификат (mTLS), как во внутренних проектах Сбера:
    #    VND_GIGACHAT_CERT_FILE + VND_GIGACHAT_KEY_FILE (+ CA_BUNDLE) и VND_GIGACHAT_BASE_URL.
    gigachat_base_url: str | None = None  # None — адрес по умолчанию из SDK gigachat
    gigachat_credentials: str | None = None
    gigachat_scope: str = "GIGACHAT_API_CORP"
    gigachat_cert_file: str | None = None  # клиентский сертификат (PEM), например certs/published_pem.txt
    gigachat_key_file: str | None = None  # приватный ключ к нему, например certs/<...>-CLIENT.key
    gigachat_key_file_password: str | None = None
    gigachat_ca_bundle: str | None = None  # цепочка УЦ для проверки сервера, например certs/chain_pem.txt
    gigachat_verify_ssl: bool = False  # проверять сертификат сервера, даже если CA_BUNDLE не задан
    gigachat_embeddings_model: str = "Embeddings"

    top_k: int = 8
    dense_k: int = 30
    sparse_k: int = 30
    rrf_k: int = 60

    # Длинные пункты и таблицы терминов режутся на перекрывающиеся части (0 — отключить)
    max_clause_chars: int = 1200
    clause_overlap: int = 150

    router: Literal["none"] = "none"
    rewriter: Literal["none"] = "none"


def get_settings() -> Settings:
    return Settings()
