#!/bin/sh
# Run ONCE on the new VM (Debian/Ubuntu), as your normal user:  sh setup-vm.sh
# Adds swap (a 1 GB VM can't build the web app without it), installs Docker and git, and makes
# the daily backup job. It does not touch your data or secrets.
set -eu

if [ ! -f /swapfile ]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab >/dev/null
fi

# Swap is for builds and large PDFs, not for an idle app: with the default (60) more than half of
# the app ended up on the slow disk, and whoever opened it next waited for it to come back.
echo "vm.swappiness=10" | sudo tee /etc/sysctl.d/90-learnable.conf >/dev/null
sudo sysctl -q -p /etc/sysctl.d/90-learnable.conf

if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi
sudo apt-get install -y git cron >/dev/null

REPO="$HOME/LEARNABLE-app"
[ -d "$REPO" ] || git clone https://github.com/MrCheope21/LEARNABLE-app.git "$REPO"

mkdir -p "$HOME/backups"
CRON="17 3 * * * sh $REPO/deploy/google/backup-on-server.sh >> $HOME/backups/backup.log 2>&1"
{ crontab -l 2>/dev/null | grep -v backup-on-server.sh || true; echo "$CRON"; } | crontab -
crontab -l | grep -q backup-on-server.sh || { echo "Could not install the daily backup job" >&2; exit 1; }

echo
echo "Done. Log out and back in (so Docker works without sudo), then follow docs/DEPLOYMENT_GOOGLE.md step 5."
