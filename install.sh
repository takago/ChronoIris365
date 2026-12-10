#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
source_dir=$PWD
role=server; service=0; autostart=1; tray=0; tray_autostart=0; dev=0; use_pip_config=0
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
 --dev) dev=1;; --use-pip-config) use_pip_config=1;;
 --tray) tray=1;; --tray-autostart) tray_autostart=1;; --no-tray-autostart) tray_autostart=0;;
 --help) echo 'Usage: ./install.sh [--server|--desktop|--headless|--all] [--service] [--tray-autostart] [--dev] [--use-pip-config]'; exit 0;;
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
# Validate before changing the installed files.
if [[ $role == server || $role == all ]]; then
 [[ $(uname -s) == Linux ]] || { echo 'Server supports Linux only'; exit 1; }
 python3 -c 'import sys; assert sys.version_info >= (3,11)' || { echo 'Python 3.11+ required'; exit 1; }
fi
if [[ $role == client || $role == all ]]; then
 python3 -c 'import sys; assert sys.version_info >= (3,9)' || { echo 'Client: Python 3.9+ required'; exit 1; }
fi
# Keep installed code separate from the existing XDG data directory.
# Separate component roots avoid changing an unselected running component.
app_root="${XDG_DATA_HOME:-$HOME/.local/share}/chronoiris365-app"
if [[ $dev == 1 ]]; then app_root=$source_dir; fi
bin_dir="$HOME/.local/bin"
mkdir -p "$bin_dir"
prepare_component(){
 local component=$1
 if [[ $dev == 1 ]]; then component_dir=$source_dir; return; fi
 component_dir="$app_root/$component"
 mkdir -p "$component_dir"
 if [[ $(realpath "$component_dir") == "$source_dir" ]]; then return; fi
 # Copy only distribution files, never local configuration, media or a venv.
 python3 - "$source_dir" "$component_dir" "$component" <<'PYCOPY'
import shutil, sys
from pathlib import Path
src, dst = map(Path, sys.argv[1:3]); component = sys.argv[3]
ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.egg-info', '.git', '.venv', 'config.json', 'config.toml', '.env', '.env.*', '*.key', '*.pem')
for name in (['chronoiris365', 'pyproject.toml', 'requirements.txt'] if component == 'server' else ['client']) + ['README.md', 'LICENSE', 'docs', 'uninstall.sh']:
    a, b = src/name, dst/name
    if a.is_dir(): shutil.copytree(a, b, dirs_exist_ok=True, ignore=ignore)
    elif a.is_file(): shutil.copy2(a, b)
PYCOPY
}
run_pip(){
 if [[ $use_pip_config == 1 ]]; then
   "$server_dir/.venv/bin/python" -m pip "$@"
 else
   env -u PIP_EXTRA_INDEX_URL -u PIP_INDEX_URL -u PIP_FIND_LINKS -u PIP_NO_INDEX \
     -u PIP_TRUSTED_HOST -u PIP_TARGET -u PIP_PREFIX -u PIP_USER \
     PIP_CONFIG_FILE=/dev/null "$server_dir/.venv/bin/python" -m pip \
     "$@" --index-url https://pypi.org/simple
 fi
}
launcher(){
 local name=$1 root=$2; shift 2
 { printf '#!/usr/bin/env bash\nset -e\ncd -- %q\nexec' "$root"; printf ' %q' "$@"; printf ' "$@"\n'; } > "$bin_dir/$name"
 chmod 755 "$bin_dir/$name"
}
if [[ $role == server || $role == all ]]; then
 prepare_component server; server_dir=$component_dir
 python3 -m venv "$server_dir/.venv"
 if [[ $dev == 1 ]]; then run_pip install -e "$server_dir"; else run_pip install "$server_dir"; fi
 launcher chronoiris365-server "$server_dir" "$server_dir/.venv/bin/python" -m chronoiris365
 echo "Server: $bin_dir/chronoiris365-server --demo"
 echo 'Server WebUI: http://127.0.0.1:8766/'
fi
if [[ $role == client || $role == all ]]; then
 prepare_component headless; client_dir=$component_dir
 launcher chronoiris365-client "$client_dir" "$(command -v python3)" "$client_dir/client/chronoiris365_client.py"
 echo "Client: $bin_dir/chronoiris365-client"
 echo 'Client WebUI: http://127.0.0.1:8767/'
fi
if [[ $tray == 1 ]]; then
 prepare_component desktop; desktop_dir=$component_dir
 launcher chronoiris365-desktop "$desktop_dir" /usr/bin/python3 "$desktop_dir/client/chronoiris365_desktop.py"
fi
if [[ $service == 1 ]]; then
 [[ $(uname -s) == Linux ]] || { echo 'systemd registration requires Linux'; exit 1; }
 mkdir -p "$HOME/.config/systemd/user"
 register(){
   local name=$1 root=$2 exec=$3
   local was_active=0
   if systemctl --user is-active --quiet "chronoiris365-$name.service"; then was_active=1; fi
   root=${root//%/%%}
   exec=${exec//%/%%}
   local unit="$HOME/.config/systemd/user/chronoiris365-$name.service"
   if [[ -f $unit ]]; then cp -p -- "$unit" "$unit.bak"; fi
   cat > "$unit" <<SERVICE
[Unit]
Description=ChronoIris365 $name
After=network-online.target
[Service]
Type=simple
WorkingDirectory=$root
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
     systemctl --user enable "chronoiris365-$name.service"
     systemctl --user restart "chronoiris365-$name.service"
   else
     systemctl --user disable "chronoiris365-$name.service"
     if [[ $was_active == 1 ]]; then systemctl --user restart "chronoiris365-$name.service"; fi
   fi
 }
 [[ $role == client ]] || register server "$server_dir" "\"$server_dir/.venv/bin/python\" -m chronoiris365"
 [[ $role == server ]] || register client "$client_dir" "\"$(command -v python3)\" \"$client_dir/client/chronoiris365_client.py\""
fi

if [[ $tray == 1 ]]; then
 /usr/bin/python3 - "$desktop_dir" "$tray_autostart" <<'PYTRAY'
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
 echo "Desktop: $bin_dir/chronoiris365-desktop"
 echo 'Launcher: ChronoIris365 Desktop Client (desktop applications menu)'
fi

if [[ $service == 0 ]]; then
 for name in server client; do
   if [[ -f "$HOME/.config/systemd/user/chronoiris365-$name.service" ]]; then
     echo "Existing service $name was not updated; use --service to migrate it if needed."
   fi
 done
fi
