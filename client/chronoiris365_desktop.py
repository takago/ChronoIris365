#!/usr/bin/env python3
"""Standalone GTK desktop camera sender. No HTTP server or systemd required."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit, parse_qs

from chronoiris365_client import command, capabilities, TIMESTAMP_FILTER, audio_sources, audio_settings

DEFAULT = dict(url='srt://127.0.0.1:9001?mode=caller', camera='/dev/video0', resolution='1280x720', fps=10, bitrate=1000, low_latency=True, timestamp_overlay=True, audio_enabled=False, audio_device='default')


def settings(raw):
    d = {k: raw.get(k, v) for k, v in DEFAULT.items()}
    if not isinstance(d['url'], str) or len(d['url']) > 4096:
        raise ValueError('送信先URLが不正です')
    if not re.fullmatch(r'/dev/video[0-9]+|desktop|demo', str(d['camera'])):
        raise ValueError('映像ソースが不正です')
    if not re.fullmatch(r'\d{2,4}x\d{2,4}', str(d['resolution'])):
        raise ValueError('解像度が不正です')
    w,h = map(int,d['resolution'].split('x'))
    if not (16 <= w <= 4096 and 16 <= h <= 2160 and w%2==0 and h%2==0):
        raise ValueError('解像度は偶数で指定してください')
    d['fps'],d['bitrate']=int(d['fps']),int(d['bitrate'])
    if not 1<=d['fps']<=60 or not 64<=d['bitrate']<=20000:
        raise ValueError('FPSまたはビットレートが範囲外です')
    if not isinstance(d['low_latency'], bool):
        raise ValueError('低遅延モードの設定が不正です')
    if not isinstance(d['timestamp_overlay'], bool):
        raise ValueError('時刻描画の設定が不正です')
    audio_settings(d)
    return d


def load_settings(path):
    return settings(json.loads(path.read_text())) if path.exists() else DEFAULT.copy()


def build_command(raw, sending, preview=True):
    d=settings(raw); camera=d['camera']; fps=str(d['fps']); size=d['resolution']
    if camera=='demo': inp=['-re','-f','lavfi','-i',f'testsrc2=size={size}:rate={fps}']
    elif camera=='desktop':
        display=os.environ.get('DISPLAY')
        if not display: raise ValueError('X11のDISPLAYが設定されていません')
        inp=['-f','x11grab','-framerate',fps,'-video_size',size,'-i',display]
    else: inp=['-f','v4l2','-framerate',fps,'-video_size',size,'-i',camera]
    if d['low_latency'] and camera != 'demo':
        inp=['-fflags','+nobuffer','-flags','+low_delay']+inp
    base=['ffmpeg','-hide_banner','-nostdin','-loglevel','warning','-progress','pipe:2','-nostats']+inp
    if sending:
        url=urlsplit(d['url']); mode=parse_qs(url.query).get('mode',['caller'])
        if url.scheme not in ('srt','udp','rtp') or not url.hostname or not url.port or url.username or url.password or url.fragment or (url.scheme=='srt' and mode!=['caller']):
            raise ValueError('SRT caller / UDP / RTP の送信先URLを指定してください')
        fmt='rtp_mpegts' if url.scheme=='rtp' else 'mpegts'
        base=command(dict(input_args=shlex.join(inp),destination=d['url'],encoder='libx264',bitrate=f"{d['bitrate']}k",format=fmt,extra_args='',timestamp_overlay=d['timestamp_overlay'],audio_enabled=d['audio_enabled'],audio_device=d['audio_device']))
        base[base.index('pipe:1')]='pipe:2'
        base[base.index('-g')+1]=fps
        if d['low_latency']:
            base[base.index('-f',base.index('-g')):base.index('-f',base.index('-g'))]=['-bf','0','-flags','+low_delay','-flush_packets','1']+(['-muxdelay','0'] if fmt=='mpegts' else [])
        else:
            i=base.index('-tune'); del base[i:i+2]
    if not preview:
        if not sending: raise ValueError('送信またはプレビューが必要です')
        return base
    # One capture process, one device handle; separate low-rate preview output.
    return base+['-map','0:v:0','-an','-vf',((TIMESTAMP_FILTER+',') if d['timestamp_overlay'] else '')+'fps=3,scale=480:-2','-c:v','mjpeg','-q:v','5','-threads','1','-f','image2pipe','pipe:1']


def save_settings(path, raw):
    d=settings(raw); path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.desktop-')
    try:
        with os.fdopen(fd,'w') as f: json.dump(d,f,ensure_ascii=False,indent=2)
        os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)


class Sender:
    def __init__(self):
        self.thread=None; self.stop_event=threading.Event(); self.frame=None
        self.state='idle'; self.error=''; self.sending=False; self.proc=None
    def start(self, raw, sending):
        if self.thread and self.thread.is_alive(): raise RuntimeError('停止処理中です')
        args=build_command(raw,sending); self.stop_event.clear(); self.frame=None
        self.sending=sending; self.error=''; self.state='connecting' if sending else 'preview'
        self.thread=threading.Thread(target=self.run,args=(args,sending),daemon=True); self.thread.start()
    def run(self,args,sending):
        while not self.stop_event.is_set():
            proc=None; readers=[]
            try:
                self.state='connecting' if sending else 'preview'
                proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
                self.proc=proc
                def frames():
                    buf=b''
                    while True:
                        block=proc.stdout.read1(65536)
                        if not block: break
                        buf+=block
                        while True:
                            start=buf.find(b'\xff\xd8'); end=buf.find(b'\xff\xd9',start+2) if start>=0 else -1
                            if end<0:
                                buf=buf[start:] if start>=0 else buf[-1:]; break
                            self.frame=buf[start:end+2]; buf=buf[end+2:]
                        if len(buf)>4*1024*1024: buf=b''
                def progress():
                    for line in proc.stderr:
                        s=line.decode(errors='replace').strip()
                        if re.fullmatch(r'frame=\s*\d+',s) and int(s.split('=')[1])>0:
                            self.state='running' if sending else 'preview'
                        elif '=' not in s and s:
                            # Do not expose destination credentials in the GUI.
                            self.error=re.sub(r'(?:srt|udp|rtp)://\S+', '[送信先URL]',s)[-300:]
                for fn in (frames,progress):
                    t=threading.Thread(target=fn,daemon=True); t.start(); readers.append(t)
                while proc.poll() is None and not self.stop_event.wait(.1): pass
            except Exception as exc:
                self.error=str(exc); self.state='error'
            finally:
                if proc is not None:
                    if proc.poll() is None:
                        proc.terminate()
                        try: proc.wait(2)
                        except subprocess.TimeoutExpired: proc.kill(); proc.wait()
                    for t in readers: t.join(1)
                    proc.stdout.close(); proc.stderr.close()
                self.proc=None
            if self.stop_event.is_set(): break
            if not sending:
                self.state='error'; self.sending=False; return
            self.state='reconnecting'; self.frame=None
            self.stop_event.wait(2)
        self.state='idle'; self.sending=False; self.frame=None
    def stop(self):
        self.stop_event.set()
        if self.thread: self.thread.join(5)
        if self.thread and self.thread.is_alive(): raise RuntimeError('FFmpeg停止処理中です')
        self.state='idle'; self.sending=False; self.frame=None


def main():
    p=argparse.ArgumentParser(); p.add_argument('--config',type=Path,default=Path.home()/'.config/chronoiris365-desktop/config.json'); a=p.parse_args()
    import gi
    gi.require_version('Gtk','3.0'); gi.require_version('AyatanaAppIndicator3','0.1')
    from gi.repository import Gtk, GLib, Gdk, GdkPixbuf, AyatanaAppIndicator3 as Indicator
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR',str(Path.home()/'.cache'))); runtime.mkdir(parents=True,exist_ok=True)
    lock=(runtime/'chronoiris365-desktop.lock').open('a')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: return
    d=load_settings(a.config)
    sender=Sender(); win=Gtk.Window(title='ChronoIris365 Desktop Client'); win.set_default_size(540,620); win.set_border_width(16)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10); win.add(box)
    def label(text):
        w=Gtk.Label(label=text,xalign=0); box.pack_start(w,False,False,0); return w
    def entry(text):
        w=Gtk.Entry(); w.set_text(text); box.pack_start(w,False,False,0); return w
    label('送信先URL（SRT / UDP / RTP）'); url=entry(d['url']); url.set_placeholder_text(DEFAULT['url']); url.set_visibility(True)
    label('映像ソース'); cam=Gtk.ComboBoxText(); box.pack_start(cam,False,False,0)
    def scan(*_):
        old=cam.get_active_id() or d['camera']; cam.remove_all()
        found=capabilities()['cameras']; ids=[]
        for c in found: cam.append(c['path'],c['label']+' ('+c['path']+')'); ids.append(c['path'])
        if old.startswith('/dev/video') and old not in ids: cam.append(old,old+'（未検出）')
        cam.append('desktop','デスクトップ（X11）'); cam.append('demo','テストパターン'); cam.set_active_id(old)
    scan(); refresh=Gtk.Button(label='カメラを再検出'); box.pack_start(refresh,False,False,0); refresh.connect('clicked',scan)
    grid=Gtk.Grid(column_spacing=12,row_spacing=5); box.pack_start(grid,False,False,0)
    def field(col,title,values,current):
        grid.attach(Gtk.Label(label=title,xalign=0),col,0,1,1); w=Gtk.ComboBoxText.new_with_entry();
        for v in values: w.append_text(str(v))
        w.get_child().set_text(str(current)); grid.attach(w,col,1,1,1); return w
    res=field(0,'解像度',['640x480','1280x720','1920x1080'],d['resolution']); fps=field(1,'FPS',[5,10,15,30],d['fps']); bitrate=field(2,'kbps',[256,512,1000,2000,4000],d['bitrate'])
    low=Gtk.CheckButton(label='低遅延モード（Low Latency）'); low.set_active(d['low_latency']); box.pack_start(low,False,False,0)
    timestamp=Gtk.CheckButton(label='送信映像の右下に日時を表示'); timestamp.set_active(d['timestamp_overlay']); box.pack_start(timestamp,False,False,0)
    audio=Gtk.CheckButton(label='音声も送信する（録音）'); audio.set_active(d['audio_enabled']); box.pack_start(audio,False,False,0)
    label('音声入力デバイス（PulseAudio / PipeWire）'); audio_device=Gtk.ComboBoxText.new_with_entry(); box.pack_start(audio_device,False,False,0)
    for item in audio_sources():audio_device.append_text(item['id'])
    audio_device.get_child().set_text(d['audio_device'])
    image=Gtk.Image(); image.set_size_request(480,270); box.pack_start(image,True,True,0)
    status=label('停止中'); status.set_line_wrap(True); error=label(''); error.set_line_wrap(True)
    controls=Gtk.Box(spacing=8); box.pack_start(controls,False,False,0)
    preview=Gtk.Button(label='プレビュー開始'); send=Gtk.Button(label='送信開始'); stop=Gtk.Button(label='停止')
    for w in (preview,send,stop): controls.pack_start(w,True,True,0)
    fields=(url,cam,refresh,res,fps,bitrate,low,timestamp,audio,audio_device); icons=tempfile.TemporaryDirectory(prefix='chronoiris365-desktop-')
    for name,color in {'idle':'#8b9299','running':'#25976b','connecting':'#d6a22e','error':'#d55750','preview':'#5285c4','reconnecting':'#d6a22e'}.items():
        Path(icons.name,f'chrono-{name}.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48"><path d="M3 24 Q24 -2 45 24 Q24 50 3 24Z" fill="none" stroke="{color}" stroke-width="4"/><circle cx="24" cy="24" r="10" fill="none" stroke="{color}" stroke-width="3"/></svg>')
    ind=Indicator.Indicator.new('chronoiris365-desktop','chrono-idle',Indicator.IndicatorCategory.APPLICATION_STATUS); ind.set_icon_theme_path(icons.name); ind.set_status(Indicator.IndicatorStatus.ACTIVE)
    menu=Gtk.Menu()
    def item(text,fn):
        w=Gtk.MenuItem(label=text); w.connect('activate',lambda *_:fn()); menu.append(w); return w
    def show(): win.show_all(); win.deiconify(); win.present()
    def stop_now(*_):
        try: sender.stop(); image.clear()
        except Exception as e: error.set_text(str(e))
    def shutdown(*_):
        save(); stop_now(); Gtk.main_quit(); return False
    def close_window(*_):
        save(); win.hide(); return True
    def current_settings():
        return dict(url=url.get_text().strip(),camera=cam.get_active_id(),resolution=res.get_child().get_text(),fps=fps.get_child().get_text(),bitrate=bitrate.get_child().get_text(),low_latency=low.get_active(),timestamp_overlay=timestamp.get_active(),audio_enabled=audio.get_active(),audio_device=audio_device.get_child().get_text().strip())
    expander=Gtk.Expander(label='FFmpegコマンド（URLの認証情報も含みます）'); box.pack_start(expander,False,False,0)
    cmd_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); expander.add(cmd_box)
    mode=Gtk.ComboBoxText(); mode.append('both','送信＋プレビュー'); mode.append('send','送信専用'); mode.append('preview','プレビュー専用'); mode.set_active_id('both'); cmd_box.pack_start(mode,False,False,0)
    scroll=Gtk.ScrolledWindow(); scroll.set_min_content_height(100); scroll.set_max_content_height(140); scroll.set_propagate_natural_height(True); cmd_box.pack_start(scroll,False,False,0)
    cmd_view=Gtk.TextView(); cmd_view.set_editable(False); cmd_view.set_monospace(True); cmd_view.set_wrap_mode(Gtk.WrapMode.CHAR); scroll.add(cmd_view)
    copy_btn=Gtk.Button(label='コマンドをコピー'); cmd_box.pack_start(copy_btn,False,False,0)
    command_text=['']
    def update_command(*_):
        try:
            choice=mode.get_active_id(); command_text[0]=shlex.join(build_command(current_settings(),choice!='preview',preview=choice!='send'))
            cmd_view.get_buffer().set_text(command_text[0]); copy_btn.set_sensitive(True)
        except Exception as e:
            command_text[0]=''; cmd_view.get_buffer().set_text(str(e)); copy_btn.set_sensitive(False)
    def copy_command(*_):
        if command_text[0]: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(command_text[0],-1)
    mode.connect('changed',update_command); copy_btn.connect('clicked',copy_command)
    update_command()
    def start(sending):
        try:
            cfg=settings(current_settings())
            build_command(cfg,sending); save_settings(a.config,cfg); sender.stop(); error.set_text(''); sender.start(cfg,sending)
        except Exception as e: error.set_text(str(e))
    def save(*_, quiet=False):
        try: save_settings(a.config,current_settings())
        except Exception as e:
            if not quiet: error.set_text(str(e))
    # Save valid edits even when the user has not started sending.
    pending=[None]
    def autosave():
        pending[0]=None; save(quiet=True); return False
    def changed(*_):
        update_command()
        if pending[0] is not None: GLib.source_remove(pending[0])
        pending[0]=GLib.timeout_add(350,autosave)
    for w in (url,cam,res.get_child(),fps.get_child(),bitrate.get_child(),audio_device.get_child()):
        w.connect('changed',changed)
    low.connect('toggled',changed); timestamp.connect('toggled',changed); audio.connect('toggled',changed)
    savebtn=Gtk.Button(label='設定保存'); box.pack_start(savebtn,False,False,0); savebtn.connect('clicked',save)
    item('設定画面を開く',show); start_item=item('送信開始',lambda:start(True)); item('映像を停止',stop_now); item('終了（送信も停止）',shutdown); menu.show_all(); ind.set_menu(menu)
    preview.connect('clicked',lambda *_:start(False)); send.connect('clicked',lambda *_:start(True)); stop.connect('clicked',stop_now)
    win.connect('delete-event',close_window); win.connect('window-state-event',lambda w,e: (w.hide() or False) if e.new_window_state & Gdk.WindowState.ICONIFIED else False)
    prev=[None]; last_state=[None]
    def update():
        st=sender.state; busy=st not in ('idle','error')
        for w in fields: w.set_sensitive(not busy)
        audio_device.set_sensitive(not busy and audio.get_active())
        preview.set_sensitive(not busy); send.set_sensitive(not busy or st=='preview'); start_item.set_sensitive(not busy or st=='preview'); stop.set_sensitive(busy); savebtn.set_sensitive(not busy)
        if st!=last_state[0]:
            status.set_text({'idle':'停止中','preview':'プレビュー中（送信なし）','connecting':'接続中','running':'送信中','reconnecting':'再接続中','error':'エラー'}[st]); ind.set_icon_full('chrono-'+st,status.get_text()); last_state[0]=st
        if sender.error: error.set_text(sender.error)
        frame=sender.frame
        if frame is not prev[0]:
            prev[0]=frame
            if frame is None: image.clear()
            else:
                try:
                    loader=GdkPixbuf.PixbufLoader.new_with_type('jpeg'); loader.write(frame); loader.close(); image.set_from_pixbuf(loader.get_pixbuf())
                except Exception: pass
        return True
    GLib.timeout_add(200,update); GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGTERM,shutdown); GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGINT,shutdown)
    win.show_all(); update()
    try: Gtk.main()
    finally: sender.stop(); icons.cleanup()

if __name__=='__main__': main()
