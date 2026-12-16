"""Opt-in matcher: cosine similarity of ``nomic-embed-text`` embeddings.

BM25 stays the default. This module runs only when ``--matcher nomic`` or
``TMA_MATCHER=nomic`` is set. If Ollama or the model is missing, matching
raises ``NomicMatcherError`` and does not score with BM25.

Scores are cosine similarity, in place of the BM25 score. Routing still
applies the thresholds in ``config/routing.json``. This file does not read
that file and does not change those thresholds.

``nomic-embed-text`` expects a prefix on each string: ``search_query:`` on
the candidate and ``search_document:`` on the task title.
"""

import os
from datetime import date

from dotenv import load_dotenv

from app.schemas import CandidateChange, MatchResult, RankedTask, TaskRecord, TaskStatus

NOMIC_MODEL = "nomic-embed-text"
QUERY_PREFIX = "search_query: "
DOCUMENT_PREFIX = "search_document: "
# Sent only when a meeting has nothing to embed, so a missing model still fails.
_PROBE = "search_query: ."
DEFAULT_HOST = "http://localhost:11434"
EMBED_TIMEOUT_S = 60.0
# Process exit code when the opt-in matcher cannot run. Distinct from the
# pipeline's other failures so the harness can stop instead of scoring zeros.
EXIT_UNAVAILABLE = 3


class NomicMatcherError(RuntimeError):
    """Ollama or nomic-embed-text is unavailable. BM25 was not used instead."""


def _unavailable(host: str, detail: str) -> NomicMatcherError:
    return NomicMatcherError(
        "The nomic matcher was requested (--matcher nomic or TMA_MATCHER=nomic) "
        f"but Ollama could not embed with model {NOMIC_MODEL} at {host}. "
        "BM25 was not used as a fallback. "
        f"Start Ollama and run: ollama pull {NOMIC_MODEL}. "
        f"Detail: {detail}"
    )


def cosine(left: list[float], right: list[float]) -> float:
    """Cosine similarity. A zero vector scores 0. Different lengths are an error."""
    if len(left) != len(right) or not left:
        raise NomicMatcherError(
            "nomic-embed-text returned vectors that cannot be compared "
            f"({len(left)} and {len(right)} dimensions). "
            "BM25 was not used as a fallback."
        )
    dot = 0.0
    norm_left = 0.0
    norm_right = 0.0
    for a, b in zip(left, right, strict=True):
        dot += a * b
        norm_left += a * a
        norm_right += b * b
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return dot / ((norm_left ** 0.5) * (norm_right ** 0.5))


def _host() -> str:
    load_dotenv()
    return os.environ.get("OLLAMA_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST


def _as_vectors(response: object, n: int, host: str) -> list[list[float]]:
    raw = response.get("embeddings") if isinstance(response, dict) else getattr(response, "embeddings", None)
    if raw is None or len(raw) != n:
        got = 0 if raw is None else len(raw)
        raise _unavailable(host, f"expected {n} embeddings, got {got}")
    vectors: list[list[float]] = []
    for row in raw:
        vector = [float(value) for value in row]
        if not vector:
            raise _unavailable(host, "Ollama returned an empty embedding")
        vectors.append(vector)
    return vectors


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed with the same Ollama client the extraction call uses (``ollama.Client``)."""
    if not texts:
        raise NomicMatcherError("nomic matcher was asked to embed nothing. BM25 was not used as a fallback.")
    host = _host()
    try:
        from ollama import Client

        response = Client(host=host, timeout=EMBED_TIMEOUT_S).embed(model=NOMIC_MODEL, input=texts)
    except NomicMatcherError:
        raise
    except Exception as exc:
        raise _unavailable(host, f"{type(exc).__name__}: {exc}") from exc
    return _as_vectors(response, len(texts), host)


def match_nomic(
    candidates: list[CandidateChange],
    tasks: list[TaskRecord],
    meeting_date: date,
    *,
    embed=None,
) -> list[MatchResult]:
    """Rank open tasks by embedding cosine. Deadline resolution is the BM25 matcher's."""
    from app.match.match import _resolve_due

    embed_fn = embed_texts if embed is None else embed
    open_tasks = [task for task in tasks if task.status == TaskStatus.open]
    documents = [DOCUMENT_PREFIX + task.description for task in open_tasks]
    queries = [QUERY_PREFIX + candidate.description for candidate in candidates]
    unique: list[str] = []
    seen: set[str] = set()
    for text in documents + queries:
        if text not in seen:
            seen.add(text)
            unique.append(text)
    to_send = unique or [_PROBE]
    try:
        rows = embed_fn(to_send)
    except NomicMatcherError:
        raise
    except Exception as exc:
        raise NomicMatcherError(
            "The nomic matcher was requested (--matcher nomic or TMA_MATCHER=nomic) "
            f"but the embedding call failed ({type(exc).__name__}: {exc}). "
            "BM25 was not used as a fallback. "
            f"Start Ollama and run: ollama pull {NOMIC_MODEL}."
        ) from exc
    if not isinstance(rows, list) or len(rows) != len(to_send):
        got = len(rows) if isinstance(rows, list) else 0
        raise NomicMatcherError(
            f"nomic-embed-text returned {got} vectors for {len(to_send)} inputs. "
            "BM25 was not used as a fallback."
        )
    by_text = {text: _row_vector(row) for text, row in zip(to_send, rows, strict=True)}

    results: list[MatchResult] = []
    for index_no, candidate in enumerate(candidates):
        query = by_text[QUERY_PREFIX + candidate.description] if open_tasks else None
        scores = [cosine(query, by_text[document]) for document in documents] if query is not None else []
        order = sorted(range(len(open_tasks)), key=lambda i: (-scores[i], open_tasks[i].task_id))
        resolved, ambiguous, removed = _resolve_due(candidate, meeting_date)
        results.append(
            MatchResult(
                candidate_index=index_no,
                ranked=[RankedTask(task_id=open_tasks[i].task_id, score=scores[i]) for i in order],
                resolved_due_date=resolved,
                due_date_ambiguous=ambiguous,
                due_date_removed=removed,
            )
        )
    return results


def _row_vector(row: object) -> list[float]:
    if not isinstance(row, (list, tuple)) or not row:
        raise NomicMatcherError(
            "nomic-embed-text returned an empty embedding. BM25 was not used as a fallback."
        )
    return [float(value) for value in row]
