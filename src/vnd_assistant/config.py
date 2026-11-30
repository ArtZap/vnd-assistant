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

    gigachat_credentials: str | None = None
    gigachat_scope: str = "GIGACHAT_API_CORP"
    gigachat_verify_ssl: bool = False
    gigachat_ca_bundle: str | None = None  # путь к сертификату Минцифры (russian_trusted_root_ca.cer)

    top_k: int = 8
    dense_k: int = 30
    sparse_k: int = 30
    rrf_k: int = 60

    router: Literal["none"] = "none"
    rewriter: Literal["none"] = "none"


def get_settings() -> Settings:
    return Settings()
