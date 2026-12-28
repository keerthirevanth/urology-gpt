"""Hybrid search: keyword + vector, merged, then reranked. Always filtered by role."""
import json
import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field

import numpy as np

from .config import (CANDIDATES, DB_FILE, EMBED_MODEL, MIN_RERANK_SCORE, MODEL_CACHE,
                     RERANK_MODEL, ROLES, TOP_K)

# Field shorthand -> the words papers use. Case-sensitive where the lower-case form is a real word.
ABBREVIATIONS = {
    "BPH": "benign prostatic hyperplasia", "BPE": "benign prostatic enlargement",
    "LUTS": "lower urinary tract symptoms", "UTI": "urinary tract infection",
    "UTIs": "urinary tract infections", "OAB": "overactive bladder", "ED": "erectile dysfunction",
    "SUI": "stress urinary incontinence", "NMIBC": "non-muscle-invasive bladder cancer",
    "MIBC": "muscle-invasive bladder cancer", "BCG": "bacillus Calmette-Guerin",
    "PCNL": "percutaneous nephrolithotomy", "RIRS": "retrograde intrarenal surgery",
    "URS": "ureteroscopy", "SWL": "shock wave lithotripsy", "ESWL": "shock wave lithotripsy",
    "DJ": "double-J ureteral", "TFL": "thulium fiber laser", "UAS": "ureteral access sheath",
    "PDE5": "phosphodiesterase type 5", "5-ARI": "5-alpha reductase inhibitor",
    "5ARI": "5-alpha reductase inhibitor", "ADT": "androgen deprivation therapy",
    "CRPC": "castration-resistant prostate cancer", "PCa": "prostate cancer",
    "TURP": "transurethral resection of the prostate", "PVR": "post-void residual",
    "POUR": "postoperative urinary retention", "PAE": "prostatic artery embolization",
    "PTNS": "percutaneous tibial nerve stimulation", "SNM": "sacral neuromodulation",
}
STOP = set("a an and are as at be by can do does for from how i in is it its me my of on or our should "
           "tell that the their these this to vs was what when where which who why will with you your "
           "about between give explain please used use".split())


@dataclass
class Passage:
    id: int
    doc_id: str
    title: str
    journal: str
    year: int | None
    license: str
    url: str
    heading: str
    kind: str
    sentences: list[str]
    authors: list[str] = field(default_factory=list)
    review_status: str = ""
    score: float = 0.0

    @property
    def text(self) -> str:
        return " ".join(self.sentences)

    @property
    def label(self) -> str:
        return f"{self.title}{f' ({self.year})' if self.year else ''} - {self.heading}"


def expand(question: str) -> str:
    """Add the long form after each abbreviation, keeping the user's own words."""
    extra = [full for abbr, full in ABBREVIATIONS.items()
             if re.search(rf"(?<![\w-]){re.escape(abbr)}(?![\w-])", question)
             and full.lower() not in question.lower()]
    return f"{question} ({'; '.join(extra)})" if extra else question


class Retriever:
    def __init__(self, db_file=DB_FILE):
        from fastembed import TextEmbedding
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        if not db_file.exists():
            raise FileNotFoundError(f"{db_file} not found. Run: python -m urogpt.ingest")
        self.con = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        # More threads are slower on laptop chips that mix fast and slow cores.
        threads = min(4, os.cpu_count() or 1)
        self.embedder = TextEmbedding(EMBED_MODEL, cache_dir=str(MODEL_CACHE), threads=threads)
        self.reranker = TextCrossEncoder(RERANK_MODEL, cache_dir=str(MODEL_CACHE), threads=threads)
        # One matrix per role: passages a role may not see are never loaded for it.
        self.vectors = {}
        for role in ROLES:
            rows = self.con.execute(
                "SELECT c.id, c.embedding FROM chunks c JOIN chunk_roles r ON r.chunk_id = c.id "
                "WHERE r.role = ? ORDER BY c.id", (role,)).fetchall()
            if rows:
                m = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
                m = m / np.linalg.norm(m, axis=1, keepdims=True)
                self.vectors[role] = (np.array([r["id"] for r in rows]), m)

    def keyword(self, query: str, role: str, n: int) -> list[int]:
        words = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in STOP}
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in sorted(words))
        with self.lock:
            rows = self.con.execute(
                "SELECT f.rowid FROM chunks_fts f JOIN chunk_roles r ON r.chunk_id = f.rowid AND r.role = ? "
                "WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts, 2.0, 1.5, 1.0) LIMIT ?",
                (role, match, n)).fetchall()
        return [r[0] for r in rows]

    def vector(self, query: str, role: str, n: int) -> list[int]:
        if role not in self.vectors:
            return []
        ids, m = self.vectors[role]
        q = next(iter(self.embedder.query_embed(query)))
        return ids[np.argsort(-(m @ (q / np.linalg.norm(q))))[:n]].tolist()

    def load(self, ids: list[int]) -> list[Passage]:
        if not ids:
            return []
        with self.lock:
            rows = {r["id"]: r for r in self.con.execute(
                "SELECT c.id, c.doc_id, c.heading, c.kind, c.sentences, d.title, d.journal, d.year, d.license, "
                "d.url, d.authors, d.review_status FROM chunks c JOIN docs d ON d.id = c.doc_id "
                f"WHERE c.id IN ({','.join('?' * len(ids))})", ids)}
        return [Passage(**{**dict(rows[i]), "sentences": json.loads(rows[i]["sentences"]),
                           "authors": json.loads(rows[i]["authors"])}) for i in ids]

    def search(self, question: str, role: str, k: int = TOP_K, mode: str = "rerank") -> list[Passage]:
        """mode: keyword | vector | hybrid | rerank (the others exist for evaluation)."""
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r}")
        query = expand(question)
        lists = []
        if mode != "vector":
            lists.append(self.keyword(query, role, CANDIDATES))
        if mode != "keyword":
            lists.append(self.vector(query, role, CANDIDATES))
        fused: dict[int, float] = {}
        for ranked in lists:  # reciprocal rank fusion
            for rank, i in enumerate(ranked):
                fused[i] = fused.get(i, 0) + 1 / (60 + rank)
        ids = sorted(fused, key=fused.get, reverse=True)
        if mode != "rerank":
            return self.load(ids[:k])
        # Similar lengths together: same scores, less padding, faster.
        passages = sorted(self.load(ids), key=lambda p: len(p.text))
        scores = self.reranker.rerank(query, [f"{p.title}. {p.heading}. {p.text}" for p in passages], batch_size=16)
        for p, s in zip(passages, scores):
            p.score = float(s)
        return sorted(passages, key=lambda p: -p.score)[:k]

    @staticmethod
    def is_supported(passages: list[Passage]) -> bool:
        return bool(passages) and passages[0].score >= MIN_RERANK_SCORE

    def file(self, doc_id: str, role: str) -> str | None:
        """The company file behind a source, if this role may see it."""
        with self.lock:
            r = self.con.execute(
                "SELECT d.file FROM docs d JOIN chunks c ON c.doc_id = d.id JOIN chunk_roles r ON r.chunk_id = c.id "
                "WHERE d.id = ? AND r.role = ? LIMIT 1", (doc_id, role)).fetchone()
        return r["file"] if r else None

    def sources(self, role: str) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute(
                "SELECT DISTINCT d.id, d.title, d.journal, d.year, d.license, d.topic, d.url, d.review_status "
                "FROM docs d JOIN chunks c ON c.doc_id = d.id JOIN chunk_roles r ON r.chunk_id = c.id "
                "WHERE r.role = ? ORDER BY d.topic, d.title", (role,))]
