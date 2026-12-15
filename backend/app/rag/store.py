"""RAG store: embed knowledge-base chunks with Gemini, keep them in pgvector, search them.

* Incremental indexing: a chunk is only (re-)embedded when its text changes (content hash).
* Search returns hits with source + score; below KB_MIN_SCORE nothing is returned and the
  result says so explicitly, so the agent can show "missing information" instead of guessing.
"""
from __future__ import annotations

import hashlib
import logging
import time

from ..config import settings
from ..db import get_conn
from ..models import KBHit, KBSearchResult
from .chunking import load_chunks

log = logging.getLogger(__name__)
EMBED_BATCH = 50
_client = None


def _gemini():
    global _client
    if _client is None:
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env")
        from google import genai
        _client = genai.Client(api_key=settings.gemini_api_key)
    return _client


def embed_texts(texts: list[str], task_type: str) -> list[list[float]]:
    """task_type: RETRIEVAL_DOCUMENT for chunks, RETRIEVAL_QUERY for questions."""
    from google.genai import types

    config = types.EmbedContentConfig(task_type=task_type, output_dimensionality=settings.kb_embedding_dim)
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start:start + EMBED_BATCH]
        for attempt in range(settings.gemini_max_retries):
            try:
                resp = _gemini().models.embed_content(model=settings.embedding_model, contents=batch, config=config)
                vectors.extend(list(e.values) for e in resp.embeddings)
                break
            except Exception as exc:  # noqa: BLE001
                code = getattr(exc, "code", None)
                if attempt == settings.gemini_max_retries - 1 or not (code == 429 or (isinstance(code, int) and code >= 500)):
                    raise
                log.warning("Embedding error %s, retrying", code)
                time.sleep(5 * 2 ** attempt)
    return vectors


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


def _hash(content: str) -> str:
    key = f"{settings.embedding_model}:{settings.kb_embedding_dim}:{content}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def index_knowledge_base() -> dict:
    """Sync the kb_chunks table with the Markdown files. Returns counts."""
    chunks = load_chunks(settings.knowledge_base_dir)
    if not chunks:
        raise RuntimeError(f"No .md files found in {settings.knowledge_base_dir}")
    wanted = {_hash(c.content): c for c in chunks}

    with get_conn() as conn:
        existing = {row[0] for row in conn.execute("SELECT content_hash FROM kb_chunks")}
        removed = conn.execute(
            "DELETE FROM kb_chunks WHERE NOT (content_hash = ANY(%s))", (list(wanted),)
        ).rowcount
        new = [(h, c) for h, c in wanted.items() if h not in existing]
        if new:
            vectors = embed_texts([c.content for _, c in new], "RETRIEVAL_DOCUMENT")
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO kb_chunks (source_id, section, content, content_hash, embedding)
                       VALUES (%s, %s, %s, %s, %s::vector)""",
                    [(c.source_id, c.section, c.content, h, _vec(v)) for (h, c), v in zip(new, vectors)],
                )
        total = conn.execute("SELECT count(*) FROM kb_chunks").fetchone()[0]
    stats = {"chunks": total, "embedded": len(new), "removed": removed, "unchanged": len(wanted) - len(new)}
    log.info("Knowledge base indexed: %s", stats)
    return stats


def search(query: str, k: int | None = None, sources: list[str] | None = None,
           min_score: float | None = None) -> KBSearchResult:
    k = k or settings.kb_top_k
    min_score = settings.kb_min_score if min_score is None else min_score
    qvec = _vec(embed_texts([query], "RETRIEVAL_QUERY")[0])

    sql = "SELECT source_id, section, content, 1 - (embedding <=> %s::vector) AS score FROM kb_chunks"
    params: list = [qvec]
    if sources:
        sql += " WHERE source_id = ANY(%s)"
        params.append(sources)
    sql += " ORDER BY embedding <=> %s::vector LIMIT %s"
    params += [qvec, k]

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    all_hits = [KBHit(source_id=r[0], section=r[1], content=r[2], score=round(float(r[3]), 3)) for r in rows]
    hits = [h for h in all_hits if h.score >= min_score]
    if hits:
        msg = f"{len(hits)} relevant section(s) found"
    else:
        best = f" (best score {all_hits[0].score:.2f} < {min_score:.2f})" if all_hits else ""
        msg = f"No information found in the knowledge base for this question{best}. Do not guess."
    return KBSearchResult(query=query, found=bool(hits), hits=hits, message=msg,
                          best_score=all_hits[0].score if all_hits else 0.0)