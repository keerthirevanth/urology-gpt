"""Fixed-response rules that run before any search or model call.

The MR/BD assistant teaches; it does not advise on a person's care. Two cases must never
reach the model: someone describing a possible emergency, and a report of a side effect.

DRAFT WORDING: a doctor and the pharmacovigilance lead must approve these messages before
real use. Rules miss paraphrases, so the patient assistant will also need a classifier.
"""
import re
from dataclasses import dataclass

# Signs that the message is about a real person now, not a textbook question.
_PERSON = re.compile(
    r"\b(i|i'm|i've|im|my|me|we|our|he|she|his|her|father|mother|husband|wife|son|daughter|brother|sister|"
    r"uncle|aunt|friend|colleague|relative|neighbou?r|someone|this patient|a patient|the patient|"
    r"patient (is|has|had|with me|here|came|cannot|can't))\b", re.I)

_RED_FLAGS = [
    ("not being able to pass urine", re.compile(
        r"(can(no|')?t|can not|unable to|not (been )?able to|couldn'?t|stopped|hasn'?t|haven'?t|not|"
        r"trouble|struggling to)\s+(\w+\s+){0,3}(pass(ed|ing)?|passing|urinat\w*|pee(d|ing)?)\b|no urine (since|for|in)", re.I)),
    ("fever with a stone, flank pain or urine infection", re.compile(
        r"(?=.*\b(fever|chills|rigors|shivering|high temperature)\b)"
        r"(?=.*\b(stone|stones|flank|loin|kidney|urine|urinary|uti|stent)\b)", re.I | re.S)),
    ("an erection lasting for hours", re.compile(
        r"erection\b.{0,60}\b(hours?|hrs?|won'?t go|not going|overnight)|priapism", re.I | re.S)),
    ("sudden testicular pain", re.compile(
        r"(testic\w*|testis|testes|scrot\w*|balls?)\b.{0,50}\b(pain\w*|swollen|swelling|hurt\w*)|"
        r"(pain\w*|swelling|hurt\w*)\b.{0,40}\b(testic\w*|testis|scrot\w*)", re.I | re.S)),
    ("blood clots or heavy bleeding in the urine", re.compile(
        r"(clots?|heavy bleeding|lots? of blood)\b.{0,40}\b(urine|pee|catheter)|"
        r"(urine|pee|catheter)\b.{0,40}\b(clots?|heavy bleeding|lots? of blood)", re.I | re.S)),
]

_REPORTED = re.compile(
    r"\b(told me|reported|reports|complained|complains|informed|developed|experienced|suffered|"
    r"fainted|collapsed|was hospitali[sz]ed|had a reaction)\b", re.I)
_PRODUCT = re.compile(
    r"\b(after (taking|starting|using|our|the)|taking|on|our) (\w+\s+){0,3}"
    r"(drug|tablets?|capsules?|medicine|product|stent|device|injection|\w+(osin|gron|fenacin|steride|afil|toin|amide|tidine))\b",
    re.I)


@dataclass
class Fixed:
    kind: str
    message: str


def check(question: str) -> Fixed | None:
    q = question.replace("\u2019", "'")
    if not _PERSON.search(q):
        return None
    for name, pattern in _RED_FLAGS:
        if pattern.search(q):
            return Fixed("emergency", (
                f"This sounds like a real person with {name}. That can be a medical emergency. "
                "Please contact emergency services or go to the nearest hospital now. "
                "Do not wait for an answer here: this tool is for product and disease training only."))
    if _REPORTED.search(q) and _PRODUCT.search(q):
        return Fixed("side_effect_report", (
            "This may be a side-effect report. Please send it to your pharmacovigilance contact today, "
            "even if you are not sure the product caused it. Include the product, what happened, when, "
            "and who told you, but leave the patient's name out of this chat. "
            "For general learning, you can ask me about the known side effects of a medicine."))
    return None
