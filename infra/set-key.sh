#!/bin/bash
# Save the Gemini API key on the server and restart the app. Run on the instance (Session Manager):
#   sudo bash /opt/chateau-social/infra/set-key.sh
# The key is typed hidden, stored only in /opt/chateau-social/.env (readable by root only), never in Git.
set -euo pipefail
cd /opt/chateau-social
read -rsp "Paste your Gemini API key and press Enter: " KEY; echo
if [ -z "$KEY" ]; then echo "No key entered, nothing changed."; exit 1; fi
if grep -q '^GEMINI_API_KEY=' .env; then
  sed -i "s|^GEMINI_API_KEY=.*|GEMINI_API_KEY=${KEY}|" .env
else
  echo "GEMINI_API_KEY=${KEY}" >> .env
fi
chmod 600 .env
docker compose -f docker-compose.prod.yml up -d app
echo "Key saved. The app restarts in about 30 seconds; then check http://<public IP>/api/health"
