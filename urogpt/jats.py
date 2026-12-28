"""Turn a JATS XML paper into metadata plus a flat list of titled sections."""
import re

from defusedxml import ElementTree as ET

XLINK = "{http://www.w3.org/1999/xlink}href"
# Boilerplate that should never be retrieved as evidence.
SKIP_TITLES = re.compile(
    r"^(\W|\d)*(references|acknowledge?ments?|funding|conflicts? of interest|competing interests?|"
    r"author contributions?|abbreviations|data availability.*|supplementary.*|search strategy|"
    r"ethic.*|consent.*|disclosures?|publisher.s note)\b", re.I)
SKIP_TAGS = {"xref", "table-wrap", "fig", "disp-formula", "inline-formula", "tex-math",
             "supplementary-material", "boxed-text", "fn", "label"}


def _text(el, skip=frozenset()) -> str:
    out = [el.text or ""]
    for child in el:
        if child.tag not in skip:
            out.append(_text(child, skip))
        out.append(child.tail or "")
    return "".join(out)


def clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[\[(][\s,;–\-]*[\])]", "", s)  # brackets left empty by removed references
    return re.sub(r"\s+([.,;:)])", r"\1", s).strip()


def _table_text(tw) -> str:
    """Tables hold much of the drug and dose detail, so keep them as 'header: value' rows."""
    caption = clean(" ".join(_text(c, {"xref"}) for c in tw.findall("caption")))
    text = " ".join(filter(None, (rows_to_text(_grid(t)) for t in tw.iter("table"))))
    return f"{caption} {text}" if text else ""


def _grid(table) -> list[list[str]]:
    """Table rows with merged cells repeated in every row and column they cover.

    Without this, a second approval date under a merged drug name loses the drug it belongs to.
    """
    span = lambda c, k: min(int(c.get(k)), 100) if (c.get(k) or "").isdigit() and int(c.get(k)) > 0 else 1
    rows, held, head = [], {}, 0  # held: column -> [rows still covered, text]
    header_rows = {id(tr) for h in table.iter("thead") for tr in h.iter("tr")}
    for tr in table.iter("tr"):
        row, cells = {}, [c for c in tr if c.tag in ("td", "th")]
        for col in [c for c in held]:
            row[col] = held[col][1]
            held[col][0] -= 1
            if not held[col][0]:
                del held[col]
        col = 0
        for c in cells:
            while col in row:
                col += 1
            text, down = clean(_text(c, {"xref"})), span(c, "rowspan")
            for _ in range(span(c, "colspan")):
                row[col] = text
                if down > 1:
                    held[col] = [down - 1, text]
                col += 1
        rows.append([row.get(i, "") for i in range(max(row, default=-1) + 1)])
        head += id(tr) in header_rows
    if head > 1:  # several header rows become one: "Dry mouth, %" above "Mirabegron"
        width = max(map(len, rows[:head]))
        top = [" ".join(dict.fromkeys(r[i] for r in rows[:head] if i < len(r) and r[i])) for i in range(width)]
        rows[:head] = [top]
    return rows


def rows_to_text(rows: list[list[str]]) -> str:
    """The first row is the header. Each later row becomes 'header: value; header: value.'"""
    lines, header = [], []
    for cells in rows:
        if not any(cells):
            continue
        if not header:
            header = cells
            continue
        filled = {c for c in cells if c}
        if len(filled) == 1 and len(cells) > 1 and all(cells):  # a group title across the whole table
            lines.append(cells[0] + ".")
        elif len(cells) == len(header):
            lines.append("; ".join(f"{h}: {c}" if h else c for h, c in zip(header, cells) if c) + ".")
        else:
            lines.append("; ".join(c for c in cells if c) + ".")
    return " ".join(lines)


def _walk(sec, trail, out):
    title_el = sec.find("title")
    title = clean(_text(title_el, {"xref"})) if title_el is not None else ""
    if title and SKIP_TITLES.match(title):
        return
    trail = trail + [title] if title else trail
    heading = " > ".join(trail) or "Body"
    paras = []

    def collect(el):
        for child in el:
            if child.tag == "p":
                t = clean(_text(child, SKIP_TAGS))
                if t:
                    paras.append(t)
                for tw in child.iter("table-wrap"):
                    tables.append(tw)
            elif child.tag == "table-wrap":
                tables.append(child)
            elif child.tag in ("list", "list-item", "disp-quote", "boxed-text", "table-wrap-group"):
                collect(child)

    tables = []
    collect(sec)
    if paras:
        out.append({"heading": heading, "text": " ".join(paras), "kind": "text"})
    for tw in tables:
        t = _table_text(tw)
        if t:
            out.append({"heading": f"{heading} (table)", "text": t, "kind": "table"})
    for sub in sec.findall("sec"):
        _walk(sub, trail, out)


def read_license(text: str) -> tuple[str, bool]:
    """Return (licence name, reusable commercially?). Anything unclear is refused."""
    text = text.lower()
    cc = re.search(r"creativecommons\.org/(licenses|publicdomain)/([a-z\-]+)/([\d.]+)", text)
    if cc:
        return f"CC {cc.group(2).upper()} {cc.group(3)}", cc.group(2) in ("by", "zero")
    # Some publishers name the licence in words, with no link.
    restricted = re.search(r"non-?\s?commercial|no-?\s?deriv|share-?\s?alike|by-n[cd]|by-sa", text)
    named = re.search(r"creative commons attribution licen[sc]e|\bcc[- ]by\b", text)
    if named and not restricted:
        return "CC BY", True
    return "unknown", False


def parse_paper(xml: bytes) -> dict:
    root = ET.fromstring(xml)
    art = root if root.tag == "article" else root.find(".//article")
    meta = art.find("front/article-meta")

    lic = ""
    for el in meta.iter("license"):
        # The licence URL may sit on the element, in a link, or in the text.
        lic += " ".join([el.get(XLINK, ""), _text(el)] + [c.get(XLINK, "") for c in el.iter()])
    low = clean(lic).lower()
    license_code, license_ok = read_license(low)

    ids = {e.get("pub-id-type"): clean(_text(e)) for e in meta.findall("article-id")}
    years = [int(y.text) for y in meta.findall("pub-date/year") if y.text and y.text.strip().isdigit()]
    authors = [clean(_text(n)) for n in meta.findall("contrib-group/contrib/name/surname")]
    journal = art.find("front/journal-meta//journal-title")

    sections = []
    for ab in meta.findall("abstract"):
        if ab.get("abstract-type") in (None, "summary"):
            t = clean(" ".join(_text(p, SKIP_TAGS) for p in ab.iter("p")))
            if t:
                sections.append({"heading": "Abstract", "text": t, "kind": "text"})
    body = art.find("body")
    if body is not None:
        _walk(body, [], sections)

    return {
        "title": clean(_text(meta.find("title-group/article-title"), {"xref"})),
        "authors": authors,
        "journal": clean(_text(journal)) if journal is not None else "",
        "year": min(years) if years else None,
        "doi": ids.get("doi"),
        "license": license_code,
        "license_ok": license_ok,
        "sections": sections,
    }
