"""Чат риск-менеджера на Gradio: вопрос → ответ со ссылками на пункты ВНД → уточнения → оценка.

Запуск из корня репозитория:  python app/gradio_app.py   →   http://127.0.0.1:7860
"""

import os

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")  # без обращений во внешнюю сеть
# За корпоративным прокси Gradio при старте не может достучаться до собственного localhost
# и падает с «When localhost is not accessible…». Исключаем локальные адреса из прокси.
_local = "localhost,127.0.0.1,0.0.0.0"
for _var in ("NO_PROXY", "no_proxy"):
    os.environ[_var] = ",".join(filter(None, [os.environ.get(_var, ""), _local]))

import gradio as gr  # noqa: E402

from vnd_assistant.config import get_settings  # noqa: E402
from vnd_assistant.models import Turn  # noqa: E402
from vnd_assistant.pipeline import Assistant  # noqa: E402

assistant = Assistant.from_settings(get_settings())
store = assistant.store

NO_SOURCES = "_Здесь появятся пункты документов, найденные для последнего ответа._"


def format_sources(answer) -> str:
    cited = {c.marker for c in answer.citations}
    parts = []
    if answer.query:
        parts.append(f"**Поисковый запрос:** {answer.query}\n")
    if answer.uncited_statements:
        items = "\n".join(f"- {s}" for s in answer.uncited_statements)
        parts.append(f"⚠️ **Утверждения без ссылки на пункт:**\n{items}\n")
    for i, r in enumerate(answer.retrieved, start=1):
        mark = "✅ " if i in cited else ""
        text = r.clause.text.replace("\n", "  \n")
        parts.append(f"{mark}**[{i}] {r.doc_title}, п. {r.clause.number}**  \n{text}\n")
    return "\n".join(parts) or NO_SOURCES


def message_text(content) -> str:
    """В Gradio 6 содержимое сообщения приходит списком частей [{"type": "text", "text": ...}]."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return str(content.get("text", ""))
    if isinstance(content, (list, tuple)):
        return " ".join(message_text(part) for part in content)
    return str(content or "")


def ask(question: str, chat: list, dialog_id: str | None):
    question = (question or "").strip()
    if not question:
        return "", chat, dialog_id, None, gr.update()
    chat = list(chat or [])
    history = [Turn(m["role"], message_text(m["content"])) for m in chat]
    answer = assistant.answer(question, history)

    if dialog_id is None:
        dialog_id = store.create_dialog("gradio")
    store.log_user_message(dialog_id, question)
    message_id = store.log_answer(dialog_id, answer, assistant.config())

    chat = chat + [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer.text},
    ]
    return "", chat, dialog_id, message_id, format_sources(answer)


def rate(value: int, message_id: int | None):
    if message_id is None:
        return "Сначала задайте вопрос."
    store.add_feedback(message_id, value)
    if value > 0:
        return "👍 Спасибо! Ответ добавлен в кандидаты для корзины вопросов."
    return "👎 Спасибо, отметили."


def reset():
    return [], None, None, NO_SOURCES, ""


def _chatbot() -> gr.Chatbot:
    kwargs = {"label": "Диалог", "height": 560}
    try:  # Gradio 4.x/5.x принимают type="messages"; в Gradio 6 это формат по умолчанию
        return gr.Chatbot(type="messages", **kwargs)
    except TypeError:
        return gr.Chatbot(**kwargs)


STUB_WARNING = (
    "> ⚠️ **Включены заглушки** (`VND_LLM=fake` / `VND_EMBEDDINGS=hash`): ответы собираются из первых "
    "предложений найденных пунктов, а не генерируются моделью. Подключите GigaChat в `.env` "
    "и проверьте командой `vnd doctor`."
)
is_stub = assistant.settings.llm == "fake" or assistant.settings.embeddings == "hash"

with gr.Blocks(title="Ассистент по ВНД") as demo:
    if is_stub:
        gr.Markdown(STUB_WARNING)
    gr.Markdown(
        f"## Ассистент по внутренним нормативным документам\n"
        f"Документов в индексе: **{len(store.list_documents())}** · "
        f"модель: `{assistant.llm.name}` · эмбеддинги: `{assistant.embeddings.name}`"
    )
    dialog_id = gr.State(None)
    last_message_id = gr.State(None)

    with gr.Row():
        with gr.Column(scale=3):
            chat = _chatbot()
            question = gr.Textbox(
                label="Вопрос", placeholder="Например: какой залоговый дисконт для оборудования?", lines=2
            )
            with gr.Row():
                send = gr.Button("Спросить", variant="primary")
                up = gr.Button("👍 Верно")
                down = gr.Button("👎 Неверно")
                new = gr.Button("Новый диалог")
            status = gr.Markdown("")
        with gr.Column(scale=2):
            gr.Markdown("### Источники")
            sources = gr.Markdown(NO_SOURCES)

    # SQLite-соединение общее, поэтому все обработчики выполняются по очереди
    queue = {"concurrency_limit": 1, "concurrency_id": "assistant"}
    outputs = [question, chat, dialog_id, last_message_id, sources]
    send.click(ask, [question, chat, dialog_id], outputs, **queue)
    question.submit(ask, [question, chat, dialog_id], outputs, **queue)
    up.click(lambda m: rate(1, m), [last_message_id], [status], **queue)
    down.click(lambda m: rate(-1, m), [last_message_id], [status], **queue)
    new.click(reset, None, [chat, dialog_id, last_message_id, sources, status])


if __name__ == "__main__":
    demo.queue().launch(
        server_name=os.environ.get("VND_HOST", "127.0.0.1"),
        server_port=int(os.environ.get("VND_PORT", "7860")),
        share=False,
    )
