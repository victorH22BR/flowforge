#!/usr/bin/env bash
# restore_database.sh
# Usage: ./restore_database.sh <backup_file> [target_db]
# WARNING: DESTROYS existing data in target database!

set -euo pipefail

BACKUP_FILE="${1:?Backup file required}"
TARGET_DB="${2:-flowforge_restore_$(date +%s)}"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_USER="${POSTGRES_USER:-flowforge}"
# POSTGRES_PASSWORD from env or .pgpass

if [[ ! -f "${BACKUP_FILE}" ]]; then
    echo "ERROR: Backup file not found: ${BACKUP_FILE}"
    exit 1
fi

echo "========================================="
echo "DATABASE RESTORE - DESTRUCTIVE OPERATION"
echo "========================================="
echo "Backup file: ${BACKUP_FILE}"
echo "Target database: ${TARGET_DB}"
echo "Host: ${POSTGRES_HOST}:${POSTGRES_PORT}"
echo ""
read -p "This will CREATE a NEW database '${TARGET_DB}' and restore into it. Continue? (yes/no): " CONFIRM
if [[ "${CONFIRM}" != "yes" ]]; then
    echo "Aborted."
    exit 1
fi

# Create target database (or use existing with --clean)
createdb -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" -U "${POSTGRES_USER}" "${TARGET_DB}" || true

echo "Restoring..."
pg_restore \
    -h "${POSTGRES_HOST}" \
    -p "${POSTGRES_PORT}" \
    -U "${POSTGRES_USER}" \
    -d "${TARGET_DB}" \
    -j 2 \
    --no-password \
    --verbose \
    "${BACKUP_FILE}"

echo "Restore completed to database: ${TARGET_DB}"
echo "Verify with: psql -h ${POSTGRES_HOST} -U ${POSTGRES_USER} -d ${TARGET_DB} -c '\dt'"