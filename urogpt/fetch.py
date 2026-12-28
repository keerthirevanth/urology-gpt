"""Download open-access urology papers from Europe PMC.

    python -m urogpt.fetch --list          show candidates for each topic
    python -m urogpt.fetch                 download the papers in data/papers.json

Only CC BY / CC0 papers are accepted: those licences allow commercial reuse with credit.
The licence is checked again inside each downloaded file, not just in the search result.
"""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .config import PAPERS_FILE, XML_DIR
from .jats import parse_paper

API = "https://www.ebi.ac.uk/europepmc/webservices/rest"

TOPICS = {
    "anatomy": ['"urinary tract" AND anatomy', '"prostate" AND anatomy'],
    "bph": ['"benign prostatic hyperplasia"'],
    "stones": ['"kidney stones"', "urolithiasis"],
    "uti": ['"urinary tract infection"', '"urinary tract infections"'],
    "oab": ['"overactive bladder"'],
    "incontinence": ['"stress urinary incontinence"'],
    "retention": ['"urinary retention"'],
    "prostate_cancer": ['"prostate cancer" AND treatment'],
    "bladder_cancer": ['"bladder cancer" AND treatment', '"non-muscle invasive bladder cancer"'],
    "ed": ['"erectile dysfunction"'],
    "stents_endoscopy": ['"ureteral stent"', "ureteroscopy", '"percutaneous nephrolithotomy"'],
}


def search(client: httpx.Client, title_query: str, limit: int) -> list[dict]:
    query = (
        f'TITLE:({title_query}) AND OPEN_ACCESS:Y AND IN_EPMC:Y AND LICENSE:"CC BY" '
        'AND PUB_TYPE:"Review" NOT PUB_TYPE:"Retracted Publication" '
        "AND FIRST_PDATE:[2018-01-01 TO 2026-12-31] sort_cited:y"
    )
    r = client.get(
        f"{API}/search",
        params={"query": query, "format": "json", "resultType": "core", "pageSize": limit},
    )
    r.raise_for_status()
    return r.json()["resultList"]["result"]


def list_candidates(limit: int) -> None:
    with httpx.Client(timeout=60) as client:
        for topic, queries in TOPICS.items():
            print(f"\n== {topic}")
            for q in queries:
                for p in search(client, q, limit):
                    print(p.get("pmcid"), p.get("pubYear"), p.get("license"),
                          f"cited={p.get('citedByCount')}", p["title"][:120])
                time.sleep(0.3)


def fetch_one(client: httpx.Client, entry: dict) -> tuple[bool, str]:
    pmcid = entry["pmcid"]
    path = XML_DIR / f"{pmcid}.xml"
    if not path.exists():
        r, problem = None, ""
        for attempt in range(4):  # the service drops connections and returns one-off 500s
            try:
                r = client.get(f"{API}/{pmcid}/fullTextXML")
                problem = f"HTTP {r.status_code}"
                if r.status_code < 500:
                    break
            except httpx.TransportError as e:
                r, problem = None, type(e).__name__
            time.sleep(1 + attempt)
        if r is None or r.status_code != 200:
            return False, f"SKIP {pmcid} {problem}"
        path.write_bytes(r.content)
    paper = parse_paper(path.read_bytes())
    if not paper["license_ok"]:
        path.unlink()
        return False, f"REJECT {pmcid} licence not reusable: {paper['license']}"
    words = sum(len(s["text"].split()) for s in paper["sections"])
    return True, f"OK {pmcid} {words} words {paper['license']} {paper['title'][:80]}"


def download() -> None:
    XML_DIR.mkdir(parents=True, exist_ok=True)
    wanted = json.loads(PAPERS_FILE.read_text(encoding="utf-8"))
    # Four at a time: quick, without hammering a free public service.
    with httpx.Client(timeout=60) as client, ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda e: fetch_one(client, e), wanted))
    for _, message in results:
        print(message)
    print(f"\n{sum(ok for ok, _ in results)}/{len(wanted)} papers ready")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--limit", type=int, default=6)
    args = ap.parse_args()
    list_candidates(args.limit) if args.list else download()
