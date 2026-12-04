import re
import ssl
from pathlib import Path
from typing import Protocol

from vnd_assistant.config import Settings
from vnd_assistant.models import Turn


class LLM(Protocol):
    name: str

    def complete(self, system: str, messages: list[Turn]) -> str: ...


class LangChainLLM:
    def __init__(self, chat, name: str):
        self._chat = chat
        self.name = name

    def complete(self, system: str, messages: list[Turn]) -> str:
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

        lc = [SystemMessage(content=system)]
        for m in messages:
            lc.append(HumanMessage(content=m.content) if m.role == "user" else AIMessage(content=m.content))
        return self._chat.invoke(lc).content


class FakeLLM:
    """Экстрактивная заглушка для тестов и CI: первое предложение из первых двух пунктов
    контекста со ссылками. Позволяет прогнать весь пайплайн и метрики без API."""

    name = "fake"
    _block = re.compile(r"^\[(\d+)\][^\n]*\n(.+?)(?=\n\n\[\d+\]|\Z)", re.S | re.M)

    def complete(self, system: str, messages: list[Turn]) -> str:
        prompt = messages[-1].content
        parts = []
        for marker, body in self._block.findall(prompt)[:2]:
            sentence = re.split(r"(?<=[.;:])\s", body.strip(), maxsplit=1)[0].rstrip(".;:")
            parts.append(f"{sentence} [{marker}].")
        return " ".join(parts) or "В найденных пунктах ответа нет."


def gigachat_ssl_context(settings: Settings) -> ssl.SSLContext | None:
    """SSL-контекст с клиентским сертификатом (mTLS) и цепочкой УЦ.

    Сертификат нельзя отдавать в SDK как cert_file: начиная с httpx 0.28 параметр cert
    молча игнорируется, если CA-цепочка задана путём к файлу, и сервер отвечает
    «certificate required». Готовый контекст работает с любой версией httpx.
    """
    cert, key, ca = settings.gigachat_cert_file, settings.gigachat_key_file, settings.gigachat_ca_bundle
    if not cert and not ca:
        return None
    if ca:
        ctx = ssl.create_default_context(cafile=ca)
    elif settings.gigachat_verify_ssl:
        ctx = ssl.create_default_context()
    else:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    if cert:
        ctx.load_cert_chain(cert, key, settings.gigachat_key_file_password)
    return ctx


def gigachat_kwargs(settings: Settings, supports_ssl_context: bool = True) -> dict:
    """Параметры подключения к GigaChat, общие для LLM и эмбеддингов.

    Если задан сертификат, SDK ходит по mTLS и без ключа авторизации (OAuth не нужен).
    """
    cert, key, ca = settings.gigachat_cert_file, settings.gigachat_key_file, settings.gigachat_ca_bundle
    if not settings.gigachat_credentials and not cert:
        raise ValueError(
            "GigaChat: не задан способ авторизации. Укажите VND_GIGACHAT_CREDENTIALS "
            "или VND_GIGACHAT_CERT_FILE + VND_GIGACHAT_KEY_FILE (см. .env.example)"
        )
    if cert and not key:
        raise ValueError("GigaChat: VND_GIGACHAT_CERT_FILE задан, а VND_GIGACHAT_KEY_FILE — нет")
    for name, path in [("CERT_FILE", cert), ("KEY_FILE", key), ("CA_BUNDLE", ca)]:
        if path and not Path(path).is_file():
            raise FileNotFoundError(f"GigaChat: файл VND_GIGACHAT_{name} не найден: {Path(path).resolve()}")

    kwargs: dict = {"scope": settings.gigachat_scope, "timeout": 120}
    if settings.gigachat_base_url:
        kwargs["base_url"] = settings.gigachat_base_url
    if settings.gigachat_credentials:
        kwargs["credentials"] = settings.gigachat_credentials

    ctx = gigachat_ssl_context(settings) if supports_ssl_context else None
    if ctx is not None:
        kwargs["ssl_context"] = ctx
        kwargs["verify_ssl_certs"] = ctx.verify_mode != ssl.CERT_NONE
    else:
        # старые langchain-gigachat без ssl_context: mTLS работает только с httpx<0.28
        kwargs["verify_ssl_certs"] = settings.gigachat_verify_ssl or bool(ca)
        optional = {
            "cert_file": cert,
            "key_file": key,
            "key_file_password": settings.gigachat_key_file_password,
            "ca_bundle_file": ca,
        }
        kwargs.update({k: v for k, v in optional.items() if v})
    return kwargs


def _supports_ssl_context(cls) -> bool:
    return "ssl_context" in getattr(cls, "model_fields", {})


def make_llm(settings: Settings) -> LLM:
    if settings.llm == "fake":
        return FakeLLM()
    if settings.llm == "gigachat":
        from langchain_gigachat import GigaChat

        chat = GigaChat(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            **gigachat_kwargs(settings, _supports_ssl_context(GigaChat)),
        )
        return LangChainLLM(chat, f"gigachat:{settings.llm_model}")
    from langchain_openai import ChatOpenAI

    chat = ChatOpenAI(
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        base_url=settings.openai_base_url,
    )
    return LangChainLLM(chat, f"openai:{settings.llm_model}")
