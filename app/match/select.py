"""Which task matcher is active. This is not read from ``config/``.

Nothing set, or ``bm25``: the BM25 ranker in ``app.match.match``.
``nomic``: cosine similarity of Ollama ``nomic-embed-text`` embeddings.

A CLI flag (``--matcher``) wins over the ``TMA_MATCHER`` environment variable.
With both absent, the matcher is BM25.
"""

import os
from contextlib import contextmanager
from contextvars import ContextVar

BM25 = "bm25"
NOMIC = "nomic"
_NOMIC_ALIASES = frozenset({"nomic", "nomic-embed", "nomic-embed-text"})

_OVERRIDE: ContextVar[str | None] = ContextVar("tma_matcher", default=None)


def normalize_matcher(value: str | None) -> str:
    """Return ``bm25`` or ``nomic``. Empty means BM25. Anything else is an error."""
    raw = (value or "").strip().lower()
    if raw in {"", BM25}:
        return BM25
    if raw in _NOMIC_ALIASES:
        return NOMIC
    raise ValueError(
        f"unknown matcher {value!r}; use bm25 or nomic "
        "(--matcher on the harness or pipeline, or TMA_MATCHER)"
    )


def validate_requested_matcher(flag: str | None) -> str:
    """Check the CLI flag, or the env var when the flag was omitted."""
    if flag is not None:
        return normalize_matcher(flag)
    return normalize_matcher(os.environ.get("TMA_MATCHER"))


def selected_matcher() -> str:
    """The matcher for this call. A surrounding ``use_matcher`` wins over the env var."""
    override = _OVERRIDE.get()
    if override is not None:
        return override
    return normalize_matcher(os.environ.get("TMA_MATCHER"))


@contextmanager
def use_matcher(flag: str | None):
    """Apply a CLI choice for the block. ``None`` leaves the env var in force."""
    if flag is None:
        yield selected_matcher()
        return
    token = _OVERRIDE.set(normalize_matcher(flag))
    try:
        yield _OVERRIDE.get()
    finally:
        _OVERRIDE.reset(token)
