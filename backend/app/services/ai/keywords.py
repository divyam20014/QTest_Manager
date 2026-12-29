"""Key words of a question or a title, for keyword retrieval (ADR-060, ADR-233)."""

import re

_STOPWORDS = frozenset(
    "the a an is are was were what which who how many much for of in on to do does did i "
    "my our show me and or about with list all any there have has can you".split()
)


def extract_keywords(question: str) -> list[str]:
    words = re.findall(r"[a-zA-Z0-9]+", question.lower())
    keywords = [w for w in words if len(w) > 2 and w not in _STOPWORDS]
    # Longest first: specific terms are better anchors than short generic ones.
    return sorted(set(keywords), key=len, reverse=True)[:5]
