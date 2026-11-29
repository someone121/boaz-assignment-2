"""Code similarity that survives renaming: normalize source, then TF-IDF over token n-grams.

Normalization (before TF-IDF):
  - comments are removed (#, //, /* */) and whitespace is ignored;
  - string and number literals become STR / NUM;
  - identifiers become ID, while language keywords and operators are kept.
So renaming variables, classes or methods, or editing comments, does not hide a copy.
Token 4-grams of that stream keep the code's structure, so different programs stay apart.

Tiers: >= 0.85 "likely copy" (flagged), 0.70-0.85 "possible similarity, review", below 0.70 none.
"""

from __future__ import annotations

import math
import re
from collections import Counter

LIKELY_COPY_THRESHOLD = 0.85
REVIEW_THRESHOLD = 0.70
NGRAM = 4

KEYWORDS = frozenset("""
False None True and as assert async await break class continue def del elif else except finally for from
global if import in is lambda nonlocal not or pass raise return try while with yield self cls
abstract boolean byte case catch char const default do double enum extends final float function goto
implements instanceof int interface let long native new null package private protected public short
static super switch synchronized this throw throws transient typeof var void volatile undefined
export extends readonly type declare namespace module keyof
func go chan defer fallthrough map range select struct
fn impl mut pub use crate trait where loop match ref move unsafe dyn
bool string void auto unsigned signed sizeof template typename virtual override operator delete friend
using inline nil
""".split())

_SOURCE_HEADER = re.compile(r"^--- (.+) ---$", re.MULTILINE)  # "--- path/file.py ---" lines from the repo snapshot
_STRING = (
    r'(?P<str>"""[\s\S]*?"""'
    r"|'''[\s\S]*?'''"
    r'|"(?:\\.|[^"\\\n])*"'
    r"|'(?:\\.|[^'\\\n])*'"
    r"|`(?:\\.|[^`\\])*`)"
)
_REST = (
    r"|(?P<num>\b\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?\b|\b0[xXbBoO][\da-fA-F_]+\b)"
    r"|(?P<id>[A-Za-z_]\w*)"
    r"|(?P<op>==|!=|<=|>=|->|=>|:=|\*\*|//|&&|\|\||\+\+|--|<<|>>|[-+*/%=<>!&|^~?:;,.()\[\]{}@#])"
)
# Comment syntax depends on the language: "#" in Python ("//" is floor division there), "//" and "/* */" elsewhere.
_TOKEN_PY = re.compile(_STRING + r"|(?P<comment>#[^\n]*)" + _REST)
_TOKEN_C = re.compile(_STRING + r"|(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)" + _REST)
_HASH_COMMENT_SUFFIXES = (".py", ".rb", ".sh", ".r", ".pl")


def _tokens(source: str, hash_comments: bool) -> list[str]:
    tokens: list[str] = []
    for match in (_TOKEN_PY if hash_comments else _TOKEN_C).finditer(source):
        kind = match.lastgroup
        if kind == "comment":
            continue
        if kind == "str":
            tokens.append("STR")
        elif kind == "num":
            tokens.append("NUM")
        elif kind == "id":
            word = match.group()
            tokens.append(word if word in KEYWORDS else "ID")
        else:
            tokens.append(match.group())
    return tokens


def normalize_tokens(source: str, filename: str = "") -> list[str]:
    """Placeholder token stream: keywords and operators kept, identifiers/literals replaced.

    A repo snapshot ("--- path ---" headers) is split into files so each uses its own comment syntax.
    """
    source = source or ""
    parts = _SOURCE_HEADER.split(source)
    if len(parts) == 1:  # a single source text
        return _tokens(source, filename.lower().endswith(_HASH_COMMENT_SUFFIXES) or not filename)
    tokens = _tokens(parts[0], True) if parts[0].strip() else []
    for path, body in zip(parts[1::2], parts[2::2]):
        tokens += _tokens(body, path.strip().lower().endswith(_HASH_COMMENT_SUFFIXES))
    return tokens


def _ngrams(tokens: list[str], n: int = NGRAM) -> Counter[str]:
    if len(tokens) < n:
        return Counter([" ".join(tokens)]) if tokens else Counter()
    return Counter(" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1))


def similarity_matrix(corpora: list[str]) -> list[list[float]]:
    """Pairwise cosine similarity of TF-IDF vectors over normalized token n-grams."""
    n = len(corpora)
    grams = [_ngrams(normalize_tokens(c)) for c in corpora]
    df: Counter[str] = Counter()
    for g in grams:
        df.update(g.keys())
    vectors = []
    for g in grams:
        total = sum(g.values()) or 1
        vectors.append({t: (c / total) * (math.log((n + 1) / (df[t] + 1)) + 1.0) for t, c in g.items()})

    def cosine(a: dict[str, float], b: dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        dot = sum(v * b.get(k, 0.0) for k, v in a.items())
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        return round(dot / (na * nb), 3) if na and nb else 0.0

    return [[1.0 if i == j else cosine(vectors[i], vectors[j]) for j in range(n)] for i in range(n)]


def similarity_tier(score: float) -> str:
    if score >= LIKELY_COPY_THRESHOLD:
        return "likely_copy"
    if score >= REVIEW_THRESHOLD:
        return "review"
    return "none"
