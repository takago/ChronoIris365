#!/usr/bin/env python3
"""Optional FFmpeg sender. Standard library only; local administration UI."""
import argparse, base64, hmac, html, json, os, re, shlex, shutil, signal, subprocess, threading, time, sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

DEFAULT={'sources':{'camera1':{'enabled':False,'input_args':'-f v4l2 -framerate 15 -video_size 1280x720 -i /dev/video0','destination':'srt://server:9001?mode=caller','encoder':'libx264','bitrate':'2M','extra_args':'','format':'mpegts'}}}
def command(s):
    args=shlex.split(s['input_args'],posix=True)
    if args.count('-i')!=1 or args[-2:-1]!=['-i']:raise ValueError('input_args must end with one -i INPUT')
    dest=s['destination']; fmt=s.get('format','mpegts'); enc=s.get('encoder','libx264')
    if urlsplit(dest).scheme not in ('srt','udp','rtp','rtmp','rtmps','rtsp','tcp'):raise ValueError('unsupported destination protocol')
    if fmt not in ('mpegts','rtp','rtp_mpegts','flv','rtsp'):raise ValueError('unsupported output format')
    if not re.fullmatch(r'[A-Za-z0-9_]+',enc):raise ValueError('invalid encoder')
    a=['ffmpeg','-hide_banner','-nostdin','-loglevel','warning']+args+['-map','0:v:0','-an','-c:v',enc]
    if enc!='copy':
        a+=['-b:v',s.get('bitrate','2M')]
        if enc=='libx264':a+=['-preset','veryfast','-tune','zerolatency','-pix_fmt','yuv420p','-g','30']
    a+=shlex.split(s.get('extra_args',''))+['-f',fmt,dest]
    return a

def validate(d):
    if not isinstance(d,dict) or not isinstance(d.get('sources'),dict) or len(d['sources'])>16:raise ValueError('sources must be object, max 16')
    for k,s in d['sources'].items():
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,48}',k) or not isinstance(s.get('enabled'),bool):raise ValueError('invalid source')
        command(s)
    return d

class Client:
    def __init__(self,path):
        self.path=path; self.lock=threading.RLock();self.stop=threading.Event();self.workers={};self.states={}
        if path.exists():self.config=validate(json.loads(path.read_text()))
        else:self.save(DEFAULT)
    def save(self,d):
        d=validate(d);self.path.parent.mkdir(parents=True,exist_ok=True);tmp=self.path.with_suffix('.tmp');tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2));tmp.chmod(0o600);tmp.replace(self.path);self.config=d
    def worker(self,k,s,stop):
        restarts=0
        while not stop.is_set() and not self.stop.is_set():
            proc=None
            try:
                proc=subprocess.Popen(command(s),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,start_new_session=(os.name=='posix'))
                self.states[k]={'state':'running','pid':proc.pid,'restarts':restarts,'started':time.time(),'last_error':''}
                def log():
                    for line in iter(proc.stderr.readline,b''):
                        self.states[k]['last_error']=line.decode(errors='replace').strip()[-500:]
                t=threading.Thread(target=log,daemon=True);t.start()
                while proc.poll() is None and not stop.wait(.2) and not self.stop.is_set():pass
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(4)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                t.join(1);proc.stderr.close()
                self.states[k]['state']='reconnecting';self.states[k]['exit_code']=proc.returncode
            except Exception as e:self.states[k]={'state':'error','last_error':str(e),'restarts':restarts}
            restarts+=1;stop.wait(2)
        self.states[k]={'state':'stopped','restarts':restarts}
    def reconcile(self):
        with self.lock:
            for k,(s,stop,t) in list(self.workers.items()):
                if not self.config['sources'].get(k,{}).get('enabled') or self.config['sources'].get(k)!=s:
                    stop.set();t.join(6)
                    if not t.is_alive():del self.workers[k]
            for k,s in self.config['sources'].items():
                if s['enabled'] and k not in self.workers:
                    stop=threading.Event();t=threading.Thread(target=self.worker,args=(k,s.copy(),stop),daemon=True);self.workers[k]=(s.copy(),stop,t);t.start()
    def shutdown(self):
        self.stop.set()
        for s,stop,t in self.workers.values():stop.set()
        for s,stop,t in self.workers.values():t.join(6)

PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ChronoIris365 Client</title><style>body{font:16px system-ui;max-width:960px;margin:30px auto;padding:16px;background:#f7f8fa;color:#253044}textarea,pre{box-sizing:border-box;width:100%;padding:12px;background:white;border:1px solid #ccd3dc;border-radius:8px;white-space:pre-wrap;overflow-wrap:anywhere}textarea{min-height:300px;font:14px monospace}button{padding:10px 18px;margin:8px 8px 8px 0;border:0;border-radius:6px;background:#325e77;color:white}small{color:#607080}</style><h1>ChronoIris365 Client</h1><p>映像送信設定（JSON）．enabled を true にすると送信開始します．</p><textarea id="cfg"></textarea><div><button id="save">保存・反映</button><button id="reload">再読込</button><button id="cmd">FFmpegコマンド表示</button></div><pre id="msg"></pre><h2>撮影・送信制御</h2><p>停止すると設定にも反映され，再起動しても自動送信しません．</p><div id="controls"></div><button id="stopAll">すべての送信を停止</button><h2>稼働状況</h2><pre id="status"></pre><script src="/client.js"></script></html>'''
JS='''const $=id=>document.getElementById(id);async function req(path,opts){let r=await fetch(path,opts);if(!r.ok)throw Error(await r.text());return r.json()}async function load(){const d=await req('/api/config');$('cfg').value=JSON.stringify(d,null,2);$('controls').replaceChildren();for(const [id,s] of Object.entries(d.sources)){const b=document.createElement('button');b.textContent=id+'：'+(s.enabled?'送信停止':'送信開始');b.onclick=()=>action(async()=>{if(!s.enabled&&!confirm('撮影・送信を開始しますか？'))return;await toggle(id,!s.enabled)});$('controls').append(b)}}async function toggle(source,enabled){await req('/api/source_enabled',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({source,enabled})});await load();await status()}$('stopAll').onclick=()=>action(()=>toggle(null,false));async function status(){try{$('status').textContent=JSON.stringify(await req('/api/status'),null,2)}catch(e){$('status').textContent=e.message}}async function action(fn){try{await fn()}catch(e){$('msg').textContent=e.message}}$('save').onclick=()=>action(async()=>{$('msg').textContent=JSON.stringify(await req('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:$('cfg').value}));await load();await status()});$('reload').onclick=()=>action(load);$('cmd').onclick=()=>action(async()=>{$('msg').textContent=Object.entries(await req('/api/commands',{method:'POST',headers:{'Content-Type':'application/json'},body:$('cfg').value})).map(([k,v])=>k+'\\n'+v).join('\\n\\n')});action(load);status();setInterval(status,2000);'''

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--config',default=str(Path.home()/'.config/chronoiris365-client/config.json'));ap.add_argument('--host',default='127.0.0.1');ap.add_argument('--port',type=int,default=8767);ap.add_argument('--no-ui',action='store_true');ap.add_argument('--print-commands',action='store_true');a=ap.parse_args();token=os.environ.get('CHRONOIRIS365_CLIENT_TOKEN','')
    if a.host not in ('127.0.0.1','localhost') and not token:ap.error('Remote UI requires CHRONOIRIS365_CLIENT_TOKEN; use HTTPS or VPN')
    if not shutil.which('ffmpeg'):ap.error('FFmpeg required')
    c=Client(Path(a.config));
    if a.print_commands:
        for k,s in c.config['sources'].items():print(k,shlex.join(command(s)))
        return
    c.reconcile()
    class Handler(BaseHTTPRequestHandler):
        def auth(self):
            host=self.headers.get('Host','').split(':')[0];origin=self.headers.get('Origin')
            if a.host in ('127.0.0.1','localhost') and host not in ('localhost','127.0.0.1'):self.send_error(403);return False
            if origin and urlsplit(origin).netloc!=self.headers.get('Host'):self.send_error(403);return False
            if self.headers.get('Sec-Fetch-Site')=='cross-site':self.send_error(403);return False
            if token:
                auth=self.headers.get('Authorization','');expected='Basic '+base64.b64encode(('admin:'+token).encode()).decode()
                if not hmac.compare_digest(auth,expected):self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="ChronoIris365 Client"');self.end_headers();return False
            return True
        def reply(self,body,typ='application/json'):
            if typ=='application/json':body=json.dumps(body,ensure_ascii=False)
            b=body.encode();self.send_response(200);self.send_header('Content-Type',typ+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(b)
        def do_GET(self):
            if not self.auth():return
            if self.path=='/':self.reply(PAGE,'text/html')
            elif self.path=='/client.js':self.reply(JS,'application/javascript')
            elif self.path=='/api/config':self.reply(c.config)
            elif self.path=='/api/status':self.reply(dict(c.states))
            else:self.send_error(404)
        def do_POST(self):
            if not self.auth():return
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=262144:raise ValueError('invalid body size')
                raw=json.loads(self.rfile.read(n))
                if self.path=='/api/source_enabled':
                    source=raw.get('source');enabled=raw.get('enabled')
                    if not isinstance(enabled,bool) or (source is None and enabled):raise ValueError('invalid enable request')
                    with c.lock:
                        d=json.loads(json.dumps(c.config))
                        if source is not None and source not in d['sources']:raise ValueError('unknown source')
                        for k,s in d['sources'].items():
                            if source is None or source==k:s['enabled']=enabled
                        c.save(d);c.reconcile()
                    self.reply({'ok':True});return
                d=validate(raw)
                if self.path=='/api/config':
                    with c.lock:c.save(d);c.reconcile()
                    self.reply({'ok':True})
                elif self.path=='/api/commands':self.reply({k:shlex.join(command(s)) for k,s in d['sources'].items()})
                else:self.send_error(404)
            except Exception as e:self.send_error(400,str(e)[:200])
        def log_message(self,*args):pass
    def stop(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    try:
        if a.no_ui:
            while True:time.sleep(1)
        else:
            with ThreadingHTTPServer((a.host,a.port),Handler) as http:http.serve_forever()
    except KeyboardInterrupt:pass
    finally:c.shutdown()
if __name__=='__main__':main()
