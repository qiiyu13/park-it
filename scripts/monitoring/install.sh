#!/bin/bash
# Install the site monitor on this PC. Run as root from this directory.
#   sudo ./install.sh [HEALTH_URL]   (HEALTH_URL only on the server PC)
#   server: sudo ./install.sh 'http://127.0.0.1/api/health?detailed=true'  (checks DB + Redis too)
# The installer roles run this; it keeps an existing /etc/parking/monitor.env.
set -euo pipefail
cd "$(dirname "$0")"
install -D -m 755 parking_monitor.py /opt/parking-monitor/parking_monitor.py
install -m 644 parking-monitor.service parking-monitor.timer \
    parking-monitor-daily.service parking-monitor-daily.timer /etc/systemd/system/
if [[ ! -f /etc/parking/monitor.env ]]; then
    install -D -m 600 /dev/null /etc/parking/monitor.env
    cat > /etc/parking/monitor.env <<CFG
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
SITE_NAME=$(hostname)
HEALTH_URL=${1:-}
IGNORE_EVENTS=
CFG
fi
systemctl daemon-reload
systemctl enable --now parking-monitor.timer parking-monitor-daily.timer
echo "installed; edit /etc/parking/monitor.env, then: sudo python3 /opt/parking-monitor/parking_monitor.py --test"
