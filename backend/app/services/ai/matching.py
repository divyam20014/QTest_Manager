"""Deterministic term matching for the AI workflows (ADR-231).

Used to find which approved insurance rules a requirement talks about, before any model
call. Words are lower-cased, very common and very generic words are dropped, a crude
plural/suffix stem is applied, and common motor-insurance abbreviations are expanded both
ways ("NCB" and "no claim bonus" match each other). No model, no database.
"""

import re

_WORD = re.compile(r"[a-z0-9]+")

# Words that say nothing about which rule is meant: English stop words plus words that
# appear in nearly every motor-insurance requirement.
_STOP = frozenset(
    (
        "the a an and or of to in on for with by at from as is are be been was were shall "
        "should must may can will would not no any all each every this that these those it "
        "its their there than then when where which who whom whose what how if else "
        "system user users customer customers policy policies insurance insurer motor vehicle "
        "vehicles car cars application app screen page field fields value values data record "
        "records process allow allowed able given based per new existing"
    ).split()
)

# Abbreviation → its words. Matching expands both, so either form finds the other.
ABBREVIATIONS: dict[str, str] = {
    "ncb": "no claim bonus",
    "idv": "insured declared value",
    "od": "own damage",
    "tp": "third party",
    "pa": "personal accident",
    "zd": "zero depreciation",
    "rti": "return to invoice",
    "rsa": "roadside assistance",
    "cc": "cubic capacity",
    "gvw": "gross vehicle weight",
    "kyc": "know your customer",
    "puc": "pollution under control",
    "rc": "registration certificate",
}
# "no claim bonus" keeps "no" here: the phrase, not the word, carries the meaning.
_PHRASES = {words: abbr for abbr, words in ABBREVIATIONS.items()}


def _stem(word: str) -> str:
    for suffix in ("ies", "es", "s", "ing", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def terms(text: str) -> set[str]:
    """The meaningful terms of a text, with abbreviations and their expansions."""
    lowered = (text or "").lower().replace("_", " ").replace("-", " ")
    found: set[str] = set()
    for phrase, abbr in _PHRASES.items():
        if phrase in lowered:
            found.add(abbr)
    for word in _WORD.findall(lowered):
        if word in ABBREVIATIONS:
            found.add(word)
            found.update(_stem(w) for w in ABBREVIATIONS[word].split() if w not in _STOP)
            continue
        if len(word) < 3 or word in _STOP:
            continue
        found.add(_stem(word))
    # A phrase found in full also counts as its abbreviation's words.
    for abbr in list(found & ABBREVIATIONS.keys()):
        found.update(_stem(w) for w in ABBREVIATIONS[abbr].split() if w not in _STOP)
    return found


def overlap(a: set[str], b: set[str]) -> int:
    return len(a & b)
