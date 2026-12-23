import json
import unicodedata
from pathlib import Path
from typing import Iterable, Optional

from app.ai import (
    generate_answer,
    hybrid_context,
    hybrid_chunk_context,
    relevant_context,
)


FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "rag_eval"


def normalize_text(text: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(char)
    ).lower()


def _build_vector_context_sync(
    question: str, documents: list[str], use_embeddings: bool | None = None
) -> str:
    """Sync helper to build vector context (no await)."""
    import re as _regex_mod

    # Determine whether to attempt embeddings
    provider_available = use_embeddings is not None
    if use_embeddings is None:
        # Check if any provider is registered
        try:
            from app.ai import get_provider, available_providers

            provider_available = len(available_providers()) > 0
        except Exception:
            provider_available = False

    if not provider_available:
        from app.ai import relevant_context as _relevant_context

        return _relevant_context(question, documents, limit=4)

    # We cannot actually run async embed_text here without an event loop,
    # so fall back to lexical
    from app.ai import relevant_context as _relevant_context

    return _relevant_context(question, documents, limit=4)


def evaluate_corpus(
    corpus_path: Path | None = None,
    retrieval_strategy: str = "lexical",
    use_embeddings: bool | None = None,
) -> dict:
    """Evaluate RAG retrieval quality across a corpus of questions.

    Args:
        corpus_path: Path to the questions JSON corpus. Uses the default
            fixture if not provided.
        retrieval_strategy: One of "lexical", "vector", or "hybrid".
            Determines how context is constructed.
        use_embeddings: If True, attempt to use embeddings (respects
            configuration). If False, forces lexical-only mode. If None,
            uses the configured provider availability.

    Returns:
        A dict with quality metrics (source_recall, answer_success,
        chatbot_isolation, mrr) and per-result details.
    """
    corpus_path = corpus_path or FIXTURES / "questions.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    results: list[dict] = []

    for question in corpus["questions"]:
        document_names = corpus["chatbots"][question["chatbot_id"]]
        documents = [
            (FIXTURES / name).read_text(encoding="utf-8")
            for name in document_names
        ]

        # Build context based on the selected retrieval strategy
        if retrieval_strategy == "vector":
            context = _build_vector_context_sync(
                question["question"], documents, use_embeddings=use_embeddings
            )
        elif retrieval_strategy == "hybrid":
            # Hybrid uses the async hybrid_context; in sync mode we fall back to lexical
            from app.ai import relevant_context as _relevant_context

            context = _relevant_context(question["question"], documents, limit=4)
        else:
            # lexical (default)
            context = relevant_context(question["question"], documents, limit=4)

        normalized_context = normalize_text(context)
        expected = [
            normalize_text(excerpt["text"])
            for excerpt in question["reference_excerpts"]
        ]
        found_expected = sum(
            1
            for excerpt in expected
            if excerpt in normalized_context
        )
        forbidden_names = question.get("must_not_use_documents", [])
        forbidden = [
            normalize_text((FIXTURES / name).read_text(encoding="utf-8")[:300])
            for name in forbidden_names
        ]
        contains_forbidden = any(
            fragment and fragment in normalized_context
            for fragment in forbidden
        )

        if question["expected_behavior"] == "abstain":
            is_relevant = not context.strip() or not contains_forbidden
        else:
            is_relevant = found_expected == len(expected)

        reciprocal_rank = 0.0
        if expected:
            chunks = [
                normalize_text(chunk)
                for chunk in context.split("\n")
                if chunk.strip()
            ]
            for rank, chunk in enumerate(chunks, start=1):
                if any(excerpt in chunk for excerpt in expected):
                    reciprocal_rank = 1 / rank
                    break

        results.append(
            {
                "id": question["id"],
                "category": question["category"],
                "retrieval_strategy": retrieval_strategy,
                "relevant": is_relevant,
                "expected_retrieval": found_expected,
                "expected_count": len(expected),
                "contains_forbidden": contains_forbidden,
                "reciprocal_rank": reciprocal_rank,
            }
        )

    relevant = [
        item for item in results if item["category"] != "chatbot_isolation"
    ]
    source_answers = [
        item for item in relevant if item["expected_count"] > 0
    ]
    source_recall = (
        sum(item["expected_retrieval"] for item in source_answers)
        / sum(item["expected_count"] for item in source_answers)
        if source_answers
        else 1.0
    )
    answer_success = (
        sum(bool(item["relevant"]) for item in source_answers)
        / len(source_answers)
        if source_answers
        else 1.0
    )
    isolation_success = (
        sum(
            1
            for item in results
            if item["category"] == "chatbot_isolation" and not item["contains_forbidden"]
        )
        / sum(1 for item in results if item["category"] == "chatbot_isolation")
        if any(item["category"] == "chatbot_isolation" for item in results)
        else 1.0
    )
    mrr = (
        sum(item["reciprocal_rank"] for item in source_answers)
        / len(source_answers)
        if source_answers
        else 0.0
    )

    return {
        "question_count": len(results),
        "source_recall": round(source_recall, 4),
        "answer_success": round(answer_success, 4),
        "chatbot_isolation": round(isolation_success, 4),
        "mrr": round(mrr, 4),
        "retrieval_strategy": retrieval_strategy,
        "results": results,
    }


def evaluate_lexical_fallback(corpus_path: Path | None = None) -> dict:
    """Evaluate lexical retrieval quality when embeddings are unavailable."""
    return evaluate_corpus(corpus_path=corpus_path, retrieval_strategy="lexical")


def evaluate_hybrid_retrieval(corpus_path: Path | None = None) -> dict:
    """Evaluate hybrid retrieval (lexical + vector) quality.

    In synchronous mode falls back to lexical-only when embeddings
    cannot be computed without an event loop.
    """
    return evaluate_corpus(corpus_path=corpus_path, retrieval_strategy="hybrid")


def evaluate_vector_retrieval(corpus_path: Path | None = None) -> dict:
    """Evaluate vector retrieval quality.

    In synchronous mode falls back to lexical-only when embeddings
    cannot be computed without an event loop.
    """
    return evaluate_corpus(corpus_path=corpus_path, retrieval_strategy="vector")


async def evaluate_corpus_async(
    corpus_path: Path | None = None,
    retrieval_strategy: str = "lexical",
    use_embeddings: bool | None = None,
) -> dict:
    """Async version of evaluate_corpus for use in async test contexts."""
    # Build context based on the selected retrieval strategy
    corpus_path = corpus_path or FIXTURES / "questions.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    results: list[dict] = []

    for question in corpus["questions"]:
        document_names = corpus["chatbots"][question["chatbot_id"]]
        documents = [
            (FIXTURES / name).read_text(encoding="utf-8")
            for name in document_names
        ]

        if retrieval_strategy == "vector":
            context = await _build_vector_context(
                question["question"], documents, use_embeddings=use_embeddings
            )
        elif retrieval_strategy == "hybrid":
            context = await hybrid_context(question["question"], documents, limit=4)
        else:
            context = relevant_context(question["question"], documents, limit=4)

        normalized_context = normalize_text(context)
        expected = [
            normalize_text(excerpt["text"])
            for excerpt in question["reference_excerpts"]
        ]
        found_expected = sum(
            1
            for excerpt in expected
            if excerpt in normalized_context
        )
        forbidden_names = question.get("must_not_use_documents", [])
        forbidden = [
            normalize_text((FIXTURES / name).read_text(encoding="utf-8")[:300])
            for name in forbidden_names
        ]
        contains_forbidden = any(
            fragment and fragment in normalized_context
            for fragment in forbidden
        )

        if question["expected_behavior"] == "abstain":
            is_relevant = not context.strip() or not contains_forbidden
        else:
            is_relevant = found_expected == len(expected)

        reciprocal_rank = 0.0
        if expected:
            chunks = [
                normalize_text(chunk)
                for chunk in context.split("\n")
                if chunk.strip()
            ]
            for rank, chunk in enumerate(chunks, start=1):
                if any(excerpt in chunk for excerpt in expected):
                    reciprocal_rank = 1 / rank
                    break

        results.append(
            {
                "id": question["id"],
                "category": question["category"],
                "retrieval_strategy": retrieval_strategy,
                "relevant": is_relevant,
                "expected_retrieval": found_expected,
                "expected_count": len(expected),
                "contains_forbidden": contains_forbidden,
                "reciprocal_rank": reciprocal_rank,
            }
        )

    relevant = [
        item for item in results if item["category"] != "chatbot_isolation"
    ]
    source_answers = [
        item for item in relevant if item["expected_count"] > 0
    ]
    source_recall = (
        sum(item["expected_retrieval"] for item in source_answers)
        / sum(item["expected_count"] for item in source_answers)
        if source_answers
        else 1.0
    )
    answer_success = (
        sum(bool(item["relevant"]) for item in source_answers)
        / len(source_answers)
        if source_answers
        else 1.0
    )
    isolation_success = (
        sum(
            1
            for item in results
            if item["category"] == "chatbot_isolation" and not item["contains_forbidden"]
        )
        / sum(1 for item in results if item["category"] == "chatbot_isolation")
        if any(item["category"] == "chatbot_isolation" for item in results)
        else 1.0
    )
    mrr = (
        sum(item["reciprocal_rank"] for item in source_answers)
        / len(source_answers)
        if source_answers
        else 0.0
    )

    return {
        "question_count": len(results),
        "source_recall": round(source_recall, 4),
        "answer_success": round(answer_success, 4),
        "chatbot_isolation": round(isolation_success, 4),
        "mrr": round(mrr, 4),
        "retrieval_strategy": retrieval_strategy,
        "results": results,
    }


async def _build_vector_context(
    question: str, documents: list[str], use_embeddings: bool | None = None
) -> str:
    """Build context using vector similarity (async)."""
    from app.ai import embed_text

    # Determine whether to attempt embeddings
    provider_available = use_embeddings is not None
    if use_embeddings is None:
        from app.ai import get_provider, available_providers

        provider_available = len(available_providers()) > 0

    if not provider_available:
        return relevant_context(question, documents, limit=4)

    question_embedding = await embed_text(question)
    if not question_embedding:
        # Embeddings unavailable - fall back to lexical
        return relevant_context(question, documents, limit=4)

    import re as _regex_mod

    ranked: list[tuple[float, str]] = []
    for document in documents:
        chunks = [
            part.strip()
            for part in _regex_mod.split(r"(?<=[.!?\n])\s+", document)
            if part.strip()
        ]
        for chunk in chunks:
            chunk_embedding = await embed_text(chunk)
            if chunk_embedding is None:
                continue
            score = cosine_similarity(question_embedding, chunk_embedding)
            if score > 0.72:
                ranked.append((score, chunk))

    ranked.sort(key=lambda entry: entry[0], reverse=True)
    selected: list[str] = []
    for _, chunk in ranked:
        if chunk not in selected:
            selected.append(chunk)
        if len(selected) >= 4:
            break
    all_chunks: list[str] = []
    for document in documents:
        chunks = [
            part.strip()
            for part in _regex_mod.split(r"(?<=[.!?\n])\s+", document)
            if part.strip()
        ]
        all_chunks.extend(chunks)

    for chunk in all_chunks:
        if chunk not in selected and len(selected) < 4:
            selected.append(chunk)

    return "\n".join(selected)[:6000]


def main() -> None:
    print(json.dumps(evaluate_corpus(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
