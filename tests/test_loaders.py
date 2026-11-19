import docx

from vnd_assistant.models import DocumentMeta
from vnd_assistant.parsing import parse_document


def _numbered(doc, text: str, level: int, num_id: str = "1"):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    p = doc.add_paragraph(text)
    ppr = p._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), str(level))
    nid = OxmlElement("w:numId")
    nid.set(qn("w:val"), num_id)
    num_pr.append(ilvl)
    num_pr.append(nid)
    ppr.append(num_pr)


def test_docx_autonumbering_and_tables(tmp_path):
    d = docx.Document()
    d.add_paragraph("ПОЛОЖЕНИЕ")
    _numbered(d, "Общие положения", 0)
    _numbered(d, "Положение определяет порядок.", 1)
    _numbered(d, "Применяется всеми.", 1)
    _numbered(d, "Лимиты", 0)
    _numbered(d, "Лимиты указаны в таблице:", 1)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Рейтинг", "Лимит"
    t.cell(1, 0).text, t.cell(1, 1).text = "1–3", "20%"
    path = tmp_path / "doc.docx"
    d.save(path)

    parsed = parse_document(path, DocumentMeta(doc_id="x", title="t"))
    nums = [c.number for c in parsed.clauses]
    assert nums == ["преамбула", "1", "1.1", "1.2", "2", "2.1"]
    assert "Рейтинг | Лимит" in parsed.clauses[-1].text
    assert "1–3 | 20%" in parsed.clauses[-1].text
