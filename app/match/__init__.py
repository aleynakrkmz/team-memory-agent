"""BM25 matching against open tasks, and relative-date resolution.

``TMA_MATCHER=nomic`` or ``--matcher nomic`` selects the optional embedding
matcher. With the switch unset, matching is BM25.
"""

from app.match.match import match_candidates

__all__ = ["match_candidates"]
