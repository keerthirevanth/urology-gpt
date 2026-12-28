"""Build the search database from the downloaded papers and the documents folder.

    python -m urogpt.ingest
"""
import hashlib
import json
import os
import re
import sqlite3
import time

import numpy as np

from .config import (CHUNK_OVERLAP_SENTENCES, CHUNK_WORDS, DB_FILE, EMBED_MODEL,
                     MODEL_CACHE, PAPERS_FILE, ROLES, XML_DIR)
from .documents import load as load_documents
from .jats import parse_paper

SCHEMA = """
CREATE TABLE docs (
    id TEXT PRIMARY KEY, title TEXT, authors TEXT, journal TEXT, year INTEGER,
    doi TEXT, license TEXT, topic TEXT, url TEXT, review_status TEXT, file TEXT
);
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY, doc_id TEXT REFERENCES docs(id), heading TEXT, kind TEXT,
    sentences TEXT, hash TEXT, embedding BLOB
);
CREATE TABLE chunk_roles (chunk_id INTEGER, role TEXT, PRIMARY KEY (role, chunk_id));
CREATE VIRTUAL TABLE chunks_fts USING fts5(title, heading, body, tokenize='porter unicode61');
"""

# Split after . ! ? before a capital, digit or bracket, but not after common abbreviations.
_SPLIT = re.compile(
    r"(?<!\bvs\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bal\.)(?<!\bFig\.)(?<!\bDr\.)(?<!\bNo\.)(?<!\bapprox\.)"
    r"(?<=[.!?])\s+(?=[A-Z0-9(\[])")


def sentences(text: str) -> list[str]:
    out = []
    for s in _SPLIT.split(text):
        words = s.split()
        # Long table rows have no full stops: cut them so no chunk is oversized.
        for i in range(0, len(words), CHUNK_WORDS):
            out.append(" ".join(words[i:i + CHUNK_WORDS]))
    return [s for s in out if s]


def chunk(sents: list[str]) -> list[list[str]]:
    chunks, cur, n = [], [], 0
    for s in sents:
        w = len(s.split())
        if cur and n + w > CHUNK_WORDS:
            chunks.append(cur)
            keep = cur[-CHUNK_OVERLAP_SENTENCES:]
            if sum(len(k.split()) for k in keep) > CHUNK_WORDS // 4:
                keep = []
            cur, n = list(keep), sum(len(k.split()) for k in keep)
        cur.append(s)
        n += w
    if cur:
        chunks.append(cur)
    return chunks


def old_embeddings() -> dict[str, bytes]:
    """Reuse vectors for unchanged text, so adding one paper does not re-embed the rest."""
    if not DB_FILE.exists():
        return {}
    con = sqlite3.connect(DB_FILE)
    try:
        return dict(con.execute("SELECT hash, embedding FROM chunks"))
    except sqlite3.OperationalError:
        return {}
    finally:
        con.close()


def build() -> None:
    from fastembed import TextEmbedding

    t0 = time.time()
    cache = old_embeddings()
    tmp = DB_FILE.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)

    rows, missing, items = [], [], []
    for entry in json.loads(PAPERS_FILE.read_text(encoding="utf-8")):
        path = XML_DIR / f"{entry['pmcid']}.xml"
        if not path.exists():
            missing.append(entry["pmcid"])
            continue
        if not set(entry["audience"]) <= set(ROLES):
            raise ValueError(f"{entry['pmcid']}: unknown audience {entry['audience']}")
        p = parse_paper(path.read_bytes())
        if not p["license_ok"]:
            raise ValueError(f"{entry['pmcid']}: licence {p['license']} is not reusable")
        items.append(({**entry, "id": entry["pmcid"]}, {
            **p, "url": f"https://pmc.ncbi.nlm.nih.gov/articles/{entry['pmcid']}/",
            "review_status": "stand-in, not medically reviewed"}))
    company, messages = load_documents()
    for entry, p in items + company:
        con.execute("INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            entry["id"], p["title"], json.dumps(p["authors"]), p["journal"], p["year"], p["doi"],
            p["license"], entry["topic"], p["url"], p["review_status"], entry.get("file")))
        for sec in p["sections"]:
            for sents in chunk(sentences(sec["text"])):
                body = " ".join(sents)
                if len(body.split()) < (12 if not entry.get("file") else 4):
                    continue
                embed_text = f"{p['title']} | {sec['heading']}\n{body}"
                h = hashlib.sha256(f"{EMBED_MODEL}\n{embed_text}".encode()).hexdigest()
                rows.append((entry, p["title"], sec, sents, body, embed_text, h))

    todo = {r[6]: r[5] for r in rows if r[6] not in cache}
    if todo:
        model = TextEmbedding(EMBED_MODEL, cache_dir=str(MODEL_CACHE), threads=max(1, (os.cpu_count() or 2) // 2))
        # Similar lengths together means less padding, which is much faster on CPU.
        order = sorted(todo, key=lambda h: len(todo[h]))
        for h, v in zip(order, model.embed([todo[h] for h in order], batch_size=16)):
            cache[h] = np.asarray(v, dtype=np.float32).tobytes()

    for i, (entry, title, sec, sents, body, _, h) in enumerate(rows, 1):
        con.execute("INSERT INTO chunks VALUES (?,?,?,?,?,?,?)", (
            i, entry["id"], sec["heading"], sec["kind"], json.dumps(sents), h, cache[h]))
        con.executemany("INSERT INTO chunk_roles VALUES (?,?)", [(i, r) for r in entry["audience"]])
        con.execute("INSERT INTO chunks_fts(rowid, title, heading, body) VALUES (?,?,?,?)",
                    (i, title, sec["heading"], body))
    con.commit()
    docs = con.execute("SELECT count(*) FROM docs").fetchone()[0]
    con.close()
    tmp.replace(DB_FILE)
    print(f"{docs - len(company)} papers and {len(company)} company documents, {len(rows)} passages ({len(todo)} newly embedded) in {time.time() - t0:.0f}s")
    for m in messages:
        print("NOTE", m)
    if missing:
        print("Not downloaded:", ", ".join(missing))


if __name__ == "__main__":
    build()
