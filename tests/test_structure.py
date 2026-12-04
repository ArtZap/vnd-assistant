from vnd_assistant.parsing.structure import Line, build_clauses, is_plausible_next, split_long_clauses


def numbers(text: str) -> list[str]:
    return [c.number for c in build_clauses("d", [Line(t) for t in text.splitlines()])]


def test_plausible_transitions():
    assert is_plausible_next([3, 2], [3, 2, 1])
    assert is_plausible_next([3, 2], [3, 3])
    assert is_plausible_next([3, 2, 4], [4])
    assert is_plausible_next([1, 3], [2, 1])
    assert not is_plausible_next([3, 4], [1])
    assert not is_plausible_next([3, 4], [3, 2])
    assert not is_plausible_next([2], [9])


def test_inner_enumeration_stays_inside_clause():
    text = "1. Общие\n1.1. Перечень:\n1. первое;\n2. второе.\n1.2. Дальше."
    assert numbers(text) == ["1", "1.1", "1.2"]


def test_chapters_without_numbered_heading():
    text = "Глава 1. Общие\n1.1. А.\n1.2. Б.\nГлава 2. Другое\n2.1. В."
    clauses = build_clauses("d", [Line(t) for t in text.splitlines()])
    assert [c.number for c in clauses] == ["1.1", "1.2", "2.1"]
    assert clauses[-1].path == ["Глава 2. Другое"]


def test_wrapped_lines_are_joined_and_lists_kept():
    text = "1.1. Начало пред-\nложения продолжается\nздесь:\nа) раз;\nб) два."
    (clause,) = build_clauses("d", [Line(t) for t in text.splitlines()])
    assert clause.text == "Начало предложения продолжается здесь:\nа) раз;\nб) два."


def test_appendix_gets_own_namespace():
    text = "1. А.\n2. Б.\nПриложение 1\nСписок\n1. Первый.\n2. Второй."
    assert numbers(text) == ["1", "2", "прил.1", "прил.1/1", "прил.1/2"]


def test_number_without_dot_is_not_a_clause():
    text = "1.1. Сумма составляет\n5 000 рублей."
    assert numbers(text) == ["1.1"]


def test_parent_and_path():
    text = "3. Просрочка\n3.2. Порядок\n3.2.1. Деталь."
    clauses = build_clauses("d", [Line(t) for t in text.splitlines()])
    leaf = clauses[-1]
    assert leaf.parent_number == "3.2"
    assert leaf.path == ["Просрочка", "Порядок"]
    assert leaf.clause_id == "d#3.2.1"


def test_russian_stemmer():
    from vnd_assistant.store.index import stem

    assert stem("залоговый") == stem("залоговая") == stem("залогового")
    assert stem("просрочка") == stem("просрочке")
    assert stem("лимиты") == stem("лимит")


def test_split_long_table_preserves_header():
    rows = ["Термин | Определение"] + [
        f"Термин {i} | Подробное определение термина номер {i} в методике банка." for i in range(1, 25)
    ]
    clauses = build_clauses("d", [Line("1. Термины")] + [Line(r) for r in rows])
    assert len(clauses) == 1
    assert "\n" in clauses[0].text  # строки таблицы не склеены в одну кашу

    chunks = split_long_clauses(clauses, max_chars=400, overlap=80)
    assert len(chunks) > 2
    assert chunks[0].number == "1~ч1"
    assert chunks[1].number == "1~ч2"
    assert all("Термин | Определение" in c.text for c in chunks)
    assert any("Термин 24" in c.text for c in chunks)
    assert split_long_clauses(clauses, max_chars=0) == clauses


def test_split_long_paragraph_with_overlap():
    long_text = "1.1. " + " ".join(f"Предложение номер {i} описывает правило анализа." for i in range(40))
    clauses = build_clauses("d", [Line(long_text)])
    chunks = split_long_clauses(clauses, max_chars=300, overlap=60)
    assert len(chunks) >= 5
    assert all(len(c.text) <= 320 for c in chunks)
    assert any("номер 39" in c.text for c in chunks)
