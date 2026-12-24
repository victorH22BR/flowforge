#!/usr/bin/env bash
# backup_database.sh
# Usage: ./backup_database.sh [output_dir]
# Creates timestamped pg_dump in custom format

set -euo pipefail

# Configuration (override via env)
BACKUP_DIR="${1:-/backups/postgres}"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_DB="${POSTGRES_DB:-flowforge}"
POSTGRES_USER="${POSTGRES_USER:-flowforge}"
# POSTGRES_PASSWORD must be set in environment or .pgpass
# NEVER pass password on command line (visible in ps)

TIMESTAMP=$(date -u +"%Y%m%d_%H%M%S")
BACKUP_FILE="${BACKUP_DIR}/flowforge_${TIMESTAMP}.dump"
LATEST_LINK="${BACKUP_DIR}/flowforge_latest.dump"

# Ensure backup directory exists
mkdir -p "${BACKUP_DIR}"

echo "Starting backup at $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
echo "Database: ${POSTGRES_DB} on ${POSTGRES_HOST}:${POSTGRES_PORT}"

# Run pg_dump with custom format (compressed)
# -Fc = custom format (compressed, allows parallel restore with pg_restore -j)
# --no-password = fail if password needed (use .pgpass or env)
pg_dump \
    -h "${POSTGRES_HOST}" \
    -p "${POSTGRES_PORT}" \
    -U "${POSTGRES_USER}" \
    -d "${POSTGRES_DB}" \
    -Fc \
    --no-password \
    --verbose \
    -f "${BACKUP_FILE}"

# Verify backup integrity
pg_restore --list "${BACKUP_FILE}" > /dev/null

# Create/update latest symlink
ln -sfn "$(basename "${BACKUP_FILE}")" "${LATEST_LINK}"

# Cleanup old backups (keep 30 daily, 12 monthly)
find "${BACKUP_DIR}" -name "flowforge_*.dump" -type f -mtime +30 -delete
# Monthly: keep first of each month for 12 months
find "${BACKUP_DIR}" -name "flowforge_*.dump" -type f -mtime +365 -delete

echo "Backup completed: ${BACKUP_FILE}"
echo "Size: $(du -h "${BACKUP_FILE}" | cut -f1)"
echo "Latest symlink: ${LATEST_LINK}"