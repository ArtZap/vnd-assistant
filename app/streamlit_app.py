"""Чат риск-менеджера: вопрос → ответ со ссылками на пункты ВНД → уточнения → оценка."""

import streamlit as st

from vnd_assistant.config import get_settings
from vnd_assistant.models import Turn
from vnd_assistant.pipeline import Assistant

st.set_page_config(page_title="Ассистент по ВНД", page_icon="📘", layout="wide")


@st.cache_resource
def get_assistant() -> Assistant:
    return Assistant.from_settings(get_settings())


assistant = get_assistant()
can_log = hasattr(assistant.store, "create_dialog")

if "messages" not in st.session_state:
    st.session_state.messages = []
    st.session_state.dialog_id = assistant.store.create_dialog("streamlit") if can_log else None

with st.sidebar:
    st.subheader("Конфигурация")
    st.json(assistant.config(), expanded=False)
    st.caption(f"Документов в индексе: {len(assistant.store.list_documents())}")
    if st.button("Новый диалог"):
        st.session_state.clear()
        st.rerun()


def render_answer(msg: dict, idx: int) -> None:
    st.markdown(msg["content"])
    answer = msg.get("answer")
    if answer is None:
        return
    if answer.query != msg.get("question"):
        st.caption(f"Поисковый запрос: {answer.query}")
    if answer.uncited_statements:
        st.warning("Утверждения без ссылки на пункт:\n\n- " + "\n- ".join(answer.uncited_statements))
    cited = {c.marker for c in answer.citations}
    with st.expander(f"Источники ({len(cited)} процитировано из {len(answer.retrieved)} найденных)"):
        for i, r in enumerate(answer.retrieved, start=1):
            mark = "**→**" if i in cited else "   "
            st.markdown(f"{mark} **[{i}] {r.doc_title}, п. {r.clause.number}**")
            st.caption(r.clause.text)
    if can_log and msg.get("message_id"):
        c1, c2, _ = st.columns([1, 1, 10])
        if c1.button("👍", key=f"up{idx}"):
            assistant.store.add_feedback(msg["message_id"], 1)
            st.toast("Ответ отправлен в кандидаты Golden dataset")
        if c2.button("👎", key=f"down{idx}"):
            assistant.store.add_feedback(msg["message_id"], -1)
            st.toast("Спасибо, отметили")


for i, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        if msg["role"] == "assistant":
            render_answer(msg, i)
        else:
            st.markdown(msg["content"])

if question := st.chat_input("Вопрос по внутренним нормативным документам"):
    history = [Turn(m["role"], m["content"]) for m in st.session_state.messages]
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"), st.spinner("Ищу в документах…"):
        answer = assistant.answer(question, history)
        msg = {"role": "assistant", "content": answer.text, "answer": answer, "question": question}
        if can_log:
            dialog_id = st.session_state.dialog_id
            assistant.store.log_user_message(dialog_id, question)
            msg["message_id"] = assistant.store.log_answer(dialog_id, answer, assistant.config())
        st.session_state.messages.append(msg)
        render_answer(msg, len(st.session_state.messages) - 1)
