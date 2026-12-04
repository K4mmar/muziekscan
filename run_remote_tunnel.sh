#!/usr/bin/env bash
set -euo pipefail
exec /home/antigravity/.local/bin/cloudflared tunnel --url http://127.0.0.1:"${PORT:-8000}" --no-autoupdate
