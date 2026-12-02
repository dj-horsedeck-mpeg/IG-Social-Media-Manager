#!/usr/bin/env bash
set -euo pipefail

# Bootstrap script for Ubuntu / Debian Google Cloud e2-micro VM (24/7 IG_Agent Docker host)

APP_DIR="$HOME/IG_Agent"
SWAP_FILE="/swapfile"

echo "=== [1/4] Configuring 2 GB swap (if not already active) ==="
if ! sudo swapon --show | grep -q "$SWAP_FILE"; then
  if [ ! -f "$SWAP_FILE" ]; then
    sudo fallocate -l 2G "$SWAP_FILE" || sudo dd if=/dev/zero of="$SWAP_FILE" bs=1M count=2048 status=progress
    sudo chmod 600 "$SWAP_FILE"
    sudo mkswap "$SWAP_FILE"
  fi
  sudo swapon "$SWAP_FILE"
else
  echo "Swap already active at $SWAP_FILE"
fi

if ! grep -q "^${SWAP_FILE} " /etc/fstab; then
  echo "${SWAP_FILE} none swap sw 0 0" | sudo tee -a /etc/fstab >/dev/null
fi

echo "=== [2/4] Installing Docker, Docker Compose v2, and unzip (if missing) ==="
NEED_UPDATE=0
for cmd in docker unzip; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    NEED_UPDATE=1
  fi
done
if ! docker compose version >/dev/null 2>&1; then
  NEED_UPDATE=1
fi

if [ "$NEED_UPDATE" -eq 1 ]; then
  sudo apt-get update
  sudo apt-get install -y docker.io unzip
  if ! docker compose version >/dev/null 2>&1; then
    if ! sudo apt-get install -y docker-compose-v2 2>/dev/null; then
      sudo apt-get install -y docker-compose-plugin 2>/dev/null || true
    fi
  fi
  if ! docker compose version >/dev/null 2>&1; then
    ARCH="$(uname -m)"
    case "$ARCH" in
      x86_64|amd64) ARCH="x86_64" ;;
      aarch64|arm64) ARCH="aarch64" ;;
    esac
    sudo mkdir -p /usr/local/lib/docker/cli-plugins
    sudo curl -fsSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-${ARCH}" \
      -o /usr/local/lib/docker/cli-plugins/docker-compose
    sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
  fi
fi

sudo systemctl enable --now docker >/dev/null 2>&1 || true

if ! id -nG "$USER" | grep -qw docker; then
  sudo usermod -aG docker "$USER"
  echo "Added $USER to docker group (takes effect on next SSH login; using sudo for this run if needed)."
fi

echo "=== [3/4] Preparing ~/IG_Agent from zip (if present in ~) ==="
ZIP_FILE=""
if [ -f "$HOME/IG_Agent.zip" ]; then
  ZIP_FILE="$HOME/IG_Agent.zip"
elif [ -f "$HOME/IG_Agent_deploy.zip" ]; then
  ZIP_FILE="$HOME/IG_Agent_deploy.zip"
fi

if [ -n "$ZIP_FILE" ]; then
  mkdir -p "$APP_DIR"
  unzip -o "$ZIP_FILE" -d "$APP_DIR"
fi

if [ ! -f "$APP_DIR/docker-compose.yml" ]; then
  echo "ERROR: $APP_DIR/docker-compose.yml not found. Upload IG_Agent.zip or IG_Agent_deploy.zip to ~ first."
  exit 1
fi

cd "$APP_DIR"
mkdir -p _cache backups credentials

if [ ! -f "$APP_DIR/.env" ]; then
  echo "WARNING: $APP_DIR/.env not found! Copy .env.example or upload .env before starting."
  exit 1
fi

echo "=== [4/4] Building and starting IG_Agent container ==="
DOCKER_CMD="docker"
if ! docker info >/dev/null 2>&1; then
  DOCKER_CMD="sudo docker"
fi

$DOCKER_CMD compose up -d --build

echo "=== Bootstrap complete! Container status: ==="
$DOCKER_CMD compose ps
