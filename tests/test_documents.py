import json

import pytest

from tests.make_samples import make
from urogpt import documents as D


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    f = tmp_path_factory.mktemp("docs")
    make(f)
    return f


def text(sections, kind="text"):
    return " ".join(s["text"] for s in sections if s["kind"] == kind)


def test_pdf(folder):
    s, warnings = D.read_pdf(folder / "Samplolol_monograph.pdf")
    t = text(s)
    assert warnings == []
    assert "Take it after breakfast. Do not crush the tablet." in t
    assert "CONFIDENTIAL" not in t and "of 3" not in t  # header and footer removed
    assert "Strength: 8 mg; Pack size: 15 tablets; Shelf life: 18 months." in text(s, "table")
    two = next(x["text"] for x in s if x["heading"].startswith("Page 2"))
    assert "washout period is 11 days" in t
    assert "Left column sentence 7 describes the mechanism of samplolol. Left column sentence 8" in two  # not interleaved
    assert "below 25 degrees" in next(x["text"] for x in s if x["heading"] == f"Page {max(int(y['heading'].split()[1]) for y in s)}")


def test_word(folder):
    s, _ = D.read_docx(folder / "Stent guide.docx")
    assert [x["heading"] for x in s] == ["Stent guide > Sizes", "Stent guide > Sizes (table)",
                                         "Stent guide > Insertion > Before the procedure"]
    assert s[0]["text"].endswith("software testing. Available in 6 Fr.")
    assert "Code: ST-101; Length: 26 cm; Coating: hydrophilic." in s[1]["text"]


def test_folder_reports_every_problem_and_keeps_details(folder):
    docs, notes = D.load(folder)
    assert [e["file"] for e, _ in docs] == ["Samplolol_monograph.pdf", "Stent guide.docx"]
    notes = " | ".join(notes)
    for part in ("scan.pdf: not added, no text", "locked.pdf: not added, the file is password",
                 "broken.pdf: not added, the file is damaged", "old.doc: not added, save it as .docx"):
        assert part in notes
    m = folder / D.MANIFEST
    entries = json.loads(m.read_text(encoding="utf-8"))
    stent = next(e for e in entries if e["file"] == "Stent guide.docx")
    stent |= {"title": "Guide A", "audience": ["mr_bd", "patient"]}
    m.write_text(json.dumps(entries), encoding="utf-8")
    docs, notes = D.load(folder)
    assert len(docs) == 1 and "needs approved_by" in " ".join(notes)  # patients: approval required
    entries = json.loads(m.read_text(encoding="utf-8"))
    stent = next(e for e in entries if e["file"] == "Stent guide.docx")
    assert stent["title"] == "Guide A"
    stent |= {"approved_by": "Dr X", "approved_on": "2026-12-28"}
    m.write_text(json.dumps(entries), encoding="utf-8")
    docs, _ = D.load(folder)
    assert docs[1][1]["review_status"] == "approved by Dr X on 2026-12-28"


def test_split_words_are_rejoined():
    assert D._join_lines(["The hydro-", "philic coat", "- first item", "2) second"]) == \
        "The hydrophilic coat. first item. second."
    assert D._join_lines(["a first-", "line drug"], frozenset({"first-line"})) == "a first-line drug."


def test_merged_cells_keep_their_drug_name(tmp_path):
    """A second approval date must never be read as belonging to the next drug."""
    from xml.etree import ElementTree as ET
    from docx import Document
    from reportlab.platypus import SimpleDocTemplate, Table
    from urogpt.documents import read_docx, read_pdf
    from urogpt.jats import _table_text
    want = "Drug: Alpha; Approved: 17 Sep 2019; Use: mCSPC."
    xml = """<table-wrap><table><thead><tr><th>Drug</th><th>Approved</th><th>Use</th></tr></thead><tbody>
      <tr><td colspan="3">New drugs</td></tr>
      <tr><td rowspan="2">Alpha</td><td>14 Feb 2018</td><td>nmCRPC</td></tr>
      <tr><td>17 Sep 2019</td><td>mCSPC</td></tr>
      <tr><td>Beta</td><td>30 Jul 2019</td><td>nmCRPC</td></tr></tbody></table></table-wrap>"""
    text = _table_text(ET.fromstring(xml))
    assert want in text and "New drugs. Drug: Alpha" in text and "Drug: Beta; Approved: 30 Jul 2019" in text

    rows = [["Drug", "Approved", "Use"], ["Alpha", "14 Feb 2018", "nmCRPC"], ["", "17 Sep 2019", "mCSPC"],
            ["Beta", "30 Jul 2019", "nmCRPC"]]
    grid = [("GRID", (0, 0), (-1, -1), 1, "black"), ("SPAN", (0, 1), (0, 2))]
    SimpleDocTemplate(str(tmp_path / "a.pdf")).build([Table(rows, style=grid)])
    d = Document()
    t = d.add_table(4, 3)
    for i, r in enumerate(rows):
        for j, c in enumerate(r):
            t.cell(i, j).text = c
    t.cell(1, 0).merge(t.cell(2, 0))
    d.save(tmp_path / "a.docx")
    for out in (read_pdf(tmp_path / "a.pdf"), read_docx(tmp_path / "a.docx")):
        assert want in str(out), out
