# FlowForge — Phase 3.2: Real Vector Retrieval & RAG Validation
## Execution Plan

### Task 1: Fix Configuration Gap — Add AI_EMBEDDING_TIMEOUT to app/config.py
**What needs to be changed:**
- Add `ai_embedding_timeout: int = 30` field to the `Settings` class in `app/config.py`
- The field should have a sensible default (30 seconds) and be documented

**Expected outcome:**
- `settings.ai_embedding_timeout` will be available throughout the codebase
- The `embed_text()` and `embed_text_batch()` methods in `OpenAIProvider` will use the configured timeout instead of potentially failing
- No more `AttributeError` when embedding code path is exercised

**Dependencies:** None

**Code change:**
```python
ai_embedding_timeout: int = Field(default=30, gt=0, le=300)
```
Add to the Settings class in app/config.py

---

### Task 2: Enable PostgreSQL Integration Tests
**What needs to be changed:**
- Modify `test_postgres_integration.py` to default to a safe SQLite-based test when `FLOWFORGE_TEST_DATABASE_URL` is not set
- The test should use the local dev PostgreSQL when `FLOWFORGE_TEST_DATABASE_URL=1` or `RUN_POSTGRES_TESTS=1` is set
- Update `conftest.py` to respect the new environment variable

**Expected outcome:**
- Unit tests remain safe without PostgreSQL (default behavior unchanged)
- When `RUN_POSTGRES_TESTS=1` is set, the PostgreSQL integration test runs against the dev database
- The test verifies database connectivity, pgvector extension, vector column compatibility, similarity operations, and migrations

**Dependencies:** None (standalone change)

**Key changes:**
1. In `test_postgres_integration.py`: Add `RUN_POSTGRES_TESTS` env var check that defaults to skipping
2. In `conftest.py`: Add `RUN_POSTGRES_TESTS` environment variable support
3. The test should connect to `postgresql://flowforge_dev:devpassword@localhost:5432/flowforge_dev` when enabled

---

### Task 3: Implement Real Vector Persistence
**What needs to be changed:**
- Update `app/models.py` `DocumentChunk.embedding` field to support pgvector natively when using PostgreSQL, while maintaining SQLite compatibility
- Add embedding model metadata column (e.g., `embedding_model`, `embedding_dimensions`)
- Add vector dimension validation

**Two approaches:**
1. **Keep embedding as Text, add pgvector cast**: Keep `embedding: Mapped[str] = mapped_column(Text, default="")` as-is. When pgvector is available, cast to `::vector` at query time. This is the simplest approach and already works.
2. **Use SQLAlchemy pgvector type**: Import `pgvector` type and use it conditionally.

**Recommended approach (Task 3a):** Keep the Text column as-is (preserves SQLite compatibility) but add a utility function that casts to vector when pgvector is available.

**Expected outcome:**
- `DocumentChunk.embedding` stores text-encoded vectors
- When pgvector is available, `embedding::vector` works for similarity search
- When using SQLite, embedding is stored as text (no vector operations)
- Embedding model name and dimensions are tracked

**Code changes needed:**
1. `app/models.py`: Add `embedding_model: Mapped[str | None] = mapped_column(String(100), nullable=True)` and `embedding_dimensions: Mapped[int | None] = mapped_column(Integer, nullable=True)` to `DocumentChunk`
2. Add utility function `get_vector_cast(column)` that returns `column::vector` for PG or `column` for SQLite
3. Keep `embedding: Mapped[str] = mapped_column(Text, default="")` as-is

**Dependencies:** Task 1 (AI_EMBEDDING_TIMEOUT must be configured first)

---

### Task 4: Implement Actual Vector Retrieval
**What needs to be changed:**
- Update `app/ai.py` vector retrieval functions to actually use pgvector similarity search
- Modify `hybrid_context()` to perform real vector similarity when embeddings are available
- Modify `generate_answer()` to use vector embeddings for the question and chunks

**Current state:**
- `hybrid_context()` does generate question and chunk embeddings via `embed_text()`, but uses cosine_similarity (Python float calculation) rather than PostgreSQL `<->` operator
- The similarity threshold of 0.72 is hardcoded

**Expected outcome:**
- Vector retrieval uses PostgreSQL `<->` (L2 distance) operator for similarity
- Results are properly filtered by `bot_id` and document status
- Chunks with `None` embeddings are gracefully skipped
- Empty results are handled without crashing

**Code changes needed:**
1. In `app/ai.py` `_build_vector_context()` or similar: Use SQLAlchemy `text()` with `<->` operator instead of Python cosine similarity
2. Filter by `KnowledgeDocument.bot_id` and `KnowledgeDocument.indexing_status == "ready"`
3. Respect `limit` parameter
4. Return chunk metadata (content, source document, position)

**Dependencies:** Task 1 (configuration), Task 3 (vector persistence infrastructure)

---

### Task 5: Connect ProviderRegistry to Retrieval Pipeline
**What needs to be changed:**
- Ensure `ProviderRegistry` is consistently used throughout `ai.py`
- Make sure `generate_answer()` and `hybrid_context()` use the registered provider rather than hardcoded OpenAI calls
- Validate provider configuration at startup

**Current state:**
- `provider_registry = ProviderRegistry()` is module-level
- `if settings.openai_api_key: register_provider(OpenAIProvider())` at module load
- `get_provider()` and `available_providers()` are defined but may not be used consistently

**Expected outcome:**
- All embedding generation goes through `get_provider()` → provider registry
- If no provider is configured, system consistently falls back to lexical `relevant_context()`
- Provider errors are normalized and don't crash the application
- Missing credentials activate the documented lexical fallback

**Code changes needed:**
1. Verify all `embed_text()` calls use `get_provider()` or `get_provider(provider_name)`
2. Ensure `hybrid_context()` uses `get_provider()` at the start
3. Add startup validation that logs provider status
4. Ensure `generate_answer()` checks provider availability before attempting chat completion

**Dependencies:** Task 1 (AI_EMBEDDING_TIMEOUT configured)

---

### Task 6: Implement and Evaluate Hybrid Ranking
**What needs to be changed:**
- Evaluate whether the current 0.72 cosine similarity threshold is justified
- Implement a documented ranking approach
- Consider Reciprocal Rank Fusion (RRF) as an alternative

**Current state:**
- `hybrid_context()` uses a hardcoded 0.72 threshold
- No empirical evaluation of the threshold

**Expected outcome:**
- Document the current threshold rationale (or lack thereof)
- If RRF is adopted, implement it with documented formula
- Provide a configurable threshold (via settings) rather than hardcoded
- Create synthetic evaluation dataset to validate ranking quality

**RRF Formula:** `score = sum(1 / (rank + k))` for each rank where the chunk appears, with `k = 60` as typical default

**Code changes needed:**
1. In `app/config.py`: Add `hybrid_similarity_threshold: float = Field(default=0.72, ge=0.0, le=1.0)`
2. In `app/ai.py`: Use the configurable threshold from `settings.hybrid_similarity_threshold`
3. Optionally implement RRF as an alternative strategy
4. Create synthetic test dataset in `tests/fixtures/rag_eval/`

**Dependencies:** Task 1 (configuration)

---

### Task 7: Vector Index and Performance
**What needs to be changed:**
- Evaluate whether a pgvector index is needed
- If justified, create an Alembic migration to add an index
- Consider HNSW (optimal for low latency, high recall) or IVFFlat (better for larger datasets)

**Current state:**
- No vector index on `document_chunks` table
- Similarity search would be sequential scan

**Expected outcome:**
- If dataset size < 10,000 chunks: no index needed (sequential scan is fast enough)
- If dataset size > 10,000 chunks: add IVFFlat index with `hnsw` or `ivfflat` opclass
- Index migration is created but not applied to production (per constraints)
- Migration validated against dev/test database

**Code changes needed:**
1. In `alembic/versions/`: Create migration adding `opclass_using ('vector_l2_ops')` index on `document_chunks.embedding`
2. Only create migration if benchmarking justifies it
3. Document the decision in the Phase 3.2 report

**Dependencies:** Task 3 (vector persistence), Task 4 (vector retrieval)

---

### Task 8: Provider Reliability Tests
**What needs to be changed:**
- Add deterministic tests for provider failure scenarios
- Use mocked HTTP responses for: timeout, 401, 429, 500, invalid response, connection failure
- Add opt-in live integration tests that require explicit `OPENAI_API_KEY`

**Expected outcome:**
- Unit tests that mock `httpx.AsyncClient` and verify graceful fallback
- Tests that verify `embed_text()` returns `None` on 401/429/500
- Tests that verify retry behavior is bounded
- Live tests are gated behind `OPENAI_API_KEY` env var and marked with `@pytest.mark.integration`

**Code changes needed:**
1. In `tests/`: Add `test_provider_reliability.py` with mocked HTTP tests
2. Add `conftest.py` support for mock HTTP responses
3. Gate live tests behind environment variable
4. Ensure unit tests never make real API calls

**Dependencies:** Task 1 (configuration)

---

### Task 9: Observability
**What needs to be changed:**
- Add safe metrics for: embedding success/failure, retrieval strategy, retrieval latency, number of retrieved chunks, provider request latency, provider error categories, token usage where available
- Ensure no API keys, full conversations, or sensitive document contents are logged

**Expected outcome:**
- Metrics are tracked but not logged by default (or logged with redactions)
- Embedding generation success/failure counted
- Retrieval strategy recorded per request
- Chunk count reported
- Provider latency measured and reported (without exposing credentials)

**Code changes needed:**
1. In `app/metrics.py` (create new file or add to existing): Add counters and timers
2. In `app/ai.py`: Wrap embed_text and chat completion with metric collection
3. Ensure all logging redacts sensitive data
4. Add Prometheus metrics or simple in-process counters

**Dependencies:** Task 1 (configuration)

---

### Task 10: Testing and Validation
**What needs to be run:**
1. Complete backend unit test suite: `python -m pytest tests/ -v`
2. PostgreSQL integration tests (with `RUN_POSTGRES_TESTS=1`)
3. pgvector retrieval tests
4. RAG evaluation suite: `python -m pytest tests/test_rag_eval.py -v`
5. Provider failure tests
6. Frontend tests if affected

**Expected results:**
- Unit tests: all passing (63 passed, 1 skipped as before)
- PostgreSQL integration tests: passing when `RUN_POSTGRES_TESTS=1`
- RAG evaluation: metrics reported for lexical, vector, and hybrid strategies
- Provider failure: all mocked tests pass

**Reporting:** Distinguish between unit tests, database integration tests, live provider tests, and empirical RAG evaluation. Do not report live provider functionality as validated if no real credentials were available.

**Dependencies:** All previous tasks

---

### Task 11: Deliverables — Create docs/reports/PHASE_3_2_IMPLEMENTATION_REPORT.md
**What needs to be included:**
- Configuration improvements (AI_EMBEDDING_TIMEOUT, hybrid_similarity_threshold)
- PostgreSQL integration test results
- Vector storage architecture (Text column + pgvector cast approach)
- Actual vector retrieval implementation
- ProviderRegistry integration status
- Hybrid ranking methodology and evaluation results
- RAG evaluation metrics
- Indexing and performance decisions
- Provider reliability tests
- Observability implementation
- Remaining limitations
- Updated feature matrix and completion roadmap based on actual evidence

**Expected outcome:**
- Comprehensive report documenting all Phase 3.2 work
- Feature matrix updated where supported by implementation evidence
- Completion roadmap updated with remaining items
- All code and documentation in English

**Dependencies:** All previous tasks completed
