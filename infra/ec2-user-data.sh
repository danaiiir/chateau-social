#!/bin/bash
# EC2 "User data" for Amazon Linux 2023: installs Docker, clones the repository and starts the app.
# Paste this whole file into: Launch instance > Advanced details > User data.
# Progress log on the instance: /var/log/cloud-init-output.log
set -euxo pipefail

REPO_URL="https://github.com/danaiiir/chateau-social.git"
AWS_REGION="eu-central-1"
SECRET_ID="chateau/gemini"
APP_DIR="/opt/chateau-social"

# 2 GB swap: building the frontend and installing Python packages on a 2 GB instance needs headroom
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Docker, Compose and Buildx
dnf install -y docker git
systemctl enable --now docker
PLUGINS=/usr/local/lib/docker/cli-plugins
mkdir -p "$PLUGINS"
curl -fsSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$(uname -m)" -o "$PLUGINS/docker-compose"
# download first, then read: piping curl into "grep -m1" makes curl fail (exit 23) and stops the script
curl -fsSL https://api.github.com/repos/docker/buildx/releases/latest -o /tmp/buildx.json
BUILDX=$(grep -m1 '"tag_name"' /tmp/buildx.json | cut -d'"' -f4)
curl -fsSL "https://github.com/docker/buildx/releases/download/${BUILDX}/buildx-${BUILDX}.linux-amd64" -o "$PLUGINS/docker-buildx"
chmod +x "$PLUGINS/docker-compose" "$PLUGINS/docker-buildx"

# Code
if [ ! -d "$APP_DIR/.git" ]; then
  git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

# Settings for docker-compose.prod.yml (random database password). The Gemini key is added afterwards
# with infra/set-key.sh, or read from Secrets Manager if the account allows creating the secret.
if [ ! -f .env ]; then
  cat > .env <<ENV
DB_PASSWORD=$(openssl rand -hex 16)
AWS_REGION=${AWS_REGION}
AWS_SECRET_ID=${SECRET_ID}
GEMINI_API_KEY=
ENV
  chmod 600 .env
fi

docker compose -f docker-compose.prod.yml up -d --build
