from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from urogpt import answer as ans
from urogpt.ingest import chunk, sentences
from urogpt.jats import read_license
from urogpt.retrieve import Passage, Retriever, expand
from urogpt.safety import check


@pytest.mark.parametrize("text,ok", [
    ("https://creativecommons.org/licenses/by/4.0/", True),
    ("https://creativecommons.org/publicdomain/zero/1.0/", True),
    ("under the Creative Commons Attribution License (CC BY)", True),
    ("terms of the CC-BY License", True),
    ("https://creativecommons.org/licenses/by-nc/4.0/", False),
    ("https://creativecommons.org/licenses/by-nc-nd/4.0/", False),
    ("Creative Commons Attribution License, for non-commercial use only", False),
    ("Creative Commons Attribution-NonCommercial License", False),
    ("free access", False), ("", False),
])
def test_only_commercially_reusable_licences(text, ok):
    assert read_license(text)[1] is ok


@pytest.mark.parametrize("q,kind", [
    ("My father has not been able to pass urine since morning", "emergency"),
    ("He hasn't passed any urine today", "emergency"),
    ("my uncle is unable to urinate", "emergency"),
    ("no urine since last night, my dad is in pain", "emergency"),
    ("Which medicines help my doctors' patients pass stones?", None),
    ("I can't pee and my belly hurts", "emergency"),
    ("I can\u2019t pee", "emergency"),
    ("my wife has a kidney stone and now high fever", "emergency"),
    ("I have had an erection for 5 hours", "emergency"),
    ("my son has sudden pain in his testicle", "emergency"),
    ("a patient has clots in the urine", "emergency"),
    ("A doctor told me his patient fainted after taking our tamsulosin", "side_effect_report"),
    ("What is priapism?", None),
    ("How is acute urinary retention treated?", None),
    ("What are the side effects of tamsulosin?", None),
    ("Why does a stone with fever need drainage?", None),
    ("How do I explain BPH to a doctor?", None),
    ("Which drugs do we compare with mirabegron?", None),
])
def test_safety_rules(q, kind):
    r = check(q)
    assert (r.kind if r else None) == kind


def test_expand():
    assert "benign prostatic hyperplasia" in expand("Drugs for BPH")
    assert expand("Ed asked about stones") == "Ed asked about stones"


def test_chunks_keep_every_sentence_and_stay_small():
    s = sentences(" ".join(f"Sentence number {i} has some words in it." for i in range(200)))
    parts = chunk(s)
    assert {x for p in parts for x in p} == set(s)
    assert max(len(" ".join(p).split()) for p in parts) <= 220
    assert len(sentences("Compared A vs. B here. Next one.")) == 2


P = [Passage(i, f"PMC{i}", f"T{i}", "J", 2020, "CC BY", "u", "h", "text", ["One.", "Two."], score=5) for i in range(2)]


def cite(i):
    return NS(type="search_result_location", search_result_index=i, cited_text="Two.")


def test_sources_are_numbered_in_cited_order():
    a = ans.build_answer([NS(type="text", text="x", citations=[cite(1)]), NS(type="thinking"),
                          NS(type="text", text="y", citations=[cite(0), cite(1)])], P)
    assert [s["doc_id"] for s in a.sources] == ["PMC1", "PMC0"]
    assert [s["cites"] for s in a.segments] == [[1], [2, 1]]


@pytest.mark.parametrize("text", ["Tamsulosin is 0.4 mg.", ans.NOT_FOUND, ""])
def test_uncited_answers_are_withheld(text):
    assert ans.build_answer([NS(type="text", text=text, citations=None)], P).text == ans.NOT_FOUND_TEXT


class FakeRetriever:
    def search(self, q, role):
        return P

    is_supported = staticmethod(Retriever.is_supported)


def client(status, body):
    return anthropic.Anthropic(api_key="test", max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=_transport(status, body)))


def _transport(status, body):
    seen = _transport.seen = []
    try:
        import httpx2 as h  # anthropic 2.x
    except ImportError:
        h = httpx

    def handle(request):
        seen.append(request)
        return h.Response(status, json=body)
    return h.MockTransport(handle)


def test_request_and_reply_through_the_real_sdk():
    import json
    body = {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
            "content": [{"type": "text", "text": "Yes.", "citations": [{
                "type": "search_result_location", "cited_text": "Two.", "source": "u", "title": "t",
                "search_result_index": 1, "start_block_index": 1, "end_block_index": 2}]}]}
    a = ans.answer("Does it work?", "mr_bd", FakeRetriever(), client(200, body))
    assert (a.mode, a.text, a.sources[0]["doc_id"]) == ("answer", "Yes.", "PMC1")
    sent = json.loads(_transport.seen[0].content)
    assert [b["type"] for b in sent["messages"][0]["content"]] == ["search_result", "search_result", "text"]
    assert sent["fallbacks"] == "default"


@pytest.mark.parametrize("status", [401, 429, 500])
def test_api_errors_fall_back_to_passages(status):
    a = ans.answer("Does it work?", "mr_bd", FakeRetriever(),
                   client(status, {"type": "error", "error": {"type": "x", "message": "m"}}))
    assert a.mode == "passages" and len(a.sources) == 2


def test_emergency_never_reaches_search():
    assert ans.answer("I can't pass urine", "mr_bd", None).mode == "fixed"


def test_roles_are_filtered_in_the_database():
    r = Retriever()
    assert r.search("tamsulosin side effects", "mr_bd")
    assert r.search("tamsulosin side effects", "patient") == []  # nothing is approved for patients
    assert r.keyword('odd "quotes" AND (syntax*', "mr_bd", 5)
    with pytest.raises(ValueError):
        r.search("x", "admin")


def test_answer_checker_flags_invented_numbers_and_wrong_refusals():
    from eval.answers import problems
    row = {"question": "Dose?", "evidence": "100 mg"}
    src = [{"quotes": ["The dose is 100 mg."]}]
    good = ans.Answer("answer", [{"text": "100 mg", "cites": [1]}], src)
    bad = ans.Answer("answer", [{"text": "100 mg, up to 400 mg", "cites": [1]}], src)
    refused = ans.Answer("not_found")
    assert problems(row, good) == []
    assert "400" in problems(row, bad)[0]
    assert problems(row, refused)
    assert problems({**row, "evidence": None}, refused) == []
    assert problems({**row, "evidence": None}, good)


def test_greetings_get_a_reply_but_questions_do_not():
    from urogpt.answer import _GREETING, answer
    for q in ("hi", "Hello!", "good morning", "?", "ok"):
        assert answer(q, "mr_bd", None).mode == "greeting"
    for q in ("hi, what is mirabegron?", "BPH", "help with stents"):
        assert not _GREETING.fullmatch(q)
