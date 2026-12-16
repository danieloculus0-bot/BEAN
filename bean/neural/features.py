"""Deterministic feature hashing for BEAN's neural learners.

Turns structured observations (nested dicts/tuples of numbers, booleans and
strings) and free text into sparse ``[(index, value), ...]`` vectors.

* Hashes use BLAKE2b, never Python's salted ``hash()``, so the same input maps
  to the same features on every machine and every restart.
* Signed hashing (one hash bit picks +1/-1) keeps collisions unbiased.
* Text tokenization is its own (2+ character content words). The lexical
  baseline used in experiments is the real ``recall_focused_claims`` SQL path,
  not a reimplementation.
"""
from __future__ import annotations

import hashlib
import math
import re

SCHEMA = "bean.neural.features.v1"

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset({
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "is", "it",
    "at", "by", "be", "as", "was", "are", "with", "that", "this", "what",
    "which", "when", "where", "how", "does", "did", "do", "about", "from",
    "my", "our", "we", "i", "you", "your", "me", "can", "should", "would",
})


def text_tokens(text, *, limit=48):
    """Lower-case content words (stopwords removed), order kept, deduplicated."""
    if not isinstance(text, str):
        raise TypeError("text required")
    words = _WORD.findall(text.casefold()[:2000])
    out = []
    for w in words:
        if w in _STOP or len(w) < 2:
            continue
        if w not in out:
            out.append(w)
        if len(out) >= limit:
            break
    return out


class FeatureHasher:
    def __init__(self, dim=4096, *, salt="bean"):
        if type(dim) is not int or not 16 <= dim <= 1 << 24:
            raise ValueError("dim must be 16..16M")
        self.dim, self.salt = dim, str(salt)
        self._cache = {}

    def __getstate__(self):
        return {"dim": self.dim, "salt": self.salt}

    def config(self):
        return {"schema": SCHEMA, "dim": self.dim, "salt": self.salt}

    def index(self, name):
        hit = self._cache.get(name)
        if hit is not None:
            return hit
        if len(self._cache) > 200000:
            self._cache.clear()
        hit = self._cache[name] = self._index(name)
        return hit

    def _index(self, name):
        digest = hashlib.blake2b(f"{self.salt}\x1f{name}".encode("utf-8"),
                                 digest_size=8).digest()
        value = int.from_bytes(digest, "little")
        return value % self.dim, (1.0 if (value >> 63) & 1 else -1.0)

    def _merge(self, named):
        acc = {}
        for name, value in named:
            if not value:
                continue
            idx, sign = self.index(name)
            acc[idx] = acc.get(idx, 0.0) + sign * value
        return sorted((i, v) for i, v in acc.items() if v)

    # ----------------------------------------------------------- structured
    def _walk(self, obj, path, out, depth):
        if depth > 6:
            raise ValueError("observation nested too deeply")
        if isinstance(obj, bool):
            out.append((f"{path}={int(obj)}", 1.0))
        elif isinstance(obj, (int, float)):
            if not math.isfinite(obj):
                raise ValueError("nonfinite observation value")
            # Numeric magnitude (squashed) plus an exact-category feature for
            # small integers, so the network can use either.
            out.append((f"{path}#", math.copysign(math.log1p(abs(obj)), obj)))
            if isinstance(obj, int) and -16 <= obj <= 16:
                out.append((f"{path}={obj}", 1.0))
        elif isinstance(obj, str):
            out.append((f"{path}={obj[:64]}", 1.0))
        elif isinstance(obj, (list, tuple)):
            if len(obj) > 256:
                raise ValueError("observation sequence too long")
            for i, v in enumerate(obj):
                self._walk(v, f"{path}[{i}]", out, depth + 1)
        elif isinstance(obj, dict):
            if len(obj) > 256:
                raise ValueError("observation mapping too large")
            for k in sorted(obj, key=str):
                self._walk(obj[k], f"{path}.{k}", out, depth + 1)
        elif obj is None:
            out.append((f"{path}=null", 1.0))
        else:
            raise ValueError("unsupported observation type: " + type(obj).__name__)

    def encode(self, obj, *, prefix="s"):
        named = [("__bias__", 1.0)]
        self._walk(obj, prefix, named, 0)
        return self._merge(named)

    # ----------------------------------------------------------------- text
    def encode_text(self, text, *, prefix="t"):
        toks = text_tokens(text)
        named = [(f"{prefix}:{t}", 1.0) for t in toks]
        named += [(f"{prefix}:{a}_{b}", 0.5) for a, b in zip(toks, toks[1:])]
        return self._merge(named)

    def encode_pair(self, query, item, *, extra=None):
        """Query x memory features for learned relevance.

        Inductive bias (chosen after Lab031 showed identity memorization):
        * an exact word match is represented GENERICALLY (``lex:*``), so the
          model learns that matching matters, not which word matched - this
          transfers to names and part numbers it has never seen;
        * learned associations ``x:<q>|<m>`` exist only between DIFFERENT
          words (e.g. car|automobile), which is what feedback can teach;
        * no per-memory prior features, so the model cannot memorize items.
        """
        q, it = text_tokens(query, limit=16), text_tokens(item, limit=32)
        its = set(it)
        n = max(1.0, math.sqrt(len(q) * len(it)))
        named = [("__bias__", 1.0)]
        named += [(f"x:{a}|{b}", 1.0 / n) for a in q for b in it if a != b]
        overlap = sum(1 for a in q if a in its)
        named.append(("lex:overlap", overlap / max(1, len(q))))
        named.append(("lex:any", 1.0 if overlap else 0.0))
        named.append(("lex:count", float(overlap)))
        for name, value in (extra or {}).items():
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("extra features must be finite numbers")
            named.append((f"e:{name}", float(value)))
        return self._merge(named)
