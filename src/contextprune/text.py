"""Tokenization shared by lexical search and reranking."""

import re
from functools import lru_cache

_WORD = re.compile(r"\w+")
# snake_case, camelCase/PascalCase and the end of an acronym run; plural acronyms stay whole.
_BOUNDARY = re.compile(r"_+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?![A-Z]s(?![a-z]))(?=[A-Z][a-z])")


def _stem(word: str) -> str:
    """Conflate plurals and -ed/-ing forms; the results are index keys, not words."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "ias")):
        word = word[:-1]
    if word.endswith("ied") and len(word) > 4:
        word = word[:-3] + "y"
    # Both run in turn so that "embedding" and "embed" end up alike.
    for suffix in ("ing", "ed"):
        base = word.removesuffix(suffix)
        if (
            base != word
            and len(base) >= 3
            and not word.endswith("eed")
            and any(letter in "aeiouy" for letter in base)
        ):
            doubled = len(base) > 3 and base[-1] == base[-2] and base[-1] not in "aeioulsz"
            word = base[:-1] if doubled else base
    if word.endswith("ie"):
        return word[:-2] + "y"
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


_STOPWORDS = frozenset(
    _stem(word)
    for word in [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "my",
        "no",
        "not",
        "of",
        "on",
        "or",
        "our",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    ]
)


@lru_cache(maxsize=65536)
def _word_terms(word: str) -> tuple[str, ...]:
    word = word.strip("_")
    if not word:
        return ()
    parts = _BOUNDARY.split(word)
    whole = _stem(word.casefold())
    if len(parts) == 1:
        return (whole,)
    return (whole, *(_stem(part.casefold()) for part in parts))


def tokenize(text: str) -> list[str]:
    """Return every term of a text: each identifier whole, followed by its parts."""
    return [term for word in _WORD.findall(text) for term in _word_terms(word)]


def query_terms(query: str) -> list[str]:
    """Return distinct search terms, keeping stopwords only if there is nothing else."""
    terms = list(dict.fromkeys(tokenize(query)))
    return [term for term in terms if term not in _STOPWORDS] or terms
