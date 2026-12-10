#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
role=server; service=0; autostart=1; tray=0; tray_autostart=0
if [[ $# == 0 && -t 0 ]]; then
 echo 'ChronoIris365 Installer'
 echo '1. Server  2. Desktop Client  3. Headless Client  4. All  0. Exit'
 read -rp '選択 [1-4]: ' choice
 case "$choice" in 1) role=server;; 2) role=desktop; tray=1;; 3) role=client;; 4) role=all; tray=1;; 0) exit 0;; *) exit 2;; esac
 if [[ $role != desktop ]]; then
   read -rp 'Server / Headless Clientをsystemdユーザサービスに登録しますか？ [Y/n]: ' answer
   if [[ ! $answer =~ ^[nN] ]]; then
     service=1
     read -rp 'サービスの自動起動を有効にしますか？ [Y/n]: ' answer
     [[ ! $answer =~ ^[nN] ]] || autostart=0
   fi
 fi
 if [[ $tray == 1 ]]; then
   read -rp 'Desktop Clientをログイン時に起動しますか？（送信は停止状態） [y/N]: ' answer
   if [[ $answer =~ ^[yY] ]]; then tray_autostart=1; fi
 fi
fi
for arg in "$@"; do
 case "$arg" in
 --server) role=server;; --client|--headless) role=client;; --desktop) role=desktop; tray=1;; --all) role=all; tray=1;; --service) service=1;;
 --tray) tray=1;; --tray-autostart) tray_autostart=1;; --no-tray-autostart) tray_autostart=0;;
 --help) echo 'Usage: ./install.sh [--server|--desktop|--headless|--all] [--service] [--tray-autostart]'; exit 0;;
 *) echo "Unknown option: $arg" >&2; exit 2;; esac
done
if [[ $role == desktop && $service == 1 ]]; then echo 'Desktop Client does not use systemd' >&2; exit 2; fi
if [[ $tray == 1 ]]; then
 [[ $role != server ]] || { echo '--tray requires a client role'; exit 2; }
 [[ -x /usr/bin/python3 ]] && /usr/bin/python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("AyatanaAppIndicator3", "0.1"); from gi.repository import Gtk, AyatanaAppIndicator3' || {
   echo 'Tray dependencies: sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1' >&2; exit 1;
 }
fi
command -v ffmpeg >/dev/null || { echo 'Install FFmpeg: sudo apt install ffmpeg'; exit 1; }
command -v python3 >/dev/null || { echo 'Python 3 required'; exit 1; }
if [[ $role == server || $role == all ]]; then
 [[ $(uname -s) == Linux ]] || { echo 'Server supports Linux only'; exit 1; }
 python3 -c 'import sys; assert sys.version_info >= (3,11)' || { echo 'Python 3.11+ required'; exit 1; }
 python3 -m venv .venv
 .venv/bin/pip install -e .
 echo 'Server: .venv/bin/python -m chronoiris365 --demo'
 echo 'Server WebUI: http://127.0.0.1:8766/'
fi
if [[ $role == client || $role == all ]]; then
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
   if [[ $autostart == 1 ]]; then
     systemctl --user enable --now "chronoiris365-$name.service"
   else
     systemctl --user disable "chronoiris365-$name.service"
   fi
 }
 [[ $role == client ]] || register server "\"$PWD/.venv/bin/python\" -m chronoiris365"
 [[ $role == server ]] || register client "\"$(command -v python3)\" \"$PWD/client/chronoiris365_client.py\""
fi

if [[ $tray == 1 ]]; then
 /usr/bin/python3 - "$PWD" "$tray_autostart" <<'PYTRAY'
import os, sys
from pathlib import Path
root = Path(sys.argv[1]); auto = sys.argv[2] == '1'
# Desktop Entry Exec quoting (not shell quoting).
def quote(s):
    return '"' + ''.join('\\'+c if c in '\\"`$' else '%%' if c == '%' else c for c in s) + '"'
base = Path(os.environ.get('XDG_DATA_HOME', str(Path.home()/'.local/share'))) / 'applications'
autodir = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home()/'.config'))) / 'autostart'
name = 'chronoiris365-tray.desktop'
entry = '[Desktop Entry]\nType=Application\nName=ChronoIris365 Desktop Client\nComment=映像送信管理\nExec=/usr/bin/python3 '+quote(str(root/'client/chronoiris365_desktop.py'))+'\nIcon=camera-video\nTerminal=false\nCategories=Utility;\n'
base.mkdir(parents=True, exist_ok=True); (base/name).write_text(entry)
if auto:
    autodir.mkdir(parents=True, exist_ok=True); (autodir/name).write_text(entry+'X-GNOME-Autostart-enabled=true\n')
else:
    (autodir/name).unlink(missing_ok=True)
PYTRAY
 echo 'Desktop: /usr/bin/python3 client/chronoiris365_desktop.py'
 echo 'Launcher: ChronoIris365 Desktop Client (desktop applications menu)'
fi
