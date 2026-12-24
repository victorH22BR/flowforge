#!/usr/bin/env bash
# restore_database_production.sh
# Usage: ./restore_database_production.sh <backup_file>
# WARNING: OVERWRITES PRODUCTION DATABASE!

set -euo pipefail

BACKUP_FILE="${1:?Backup file required}"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_DB="${POSTGRES_DB:-flowforge}"
POSTGRES_USER="${POSTGRES_USER:-flowforge}"
COMPOSE_FILE="${COMPOSE_FILE:-/opt/flowforge/docker-compose.prod.yml}"

if [[ ! -f "${BACKUP_FILE}" ]]; then
    echo "ERROR: Backup file not found: ${BACKUP_FILE}"
    exit 1
fi

echo "========================================="
echo "PRODUCTION DATABASE RESTORE - DESTRUCTIVE"
echo "========================================="
echo "Backup file: ${BACKUP_FILE}"
echo "Target database: ${POSTGRES_DB} (PRODUCTION)"
echo ""
echo "SAFEGUARDS:"
echo "  1. This will DROP and RECREATE the production database"
echo "  2. All current data will be LOST"
echo "  3. A pre-restore backup will be created first"
echo ""
read -p "Type 'I UNDERSTAND THIS DESTROYS PRODUCTION DATA' to continue: " CONFIRM
if [[ "${CONFIRM}" != "I UNDERSTAND THIS DESTROYS PRODUCTION DATA" ]]; then
    echo "Aborted."
    exit 1
fi

# 1. Create pre-restore backup
PRE_RESTORE_BACKUP="/backups/postgres/pre_restore_$(date -u +%Y%m%d_%H%M%S).dump"
echo "Creating pre-restore backup: ${PRE_RESTORE_BACKUP}"
mkdir -p "$(dirname "${PRE_RESTORE_BACKUP}")"
pg_dump -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc -f "${PRE_RESTORE_BACKUP}"
echo "Pre-restore backup saved."

# 2. Stop API to prevent connections
echo "Stopping API service..."
docker compose -f "${COMPOSE_FILE}" stop api

# 3. Terminate existing connections
echo "Terminating existing connections..."
psql -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" -U "${POSTGRES_USER}" -d postgres -c "
    SELECT pg_terminate_backend(pid)
    FROM pg_stat_activity
    WHERE datname = '${POSTGRES_DB}' AND pid <> pg_backend_pid();
"

# 4. Drop and recreate database
echo "Dropping and recreating database..."
psql -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" -U "${POSTGRES_USER}" -d postgres -c "DROP DATABASE IF EXISTS ${POSTGRES_DB};"
psql -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" -U "${POSTGRES_USER}" -d postgres -c "CREATE DATABASE ${POSTGRES_DB};"

# 5. Restore
echo "Restoring from backup..."
pg_restore \
    -h "${POSTGRES_HOST}" \
    -p "${POSTGRES_PORT}" \
    -U "${POSTGRES_USER}" \
    -d "${POSTGRES_DB}" \
    -j 2 \
    --no-password \
    --verbose \
    "${BACKUP_FILE}"

# 6. Run migrations (in case backup is from older schema)
echo "Running migrations..."
docker compose -f "${COMPOSE_FILE}" run --rm migrate

# 7. Start API
echo "Starting API service..."
docker compose -f "${COMPOSE_FILE}" up -d api

# 8. Verify
sleep 5
curl -f http://localhost:8000/health/ready || {
    echo "ERROR: Health check failed after restore!"
    exit 1
}

echo "========================================="
echo "PRODUCTION RESTORE COMPLETED SUCCESSFULLY"
echo "========================================="
echo "Pre-restore backup: ${PRE_RESTORE_BACKUP}"
echo "Restored from: ${BACKUP_FILE}"