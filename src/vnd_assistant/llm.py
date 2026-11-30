import re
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


def make_llm(settings: Settings) -> LLM:
    if settings.llm == "fake":
        return FakeLLM()
    if settings.llm == "gigachat":
        from langchain_gigachat import GigaChat

        chat = GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            model=settings.llm_model,
            temperature=settings.llm_temperature or None,
            verify_ssl_certs=settings.gigachat_verify_ssl or bool(settings.gigachat_ca_bundle),
            ca_bundle_file=settings.gigachat_ca_bundle,
        )
        return LangChainLLM(chat, f"gigachat:{settings.llm_model}")
    from langchain_openai import ChatOpenAI

    chat = ChatOpenAI(
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        base_url=settings.openai_base_url,
    )
    return LangChainLLM(chat, f"openai:{settings.llm_model}")
