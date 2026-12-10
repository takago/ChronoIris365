#!/usr/bin/env python3
"""Optional FFmpeg sender. Standard library only; local administration UI."""
import argparse, base64, hmac, html, json, os, re, shlex, shutil, signal, subprocess, threading, time, sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

DEFAULT={'sources':{'camera1':{'enabled':False,'label':'内蔵カメラ','ui':{'kind':'camera','uri':'/dev/video0','width':1280,'height':720,'fps':15,'protocol':'srt','host':'server','port':9001},'input_args':'-f v4l2 -framerate 15 -video_size 1280x720 -i /dev/video0','destination':'srt://server:9001?mode=caller','encoder':'libx264','timestamp_overlay':True,'audio_enabled':False,'audio_device':'default','bitrate':'1M','extra_args':'','format':'mpegts'}}}
# Use the sender's local wall clock at filter time, not the receiver's clock.
# FFmpeg needs drawtext (with fontconfig) and an installed Sans font.
TIMESTAMP_FILTER = r"drawtext=font=Sans:text='%{localtime\:%Y-%m-%d %H\\\:%M\\\:%S}':x=w-tw-max(4\,h*0.015):y=h-th-max(4\,h*0.015):fontsize=max(8\,min(h*0.025\,w/14)):fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=3"


def output_options(s, enc):
    extra=shlex.split(s.get('extra_args',''))
    enabled=s.get('timestamp_overlay',enc!='copy')
    if not isinstance(enabled,bool):raise ValueError('timestamp_overlay must be boolean')
    if not enabled:return extra
    if enc=='copy':raise ValueError('時刻描画には再エンコードが必要です（copyでは無効にしてください）')
    # Preserve an existing simple video filter by appending the clock.
    if any(x.split('=')[0].startswith(('-filter_complex','-lavfi','-filter_script')) for x in extra):
        raise ValueError('複雑なフィルタを使う場合は時刻描画を無効にしてください')
    indices=[i for i,x in enumerate(extra) if x.split('=')[0] in ('-vf','-filter:v','-filter:v:0','-filter:0','-filter')]
    if len(indices)>1:raise ValueError('時刻描画と併用する映像フィルタは1つにまとめてください')
    if indices:
        i=indices[0]
        if '=' in extra[i]:extra[i]+=','+TIMESTAMP_FILTER
        elif i+1<len(extra):extra[i+1]+=','+TIMESTAMP_FILTER
        else:raise ValueError('映像フィルタが指定されていません')
    else:extra+=['-vf',TIMESTAMP_FILTER]
    return extra

def audio_sources():
    result=[{'id':'default','label':'デフォルトのマイク'}]
    try:
        p=subprocess.run(['pactl','-f','json','list','sources'],capture_output=True,text=True,timeout=3,check=True)
        for item in json.loads(p.stdout):
            name=item.get('name')
            if name and name!='default':result.append({'id':name,'label':item.get('description') or name})
    except (OSError,subprocess.SubprocessError,ValueError,TypeError):pass
    return result


def audio_settings(s):
    enabled=s.get('audio_enabled',False); device=s.get('audio_device','default')
    if not isinstance(enabled,bool):raise ValueError('音声送信の設定が不正です')
    if not isinstance(device,str) or not device.strip() or len(device)>512 or any(ord(c)<32 for c in device) or device.startswith('-'):
        raise ValueError('音声入力デバイスが不正です')
    return enabled,device


def command(s):
    args=shlex.split(s['input_args'],posix=True)
    if args.count('-i')!=1 or args[-2:-1]!=['-i']:raise ValueError('input_args must end with one -i INPUT')
    dest=s['destination']; fmt=s.get('format','mpegts'); enc=s.get('encoder','libx264')
    if urlsplit(dest).scheme not in ('srt','udp','rtp','rtmp','rtmps','rtsp','tcp'):raise ValueError('unsupported destination protocol')
    if fmt not in ('mpegts','rtp','rtp_mpegts','flv','rtsp'):raise ValueError('unsupported output format')
    if not re.fullmatch(r'[A-Za-z0-9_]+',enc):raise ValueError('invalid encoder')
    audio,device=audio_settings(s)
    if audio and fmt=='rtp':raise ValueError('音声付きRTPには rtp_mpegts を指定してください')
    a=['ffmpeg','-hide_banner','-nostdin','-loglevel','warning','-progress','pipe:1','-nostats']+(['-thread_queue_size','64'] if audio else [])+args
    if audio:a+=['-thread_queue_size','512','-f','pulse','-i',device]
    a+=['-map','0:v:0']
    if audio:a+=['-map','1:a:0','-c:a','aac','-b:a','64k','-ar','48000','-ac','1']
    else:a+=['-an']
    a+=['-c:v',enc]
    if enc!='copy':
        a+=['-b:v',s.get('bitrate','2M')]
        if enc=='libx264':a+=['-preset','veryfast','-tune','zerolatency','-pix_fmt','yuv420p','-g','30']
    a+=output_options(s,enc)+['-f',fmt,dest]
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
                proc=subprocess.Popen(command(s),stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=(os.name=='posix'))
                self.states[k]={'state':'connecting','pid':proc.pid,'restarts':restarts,'started':time.time(),'last_error':''}
                def log():
                    for line in iter(proc.stderr.readline,b''):
                        msg=line.decode(errors='replace').strip()[-500:]
                        state=self.states[k];state['last_error']=msg
                        state['logs']=(state.get('logs',[])+[msg])[-30:]
                def progress():
                    for line in iter(proc.stdout.readline,b''):
                        key,_,val=line.decode(errors='replace').strip().partition('=')
                        if key in ('fps','bitrate','frame','out_time','speed'):
                            self.states[k][key]=val
                        if key=='frame' and val.isdigit() and int(val)>0:self.states[k]['state']='running'
                pt=threading.Thread(target=progress,daemon=True);pt.start()
                t=threading.Thread(target=log,daemon=True);t.start()
                while proc.poll() is None and not stop.wait(.2) and not self.stop.is_set():pass
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(4)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                t.join(1);pt.join(1);proc.stderr.close();proc.stdout.close()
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

def capabilities():
    cameras=[]
    for p in sorted(Path('/dev').glob('video[0-9]*')):
        name=Path('/sys/class/video4linux')/p.name/'name'
        try: label=name.read_text().strip()
        except OSError: label=p.name
        cameras.append({'path':str(p),'label':label})
    try:
        out=subprocess.run(['ffmpeg','-hide_banner','-encoders'],capture_output=True,text=True,timeout=5).stdout
        encoders=[x.split()[1] for x in out.splitlines() if re.match(r'^\s*V[.A-Z]{5}\s+\w+',x)]
    except (OSError,subprocess.TimeoutExpired): encoders=[]
    return {'cameras':cameras,'encoders':encoders,'audio_sources':audio_sources()}

UI=Path(__file__).resolve().parent/'static'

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
            if self.path=='/':self.reply((UI/'index.html').read_text(),'text/html')
            elif self.path=='/client.js':self.reply((UI/'client.js').read_text(),'application/javascript')
            elif self.path=='/style.css':self.reply((UI/'style.css').read_text(),'text/css')
            elif self.path=='/api/capabilities':self.reply(capabilities())
            elif self.path=='/api/config':self.reply(c.config)
            elif self.path=='/api/status':self.reply(dict(c.states))
            else:self.send_error(404)
        def do_POST(self):
            if not self.auth():return
            try:
                if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('JSON required')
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
