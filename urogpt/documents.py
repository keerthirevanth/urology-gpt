"""Read PDF and Word files from the documents folder.

Each reader returns the same sections as jats.parse_paper: heading, text and kind.
Anything that could not be read is reported, never skipped silently.
"""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .config import DOCS_DIR, ROLES
from .jats import clean, rows_to_text

MANIFEST = "documents.json"
_BULLET = re.compile(r"^\s*(?:[\u2022\u25aa\u25cf\u25e6\u2023\uf0b7\uf0a7*]|[-\u2013](?=\s)|\d{1,2}[.)](?=\s))\s*")
MIN_PAGE_CHARS = 40


class CannotRead(Exception):
    """The message is shown to the user."""


def _end(s: str) -> str:
    """Close bullets and short lines, so they become sentences that can be cited."""
    return s if not s or s[-1] in ".!?:;" else s + "."


def _join_lines(lines: list[str], hyphenated: frozenset = frozenset()) -> str:
    """Rebuild sentences from the visual lines of a PDF page."""
    items, cur = [], ""
    for line in lines:
        line = line.strip()
        if not line or _BULLET.match(line):
            if cur:
                items.append(cur)
            cur = _BULLET.sub("", line)
        elif re.search(r"[A-Za-z]{2}-$", cur) and line[0].islower():
            # "hydro-/philic" is one split word, but "first-/line" keeps its hyphen. If the
            # document writes the word with a hyphen elsewhere, keep it.
            word = re.search(r"[\w-]+$", cur).group() + re.match(r"[\w-]*", line).group()
            cur = (cur if word.lower() in hyphenated else cur[:-1]) + line
        else:
            cur = f"{cur} {line}".strip()
    if cur:
        items.append(cur)
    return clean(" ".join(_end(i.strip()) for i in items if i.strip()))


def _merged(table) -> list[list[tuple[int, int]]]:
    """For each place in a PDF table, the (row, column) holding its text: a merged cell covers several."""
    rows = [r.cells for r in table.rows]
    where = {(i, j): c for i, r in enumerate(rows) for j, c in enumerate(r) if c}
    left = {j: c[0] for (_, j), c in where.items()}
    top = {i: c[1] for (i, _), c in where.items()}

    def owner(i, j):
        if (i, j) in where or i not in top or j not in left:
            return i, j
        x, y = left[j] + 1, top[i] + 1
        return next((k for k, c in where.items() if c[0] <= x < c[2] and c[1] <= y < c[3]), (i, j))
    return [[owner(i, j) for j in range(len(r))] for i, r in enumerate(rows)]


def read_pdf(path: Path) -> tuple[list[dict], list[str]]:
    import pdfplumber
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as e:
        reason = "is password-protected" if "password" in str(e).lower() else "is damaged or not a real PDF"
        raise CannotRead(f"the file {reason}") from e
    try:
        pages = []
        for page in pdf:
            # pdfium marks a hyphen at a line end with U+FFFE or U+0002
            text = page.get_textpage().get_text_bounded().replace("\ufffe", "-\n").replace("\x02", "-\n")
            pages.append([ln.strip() for ln in text.replace("\r", "").split("\n")])
    finally:
        pdf.close()

    tables = {}
    with pdfplumber.open(path) as doc:
        for n, page in enumerate(doc.pages, 1):
            found = [([[clean(c or "") for c in row] for row in t.extract()], _merged(t)) for t in page.find_tables()]
            tables[n] = [(t, m) for t, m in found if len(t) > 1 and max(len(r) for r in t) > 1]

    # Headers and footers: the same line (ignoring page numbers) at the edge of most pages.
    key = lambda s: re.sub(r"\d+", "#", s)
    edges = Counter(k for p in pages for k in {key(s) for s in p[:3] + p[-3:] if s})
    repeated = {k for k, n in edges.items() if len(pages) >= 3 and n > len(pages) / 2}

    hyphenated = frozenset(w.lower() for p in pages for s in p for w in re.findall(r"\w+(?:-\w+)+", s))
    sections, empty = [], []
    for n, lines in enumerate(pages, 1):
        # Table lines are read as tables below. Here they only mark where a paragraph ends.
        in_table = {re.sub(r"\W", "", x) for t, _ in tables[n] for row in t for x in [*row, "".join(row)]} - {""}
        body = ["" if re.sub(r"\W", "", s) in in_table else s for i, s in enumerate(lines)
                if not (key(s) in repeated and (i < 3 or i >= len(lines) - 3))]
        text = _join_lines(body, hyphenated)
        rows = [rows_to_text([[t[a][b] for a, b in row] for row in m]) for t, m in tables[n]]
        if len(text) + sum(map(len, rows)) < MIN_PAGE_CHARS:
            empty.append(n)
            continue
        if text:
            sections.append({"heading": f"Page {n}", "text": text, "kind": "text"})
        sections += [{"heading": f"Page {n} (table)", "text": t, "kind": "table"} for t in rows if t]
    if not sections:
        raise CannotRead("no text found. It looks like a scan: save it as a searchable PDF (OCR) first")
    warnings = [f"no text on page(s) {', '.join(map(str, empty))}: probably pictures or scans"] if empty else []
    return sections, warnings


def read_docx(path: Path) -> tuple[list[dict], list[str]]:
    import docx
    from docx.table import Table

    try:
        d = docx.Document(str(path))
    except Exception as e:
        raise CannotRead("the file is damaged, password-protected or not a real Word file") from e
    sections, trail, paras = [], [], []

    def heading():
        return " > ".join(t for _, t in trail) or "Body"

    def flush():
        if paras:
            sections.append({"heading": heading(), "text": " ".join(paras), "kind": "text"})
            paras.clear()

    for block in d.iter_inner_content():
        if isinstance(block, Table):
            flush()
            rows = []
            for row in block.rows:
                cells, seen = [], set()
                for c in row.cells:  # merged cells are listed once per column
                    cells.append("" if id(c._tc) in seen else clean(c.text))
                    seen.add(id(c._tc))
                rows.append(cells)
            text = rows_to_text(rows)
            if text:
                sections.append({"heading": f"{heading()} (table)", "text": text, "kind": "table"})
            continue
        text = clean(block.text)
        if not text:
            continue
        style = (block.style.name if block.style is not None else "") or ""
        level = re.match(r"Heading (\d)", style)
        if level or style == "Title":
            flush()
            n = int(level.group(1)) if level else 0
            while trail and trail[-1][0] >= n:
                trail.pop()
            trail.append((n, text))
        else:
            paras.append(_end(_BULLET.sub("", text)))
    flush()
    if not sections:
        raise CannotRead("no text found")
    boxes = d.element.body.xpath(".//w:txbxContent")
    return sections, ["text inside text boxes was not read"] if boxes else []


READERS = {".pdf": read_pdf, ".docx": read_docx}


def doc_id(name: str) -> str:
    return "DOC-" + hashlib.sha256(name.encode()).hexdigest()[:10]


def update_manifest(folder: Path = DOCS_DIR) -> tuple[list[dict], list[str]]:
    """List the files in the folder, keeping details that people have already filled in."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MANIFEST
    known = {}
    if path.exists():
        try:
            known = {e["file"]: e for e in json.loads(path.read_text(encoding="utf-8-sig"))}
        except (ValueError, KeyError, TypeError) as e:
            raise SystemExit(f"{path} has a typing mistake: {e}. Fix it, then run this again.")
    entries, problems = [], []
    for f in sorted(folder.rglob("*")):
        if not f.is_file() or f.name == MANIFEST or f.name.startswith(("~$", ".")):
            continue
        name = f.relative_to(folder).as_posix()
        if f.suffix.lower() not in READERS:
            hint = "save it as .docx" if f.suffix.lower() == ".doc" else "only PDF and .docx are supported"
            problems.append(f"{name}: not added, {hint}")
            continue
        e = {"file": name, "title": f.stem.replace("_", " ").strip(), "topic": "company", "audience": ["mr_bd"],
             "year": None, "approved_by": "", "approved_on": ""} | known.get(name, {})
        if not e["audience"] or not set(e["audience"]) <= set(ROLES):
            problems.append(f"{name}: not added, audience must be from {', '.join(ROLES)}")
        elif "patient" in e["audience"] and not (e["approved_by"] and e["approved_on"]):
            problems.append(f"{name}: not added, patient material needs approved_by and approved_on")
        else:
            entries.append(e)
            known.pop(name, None)
            continue
        known[name] = e
    # Rejected and removed files stay listed, so typed details are not lost.
    out = sorted(entries + list(known.values()), key=lambda e: e["file"])
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return entries, problems


def load(folder: Path = DOCS_DIR) -> tuple[list[tuple[dict, dict]], list[str]]:
    """Return [(entry, parsed document)] and a list of messages for the user."""
    entries, messages = update_manifest(folder)
    out = []
    for e in entries:
        path = folder / e["file"]
        try:
            sections, warnings = READERS[path.suffix.lower()](path)
        except CannotRead as err:
            messages.append(f"{e['file']}: not added, {err}")
            continue
        except Exception as err:  # one bad file must not stop the others
            messages.append(f"{e['file']}: not added, unexpected problem ({type(err).__name__})")
            continue
        messages += [f"{e['file']}: added, but {w}" for w in warnings]
        approved = e["approved_by"] and e["approved_on"]
        i = doc_id(e["file"])
        out.append(({**e, "id": i}, {
            "title": e["title"], "authors": [], "journal": "Company document", "year": e["year"], "doi": None,
            "license": "", "sections": sections, "url": f"/documents/{i}",
            "review_status": f"approved by {e['approved_by']} on {e['approved_on']}" if approved
            else "not medically reviewed"}))
    return out, messages
