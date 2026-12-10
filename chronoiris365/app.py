from __future__ import annotations
import asyncio, base64, contextlib, hmac, json, logging, os, shutil, subprocess, tempfile, time
from datetime import datetime, timezone
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlsplit, urlencode, quote
import hashlib, secrets, threading, math
from typing import Literal
from .tls import tls_verify
from .media import extract,decode,capabilities
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from .config import Config, Vision
from .engine import Manager, recognize, resize, jpeg, get_model, encode_video, headers, embed, embedding_key
from .store import Store
from . import __version__

LOG=logging.getLogger('chronoiris365')
STATIC=Path(__file__).parent/'static'
def timestamp(v):
    if isinstance(v,(float,int)): return float(v)
    try:return float(v)
    except (ValueError,TypeError):pass
    try:
        dt=datetime.fromisoformat(v.replace('Z','+00:00'))
        if dt.tzinfo is None:raise ValueError('timezone required')
        return dt.timestamp()
    except Exception:raise HTTPException(400,'Use UNIX seconds or ISO 8601 with timezone')
def bounds(start,end,maxspan=None):
    a,b=timestamp(start),timestamp(end)
    if not (0<=a<b<1e12) or (maxspan and b-a>maxspan):raise HTTPException(400,'Invalid time range')
    return a,b

# Display precision only: do not modify stored times, signed URLs or durations.
_MCP_ABSOLUTE_TIMES = frozenset(('start','end','created','checked','now','started','last_frame','observed_end','requested_start','requested_end','time','x-chronoiris365-timestamp'))
def mcp_seconds(value):
    if isinstance(value,list):return [mcp_seconds(v) for v in value]
    if not isinstance(value,dict):return value
    result={}
    for k,v in value.items():
        if k.lower() in _MCP_ABSOLUTE_TIMES and isinstance(v,(int,float)) and not isinstance(v,bool):
            result[k]=int(v)
        elif k.lower()=='x-chronoiris365-timestamp' and isinstance(v,str):
            result[k]=str(int(float(v)))
        elif k in ('detail','profile','usage','ffmpeg','sources','vlm_inflight'):
            result[k]=v
        else:result[k]=mcp_seconds(v)
    return result

def create_app(config_path=None,data_dir=None):
    home=Path(os.getenv('XDG_CONFIG_HOME',Path.home()/'.config'))/'chronoiris365'
    root=Path(data_dir or os.getenv('CHRONOIRIS365_DATA',Path(os.getenv('XDG_DATA_HOME',Path.home()/'.local/share'))/'chronoiris365'))
    cfg=Config(config_path or os.getenv('CHRONOIRIS365_CONFIG',home/'config.toml')); store=Store(root); mgr=Manager(cfg,store)
    startup=cfg.get(); token=os.getenv('CHRONOIRIS365_TOKEN') or startup.access_token
    bind_host=os.getenv('CHRONOIRIS365_BIND_HOST',startup.host); allowed={'localhost','127.0.0.1','::1',bind_host}
    if startup.public_url:allowed.add(urlsplit(startup.public_url).hostname)
    @contextlib.asynccontextmanager
    async def lifespan(app):
        mgr.start();yield;await asyncio.to_thread(mgr.shutdown)
    app=FastAPI(title='ChronoIris365',version=__version__,lifespan=lifespan,docs_url=None,redoc_url=None);app.state.manager=mgr;app.state.store=store
    principal=ContextVar('principal',default=None)
    deletion_lock=threading.RLock()
    ADMIN='chronoiris365'
    def authenticate(request):
        settings=cfg.get();auth=request.headers.get('authorization','');uid=None;secret=''
        if auth.startswith('Bearer '):secret=auth[7:]
        elif auth.startswith('Basic '):
            try:uid,secret=base64.b64decode(auth[6:],validate=True).decode().split(':',1)
            except Exception:return None
        if not token:
            # Backward-compatible local single-user mode; never enable with user keys.
            if not settings.users and bind_host in ('127.0.0.1','localhost','::1'):return ADMIN
            return None
        def match(x):return hmac.compare_digest(secret.encode(),x.encode())
        if uid in (None,ADMIN) and match(token):return ADMIN
        for name,user in settings.users.items():
            if user.enabled and uid in (None,name) and match(user.token):return name
        return None
    def allowed_sources(user=None):
        user=principal.get() if user is None else user
        if user==ADMIN:return None
        settings=cfg.get();u=settings.users.get(user)
        if not u or not u.enabled:return set()
        return {sid for sid,r in settings.source_access.items() if r.owner==user or r.visibility=='common' or (r.visibility=='shared' and user in r.members)}
    def can_access(user,source):
        ids=allowed_sources(user);return ids is None or source in ids
    def require_admin():
        if principal.get()!=ADMIN:raise HTTPException(403,'Administrator required')
    def filtered_status():
        d=mgr.status();ids=allowed_sources()
        if ids is None:return d
        # Never expose global usage, connection URLs, raw errors or other sources.
        safe={'id','label','state','avg_latency','p95_latency','interval','effective_interval','queue','archive_queue','utilization','last_frame','success','failed','skipped','archive_dropped','transport','received_frames','reconnects','jpeg_errors','motion_dropped','usage'}
        cams=[{k:v for k,v in c.items() if k in safe} for c in d['cameras'] if c['id'] in ids]
        return {'now':d['now'],'cameras':cams,'started':None,'storage_bytes':None,'embedding':None,'ffmpeg':None}
    # Process-local signing key: restart invalidates all issued capabilities.
    signing_key=secrets.token_bytes(32)
    def credential(user):
        if user==ADMIN:return token or None
        u=cfg.get().users.get(user)
        return u.token if u and u.enabled else None
    def media_scope(path,params):
        # Bind the exact resource and its parameters. Include the stored path
        # to prevent an old URL accessing a reused SQLite row ID.
        import re
        m=re.fullmatch(r'/api/media/([0-9]+)',path)
        if m and not params:
            r=store.media_id(int(m[1]))
            if r:return r['source'],[r['path'],r['start'],r['end'],r['kind']]
        m=re.fullmatch(r'/api/(current_video|image_at)/([A-Za-z0-9_-]+)',path)
        if m and m[1]=='current_video' and set(params)=={'seconds'}:return m[2],[]
        if m and m[1]=='image_at' and set(params)=={'time'}:
            t=timestamp(params['time']);rows=store.media(m[2],t-.00001,t+.00001,10)
            if rows:
                r=rows[0];return m[2],[r['path'],r['start'],r['end'],r['kind']]
        m=re.fullmatch(r'/api/live/([A-Za-z0-9_-]+)\.jpg',path)
        if m and not params:return m[1],[]
        return None
    def digest(user,path,params,expires,scope):
        key=credential(user)
        if not key:return None
        msg=json.dumps([user,path,sorted(params.items()),expires,scope,key],ensure_ascii=False,separators=(',',':')).encode()
        return hmac.new(signing_key,msg,hashlib.sha256).hexdigest()
    def signed_url(base,relative):
        from urllib.parse import parse_qsl
        u=urlsplit(relative);params=dict(parse_qsl(u.query));user=principal.get();ttl=cfg.get().signed_media_ttl
        scope=media_scope(u.path,params)
        if not ttl or not scope or not can_access(user,scope[0]) or not credential(user):return base+relative
        expires=int(time.time())+ttl;sig=digest(user,u.path,params,expires,scope)
        if sig is None:return base+relative
        return base+u.path+'?'+urlencode({**params,'expires':expires,'viewer':user,'signature':sig})
    def signed_principal(request):
        if request.method not in ('GET','HEAD','OPTIONS') or not cfg.get().signed_media_ttl:return None
        pairs=request.query_params.multi_items();q=dict(pairs)
        if len(pairs)!=len(q):return None
        try:
            expiry=int(q.pop('expires'));user=q.pop('viewer');sig=q.pop('signature')
            if expiry<=time.time() or expiry>time.time()+3600 or len(sig)!=64:return None
            scope=media_scope(request.url.path,q)
            if not scope or not can_access(user,scope[0]):return None
            expected=digest(user,request.url.path,q,expiry,scope)
            if expected and hmac.compare_digest(expected,sig):return user
        except (ValueError,KeyError,TypeError,OverflowError,HTTPException):pass
        return None
    @app.middleware('http')
    async def security(request,call_next):
        host=request.url.hostname
        if bind_host not in ('0.0.0.0','::') and host not in allowed:return Response('Invalid host',status_code=400)
        origin=request.headers.get('origin');signed='signature' in request.query_params
        user=signed_principal(request) if signed else authenticate(request)
        if signed and user is None:return Response('Invalid or expired media URL',status_code=403)
        cors=False
        if signed:
            origins={v.strip() for v in cfg.get().media_cors_origins.split(',') if v.strip()}
            cors=bool(origin and origin in origins)
            if request.method=='OPTIONS':
                if not cors or request.headers.get('access-control-request-method') not in ('GET','HEAD'):return Response(status_code=403)
                if set(x.strip().lower() for x in request.headers.get('access-control-request-headers','').split(',') if x.strip())-{'range'}:return Response(status_code=403)
                response=Response(status_code=204,headers={'Access-Control-Allow-Methods':'GET, HEAD','Access-Control-Allow-Headers':'Range'})
            else:response=None
        else:
            if origin and origin!='null' and urlsplit(origin).netloc!=request.headers.get('host') and origin.rstrip('/')!=startup.public_url.rstrip('/'):return Response('Invalid origin',status_code=403)
            if origin=='null' or request.headers.get('sec-fetch-site')=='cross-site':return Response('Cross-site request denied',status_code=403)
            response=None
        if user is None:return Response('Authentication required',status_code=401,headers={'WWW-Authenticate':'Basic realm="ChronoIris365"'})
        if response is None:
            ctx=principal.set(user)
            try:response=await call_next(request)
            finally:principal.reset(ctx)
        if cors:
            response.headers['Access-Control-Allow-Origin']=origin;response.headers['Vary']='Origin';response.headers['Access-Control-Expose-Headers']='Content-Range, Accept-Ranges, Content-Length'
        response.headers['Referrer-Policy']='no-referrer';response.headers['X-Content-Type-Options']='nosniff';response.headers['Cache-Control']='no-store';response.headers['X-Frame-Options']='DENY';response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'";return response
    def source_exists(s):
        if not isinstance(s,str) or not can_access(principal.get(),s):raise HTTPException(404,'Unknown source')
        if s not in cfg.get().sources and s not in store.known_sources():raise HTTPException(404,'Unknown source')
    def media_record(r):
        return {k:v for k,v in r.items() if k!='path'}|{'url':f'/api/media/{r["id"]}'}
    def current(s):
        source_exists(s);settings=cfg.get();src=settings.sources.get(s)
        if src and not src.remember:
            with mgr.lock:cam=mgr.cameras.get(s)
            if cam:
                with cam.lock:c=dict(cam.current_memory or {})
            else:c={}
        else:c=store.current(s)
        c=c or {'source':s,'observation':None,'state':'not_observed','checked':None}; statuses={x['id']:x for x in filtered_status()['cameras']};c['capture_status']=statuses.get(s); c['now']=time.time();o=c.get('observation');c['observation_age_seconds']=max(0,time.time()-o['end']) if o else None;return c
    def media_range(s,a,b):
        source_exists(s);a,b=bounds(a,b);rows=store.media(s,a,b,1001);truncated=len(rows)>1000;rows=rows[:1000];parts=[];cursor=a
        for r in rows:
            l=max(a,r['start']);rr=min(b,r['end'])
            if l>cursor+.001:parts.append({'kind':'gap','start':cursor,'end':l})
            parts.append(media_record(r)|{'requested_start':l,'requested_end':rr});cursor=max(cursor,rr)
        if cursor<b and not truncated:parts.append({'kind':'gap','start':cursor,'end':b})
        return {'source':s,'start':a,'end':b,'parts':parts,'truncated':truncated,'note':'image = representative frame, not continuous video; gap = no retained media'}
    def snapshot(s,t):
        source_exists(s);t=timestamp(t);rows=store.media(s,t-.00001,t+.00001,10)
        if not rows:raise HTTPException(404,'No retained image or video at that time')
        r=rows[0];path=store.root/r['path']
        if r['kind']=='image':return Response(path.read_bytes(),media_type='image/jpeg',headers={'X-ChronoIris365-Image-Kind':'representative','X-ChronoIris365-Timestamp':str(r['start'])})
        frames=extract(path,t-r['start'])
        if not frames:raise HTTPException(404,'Frame unavailable')
        return Response(frames[0],media_type='image/jpeg',headers={'X-ChronoIris365-Image-Kind':'video-frame-approximate','X-ChronoIris365-Timestamp':str(t)})
    def reanalyze(s,a,b,instruction):
        with deletion_lock:return reanalyze_locked(s,a,b,instruction)
    def reanalyze_locked(s,a,b,instruction):
        source_exists(s);a,b=bounds(a,b,30);settings=cfg.get();p=settings.profiles[settings.sources[s].profile] if s in settings.sources else next(iter(settings.profiles.values()));frames=[]
        for r in store.media(s,a,b):
            path=store.root/r['path']
            if r['kind']=='image':
                if a<=r['start']<b:
                    frames.append((r['start'],jpeg(resize(decode(path.read_bytes()),p.vision_width,p.vision_height))))
                continue
            ts=max(a,r['start']);end=min(b,r['end'])
            for i,frame in enumerate(extract(path,ts-r['start'],end-ts,p.vision_fps,p.vision_width,p.vision_height)):
                frames.append((ts+i/p.vision_fps,frame))
        frames.sort(key=lambda x:x[0]);frames=frames[:240]
        if not frames:raise HTTPException(404,'No saved frames in period')
        # Irregular archived samples use image input to preserve timestamps and gaps.
        base_e=settings.vision_for(s);e=base_e.model_copy(update={'mode':'images'}) if base_e.mode!='mock' else base_e
        with mgr.vision_slot(settings.sources[s].vlm_id if s in settings.sources else next(iter(settings.vlms)),e.max_parallel):detail,model,latency,usage=recognize(e,frames,p,instruction=instruction+'．保存画像には欠落区間があり得る．フレーム間の出来事を断定しない．')
        src=cfg.get().sources.get(s);oid=store.observation(s,frames[0][0],frames[-1][0],detail,model,p.model_dump(),latency,'reanalysis') if src is None or src.remember else None;return {'id':oid,'detail':detail,'start':frames[0][0],'end':frames[-1][0],'frames':len(frames),'usage':usage,'coverage':media_range(s,a,b),'input_mode':e.mode}
    @app.get('/')
    def index():return FileResponse(STATIC/'index.html')
    @app.get('/static/{name}')
    def static(name:str):
        if name not in ('app.js','style.css','logo.svg'):raise HTTPException(404)
        return FileResponse(STATIC/name)
    @app.get('/api/status')
    def status():return filtered_status()|{'version':__version__,'disk_free_bytes':shutil.disk_usage(root).free if principal.get()==ADMIN else None}
    @app.get('/api/me')
    def me():return {'user':principal.get(),'admin':principal.get()==ADMIN}
    @app.get('/api/config')
    def config():require_admin();return cfg.public()
    @app.get('/api/sources')
    def sources():
        d={**{k:{'label':k+' (archive)','archived':True} for k in store.known_sources()},**{k:{'label':v.label,'archived':False} for k,v in cfg.get().sources.items()}}
        ids=allowed_sources();return {k:v for k,v in d.items() if ids is None or k in ids}
    @app.put('/api/config')
    def update(body:dict):
        require_admin()
        if body.get('users') and not token:raise HTTPException(409,'Set administrator token and restart before adding user keys')
        if token and isinstance(body.get('users',{}),dict) and any(u.get('token')==token for u in body.get('users',{}).values() if isinstance(u,dict)):raise HTTPException(422,'User key duplicates active administrator token')
        nonlocal signing_key
        try:
            with deletion_lock, cfg.lock:
                old=cfg.get();new=cfg.update(body)
                if old.users!=new.users or old.source_access!=new.source_access or old.signed_media_ttl!=new.signed_media_ttl:
                    signing_key=secrets.token_bytes(32)
        except (ValueError,ValidationError) as e:raise HTTPException(422,str(e))
        # Reconcile off the HTTP thread; maintenance will retry draining changed sources.
        import threading
        threading.Thread(target=mgr.reconcile,daemon=True).start();return {'ok':True,'network_restart_required':True,'config':cfg.public()}
    @app.get('/api/storage')
    def storage():
        require_admin();return store.storage_summary()|{'sources':sources(),'max_storage_gb':cfg.get().max_storage_gb}
    @app.post('/api/storage/delete')
    def delete_storage(body:dict):
        nonlocal signing_key
        require_admin()
        for key in ('execute','complete','include_memory','include_protected','archived_only'):
            if key in body and type(body[key]) is not bool:raise HTTPException(422,'Boolean required: '+key)
        execute=body.get('execute',False);complete=body.get('complete',False);memory=body.get('include_memory',False) or complete;protected=body.get('include_protected',False)
        source=body.get('source');mid=body.get('media_id');archived=body.get('archived_only',False)
        if source is not None and not isinstance(source,str):raise HTTPException(422,'Invalid source')
        if mid is not None and (type(mid) is not int or mid<=0 or memory or archived):raise HTTPException(422,'Invalid media selection')
        a,b=bounds(body.get('start',0),body.get('end',999999999999))
        if complete and (a!=0 or b!=999999999999 or mid is not None or (source is None and not archived)):raise HTTPException(422,'Complete deletion requires a source or archived-only selection and all time')
        if execute and body.get('confirm')!='DELETE':raise HTTPException(422,'Confirmation required')
        with deletion_lock:
            settings=cfg.get();known=set(store.known_sources())|set(settings.sources)
            if source is not None and source not in known:raise HTTPException(404,'Unknown source')
            if mid is not None:
                row=store.media_id(mid)
                if not row or (source is not None and row['source']!=source):raise HTTPException(404,'Unknown media')
                source=row['source']
            ids=sorted(({source} if source is not None else known) - (set(settings.sources) if archived else set()))
            if execute and 'expected_sources' in body and body['expected_sources']!=ids:raise HTTPException(409,'Source selection changed; preview again')
            if execute and complete:
                preview=store.delete_records(ids,a,b,memory,protected,mid,False,True)
                if preview['protected_count'] and not protected:raise HTTPException(409,'Protected media must be explicitly included')
                # Disable first, then drain all capture/recognition threads before deleting.
                with cfg.lock:
                    settings=cfg.get()
                    for sid in ids:
                        if sid in settings.sources:settings.sources[sid].enabled=False
                    cfg.save(settings)
                mgr.reconcile()
                with mgr.lock:
                    if any(sid in mgr.cameras for sid in ids):raise HTTPException(409,'Source stopping; retry after capture and recognition have stopped')
            try:result=store.delete_records(ids,a,b,memory,protected,mid,execute,complete)
            except ValueError as e:raise HTTPException(409,str(e))
            if execute and complete and not result['failed']:
                with cfg.lock:
                    settings=cfg.get()
                    for sid in ids:settings.sources.pop(sid,None);settings.source_access.pop(sid,None)
                    cfg.save(settings)
                    signing_key=secrets.token_bytes(32)
            return result|{'sources':ids,'complete':complete,'executed':execute}
    @app.put('/api/sources/{source}/enabled')
    def enable_source(source:str,body:dict):
        require_admin()
        if type(body.get('enabled')) is not bool:raise HTTPException(422,'Boolean enabled required')
        with deletion_lock, cfg.lock:
            s=cfg.get()
            if source not in s.sources:raise HTTPException(404,'Unknown source')
            s.sources[source].enabled=body['enabled'];cfg.save(s)
        threading.Thread(target=mgr.reconcile,daemon=True).start()
        return {'enabled':body['enabled']}
    @app.post('/api/test/{kind}')
    def test(kind:str, vlm_id:str='default'):
        require_admin()
        e=cfg.get().vlms.get(vlm_id) if kind=='vlm' else cfg.get().embedding if kind=='embedding' else None
        if e is None:raise HTTPException(404)
        try:
            import httpx
            if kind=='vlm' and e.mode=='mock':return {'model':'mock','note':'Synthetic recognition only'}
            with httpx.Client(verify=tls_verify(e.verify_tls),timeout=e.timeout) as c:
                r=c.get(e.url.rstrip('/')+'/models',headers=headers(e));r.raise_for_status(); models=[x['id'] for x in r.json()['data']]
            return {'model':e.model or (models[0] if models else None),'available_models':models,'configured_model_found':not e.model or e.model in models,'note':'Model listing only; live inference tested by recognition status'}
        except Exception as ex:raise HTTPException(502,str(ex)[:500])
    @app.get('/api/embedding/progress')
    def embedding_progress():
        require_admin();e=cfg.get().embedding
        key=embedding_key(e,e.model) if e.model else (mgr.embedding_model_key if mgr.embedding_model_url==e.url else None)
        return store.embedding_counts(key)|{'status':mgr.embedding_status,'enabled':e.enabled}
    @app.post('/api/embedding/probe')
    def embedding_probe():
        require_admin();e=cfg.get().embedding;started=time.monotonic()
        try:
            model=get_model(e);vectors=embed(e,['男性が椅子に腰掛けた','人が座った','自動車が道路を走る'],model)
            if len(vectors)!=3 or not vectors[0] or any(len(v)!=len(vectors[0]) for v in vectors):raise ValueError('Invalid embedding dimensions')
            def cosine(a,b):
                value=sum(x*y for x,y in zip(a,b))/(math.sqrt(sum(x*x for x in a))*math.sqrt(sum(y*y for y in b)))
                if not math.isfinite(value):raise ValueError('Invalid embedding')
                return max(-1.,min(1.,value))
            return {'model':model,'dimensions':len(vectors[0]),'similar':cosine(vectors[0],vectors[1]),'different':cosine(vectors[0],vectors[2]),'elapsed_seconds':time.monotonic()-started}
        except Exception as ex:raise HTTPException(502,str(ex)[:500])
    @app.post('/api/embedding/rebuild')
    def embedding_rebuild():
        require_admin();e=cfg.get().embedding
        if not e.enabled:raise HTTPException(409,'Enable Embedding first')
        if not mgr.embedding_lock.acquire(blocking=False):raise HTTPException(409,'Indexing in progress; retry later')
        try:
            model=get_model(e);key=embedding_key(e,model);count=store.clear_embeddings(key)
            mgr.embedding_status='indexing';return {'deleted':count}
        except Exception as ex:raise HTTPException(502,str(ex)[:500])
        finally:mgr.embedding_lock.release()
    probe_lock=threading.Lock()
    @app.post('/api/vlm/probe')
    def probe(body:dict):
        require_admin()
        from .probe import run_probe
        kind=body.get('kind')
        if kind not in ('models','text','image','video'):raise HTTPException(422,'Unknown test kind')
        raw=body.get('endpoint')
        if not isinstance(raw,dict):raise HTTPException(422,'Endpoint settings required')
        raw=dict(raw); sid=body.get('saved_id'); saved=cfg.get().vlms.get(sid) if isinstance(sid,str) else None
        if raw.get('api_key')=='********':
            if saved is None:raise HTTPException(422,'Saved API key not found')
            # Never forward a saved secret to a newly edited destination.
            if raw.get('url')!=saved.url:raise HTTPException(422,'URL changed; enter API key again before testing')
            raw['api_key']=saved.api_key
        try:e=Vision.model_validate(raw)
        except (ValueError,ValidationError):raise HTTPException(422,'Invalid VLM settings')
        if urlsplit(e.url).scheme not in ('http','https'):raise HTTPException(422,'HTTP(S) URL required')
        if e.mode=='mock' and kind!='models':raise HTTPException(422,'Select a real VLM input mode before testing')
        # Probes do not write observations; serialize probes and share the saved VLM slot.
        with probe_lock:
            with mgr.vision_slot(sid if saved else '__probe__',saved.max_parallel if saved else 1):
                return run_probe(e,kind)
    @app.get('/api/current/{source}')
    def cur(source:str):return current(source)
    @app.get('/api/live/{source}.jpg')
    def live(source:str):
        source_exists(source)
        with mgr.lock:cam=mgr.cameras.get(source)
        if not cam:raise HTTPException(503,'No fresh live frame')
        with cam.lock:f=cam.ring[-1] if cam.ring else None
        if not f or time.time()-f[0]>10:raise HTTPException(503,'No fresh live frame')
        return Response(f[1],media_type='image/jpeg',headers={'X-ChronoIris365-Timestamp':str(f[0])})
    @app.get('/api/live/{source}/stream')
    async def stream(source:str,request:Request):
        source_exists(source);user=principal.get()
        async def gen():
            last=0; active=None
            try:
                while not await request.is_disconnected():
                    if authenticate(request)!=user or not can_access(user,source):break
                    cam=mgr.cameras.get(source)
                    if cam is not active:
                        if active:
                            with active.lock:active.viewers=max(0,active.viewers-1)
                        active=cam
                        if active:
                            with active.lock:active.viewers+=1
                    f=cam.live if cam else None
                    if f and f[0]!=last and time.time()-f[0]<10:
                        last=f[0];yield b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(f[1])).encode()+b'\r\n\r\n'+f[1]+b'\r\n'
                    await asyncio.sleep(.2)
            finally:
                if active:
                    with active.lock:active.viewers=max(0,active.viewers-1)
        return StreamingResponse(gen(),media_type='multipart/x-mixed-replace; boundary=frame')
    @app.get('/api/current_video/{source}')
    def current_video(source:str,seconds:float=Query(10,ge=1,le=30)):
        source_exists(source); frames=[f for f in mgr.frames(source) if f[0]>=time.time()-seconds]
        if len(frames)<2:raise HTTPException(503,'Insufficient recent frames')
        fps=(len(frames)-1)/max(.01,frames[-1][0]-frames[0][0])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'clip.mp4';encode_video([b for _,b in frames],fps,path);data=path.read_bytes()
        return Response(data,media_type='video/mp4',headers={'X-ChronoIris365-Start':str(frames[0][0]),'X-ChronoIris365-End':str(frames[-1][0]),'X-ChronoIris365-Mode':'sampled-ring-buffer'})
    @app.get('/api/observations')
    def obs(source:str|None=None,start:str='0',end:str='999999999999',limit:int=Query(100,ge=1,le=1000)):
        if source is not None:source_exists(source)
        a,b=bounds(start,end);return store.observations(source,a,b,limit,allowed_sources())
    @app.get('/api/scene_at/{source}')
    def at(source:str,time:str):
        source_exists(source);t=timestamp(time);return {'source':source,'time':t,'observations':store.at(source,t),'estimates':store.estimates(source,t-.001,t+.001),'media':media_range(source,max(0,t-.001),t+.001),'gaps':store.gaps(source,t-.001,t+.001)}
    @app.get('/api/timeline/{source}')
    def timeline(source:str,start:str,end:str):
        a,b=bounds(start,end);return {'media':media_range(source,a,b),'observations':store.observations(source,a,b,1000),'estimates':store.estimates(source,a,b),'gaps':store.gaps(source,a,b)}
    @app.get('/api/media_range/{source}')
    def mr(source:str,start:str,end:str):return media_range(source,start,end)
    @app.api_route('/api/media/{media_id}',methods=['GET','HEAD'])
    def media(media_id:int):
        r=store.media_id(media_id)
        if not r or not can_access(principal.get(),r['source']):raise HTTPException(404,'Media unavailable')
        path=store.root/r['path']
        if not path.is_file():raise HTTPException(404,'File missing')
        return FileResponse(path,media_type='video/mp4' if r['kind']=='video' else 'image/jpeg')
    @app.get('/api/image_at/{source}')
    def image(source:str,time:str):return snapshot(source,time)
    def scoped_search(q,source,a,b,limit,mode="hybrid",min_similarity=None):
        try:result=mgr.search(q,source,a,b,limit,allowed_sources(),mode,min_similarity)
        except ValueError as ex:raise HTTPException(422,str(ex))
        if principal.get()!=ADMIN and result.get('warning'):result['warning']='Embedding unavailable or disabled'
        return result
    @app.get('/api/search')
    def search(q:str=Query(min_length=1,max_length=1000),source:str|None=None,start:str='0',end:str='999999999999',limit:int=Query(30,ge=1,le=100),mode:Literal["lexical","semantic","hybrid"]="hybrid",min_similarity:float|None=Query(None,ge=-1,le=1)):
        if source is not None:source_exists(source)
        a,b=bounds(start,end);return scoped_search(q,source,a,b,limit,mode,min_similarity)
    @app.post('/api/reanalyze/{source}')
    def rean(source:str,body:dict):
        try:return reanalyze(source,body['start'],body['end'],str(body.get('instruction',''))[:4000])
        except KeyError:raise HTTPException(400,'start/end required')
        except HTTPException:raise
        except Exception as e:raise HTTPException(502,str(e)[:500] if principal.get()==ADMIN else 'Recognition failed')
    @app.post('/api/observe/{source}')
    def observe(source:str,body:dict):
        source_exists(source);s=cfg.get();
        if source not in s.sources:raise HTTPException(503,'Source is archived')
        p=s.profiles[s.sources[source].profile];frames=mgr.frames(source);frames=[x for x in frames if x[0]>=time.time()-p.window]
        if not frames:raise HTTPException(503,'No fresh frames')
        try:
            with mgr.vision_slot(s.sources[source].vlm_id,s.vision_for(source).max_parallel):detail,model,latency,usage=recognize(s.vision_for(source),frames,p,instruction=str(body.get('instruction',''))[:4000])
            return {'detail':detail,'model':model,'start':frames[0][0],'end':frames[-1][0],'latency':latency,'usage':usage}
        except Exception as e:raise HTTPException(502,str(e)[:500] if principal.get()==ADMIN else 'Recognition failed')
    @app.post('/api/protect/{source}')
    def protect(source:str,body:dict):
        require_admin();source_exists(source);a,b=bounds(body.get('start'),body.get('end'));return {'updated':store.protect(source,a,b,bool(body.get('protect',True)))}
    # Stateless MCP Streamable HTTP, JSON response or one-shot SSE when requested.
    def tool(name,desc,props,required):return {'name':name,'description':desc,'inputSchema':{'type':'object','properties':props,'required':required,'additionalProperties':False}}
    st={'type':'string'};num={'type':'number'};tm={'anyOf':[num,st],'description':'UNIX seconds or ISO8601 with timezone'};src={'source':st};rg={**src,'start':tm,'end':tm};names=[
        tool('list_sources','List current sources and health',{},[]),tool('get_current_scene','Cached current scene, including age and capture status',src,['source']),tool('get_current_image','Latest camera JPEG (image content)',src,['source']),tool('observe_scene','Analyze recent frames on demand',{**src,'instruction':st},['source']),tool('get_scene_at','Retrieve observations covering a time',{**src,'time':tm},['source','time']),tool('get_recent_activity','Recent observations',{**src,'seconds':num},['source']),tool('get_image_at','Archived image at time, representative if no motion video',{**src,'time':tm},['source','time']),tool('get_video_range','Video manifest with time offsets and missing intervals',rg,['source','start','end']),tool('get_video_at','Saved clip covering specified time',{**src,'time':tm},['source','time']),tool('get_current_video','Sampled current clip URL and recently archived video manifest',{**src,'seconds':num},['source']),tool('search_memory','Hybrid semantic/lexical search',{'source':st,'q':st,'start':tm,'end':tm,'mode':{'type':'string','enum':['lexical','semantic','hybrid']},'limit':{'type':'integer','minimum':1,'maximum':100},'min_similarity':{'type':'number','minimum':-1,'maximum':1}},['q']),tool('reanalyze_period','Reanalyze stored frames, maximum 30 seconds',{**rg,'instruction':st},['source','start','end'])]
    def call(n,a,base):
        if not isinstance(a,dict):raise ValueError('Invalid arguments')
        spec=next((t for t in names if t['name']==n),None)
        if not spec or any(k not in a for k in spec['inputSchema']['required']):raise ValueError('Missing required argument or unknown tool')
        s=a.get('source');now=time.time()
        if 'source' in a:source_exists(s)
        if n=='list_sources':return filtered_status()|{'sources':sources()}
        if n=='get_current_scene':return current(s)
        if n in ('get_current_image','get_image_at'):
            r=live(s) if n=='get_current_image' else snapshot(s,a['time']);rel='/api/live/'+quote(s,safe='')+'.jpg' if n=='get_current_image' else '/api/image_at/'+quote(s,safe='')+'?'+urlencode({'time':a['time']});return [{'type':'text','text':json.dumps(mcp_seconds(dict(r.headers)|{'url':signed_url(base,rel),'url_note':'Live image URL changes with time' if n=='get_current_image' else 'Archived frame URL'}),ensure_ascii=False)},{'type':'image','data':base64.b64encode(r.body).decode(),'mimeType':'image/jpeg'}]
        if n=='observe_scene':return observe(s,a)
        if n=='get_scene_at':
            result=at(s,a['time'])
            for part in result['media']['parts']:
                if 'url' in part:part['url']=signed_url(base,part['url'])
            return result
        if n=='get_recent_activity':return store.observations(s,now-min(max(float(a.get('seconds',60)),1),86400),now,100)
        if n in ('get_video_range','get_current_video','get_video_at'):
            if n=='get_video_range':result=media_range(s,a['start'],a['end'])
            elif n=='get_video_at':
                t=timestamp(a['time']);result=media_range(s,max(0,t-.001),t+.001)
            else:
                seconds=min(max(float(a.get('seconds',10)),1),30);result=media_range(s,now-seconds,now);result['live_clip_url']=signed_url(base,'/api/current_video/'+quote(s,safe='')+'?seconds='+str(seconds));result['live_clip_note']='Sampled ring buffer at retrieval time, not original FPS' 
            for part in result['parts']:
                if 'url' in part:part['url']=signed_url(base,part['url'])
            return result
        if n=='search_memory':
            l,r=bounds(a.get('start',0),a.get('end',now+1));return scoped_search(str(a['q'])[:1000],s,l,r,min(100,max(1,int(a.get('limit',20)))),a.get('mode','hybrid'),a.get('min_similarity'))
        if n=='reanalyze_period':
            result=reanalyze(s,a['start'],a['end'],str(a.get('instruction',''))[:4000])
            for part in result['coverage']['parts']:
                if 'url' in part:part['url']=signed_url(base,part['url'])
            return result
        raise ValueError('Unknown tool')
    @app.post('/mcp')
    async def mcp(request:Request):
        try:b=await request.json()
        except Exception:return JSONResponse({'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}},400)
        if not isinstance(b,dict) or b.get('jsonrpc')!='2.0':return JSONResponse({'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}},400)
        method=b.get('method');p=b.get('params') or {};i=b.get('id');out={'jsonrpc':'2.0','id':i}
        if 'id' not in b:return Response(status_code=202)
        if method=='initialize':out['result']={'protocolVersion':p.get('protocolVersion') if p.get('protocolVersion') in ('2025-03-26','2025-06-18','2025-11-25') else '2025-11-25','capabilities':{'tools':{}},'serverInfo':{'name':'ChronoIris365','version':__version__}}
        elif method=='ping':out['result']={}
        elif method=='tools/list':out['result']={'tools':names}
        elif method=='tools/call':
            try:
                base=cfg.get().public_url.rstrip('/') or str(request.base_url).rstrip('/');result=await asyncio.to_thread(call,p['name'],p.get('arguments') or {},base)
                out['result']={'content':result if isinstance(result,list) and result and isinstance(result[0],dict) and 'type' in result[0] else [{'type':'text','text':json.dumps(mcp_seconds(result),ensure_ascii=False)}]}
            except Exception as e:out['result']={'content':[{'type':'text','text':str(e)[:1000] if principal.get()==ADMIN or isinstance(e,HTTPException) else 'Tool failed'}],'isError':True}
        else:out['error']={'code':-32601,'message':'Method not found'}
        accept=request.headers.get('accept','')
        if 'text/event-stream' in accept and 'application/json' not in accept:return Response('event: message\ndata: '+json.dumps(out,ensure_ascii=False)+'\n\n',media_type='text/event-stream')
        return JSONResponse(out)
    return app
