#!/usr/bin/env bash
# Daily PostgreSQL backup for E-Parking v2
# Called by systemd timer: parking-backup.timer
#
# Output is pg_dump custom format (.dump). Restore with:
#   sudo -u postgres pg_restore --clean --if-exists -d parking parking_YYYYMMDD_HHMMSS.dump
#
# Optional off-box copy (set in .env), run after each verified dump:
#   BACKUP_COPY_DIR=/media/usb-backup        mounted disk, writable by user parking
#   BACKUP_RSYNC_TARGET=user@host:/path/     ssh key in /home/parking/.ssh (no passphrase)
# Any failure exits non-zero, so the unit fails and the site monitor alerts.
set -euo pipefail

# Load environment
if [ -f /opt/parking-system-v2/.env ]; then
    set -a
    source /opt/parking-system-v2/.env
    set +a
fi

BACKUP_DIR="${BACKUP_DIR:-/var/backups/parking}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
DB_HOST="${DB_HOST:-localhost}"
DB_PORT="${DB_PORT:-5432}"
DB_NAME="${DB_NAME:-parking}"
DB_USER="${DB_USER:-parking}"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="${BACKUP_DIR}/parking_${TIMESTAMP}.dump"

mkdir -p "$BACKUP_DIR"

echo "Starting backup: ${DB_NAME} -> ${BACKUP_FILE}"
# Dump to .partial and rename only after it verifies: a half-written file
# must never look like a good backup to retention or the off-box copy.
PGPASSWORD="${DB_PASSWORD}" pg_dump \
    -h "$DB_HOST" \
    -p "$DB_PORT" \
    -U "$DB_USER" \
    -d "$DB_NAME" \
    --format=custom \
    --compress=6 \
    --verbose \
    -f "${BACKUP_FILE}.partial"
pg_restore --list "${BACKUP_FILE}.partial" > /dev/null
mv "${BACKUP_FILE}.partial" "$BACKUP_FILE"

echo "Backup complete: $(du -h "$BACKUP_FILE" | cut -f1)"

# Clean up old backups (*.sql.gz: files from before the .dump rename)
echo "Removing backups older than ${RETENTION_DAYS} days..."
find "$BACKUP_DIR" \( -name "parking_*.dump" -o -name "parking_*.sql.gz" -o -name "parking_*.partial" \) \
    -mtime "+${RETENTION_DAYS}" -delete

if [ -n "${BACKUP_COPY_DIR:-}" ]; then
    # An unplugged USB leaves an empty mountpoint on the root disk: refuse to
    # "copy" onto the same filesystem as the local backups.
    if [ ! -d "$BACKUP_COPY_DIR" ] || [ "$(stat -c %d "$BACKUP_COPY_DIR")" = "$(stat -c %d "$BACKUP_DIR")" ]; then
        echo "ERROR: BACKUP_COPY_DIR ${BACKUP_COPY_DIR} is missing or not a separate disk (not mounted?)" >&2
        exit 1
    fi
    cp "$BACKUP_FILE" "$BACKUP_COPY_DIR/"
    find "$BACKUP_COPY_DIR" -maxdepth 1 -name "parking_*.dump" -mtime "+${RETENTION_DAYS}" -delete
    echo "Copied to ${BACKUP_COPY_DIR}"
fi

if [ -n "${BACKUP_RSYNC_TARGET:-}" ]; then
    command -v rsync > /dev/null || { echo "ERROR: rsync not installed" >&2; exit 1; }
    rsync -t -e "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10" \
        "$BACKUP_FILE" "$BACKUP_RSYNC_TARGET"
    echo "Copied to ${BACKUP_RSYNC_TARGET}"
fi

echo "Backup finished successfully"
