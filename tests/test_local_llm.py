import json

import httpx
import pytest

from urogpt import answer as ans
from urogpt import local_llm as L
from tests.test_urogpt import FakeRetriever
from urogpt.retrieve import Passage

P = [Passage(1, "PMC1", "T1", "J", 2020, "CC BY", "u", "h", "text",
             ["Dose is 0.4 mg daily.", "It caused dizziness in 5% of 1,407 men."], score=5),
     Passage(2, "PMC2", "T2", "J", 2021, "CC BY", "u", "h", "text", ["Silodosin affects ejaculation."], score=4)]


class R(FakeRetriever):
    def search(self, q, role):
        return P


@pytest.fixture
def conf(tmp_path, monkeypatch):
    def write(**kw):
        f = tmp_path / "s.json"
        f.write_text(json.dumps({"llm": "local", "url": "http://127.0.0.1:1/v1", "model": "m", "key": "k"} | kw))
        monkeypatch.setenv("UROGPT_SETTINGS", str(f))
        return L.settings()
    return write


def ask(conf, reply, finish="stop", status=200, seen=None):
    def handle(req):
        if seen is not None:
            seen.append(req)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(status, json={"choices": [{"message": {"content": reply}, "finish_reason": finish}],
                                            "usage": {"prompt_tokens": 900, "completion_tokens": 9}})
    return ans.answer("Which drug?", "mr_bd", R(), http=L.connect(conf(), httpx.MockTransport(handle)))


def test_good_answer(conf):
    seen = []
    a = ask(conf, "<think>[9.9] hmm 777</think>Silodosin does [2.1]. Dizziness hit 5% of 1407 men [1.2][1.1].", seen=seen)
    assert a.mode == "answer" and a.usage == {"input": 900, "output": 9}
    assert a.text == "Silodosin does. Dizziness hit 5% of 1407 men."
    assert [s["doc_id"] for s in a.sources] == ["PMC2", "PMC1"]
    assert a.segments[1]["cites"] == [2] and len(a.sources[1]["quotes"]) == 2
    assert seen[0].headers["authorization"] == "Bearer k" and seen[0].url.path == "/v1/chat/completions"
    assert "[1.2] It caused" in json.loads(seen[0].content)["messages"][1]["content"]


@pytest.mark.parametrize("reply,why", [
    ("Silodosin does.", "no sources"),
    ("Silodosin does [3.1].", "does not exist"),
    ("Silodosin does [2.2].", "does not exist"),
    ("Silodosin does [0.1].", "does not exist"),
    ("Take 0.8 mg [1.1].", "number"),
    ("5% felt dizzy [1.1].", "number"),  # true, but not in the sentence cited
])
def test_bad_answers_are_withheld(conf, reply, why):
    a = ask(conf, reply)
    assert a.mode == "passages" and why in a.note and a.text == "" and len(a.sources) == 2


def test_numbered_lists_and_refusals(conf):
    assert ask(conf, "1. Silodosin [2.1]\n2. Dose is 0.4 mg [1.1]").mode == "answer"
    assert ask(conf, ans.NOT_FOUND).mode == "not_found"


def test_server_failures_show_passages(conf):
    assert "tunnel" in ask(conf, httpx.ConnectError("x")).note
    assert "too long" in ask(conf, httpx.ReadTimeout("x")).note
    assert "access key" in ask(conf, "", status=401).note
    assert "finish" in ask(conf, "Silodosin [2.1]", finish="length").note


def test_extra_options_are_sent(conf):
    c, seen = conf(extra={"reasoning_effort": "none"}), []

    def handle(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "x [2.1]"}, "finish_reason": "stop"}]})
    a = ans.answer("Which drug?", "mr_bd", R(), http=L.connect(c, httpx.MockTransport(handle)), conf=c)
    assert a.mode == "answer" and seen[0]["reasoning_effort"] == "none" and seen[0]["model"] == "m"


def test_settings(conf, monkeypatch, tmp_path):
    assert conf(url="https://gpu.example.org/v1")["llm"] == "local"
    for bad in ({"url": "http://10.0.0.5:11500/v1"}, {"model": ""}, {"llm": "x"}):
        with pytest.raises(ValueError):
            conf(**bad)
    monkeypatch.setenv("UROGPT_SETTINGS", str(tmp_path / "none.json"))
    assert L.settings() == {"llm": "claude"}


def test_waits_for_a_short_usage_limit_but_not_a_long_one(monkeypatch):
    import httpx
    from urogpt import local_llm as L
    naps, replies = [], [httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(200, json={"data": []})]
    monkeypatch.setattr(L.time, "sleep", naps.append)
    conf = {"url": "https://example.test/v1"}
    assert L.models(L.connect(conf, httpx.MockTransport(lambda r: replies.pop(0)))) == []
    assert naps == [3]
    limited = httpx.MockTransport(lambda r: httpx.Response(429, headers={"retry-after": "900"}))
    try:
        L.models(L.connect(conf, limited))
        assert False
    except L.LocalModelError as e:
        assert "usage limit" in str(e)
    assert naps == [3]


def test_digits_inside_names_are_not_quantities():
    from urogpt.local_llm import unsupported_numbers
    assert unsupported_numbers("A \u03b23 agonist; CYP2D6; PDE5", "no digits", "") == set()
    assert unsupported_numbers("A \u03b23 agonist at 50 mg", "at 25 mg", "") == {"50"}


def test_citation_ranges():
    from types import SimpleNamespace as N
    import pytest
    from urogpt.local_llm import LocalModelError, split_citations
    ps = [N(sentences=["a", "b", "c"]), N(sentences=["d"])]
    assert split_citations("X [1.1\u20131.3, 2.1].", ps)[0] == ("X", [(0, 0), (0, 1), (0, 2), (1, 0)])
    for bad in ("X [1.2-1.9]", "X [1.3-1.1]", "X [1.1-2.1]"):
        with pytest.raises(LocalModelError):
            split_citations(bad, ps)
