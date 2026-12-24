#!/usr/bin/env bash
# verify_restore.sh
# Usage: ./verify_restore.sh [target_db]

set -euo pipefail

TARGET_DB="${1:-flowforge}"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_USER="${POSTGRES_USER:-flowforge}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-devpassword}"

# Get PostgreSQL container ID
POSTGRES_CONTAINER=$(docker ps --filter "name=postgres" --filter "status=running" --format "{{.ID}}" | head -n1)
if [[ -z "${POSTGRES_CONTAINER}" ]]; then
    echo "ERROR: No running PostgreSQL container found"
    exit 1
fi

PSQL_CMD="docker exec -e PGPASSWORD=${POSTGRES_PASSWORD} ${POSTGRES_CONTAINER} psql -h localhost -U ${POSTGRES_USER} -d ${TARGET_DB}"

echo "Verifying restore of database: ${TARGET_DB}"
echo "Using container: ${POSTGRES_CONTAINER}"

# 1. Check tables exist
echo "1. Checking core tables..."
${PSQL_CMD} -c "
    SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;
"

# 2. Check row counts
echo "2. Checking row counts..."
${PSQL_CMD} -c "
    SELECT 'users' AS table, COUNT(*) FROM users
    UNION ALL SELECT 'chatbots', COUNT(*) FROM chatbots
    UNION ALL SELECT 'knowledge_documents', COUNT(*) FROM knowledge_documents
    UNION ALL SELECT 'document_chunks', COUNT(*) FROM document_chunks
    UNION ALL SELECT 'document_index_jobs', COUNT(*) FROM document_index_jobs
    UNION ALL SELECT 'conversations', COUNT(*) FROM conversations
    UNION ALL SELECT 'messages', COUNT(*) FROM messages
    UNION ALL SELECT 'rate_limit_buckets', COUNT(*) FROM rate_limit_buckets
    UNION ALL SELECT 'widget_capability_tokens', COUNT(*) FROM widget_capability_tokens;
"

# 3. Check document integrity (content not null)
echo "3. Checking document content integrity..."
${PSQL_CMD} -c "
    SELECT 
        COUNT(*) AS total_docs,
        COUNT(content) AS docs_with_content,
        SUM(LENGTH(content)) AS total_chars
    FROM knowledge_documents;
"

# 4. Check embedding integrity
echo "4. Checking embedding integrity..."
${PSQL_CMD} -c "
    SELECT 
        COUNT(*) AS total_chunks,
        COUNT(embedding) AS chunks_with_embedding,
        COUNT(CASE WHEN embedding != '' THEN 1 END) AS chunks_with_nonempty_embedding
    FROM document_chunks;
"

# 5. Check foreign key integrity
echo "5. Checking foreign key constraints..."
${PSQL_CMD} -c "
    SELECT conname, conrelid::regclass, confrelid::regclass
    FROM pg_constraint
    WHERE contype = 'f' AND connamespace = 'public'::regnamespace;
"

# 6. Test API health (if API running)
echo "6. Testing API health (if available)..."
curl -sf http://localhost:8000/health/ready | jq . 2>/dev/null || echo "API not reachable (expected if not running)"

echo "Verification complete."