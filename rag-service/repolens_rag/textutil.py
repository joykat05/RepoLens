"""Code-aware tokenisation shared by BM25 and the dummy embedder."""
from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

STOPWORDS = frozenset(
    """a an the is are was were be been being of to in on at for from by with and or not
    it its this that these those as if then else what which who whom how why where when
    do does did can could should would will shall may might must i you we they he she
    me my our your their about into over under up down out so than too very just also
    def class return import self true false none null var let const function""".split()
)


def split_identifier(ident: str) -> list[str]:
    """`getUserByID` / `get_user_by_id` -> ['get', 'user', 'by', 'id']."""
    parts: list[str] = []
    for piece in ident.split("_"):
        if not piece:
            continue
        parts.extend(m.group(0).lower() for m in _CAMEL.finditer(piece))
    return parts


def stem(w: str) -> str:
    """Tiny suffix stripper so 'passwords'/'hashed'/'hashing' match 'password'/'hash'."""
    if len(w) <= 4:
        return w
    if w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)]
            break
    return w


def tokenize(text: str, keep_stopwords: bool = False) -> list[str]:
    """Tokens = whole identifiers (lowercased) + their sub-words.

    Keeping the whole identifier preserves exact-match power for BM25
    (e.g. `hash_password`), while the sub-words let natural-language queries
    like "hash the password" match it.
    """
    out: list[str] = []
    for m in _WORD.finditer(text):
        word = m.group(0)
        low = word.lower()
        subs = split_identifier(word)
        if len(subs) > 1:
            out.append(low)
        for s in subs:
            if s:
                out.append(s)
        if len(subs) <= 1 and not subs:
            out.append(low)
    if keep_stopwords:
        return out
    return [stem(t) for t in out if t not in STOPWORDS and len(t) > 1]
