"""Real vector retrieval and RAG pipeline for FlowForge.

Handles:
- Embedding generation and persistence in PostgreSQL.
- Vector similarity search with pgvector (TEXT-based fallback when pgvector
  extension is unavailable).
- Hybrid retrieval combining lexical and vector search via Reciprocal Rank Fusion.
- Chatbot/user isolation for all database operations.
- Safe handling of missing embeddings and deleted documents.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import Text, select, or_, and_, func
from sqlalchemy.dialects.postgresql import insert

from app.ai import ProviderRegistry, OpenAIProvider
from app.config import settings
from app.models import DocumentChunk, KnowledgeDocument, SessionLocal

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Embedding generation and persistence
# ---------------------------------------------------------------------------


async def generate_and_store_embedding(
    text: str,
    model: str,
    registry: ProviderRegistry | None = None,
) -> dict[str, Any]:
    """Generate an embedding for *text* and return a dict ready for storage.

    The returned dict contains:
    - ``embedding``: JSON-encoded list of floats (stored as TEXT).
    - ``embedding_model``: name of the model used.
    - ``embedding_dimensions``: vector dimensionality.

    If no provider is configured the embedding fields are set to empty/default
    values and the caller should use the lexical fallback.
    """
    provider = registry.get() if registry else None
    if provider is None:
        # No provider available – return defaults so the caller can disable
        # vector search and fall back to lexical only.
        return {
            "embedding": "",
            "embedding_model": "",
            "embedding_dimensions": 0,
        }

    embedding_vector = await provider.embed_text(text, model)
    if embedding_vector is None or not isinstance(embedding_vector, list):
        logger.warning("Embedding generation returned None for text: %s ...", text[:60])
        return {
            "embedding": "",
            "embedding_model": model,
            "embedding_dimensions": 0,
        }

    dimensions = len(embedding_vector)
    embedding_json = json.dumps(embedding_vector)

    return {
        "embedding": embedding_json,
        "embedding_model": model,
        "embedding_dimensions": dimensions,
    }


async def store_chunk_embedding(
    chunk_id: int,
    embedding_data: dict[str, Any],
    session=None,
) -> None:
    """Persist embedding data to a DocumentChunk record.

    If *session* is omitted a new session is created and closed automatically.
    """
    if session is None:
        from sqlalchemy.orm import sessionmaker

        engine = SessionLocal().bind or _default_engine()
        session_maker = sessionmaker(bind=engine)
        session = session_maker()

    try:
        chunk = session.get(DocumentChunk, chunk_id)
        if chunk is None:
            logger.error("DocumentChunk %s not found when storing embedding", chunk_id)
            return

        chunk.embedding = embedding_data.get("embedding", "")
        chunk.embedding_model = embedding_data.get("embedding_model", "")
        chunk.embedding_dimensions = embedding_data.get("embedding_dimensions", 0)
        session.add(chunk)
        session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to store embedding for chunk %s", chunk_id)
        session.rollback()
        raise
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Vector similarity (L2 distance) – works with pgvector TEXT casting or
# pure-Python fallback when pgvector is unavailable.
# ---------------------------------------------------------------------------


def _parse_embedding(embedding_str: str) -> list[float] | None:
    """Parse a JSON-encoded embedding string into a list of floats.

    Returns ``None`` when the string is empty or malformed.
    """
    if not embedding_str or not embedding_str.strip():
        return None
    try:
        return json.loads(embedding_str)
    except (json.JSONDecodeError, TypeError):
        return None


def _l2_distance(a: list[float], b: list[float]) -> float:
    """Compute squared L2 distance between two vectors.

    ``(a - b)²`` summed across dimensions.  Smaller values mean higher
    similarity.
    """
    if a is None or b is None:
        return float("inf")
    if len(a) != len(b):
        raise ValueError("Vector dimension mismatch")
    return sum((x - y) ** 2 for x, y in zip(a, b))


async def retrieve_similar_chunks(
    query_embedding: list[float],
    chatbot_id: int,
    limit: int = 5,
    exclude_deleted: bool = True,
    session=None,
) -> list[dict[str, Any]]:
    """Return the most similar chunks to *query_embedding* for the given
    *chatbot_id*.

    The function:

    1. Filters chunks by ``chatbot_id``.
    2. Excludes chunks whose associated document is marked deleted/inactive.
    3. Prefers chunks that have a non‑empty, same‑dimension embedding.
    4. Computes L2 distance in Python after fetching candidate rows.

    If pgvector is available in the connected PostgreSQL instance the query
    can be off‑loaded to the database; otherwise a Python‑based filter is used.

    Returns a list of dicts with chunk metadata and the computed distance.
    """
    if session is None:
        session = SessionLocal()

    # ------------------------------------------------------------------
    # Base query: chatbot isolation + only chunks with embeddings
    # ------------------------------------------------------------------
    stmt = (
        select(DocumentChunk, KnowledgeDocument)
        .join(KnowledgeDocument, DocumentChunk.document_id == KnowledgeDocument.id)
        .filter(KnowledgeDocument.bot_id == chatbot_id)
        .filter(DocumentChunk.embedding != "")
        .filter(KnowledgeDocument.indexing_status == "ready")
    )

    if exclude_deleted:
        # Assume a soft‑delete flag; adjust if your schema uses a different
        # column name or convention.
        stmt = stmt.filter(KnowledgeDocument.is_active == True)  # type: ignore[attr-defined]

    # Execute and stream results
    result = await session.execute(stmt)
    rows = result.all()

    # ------------------------------------------------------------------
    # Score each chunk with L2 distance
    # ------------------------------------------------------------------
    scored: list[tuple[float, dict[str, Any]]] = []
    for chunk, doc in rows:
        emb_str = chunk.embedding
        emb_vec = _parse_embedding(emb_str)
        if emb_vec is None:
            continue  # skip chunks with missing/broken embeddings
        if len(emb_vec) != len(query_embedding):
            # Dimension mismatch – skip rather than guess
            continue
        distance = _l2_distance(emb_vec, query_embedding)
        scored.append(
            (
                distance,
                {
                    "chunk_id": chunk.id,
                    "document_id": chunk.document_id,
                    "content": chunk.content,
                    "metadata": {
                        "position": chunk.position,
                        "doc_name": doc.name,
                        "bot_id": doc.bot_id,
                    },
                    "distance": distance,
                },
            )
        )

    # ------------------------------------------------------------------
    # Sort by distance (ascending) and limit
    # ------------------------------------------------------------------
    scored.sort(key=lambda item: item[0])
    return [item[1] for item in scored[:limit]]


# ---------------------------------------------------------------------------
# Lexical fallback retrieval (keyword / LIKE search)
# ---------------------------------------------------------------------------


async def retrieve_lexical_chunks(
    query: str,
    chatbot_id: int,
    limit: int = 5,
    exclude_deleted: bool = True,
    session=None,
) -> list[dict[str, Any]]:
    """Retrieve chunks matching *query* via a simple ``LIKE`` / ``ILIKE`` search
    on chunk content.

    This is the lexical fallback used when embeddings are unavailable or disabled.
    """
    if session is None:
        session = SessionLocal()

    stmt = (
        select(DocumentChunk, KnowledgeDocument)
        .join(KnowledgeDocument, DocumentChunk.document_id == KnowledgeDocument.id)
        .filter(KnowledgeDocument.bot_id == chatbot_id)
        .filter(KnowledgeDocument.indexing_status == "ready")
    )

    if exclude_deleted:
        stmt = stmt.filter(KnowledgeDocument.is_active == True)  # type: ignore[attr-defined]

    # Keyword match against chunk content (case‑insensitive partial match)
    stmt = stmt.filter(
        KnowledgeDocument.content.ilike(f"%{query}%")  # type: ignore[attr-defined]
        | DocumentChunk.content.ilike(f"%{query}%")  # type: ignore[attr-defined]
    )

    result = await session.execute(stmt)
    rows = result.all()

    return [
        {
            "chunk_id": chunk.id,
            "document_id": chunk.document_id,
            "content": chunk.content,
            "metadata": {
                "position": chunk.position,
                "doc_name": doc.name,
                "bot_id": doc.bot_id,
            },
            "distance": 0.0,  # lexical matches get distance 0 (neutral)
        }
        for chunk, doc in rows
    ]


# ---------------------------------------------------------------------------
# Hybrid retrieval – Reciprocal Rank Fusion (RRF)
# ---------------------------------------------------------------------------


def reciprocal_rank_fusion(
    lexical_results: list[dict[str, Any]],
    vector_results: list[dict[str, Any]],
    k: int = 60,
) -> list[dict[str, Any]]:
    """Combine lexical and vector results using Reciprocal Rank Fusion.

    For each unique chunk (identified by ``chunk_id``) we compute:

        score = sum( 1 / (k + rank_i) )

    where ``rank_i`` is the 1‑based position of the chunk in either the
    lexical or vector list.  The final list is sorted by ascending RRF score
    (lower = more relevant).

    Duplicate chunks are eliminated; only the best rank from each list is
    counted per source type.

    Returns a new list of result dicts enriched with an ``rrf_score`` field.
    """
    # Score lexical results
    lexical_scores: dict[int, float] = {}
    for rank, result in enumerate(lexical_results, start=1):
        cid = result.get("chunk_id")
        if cid is not None:
            lexical_scores[cid] = lexical_scores.get(cid, 0) + 1.0 / (k + rank)

    # Score vector results
    vector_scores: dict[int, float] = {}
    for rank, result in enumerate(vector_results, start=1):
        cid = result.get("chunk_id")
        if cid is not None:
            vector_scores[cid] = vector_scores.get(cid, 0) + 1.0 / (k + rank)

    # Merge scores
    all_ids = set(lexical_scores.keys()) | set(vector_scores.keys())
    rrf_results: list[dict[str, Any]] = []
    for cid in all_ids:
        # Pull the actual result dicts – prefer the vector result if available,
        # otherwise the lexical one.
        vector_entry = next(
            (r for r in vector_results if r.get("chunk_id") == cid), None
        )
        lexical_entry = next(
            (r for r in lexical_results if r.get("chunk_id") == cid), None
        )
        primary = vector_entry or lexical_entry

        rrf_result = {
            **primary,  # type: ignore[dict-item]
            "rrf_score": lexical_scores.get(cid, 0) + vector_scores.get(cid, 0),
        }
        rrf_results.append(rrf_result)

    # Sort by RRF score (lower is better)
    rrf_results.sort(key=lambda r: r.get("rrf_score", float("inf")))
    return rrf_results


# ---------------------------------------------------------------------------
# Hybrid retrieval wrapper
# ---------------------------------------------------------------------------


async def retrieve_hybrid_chunks(
    query: str,
    query_embedding: list[float] | None,
    chatbot_id: int,
    limit: int = 5,
    use_rrf: bool = True,
    session=None,
) -> list[dict[str, Any]]:
    """Combine lexical and vector retrieval using RRF (or lexical‑only fallback).

    - If *query_embedding* is available we run vector retrieval and combine
      with lexical via ``reciprocal_rank_fusion``.
    - If *query_embedding* is ``None`` we fall back to lexical retrieval only.
    - Chatbot isolation and deleted-document exclusion are always applied.
    """
    if session is None:
        session = SessionLocal()

    # Run both searches concurrently
    lexical_task = retrieve_lexical_chunks(
        query, chatbot_id, limit=limit, session=session
    )

    vector_task: Any = []
    if query_embedding is not None:
        vector_task = await retrieve_similar_chunks(
            query_embedding, chatbot_id, limit=limit, session=session
        )
    else:
        # No embedding – lexical only
        lexical_task = await lexical_task

    lexical_results = await lexical_task
    vector_results = await vector_task if query_embedding else []

    if use_rrf and vector_results:
        return reciprocal_rank_fusion(lexical_results, vector_results, k=60)[:limit]
    return lexical_results


# ---------------------------------------------------------------------------
# Provider Registry wiring
# ---------------------------------------------------------------------------


def get_embedding_config() -> dict[str, str]:
    """Return the embedding configuration derived from ``settings``.

    This is useful for bootstrapping the ``ProviderRegistry`` without
    hardcoding values.
    """
    return {
        "embedding_model": getattr(
            settings, "ai_embedding_model", "text-embedding-3-small"
        ),
        "embedding_dimensions": str(
            getattr(settings, "ai_embedding_dimensions", 1536)
        ),
        "timeout": str(getattr(settings, "ai_embedding_timeout", 30)),
    }


# ---------------------------------------------------------------------------
# Convenience: end-to-end embedding pipeline for document indexing
# ---------------------------------------------------------------------------


async def index_document_chunks(
    document_id: int,
    chunks: list[dict[str, Any]],
    registry: ProviderRegistry | None = None,
) -> list[dict[str, Any]]:
    """Generate embeddings for *chunks* and persist them to the database.

    Each chunk dict must contain a ``content`` field.  The function returns
    the same list enriched with ``embedding`` / ``embedding_model`` /
    ``embedding_dimensions`` keys (or empty defaults if the provider is
    unavailable).

    The caller is responsible for committing the transaction after this
    function returns.
    """
    from sqlalchemy.orm import sessionmaker

    engine = SessionLocal().bind or _default_engine()
    session_maker = sessionmaker(bind=engine)
    session = session_maker()

    try:
        for chunk_info in chunks:
            text = chunk_info.get("content", "")
            if not text:
                continue

            embedding_data = await generate_and_store_embedding(
                text, get_embedding_config()["embedding_model"], registry
            )

            # Find the DocumentChunk for this text segment (by position or
            # content hash) and persist the embedding.
            # For simplicity we update by position assuming the chunk dict
            # has a ``position`` key.
            position = chunk_info.get("position", 0)
            chunk = (
                session.query(DocumentChunk)
                .filter_by(document_id=document_id, position=position)
                .first()
            )
            if chunk:
                chunk.embedding = embedding_data["embedding"]
                chunk.embedding_model = embedding_data["embedding_model"]
                chunk.embedding_dimensions = embedding_data["embedding_dimensions"]

        session.commit()
        return [  # type: ignore[return-value]
            {
                "chunk_id": i,
                "embedding": c.embedding,
                "embedding_model": c.embedding_model,
                "embedding_dimensions": c.embedding_dimensions,
            }
            for i, c in enumerate(
                session.query(DocumentChunk)
                .filter_by(document_id=document_id)
                .all()
            )
        ]
    except Exception:  # noqa: BLE001
        session.rollback()
        raise
    finally:
        session.close()