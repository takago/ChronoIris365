#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
role=server; service=0
for arg in "$@"; do
 case "$arg" in
 --server) role=server;; --client) role=client;; --all) role=all;; --service) service=1;;
 --help) echo 'Usage: ./install.sh [--server|--client|--all] [--service]'; exit 0;;
 *) echo "Unknown option: $arg" >&2; exit 2;; esac
done
command -v ffmpeg >/dev/null || { echo 'Install FFmpeg: sudo apt install ffmpeg'; exit 1; }
command -v python3 >/dev/null || { echo 'Python 3 required'; exit 1; }
if [[ $role != client ]]; then
 [[ $(uname -s) == Linux ]] || { echo 'Server supports Linux only'; exit 1; }
 python3 -c 'import sys; assert sys.version_info >= (3,11)' || { echo 'Python 3.11+ required'; exit 1; }
 python3 -m venv .venv
 .venv/bin/pip install -e .
 echo 'Server: .venv/bin/python -m chronoiris365 --demo'
 echo 'Server WebUI: http://127.0.0.1:8766/'
fi
if [[ $role != server ]]; then
 python3 -c 'import sys; assert sys.version_info >= (3,9)' || { echo 'Client: Python 3.9+ required'; exit 1; }
 echo 'Client: python3 client/chronoiris365_client.py'
 echo 'Client WebUI: http://127.0.0.1:8767/'
fi
if [[ $service == 1 ]]; then
 [[ $(uname -s) == Linux ]] || { echo 'systemd registration requires Linux'; exit 1; }
 mkdir -p "$HOME/.config/systemd/user"
 register(){
   local name=$1 exec=$2
   cat > "$HOME/.config/systemd/user/chronoiris365-$name.service" <<SERVICE
[Unit]
Description=ChronoIris365 $name
After=network-online.target
[Service]
Type=simple
WorkingDirectory=${PWD//%/%%}
ExecStart=$exec
Restart=on-failure
RestartSec=5
TimeoutStopSec=45
UMask=0077
[Install]
WantedBy=default.target
SERVICE
   if command -v systemd-analyze >/dev/null; then
     systemd-analyze --user verify "$HOME/.config/systemd/user/chronoiris365-$name.service"
   fi
   systemctl --user daemon-reload
   systemctl --user enable --now "chronoiris365-$name.service"
 }
 [[ $role == client ]] || register server "\"$PWD/.venv/bin/python\" -m chronoiris365"
 [[ $role == server ]] || register client "\"$(command -v python3)\" \"$PWD/client/chronoiris365_client.py\""
fi
