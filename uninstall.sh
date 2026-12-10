#!/usr/bin/env bash
set -euo pipefail
role=; configs=0; data=0; yes=0
if [[ $# == 0 && -t 0 ]]; then
 echo 'ChronoIris365 Uninstaller'
 echo '1. Server  2. Desktop Client  3. Headless Client  4. All  0. Exit'
 read -rp '選択 [1-4]: ' choice
 case "$choice" in 1) role=server;; 2) role=desktop;; 3) role=headless;; 4) role=all;; 0) exit 0;; *) exit 2;; esac
 read -rp '設定ファイルも削除しますか？ [y/N]: ' answer
 [[ $answer =~ ^[yY]$ ]] && configs=1
 if [[ $role == server || $role == all ]]; then
  read -rp 'Serverの記録データも削除しますか？ [y/N]: ' answer
  [[ $answer =~ ^[yY]$ ]] && data=1
 fi
fi
for arg in "$@"; do
 case "$arg" in
 --server) role=server;; --desktop) role=desktop;; --headless|--client) role=headless;; --all) role=all;;
 --purge-config) configs=1;; --purge-data) data=1;; --yes) yes=1;;
 --help) echo 'Usage: ./uninstall.sh --server|--desktop|--headless|--all [--purge-config] [--purge-data] [--yes]';exit 0;;
 *) echo "Unknown option: $arg" >&2;exit 2;; esac
done
[[ -n $role ]] || { echo 'Select a component (--help)'; exit 2; }
[[ $data == 0 || $role == server || $role == all ]] || { echo '--purge-data requires Server'; exit 2; }
[[ $(id -u) != 0 || ${HOME:-} != /root ]] || { echo 'Run as the user who installed the application, not sudo.'; exit 2; }
app_root="${XDG_DATA_HOME:-$HOME/.local/share}/chronoiris365-app"
config_root="${XDG_CONFIG_HOME:-$HOME/.config}"
data_root="${XDG_DATA_HOME:-$HOME/.local/share}/chronoiris365"
roles=(); [[ $role != all ]] && roles=("$role") || roles=(server desktop headless)
echo "Components: ${roles[*]}"
echo 'Code: installed copies only; development checkout is retained.'
if [[ $configs == 1 ]]; then echo "Delete default configuration files under $config_root and $HOME/.config"; else echo 'Configuration: retained'; fi
if [[ $data == 1 ]]; then echo "DELETE ALL SERVER RECORDS: $data_root"; else echo 'Recordings and memory: retained'; fi
if [[ $yes == 0 ]]; then read -rp 'アンインストールしますか？ [y/N]: ' answer; [[ $answer =~ ^[yY]$ ]] || exit 0; fi
# Do not follow a symlink into a development checkout or another installation.
if [[ -L $app_root ]]; then echo 'Refusing symlink application root' >&2; exit 1; fi
if [[ $data == 1 && -L $data_root ]]; then echo 'Refusing symlink data root; inspect it manually' >&2; exit 1; fi
# Stop registered services before removing their launchers or installed code.
units="$HOME/.config/systemd/user"
for r in "${roles[@]}"; do
 case "$r" in server) unit=chronoiris365-server;; headless) unit=chronoiris365-client;; *) continue;; esac
 if [[ -f $units/$unit.service || -L $units/$unit.service ]]; then
  systemctl --user disable --now "$unit.service"
  rm -f -- "$units/$unit.service" "$units/$unit.service.bak"
  systemctl --user daemon-reload
 fi
done
# Manually launched processes must be shut down explicitly. Match exact executable
# arguments owned by this user; never use a broad pkill pattern.
python3 - "${roles[@]}" <<'PY'
import os,sys
from pathlib import Path
roles=set(sys.argv[1:]); scripts={'chronoiris365_desktop.py':'desktop','chronoiris365_tray.py':'desktop','chronoiris365_client.py':'headless'}
found=[]
for p in Path('/proc').glob('[0-9]*'):
    try:
        if p.stat().st_uid!=os.getuid():continue
        args=[os.fsdecode(x) for x in (p/'cmdline').read_bytes().split(b'\0') if x]
    except (OSError,PermissionError):continue
    if not args:continue
    exe=Path(args[0]).name
    if not (exe.startswith('python') or exe in ('chronoiris365','chronoiris365-server','chronoiris365-client','chronoiris365-desktop')):continue
    if ('server' in roles and (exe in ('chronoiris365','chronoiris365-server') or any(a=='-m' and b=='chronoiris365' for a,b in zip(args,args[1:])))) or any(scripts.get(Path(a).name) in roles for a in args[1:]):found.append(p.name)
if found:sys.exit('Close manually running ChronoIris365 processes and retry. PID: '+', '.join(found))
PY
for r in "${roles[@]}"; do
 case "$r" in
 server)
  rm -f -- "$HOME/.local/bin/chronoiris365-server"
  if [[ $configs == 1 ]]; then rm -f -- "$config_root/chronoiris365/config.toml"; fi
  if [[ $data == 1 ]]; then rm -rf -- "$data_root"; fi;;
 desktop)
  rm -f -- "$HOME/.local/bin/chronoiris365-desktop" "${XDG_DATA_HOME:-$HOME/.local/share}/applications/chronoiris365-tray.desktop" "$config_root/autostart/chronoiris365-tray.desktop"
  if [[ $configs == 1 ]]; then rm -f -- "$HOME/.config/chronoiris365-desktop/config.json"; fi;;
 headless)
  rm -f -- "$HOME/.local/bin/chronoiris365-client"
  if [[ $configs == 1 ]]; then rm -f -- "$HOME/.config/chronoiris365-client/config.json"; fi;;
 esac
 rm -rf -- "$app_root/$r"
done
rmdir -- "$app_root" 2>/dev/null || true
echo 'Uninstall complete. System packages and custom config/data paths were not removed.'
