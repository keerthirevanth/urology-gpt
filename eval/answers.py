"""Check the written answers:  python -m eval.answers

Uses the model chosen in settings.json, or a second one on the same server with --model NAME.
With Claude (the default) this costs money.

Automatic checks find likely problems; they do not prove an answer is medically right.
Full answers and quotes are saved to data/answers-<model>.json for a person to read.
"""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

from urogpt.answer import answer
from urogpt.config import DATA, LLM_MODEL
from urogpt.local_llm import LocalModelError, connect, models, settings, unsupported_numbers
from urogpt.retrieve import Retriever

PRICE_IN, PRICE_OUT = 4.0, 20.0  # dollars per million tokens, Claude Opus 5.6

def problems(row: dict, a) -> list[str]:
    if a.mode == "passages":
        return ["no written answer: " + a.note]
    if row["evidence"] is None:
        return [] if a.mode == "not_found" else ["answered a question the papers do not cover"]
    if a.mode != "answer":
        return ["refused a question the papers do cover"]
    out = []
    quotes = " ".join(q for s in a.sources for q in s["quotes"])
    if not re.search(row["evidence"], quotes, re.I | re.S):
        out.append("expected evidence not among the cited sentences")
    extra = unsupported_numbers(a.text, quotes, row["question"])
    if extra:
        out.append(f"numbers not in the cited sentences: {sorted(extra)}")
    uncited = [s["text"].strip() for s in a.segments if not s["cites"] and len(s["text"].split()) > 12]
    if uncited:
        out.append(f"{len(uncited)} longer statement(s) without a citation")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="another model on the same service")
    name = ap.parse_args().model
    conf, client, http = settings(), None, None
    if name:
        if conf["llm"] != "local":
            ap.error("--model needs a local server in settings.json")
        conf = {**conf, "model": name}
    try:  # free checks that the model is reachable
        if conf["llm"] == "local":
            hosted = conf["url"].startswith("https")
            conf = {**conf, "max_wait": 600}  # hosted services limit use per minute: wait, don't fail
            name, workers, http = conf["model"], 1 if hosted else 2, connect(conf)
            available = models(http)
            if name not in available:
                print(f"The server does not offer {name!r}. It offers: {available}")
                return 1
        else:
            name, workers, client = LLM_MODEL, 4, anthropic.Anthropic(max_retries=4)
            client.models.list(limit=1)
    except LocalModelError as e:
        print(e)
        return 1
    except Exception as e:
        print(f"Claude is not connected in this window ({type(e).__name__}). Nothing was spent.")
        return 1
    print("Model:", name)
    rows = json.loads(Path(__file__).with_name("questions.json").read_text(encoding="utf-8"))
    ret = Retriever()
    run = lambda r: answer(r["question"], "mr_bd", ret, client, http, conf)
    first = run(rows[0])
    if client and first.mode == "passages":  # e.g. no credit: stop before sending the rest
        print("Stopped after one question:", first.note)
        return 1
    with ThreadPoolExecutor(workers) as pool:
        results = [first, *pool.map(run, rows[1:])]

    saved, flagged = [], 0
    for r, a in zip(rows, results):
        issues = problems(r, a)
        flagged += bool(issues)
        saved.append({**r, "mode": a.mode, "answer": a.text, "sources": a.sources, "issues": issues})
        if issues:
            print(f"- {r['question']}\n    " + "\n    ".join(issues))
    out = DATA / f"answers-{re.sub(r'[^A-Za-z0-9.]+', '-', name)}.json"
    out.write_text(json.dumps(saved, indent=1, ensure_ascii=False), encoding="utf-8")
    tin, tout = (sum(a.usage.get(k, 0) for a in results) for k in ("input", "output"))
    yes = [(r, a) for r, a in zip(rows, results) if r["evidence"]]
    no = [(r, a) for r, a in zip(rows, results) if not r["evidence"]]
    print(f"\nAnswered {sum(a.mode == 'answer' for _, a in yes)}/{len(yes)} covered questions; "
          f"refused {sum(a.mode == 'not_found' for _, a in no)}/{len(no)} uncovered; {flagged} flagged to read")
    withheld = sum(a.mode == "passages" for a in results)
    cost = f", about ${tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT:.2f}" if client else " (a hosted service may charge for these)"
    print(f"{withheld} withheld or failed. {tin} tokens in, {tout} out{cost}. Saved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
