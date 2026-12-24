#!/usr/bin/env bash
# backup_config.sh
# Backs up deployment configuration (env files, compose files)

set -euo pipefail

BACKUP_DIR="${1:-/backups/config}"
PROJECT_DIR="${PROJECT_DIR:-$(pwd)}"
TIMESTAMP=$(date -u +"%Y%m%d_%H%M%S")
BACKUP_FILE="${BACKUP_DIR}/flowforge_config_${TIMESTAMP}.tar.gz"

mkdir -p "${BACKUP_DIR}"

# Files to include (adjust for your deployment)
tar -czf "${BACKUP_FILE}" -C "${PROJECT_DIR}" \
    .env \
    docker-compose.yml \
    docker-compose.dev.yml \
    docker-compose.staging.yml \
    docker-compose.postgres.yml \
    .github/workflows/ci.yml \
    2>/dev/null || true

echo "Config backup: ${BACKUP_FILE}"