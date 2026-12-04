#!/bin/bash
set -e

cd "$(dirname "$0")"

REPO_URL="https://github.com/licentedetopromania/CAN_UDS_Monitor.git"
BRANCH="main"

mkdir -p backups

TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
BACKUP="backups/backup_before_sync_${TIMESTAMP}.tar.gz"

echo "1. Creez backup complet..."
tar -czf "$BACKUP" \
    --exclude='./.git' \
    --exclude='./backups' \
    --exclude='./.venv*' \
    --exclude='*/__pycache__' \
    .

echo "2. Verific GitHub..."
git remote get-url origin >/dev/null 2>&1 || \
    git remote add origin "$REPO_URL"

git fetch origin

echo "3. Sincronizez TOATE fișierele cu GitHub..."
git reset --hard "origin/$BRANCH"

echo ""
echo "SINCRONIZARE COMPLETĂ!"
echo "Backup: $BACKUP"
echo "Branch: $BRANCH"
echo ""
git status --short
