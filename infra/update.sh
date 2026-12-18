#!/bin/bash
# Deploy the latest code from GitHub. Run on the instance (Session Manager):
#   sudo bash /opt/chateau-social/infra/update.sh
set -euo pipefail
cd /opt/chateau-social
git pull
docker compose -f docker-compose.prod.yml up -d --build
docker image prune -f
docker compose -f docker-compose.prod.yml ps
