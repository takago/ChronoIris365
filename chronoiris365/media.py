"""Linux FFmpeg capture: compressed JPEG transport and independent archive muxing."""
from __future__ import annotations
import functools, io, os, re, shlex, subprocess, shutil
from PIL import Image, ImageChops

@functools.lru_cache(maxsize=1)
def capabilities():
    def query(arg):
        p=subprocess.run(['ffmpeg','-hide_banner',arg],capture_output=True,text=True,timeout=10)
        return p.stdout+p.stderr
    version=subprocess.run(['ffmpeg','-version'],capture_output=True,text=True,timeout=10).stdout.splitlines()[0]
    protocols=query('-protocols'); muxers=query('-muxers'); encoders=query('-encoders')
    return {'version':version,'unix':bool(re.search(r'^\s+unix\s*$',protocols,re.M)), 'fifo':bool(re.search(r'\bfifo\s+',muxers)), 'srt':bool(re.search(r'^\s+srt\s*$',protocols,re.M)), 'libx264':bool(re.search(r'\blibx264\s',encoders)), 'input_protocols': re.findall(r'^\s+([A-Za-z0-9_]+)\s*$',protocols.split('Output:')[0],re.M)}

def input_args(src,p):
    whitelist=','.join(capabilities()['input_protocols']) if src.protocol_whitelist.upper()=='ALL' else src.protocol_whitelist
    a=['-protocol_whitelist',whitelist] if whitelist else []
    if src.input_args:
        # trusted administrator: no shell; accept full input arguments only
        custom=shlex.split(src.input_args)
        if custom.count('-i')!=1 or custom[-2:-1]!=['-i']:raise ValueError('custom arguments must end with exactly one -i INPUT')
        return a+custom
    if src.kind=='custom':raise ValueError('custom input requires input_args')
    if src.kind=='demo':return ['-re','-f','lavfi','-i',f'testsrc2=size={p.capture_width}x{p.capture_height}:rate={p.capture_fps}']
    if src.kind=='camera':return a+['-f','v4l2','-framerate',str(p.capture_fps),'-video_size',f'{p.capture_width}x{p.capture_height}','-i','/dev/video'+src.uri if src.uri.isdecimal() else src.uri]
    if src.kind=='desktop':return a+['-f','x11grab','-framerate',str(p.capture_fps),'-video_size',f'{p.capture_width}x{p.capture_height}','-i',src.uri if ':' in src.uri else os.getenv('DISPLAY',':0.0')]
    if src.kind=='file':return a+['-re','-stream_loop','-1','-i',src.uri]
    if src.uri.startswith('rtsp://'):a+=['-rtsp_transport',src.rtsp_transport]
    return a+['-i',src.uri]

def scale(w,h):return f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2'

def capture_command(src,p,target,folder=None):
    caps=capabilities(); a=['ffmpeg','-hide_banner','-nostdin','-loglevel','warning','-filter_threads','1','-y']+input_args(src,p)
    if folder is not None:
        copy=src.archive_codec=='copy' or (src.archive_codec=='auto' and src.kind in ('rtsp','network') and src.uri.lower().startswith(('rtsp://','srt://','udp://','rtp://')))
        a+=['-map','0:v:0','-sn','-dn']
        if src.record_audio:a+=['-map','0:a:0?','-c:a','aac','-b:a','64k','-ar','48000','-ac','1']
        else:a+=['-an']
        if copy:a+=['-c:v','copy']
        else:
            if not caps['libx264']:raise RuntimeError('libx264 unavailable; choose copy for compatible compressed sources')
            a+=['-vf',f'fps={p.capture_fps},'+scale(p.capture_width,p.capture_height),'-c:v','libx264','-threads','2','-preset','veryfast','-crf',str(p.crf),'-pix_fmt','yuv420p','-force_key_frames',f'expr:gte(t,n_forced*{p.segment_seconds})']
        a+=['-f','segment','-segment_time',str(p.segment_seconds),'-reset_timestamps','1','-segment_format','mp4','-segment_format_options','movflags=+faststart','-segment_list',str(folder/'segments.csv'),'-segment_list_size','64','-segment_list_type','csv',str(folder/'%012d.mp4')]
    a+=['-map','0:v:0','-an','-sn','-dn','-vf',f'fps={p.vision_fps},'+scale(p.vision_width,p.vision_height),'-c:v','mjpeg','-threads','1','-q:v',str(max(2,min(15,round((100-p.jpeg_quality)/5))))]
    # fifo isolates slow JPEG output when available. No custom FFmpeg patches.
    if folder is not None and caps['fifo'] and target.startswith('unix:'):
        a+=['-f','fifo','-fifo_format','image2pipe','-queue_size','8','-drop_pkts_on_overflow','1','-attempt_recovery','1','-recover_any_error','1','-recovery_wait_time','1','-format_opts','flush_packets=1',target]
    else:a+=['-f','image2pipe','-flush_packets','1',target]
    return a

class JPEGParser:
    """Incremental marker parser; ignore embedded JPEG thumbnails in APP segments."""
    def __init__(self,max_size=8*1024*1024):self.buf=bytearray();self.max_size=max_size;self.errors=0
    def feed(self,chunk):
        self.buf.extend(chunk);out=[]
        while True:
            start=self.buf.find(b'\xff\xd8')
            if start<0:
                self.buf[:]=self.buf[-1:] if self.buf[-1:]==b'\xff' else b'';break
            if start:del self.buf[:start]
            pos=2; scan=False;end=None;bad=False
            while pos<len(self.buf):
                if scan:
                    pos=self.buf.find(b'\xff',pos)
                    if pos<0:break
                if self.buf[pos]!=255:bad=True;break
                while pos<len(self.buf) and self.buf[pos]==255:pos+=1
                if pos>=len(self.buf):break
                marker=self.buf[pos];pos+=1
                if marker==0xd9:end=pos;break
                if marker==0xd8:bad=True;break
                if scan and (marker==0 or 0xd0<=marker<=0xd7):continue
                if marker==1 or 0xd0<=marker<=0xd7:continue
                if pos+2>len(self.buf):break
                n=int.from_bytes(self.buf[pos:pos+2],'big')
                if n<2:bad=True;break
                if pos+n>len(self.buf):break
                pos+=n;scan=marker==0xda
            if end:out.append(bytes(self.buf[:end]));del self.buf[:end];continue
            if bad or len(self.buf)>self.max_size:self.errors+=1;del self.buf[:2];continue
            break
        return out

def decode(b):
    with Image.open(io.BytesIO(b)) as im:return im.convert('RGB')
def jpeg(im,quality=80):
    f=io.BytesIO();im.save(f,'JPEG',quality=quality);return f.getvalue()
def small(b):
    with Image.open(io.BytesIO(b)) as im:
        im.draft('L',(160,90));return im.convert('L').resize((160,90),Image.Resampling.BILINEAR)
def difference(a,b,threshold):
    if a is None:return 1.
    h=ImageChops.difference(a,b).histogram();return sum(h[threshold+1:])/(b.width*b.height)
def resize(im,w,h):
    im=im.copy();im.thumbnail((w,h));return im

def extract(path,offset=0,duration=None,fps=1,width=0,height=0):
    a=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-ss',str(max(0,offset)),'-i',str(path),'-map','0:v:0','-an','-filter_threads','1']
    if duration is None:a+=['-frames:v','1']
    else:a+=['-t',str(duration)]
    filters=[]
    if duration is not None:filters.append(f'fps={fps}')
    if width and height:filters.append(scale(width,height))
    if filters:a+=['-vf',','.join(filters)]
    a+=['-c:v','mjpeg','-threads','1','-q:v','3','-f','image2pipe','pipe:1']
    r=subprocess.run(a,capture_output=True,timeout=60)
    if r.returncode:raise RuntimeError('FFmpeg extraction failed: '+r.stderr.decode(errors='replace')[-400:])
    return JPEGParser().feed(r.stdout)
