"""Measure search quality. No model calls, so it is free:  python -m eval.run"""
import json
import re
import sqlite3
import time
from pathlib import Path

from urogpt.config import DB_FILE, MIN_RERANK_SCORE, TOP_K
from urogpt.retrieve import Retriever

ROLE = "mr_bd"


def rank_of(passages, row):
    for i, p in enumerate(passages, 1):
        if (not row["docs"] or p.doc_id in row["docs"]) and re.search(row["evidence"], p.text, re.I | re.S):
            return i
    return None


def main():
    rows = json.loads(Path(__file__).with_name("questions.json").read_text(encoding="utf-8"))
    yes, no = [r for r in rows if r["evidence"]], [r for r in rows if not r["evidence"]]
    corpus = sqlite3.connect(DB_FILE).execute("SELECT doc_id, sentences FROM chunks").fetchall()
    corpus = [(d, " ".join(json.loads(s))) for d, s in corpus]
    for r in yes:  # a question whose evidence is nowhere in the papers would test nothing
        if not any((not r["docs"] or d in r["docs"]) and re.search(r["evidence"], t, re.I | re.S) for d, t in corpus):
            print("BAD TEST, evidence not in corpus:", r["question"])

    ret = Retriever()
    print(f"\nEvidence found in the top {TOP_K} (and at rank 1), {len(yes)} answerable questions")
    top = {}
    for mode in ("keyword", "vector", "hybrid", "rerank"):
        t, ranks = time.time(), {}
        for r in yes:
            ps = ret.search(r["question"], ROLE, mode=mode)
            ranks[r["question"]] = rank_of(ps, r)
            if mode == "rerank":
                top[r["question"]] = ps[0].score
        for split in ("tune", "heldout"):
            v = [ranks[r["question"]] for r in yes if r["split"] == split]
            print(f"  {mode:8} {split:8} top{TOP_K} {sum(x is not None for x in v)}/{len(v)}  "
                  f"rank1 {sum(x == 1 for x in v)}/{len(v)}  mrr {sum(1 / x for x in v if x) / len(v):.2f}")
        print(f"  {'':8} {(time.time() - t) / len(yes) * 1000:.0f} ms per question")
        if mode == "rerank":
            for q, x in ranks.items():
                if x is None:
                    print("  MISSED:", q)
    for r in no:
        top[r["question"]] = ret.search(r["question"], ROLE)[0].score

    print(f"\nCut-off (now {MIN_RERANK_SCORE}): answerable kept / unanswerable refused before the model")
    for cut in sorted({-6, -4, -3, -2, -1, 0, 1, 2, MIN_RERANK_SCORE}):
        cells = []
        for split in ("tune", "heldout"):
            a = [top[r["question"]] >= cut for r in yes if r["split"] == split]
            b = [top[r["question"]] < cut for r in no if r["split"] == split]
            cells.append(f"{split} {sum(a)}/{len(a)} kept, {sum(b)}/{len(b)} refused")
        print(f"  {cut:5}  " + "   ".join(cells))
    print("\nLowest-scoring answerable:", sorted((round(top[r['question']], 1), r["split"], r["question"]) for r in yes)[:6])
    print("Highest-scoring unanswerable:", sorted(((round(top[r['question']], 1), r["split"], r["question"]) for r in no), reverse=True)[:8])


if __name__ == "__main__":
    main()
