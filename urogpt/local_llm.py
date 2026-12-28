"""Written answers from an open model: hosted (such as Groq) or on your own server (vLLM, Ollama).

Open models have no built-in citations. So every sentence is given an id such as [2.5], the
model must cite those ids, and the reply is checked before anyone sees it.
"""
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .config import ROOT
from .retrieve import Passage

log = logging.getLogger("urogpt")

CITING = """

How to cite: every sentence in the search results starts with an id such as [2.5]. After each statement \
you write, put the id of the sentence that supports it, like this: Drug A caused dizziness in 5% of men \
[2.5]. If two sentences support it, write [2.5, 3.1]. Use only ids that appear in the results. Never \
write a number that is not in a sentence you cite."""

_ID = r"\d+\.\d+"
_ITEM = rf"{_ID}(?:\s*[-\u2013]\s*{_ID})?"  # one id, or a range such as 3.1-3.4
_GROUP = re.compile(rf"\s*\[\s*({_ITEM}(?:\s*[,;]\s*{_ITEM})*)\s*\]")
_NUMBER = re.compile(r"\d+(?:[.,\u00b7]\d+)*")
_NAME_DIGITS = re.compile(r"[^\W\d_]\d+")  # beta-3, CYP2D6, PDE5: part of a name, not a quantity
_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s+", re.M)


class LocalModelError(Exception):
    """The message is safe to show to the user."""


def settings() -> dict:
    """Read settings.json. Without that file the app uses Claude."""
    path = Path(os.environ.get("UROGPT_SETTINGS", ROOT / "settings.json"))
    if not path.exists():
        return {"llm": "claude"}
    s = json.loads(path.read_text(encoding="utf-8-sig"))
    if s.get("llm") not in ("claude", "local"):
        raise ValueError(f'{path.name}: "llm" must be "claude" or "local"')
    if s["llm"] == "local":
        if not s.get("url") or not s.get("model"):
            raise ValueError(f'{path.name}: a local model needs "url" and "model"')
        u = urlparse(s["url"])
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(f"{path.name}: use an SSH tunnel (http://127.0.0.1:...) or https, "
                             "otherwise questions cross the network unprotected")
    return s


def connect(s: dict, transport=None) -> httpx.Client:
    headers = {"Authorization": f"Bearer {s['key']}"} if s.get("key") else {}
    # trust_env=False: a system proxy must not intercept the tunnel.
    return httpx.Client(base_url=s["url"].rstrip("/") + "/", headers=headers, trust_env=False,
                        timeout=httpx.Timeout(180, connect=5), transport=transport)


def _call(http: httpx.Client, method: str, path: str, max_wait: float = 20, **kw) -> dict:
    """max_wait: total seconds to wait when a hosted service says its usage limit is reached."""
    try:
        while True:
            r = http.request(method, path, **kw)
            if r.status_code != 429:
                break
            try:
                pause = max(1.0, float(r.headers.get("retry-after", 5)))
            except ValueError:
                pause = 5.0
            if pause > max_wait:
                break
            max_wait -= pause
            time.sleep(pause)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        log.error("model server returned HTTP %s: %s", code, e.response.text[:300])
        reason = {401: "refused the access key", 403: "refused the access key",
                  404: "does not have this model or address",
                  429: "has reached its usage limit; try again later"}.get(code, f"returned an error ({code})")
        raise LocalModelError(f"The model server {reason}.") from e
    except httpx.TimeoutException as e:
        raise LocalModelError("The model server took too long to reply.") from e
    except httpx.TransportError as e:
        raise LocalModelError("The model server could not be reached. Check the internet connection, "
                              "or the SSH tunnel if you use your own server.") from e
    except ValueError as e:
        raise LocalModelError("The model server sent a reply that could not be read.") from e


def models(http: httpx.Client) -> list[str]:
    return [m["id"] for m in _call(http, "GET", "models").get("data", [])]


def prompt(question: str, passages: list[Passage]) -> str:
    parts = []
    for i, p in enumerate(passages, 1):
        body = "\n".join(f"[{i}.{j}] {s}" for j, s in enumerate(p.sentences, 1))
        parts.append(f"RESULT {i}: {p.label}\n{body}")
    return "\n\n".join(parts) + f"\n\nQUESTION: {question}"


def ask(http: httpx.Client, model: str, system: str, question: str, passages: list[Passage],
        extra: dict | None = None, max_wait: float = 20, rejected: tuple[str, str] | None = None) -> tuple[str, dict]:
    """rejected: (earlier answer, why it was withheld), to give the model one chance to correct it."""
    user = prompt(question, passages)
    more = [] if not rejected else [
        {"role": "assistant", "content": rejected[0]},
        {"role": "user", "content": f"{rejected[1]} Write the whole answer again. Cite every sentence that "
         "contains a number you use, use only ids that exist, and leave out anything you cannot cite. "
         "Do not mention this correction."}]
    data = _call(http, "POST", "chat/completions", max_wait=max_wait, json={
        "model": model, "temperature": 0, "max_tokens": 4000, **(extra or {}),
        "messages": [{"role": "system", "content": system + CITING}, {"role": "user", "content": user}, *more]})
    try:
        choice = data["choices"][0]
        text, finish = choice["message"].get("content") or "", choice.get("finish_reason")
    except (KeyError, IndexError, TypeError) as e:
        raise LocalModelError("The model server sent a reply that could not be read.") from e
    if finish != "stop":
        raise LocalModelError("The model did not finish its answer.")
    usage = data.get("usage") or {}
    usage = {"input": usage.get("prompt_tokens", 0), "output": usage.get("completion_tokens", 0)}
    # Ollama silently drops the start of a prompt that is longer than its context setting.
    if 0 < usage["input"] < len(user) / 8:
        log.warning("the server read only %s tokens: its context length may be too small", usage["input"])
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return text.strip(), usage


def numbers(text: str) -> set[str]:
    return {n.replace("\u00b7", ".").replace(",", "") for n in _NUMBER.findall(text)}


def split_citations(text: str, passages: list[Passage]) -> list[tuple[str, list[tuple[int, int]]]]:
    """'A [1.2]. B' -> [('A', [(0, 1)]), ('. B', [])]. Raises if an id does not exist."""
    out, pos = [], 0
    for m in _GROUP.finditer(text):
        ids = []
        for ref in re.split(r"[,;]", m.group(1)):
            ends = [tuple(int(x) - 1 for x in r.split(".")) for r in re.findall(_ID, ref)]
            (i, j), (i2, j2) = ends[0], ends[-1]
            if not (i == i2 and 0 <= i < len(passages) and 0 <= j <= j2 < len(passages[i].sentences)):
                raise LocalModelError("The model cited a sentence that does not exist, so its answer was withheld.")
            ids.extend((i, k) for k in range(j, j2 + 1))
        before = text[pos:m.start()]
        if not before.strip() and out:  # [1.2][1.3] belong to the same statement
            out[-1][1].extend(ids)
        else:
            out.append((before, ids))
        pos = m.end()
    if text[pos:]:
        out.append((text[pos:], []))
    return out


def unsupported_numbers(answer: str, quotes: str, question: str) -> set[str]:
    return numbers(_NAME_DIGITS.sub("", _LIST_MARKER.sub("", answer))) - numbers(quotes) - numbers(question)
