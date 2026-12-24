#!/usr/bin/env bash
# backup_volume.sh
# Backs up PostgreSQL data volume using temporary container

set -euo pipefail

VOLUME_NAME="${1:-flowforge_postgres_data}"
BACKUP_DIR="${2:-/backups/volumes}"
TIMESTAMP=$(date -u +"%Y%m%d_%H%M%S")
BACKUP_FILE="${BACKUP_DIR}/${VOLUME_NAME}_${TIMESTAMP}.tar.gz"

mkdir -p "${BACKUP_DIR}"

# Stop postgres to ensure consistency (optional but recommended)
# docker compose stop postgres

# Backup volume using temporary alpine container
docker run --rm \
    -v "${VOLUME_NAME}:/source:ro" \
    -v "${BACKUP_DIR}:/backup" \
    alpine:3.20 \
    tar -czf "/backup/$(basename "${BACKUP_FILE}")" -C /source .

# docker compose start postgres

echo "Volume backup: ${BACKUP_FILE}"