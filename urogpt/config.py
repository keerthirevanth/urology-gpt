import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
XML_DIR = DATA / "papers"
PAPERS_FILE = DATA / "papers.json"
DB_FILE = Path(os.environ.get("UROGPT_DB", DATA / "urogpt.db"))
DOCS_DIR = Path(os.environ.get("UROGPT_DOCUMENTS", ROOT / "documents"))
MODEL_CACHE = DATA / "models"

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
LLM_MODEL = "claude-opus-5-6"

# Roles are enforced in the database query, never in the prompt.
ROLES = ("mr_bd", "clinician", "patient")

CHUNK_WORDS = 220
CHUNK_OVERLAP_SENTENCES = 1
CANDIDATES = 30      # taken from each of keyword and vector search
TOP_K = 6            # passages given to the model
# Best reranker score below this means "not in our sources". Chosen on the tuning half of
# eval/questions.json. Kept loose on purpose: the model is a second check and can also refuse.
MIN_RERANK_SCORE = -3.0
