from vnd_assistant.parsing.structure import Line, build_clauses, is_plausible_next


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
