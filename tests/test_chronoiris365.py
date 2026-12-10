import base64,json,threading,time,subprocess,sqlite3
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from chronoiris365.config import Config,Source,Profile,Vision
from chronoiris365.store import Store
from chronoiris365.engine import difference,parse_answer,recognize,jpeg,encode_video
from chronoiris365.app import create_app


def test_config(tmp_path):
    path=tmp_path/'config.toml';c=Config(path);s=c.get();s.vlm.api_key='abc';s.profiles['Custom']=Profile(prompt='日本語\n複数行 "test"');c.save(s)
    c=Config(path);assert c.get().profiles['Custom'].prompt==s.profiles['Custom'].prompt
    d=c.public();assert d['vlms']['default']['api_key']=='********';d['port']=9876;c.update(d);assert c.get().vlm.api_key=='abc';assert c.get().port==9876
    assert path.stat().st_mode&0o777==0o600


def test_store(tmp_path):
    st=Store(tmp_path);oid=st.observation('cam',100,110,{'current_scene':'机の上の白いコップ','changes':'持ち上げた'},'x',{},1)
    st.check('cam',115,'unchanged_estimate',10);st.check('cam',120,'unchanged_estimate',10)
    assert st.current('cam')['checked']==120
    assert st.estimates('cam',116,119)[0]['start']==110
    assert st.at('cam',105)[0]['id']==oid
    assert st.search('コップ','cam',0,200,10)[0]['id']==oid
    st.put_embedding(oid,'model',[1,0]);assert st.search('カップ','cam',0,200,10,[1,0],'model')[0]['id']==oid
    path=st.media_root/'sample.jpg';path.write_bytes(b'abc');mid=st.add_media('cam',100,110,'image',path);assert st.media('cam',105,106)[0]['id']==mid
    st.protect('cam',100,110,True);assert st.prune(1,0,0)==0;st.protect('cam',100,110,False);assert st.prune(1,0,0)==1
    assert st.gaps('cam',100,110)[0]['reason']=='retention'


def test_motion_and_parse():
    a=Image.new("L",(160,90));b=a.copy();ImageDraw.Draw(b).rectangle((1,1,9,9),fill=255)
    assert 0<difference(a,b,22)<.01
    assert parse_answer('```json\n{"current_scene":"hello"}\n```')['format']=='json'
    assert parse_answer('not JSON')['format']=='text'


def test_api_and_mcp(tmp_path):
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.access_token='secret';cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data')
    with TestClient(app,base_url='http://localhost') as c:
        h={'Authorization':'Bearer secret'}
        assert c.get('/api/status').status_code==401
        assert c.get('/api/status',headers=h).status_code==200
        assert c.get('/api/status',headers={**h,'Origin':'https://bad.example'}).status_code==403
        assert c.get('/api/status',headers={**h,'Host':'bad.example'}).status_code==400
        assert c.get('/api/config',headers=h).json()['access_token']=='********'
        def rpc(method,params=None):return c.post('/mcp',headers=h,json={'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
        assert rpc('initialize',{'protocolVersion':'2025-06-18'}).json()['result']['protocolVersion']=='2025-06-18'
        assert any(x['name']=='get_video_range' for x in rpc('tools/list').json()['result']['tools'])
        assert 'not_observed' in rpc('tools/call',{'name':'get_current_scene','arguments':{'source':'camera1'}}).json()['result']['content'][0]['text']
        assert c.post('/mcp',headers={**h,'Accept':'text/event-stream'},json={'jsonrpc':'2.0','id':1,'method':'ping'}).headers['content-type'].startswith('text/event-stream')
        assert c.get('/mcp',headers=h).status_code==405
        assert c.get('/api/scene_at/camera1?time=2026-12-10T00:00:00%2B09:00',headers=h).status_code==200


def test_openai_video_and_images(tmp_path):
    received=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers['Content-Length'])));received.append(data)
            body=json.dumps({'choices':[{'message':{'content':'{"current_scene":"黄色い四角","changes":"移動"}'}}],'usage':{'prompt_tokens':100,'completion_tokens':20}}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        e=Vision(url=f'http://127.0.0.1:{server.server_port}/v1',model='test',mode='video');p=Profile(vision_fps=2);b=jpeg(Image.new("RGB",(160,120)));frames=[(100,b),(100.5,b),(101,b)]
        d,m,t,u=recognize(e,frames,p);assert d['current_scene']=='黄色い四角';assert u['prompt_tokens']==100
        url=received[-1]['messages'][1]['content'][0]['video_url']['url'];path=tmp_path/'input.mp4';path.write_bytes(base64.b64decode(url.split(',')[1]));assert subprocess.run(['ffprobe','-v','error',str(path)]).returncode==0
        e.mode='images';recognize(e,frames,p);assert len([v for v in received[-1]['messages'][1]['content'] if v['type']=='image_url'])==3
    finally:server.shutdown();server.server_close()


def test_continuous_demo(tmp_path):
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.vlm.mode='mock';s.min_free_gb=0;s.sources={'demo':Source(kind='demo',label='demo')};s.profiles['Stationary']=Profile(capture_fps=5,capture_width=320,capture_height=240,vision_fps=2,vision_width=320,vision_height=240,window=2,interval=1,segment_seconds=2,recognition='periodic',storage='continuous');cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data')
    with TestClient(app,base_url='http://localhost') as c:
        end=time.monotonic()+15
        while time.monotonic()<end:
            status=c.get('/api/status').json();cams=status['cameras'];
            if cams and cams[0]['success']>=2 and status['storage_bytes']>0:break
            time.sleep(.25)
        assert cams[0]['success']>=2,status
        assert status['storage_bytes']>0,status
        assert c.get('/api/live/demo.jpg').status_code==200
        assert c.get('/api/current_video/demo?seconds=2').status_code==200
        cur=c.get('/api/current/demo').json();assert cur['observation']['model']=='mock'
        obs=c.get('/api/observations?source=demo').json();assert len(obs)>=2
        a=time.time()-60;b=time.time();timeline=c.get(f'/api/timeline/demo?start={a}&end={b}').json();video=next(p for p in timeline['media']['parts'] if p['kind']=='video');r=c.get(video['url'],headers={'Range':'bytes=0-99'});assert r.status_code==206 and len(r.content)==100
        r=c.get(f'/api/image_at/demo?time={video["start"]+.2}');assert r.status_code==200
        r=c.post('/api/reanalyze/demo',json={'start':video['start'],'end':video['end'],'instruction':'test'});assert r.status_code==200,r.text
        assert r.json()['detail']['format']=='mock'
        assert c.get('/api/search?q=デモ認識').json()['results']
    # Shutdown drains video storage.
    assert list((tmp_path/'data'/'media').rglob('*.mp4'))


def test_jpeg_parser_and_ffmpeg_config(tmp_path):
    from chronoiris365.media import JPEGParser,capture_command,capabilities
    b=jpeg(Image.new('RGB',(160,120),'blue')); p=JPEGParser()
    # APP marker includes a nested thumbnail JPEG with EOI.
    nested=b[:2]+b'\xff\xe1'+(len(b)+2).to_bytes(2,'big')+b+b[2:]
    received=[]
    data=nested+b
    for i in range(0,len(data),13):received+=p.feed(data[i:i+13])
    assert received==[nested,b]
    src=Source(kind='network',uri='srt://127.0.0.1:12345?mode=listener')
    cmd=capture_command(src,Profile(),'unix:/tmp/test.sock',tmp_path)
    assert 'copy' in cmd and '-protocol_whitelist' in cmd and 'srt' in cmd[cmd.index('-protocol_whitelist')+1].split(',')
    assert capabilities()['version'].startswith('ffmpeg version')


def test_multi_vlm_and_migration(tmp_path):
    import tomllib
    from chronoiris365.config import Settings
    from chronoiris365.engine import Manager
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.vlms['other']=Vision(model='other',api_key='secret',max_parallel=2);s.sources['camera1'].vlm_id='other';cfg.save(s)
    assert cfg.get().vision_for('camera1').model=='other'
    d=cfg.public();assert d['vlms']['other']['api_key']=='********';cfg.update(d);assert cfg.get().vlms['other'].api_key=='secret'
    old=s.model_dump();old['vlm']=old.pop('vlms')['default'];old['sources']['camera1'].pop('vlm_id');assert 'default' in Settings.model_validate(old).vlms
    mgr=Manager(cfg,Store(tmp_path/'db'))
    with mgr.vision_slot('default',1):
        with mgr.vision_slot('other',1):assert mgr.vision_counts=={'default':1,'other':1}
    assert mgr.vision_counts=={'default':0,'other':0}


def test_client_command():
    import runpy
    c=runpy.run_path(str(Path(__file__).resolve().parents[1]/'client'/'chronoiris365_client.py'))
    args=c['command'](c['DEFAULT']['sources']['camera1']);assert args[0]=='ffmpeg' and args[-1].startswith('srt://')
    assert args[args.index('-c:v')+1]=='libx264'


def test_network_srt(tmp_path):
    import socket,pytest
    from chronoiris365.media import capabilities
    if not capabilities()['srt']:pytest.skip('SRT unavailable in FFmpeg build')
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.vlm.mode='mock';s.min_free_gb=0
    s.sources={'net':Source(kind='network',uri=f'srt://127.0.0.1:{port}?mode=listener',archive_codec='copy',read_timeout=10)}
    s.profiles['Stationary']=Profile(capture_fps=5,capture_width=320,capture_height=240,vision_fps=2,vision_width=320,vision_height=240,window=2,interval=1,segment_seconds=2,recognition='periodic',storage='continuous');cfg.save(s)
    sender=None
    with TestClient(create_app(cfg.path,tmp_path/'data'),base_url='http://localhost') as c:
        try:
            time.sleep(.8)
            sender=subprocess.Popen(['ffmpeg','-hide_banner','-loglevel','error','-re','-f','lavfi','-i','testsrc2=size=320x240:rate=5','-an','-c:v','libx264','-threads','1','-preset','ultrafast','-tune','zerolatency','-g','10','-f','mpegts',f'srt://127.0.0.1:{port}?mode=caller'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            end=time.monotonic()+18
            while time.monotonic()<end:
                st=c.get('/api/status').json()
                if st['cameras'][0]['success']>=2 and st['storage_bytes']>0:break
                if sender.poll() is not None:break
                time.sleep(.3)
            assert st['cameras'][0]['success']>=2,st
            assert st['storage_bytes']>0,st
        finally:
            if sender and sender.poll() is None:sender.terminate();sender.wait(timeout=5)


def test_source_access_api_and_mcp(tmp_path):
    from chronoiris365.config import UserKey,SourceAccess
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.access_token='admin-secret'
    s.users={'alice':UserKey(token='a'*48),'bob':UserKey(token='b'*48),'eve':UserKey(token='e'*48)}
    s.sources={sid:Source(enabled=False,label=sid) for sid in ('personal','shared','common','unassigned')}
    s.source_access={'personal':SourceAccess(owner='alice'),'shared':SourceAccess(visibility='shared',owner='alice',members=['bob']), 'common':SourceAccess(visibility='common'),'old':SourceAccess(owner='alice')}
    cfg.save(s);app=create_app(cfg.path,tmp_path/'data');st=app.state.store
    mids={}
    for sid in ('personal','shared','common','unassigned','old','orphan'):
        oid=st.observation(sid,100,110,{'current_scene':'コップ '+sid},'model',{},1)
        st.put_embedding(oid,'test',[1,0]);p=st.media_root/(sid+'.jpg');p.write_bytes(jpeg(Image.new('RGB',(160,120))))
        mids[sid]=st.add_media(sid,100,110,'image',p)
    # More inaccessible events/observations than the API page limit.
    for i in range(105):st.observation('personal',120+i,121+i,{'current_scene':'コップ private'},'model',{},1)
    ah={'Authorization':'Bearer '+s.access_token};bh={'Authorization':'Bearer '+'b'*48};eh={'Authorization':'Bearer '+'e'*48};lh={'Authorization':'Bearer '+'a'*48}
    with TestClient(app,base_url='http://localhost') as c:
        assert c.get('/api/me',headers=bh).json()=={'user':'bob','admin':False}
        assert c.get('/api/me',auth=('bob','b'*48)).json()['user']=='bob'
        assert c.get('/api/me',auth=('alice','b'*48)).status_code==401
        assert c.get('/api/me').status_code==401
        assert set(c.get('/api/sources',headers=bh).json())=={'shared','common'}
        assert set(c.get('/api/sources',headers=eh).json())=={'common'}
        assert set(c.get('/api/sources',headers=lh).json())=={'personal','shared','common','old'}
        assert set(c.get('/api/sources',headers=ah).json())==set(mids)
        assert c.get('/api/config',headers=bh).status_code==403
        assert c.put('/api/config',headers=bh,json={}).status_code==403
        assert c.post('/api/test/vlm',headers=bh).status_code==403
        assert c.get('/api/config',headers=ah).json()['users']['alice']['token']=='********'
        assert c.get('/api/status',headers=bh).json()['storage_bytes'] is None
        assert 'vlm_inflight' not in c.get('/api/status',headers=bh).json()
        for route in ('current/personal','live/personal.jpg','live/personal/stream','current_video/personal','scene_at/personal?time=105','timeline/personal?start=100&end=110','media_range/personal?start=100&end=110','image_at/personal?time=105','observations?source=personal','search?q=コップ&source=personal','media/'+str(mids['personal'])):
            assert c.get('/api/'+route,headers=bh).status_code==404,route
        assert c.get('/api/media/'+str(mids['shared']),headers=bh).status_code==200
        assert c.get('/api/image_at/old?time=105',headers=lh).status_code==200
        assert c.get('/api/media/'+str(mids['orphan']),headers=lh).status_code==404
        assert c.post('/api/observe/personal',headers=bh,json={}).status_code==404
        assert c.post('/api/reanalyze/personal',headers=bh,json={'start':100,'end':110}).status_code==404
        assert c.post('/api/protect/shared',headers=bh,json={'start':100,'end':110}).status_code==403
        for path in ('observations?limit=2',):
            assert {x['source'] for x in c.get('/api/'+path,headers=bh).json()}=={'shared','common'},path
        assert {x['source'] for x in c.get('/api/search?q=コップ',headers=bh).json()['results']}=={'shared','common'}
        assert {x['source'] for x in st.search('カップ',None,0,1e6,20,[1,0],'test',{'shared','common'})}=={'shared','common'}
        def rpc(name,args,h=bh):
            return c.post('/mcp',headers=h,json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}}).json()['result']
        assert set(json.loads(rpc('list_sources',{})['content'][0]['text'])['sources'])=={'shared','common'}
        for name,args in [('get_current_scene',{}),('get_recent_activity',{}),('get_recent_activity',{'source':None}),('get_recent_activity',{'source':'personal'}),('get_image_at',{'source':'personal','time':105}),('get_video_range',{'source':'personal','start':100,'end':110}),('search_memory',{'q':'コップ','source':'personal'})]:
            assert rpc(name,args)['isError'],name
        assert {x['source'] for x in json.loads(rpc('search_memory',{'q':'コップ'})['content'][0]['text'])['results']}=={'shared','common'}
        assert rpc('get_image_at',{'source':'shared','time':105})['content'][1]['type']=='image'
        d=c.get('/api/config',headers=ah).json();d['source_access']['shared']['visibility']='private';d['users']['alice']['enabled']=False
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        assert c.get('/api/media/'+str(mids['shared']),headers=bh).status_code==404
        assert c.get('/api/sources',headers=lh).status_code==401
        assert set(c.get('/api/sources',headers=bh).json())=={'common'}
        d=c.get('/api/config',headers=ah).json();d['users']['bob']['token']='z'*48;del d['sources']['personal'];d['source_access']['personal']['owner']='bob'
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        assert c.get('/api/sources',headers=bh).status_code==401
        assert c.get('/api/media/'+str(mids['personal']),headers={'Authorization':'Bearer '+'z'*48}).status_code==200
    assert Config(cfg.path).get().source_access['personal'].owner=='bob'


def test_acl_defaults_and_no_admin_token(tmp_path):
    cfg=Config(tmp_path/'config.toml');app=create_app(cfg.path,tmp_path/'data')
    with TestClient(app,base_url='http://localhost') as c:
        d=c.get('/api/config').json();assert d['source_access']['camera1']['visibility']=='private'
        d['users']['bob']={'token':'b'*48,'enabled':True};d['access_token']='newadmin'
        assert c.put('/api/config',json=d).status_code==409
        d['users']={};assert c.put('/api/config',json=d).status_code==200


def test_live_only_does_not_persist_scene(tmp_path):
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.vlm.mode='mock';s.sources={'demo':Source(kind='demo',profile='Stationary',label='demo',record=False,remember=False)}
    p=s.profiles['Stationary'];p.capture_width=320;p.capture_height=240;p.capture_fps=4;p.vision_fps=2;p.window=2;p.interval=1;p.recognition='periodic';cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data')
    with TestClient(app,base_url='http://localhost') as c:
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            current=c.get('/api/current/demo').json()
            if current.get('observation'):break
            time.sleep(.25)
        assert current['volatile'] is True and current['observation']['id'] is None
        assert c.get('/api/observations?source=demo').json()==[]
        assert c.get('/api/search?q=デモ認識').json()['results']==[]
        assert app.state.store.media('demo',0,time.time()+1)==[]
        assert c.get('/api/live/demo.jpg').status_code==200


def test_signed_media_and_cors(tmp_path):
    from chronoiris365.config import UserKey,SourceAccess
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.access_token='admin-secret'
    s.users={'alice':UserKey(token='a'*48),'bob':UserKey(token='b'*48)}
    s.sources={'camera1':Source(enabled=False),'other':Source(enabled=False)}
    s.source_access={'camera1':SourceAccess(owner='alice'),'other':SourceAccess(owner='bob')}
    s.media_cors_origins='https://viewer.example';cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data');st=app.state.store
    for source in ('camera1','other'):
        p=st.media_root/(source+'.mp4');p.write_bytes(b'0123456789'*20)
        mid=st.add_media(source,100,110,'video',p)
        if source=='camera1':first=mid
        else:second=mid
    ah={'Authorization':'Bearer admin-secret'};lh={'Authorization':'Bearer '+'a'*48};bh={'Authorization':'Bearer '+'b'*48}
    with TestClient(app,base_url='http://localhost') as c:
        def rpc(name,args,h=lh):
            return c.post('/mcp',headers=h,json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}}).json()['result']
        def issue():
            result=rpc('get_video_at',{'source':'camera1','time':105});return next(p['url'] for p in json.loads(result['content'][0]['text'])['parts'] if 'url' in p)
        u=issue();assert 'signature=' in u and 'a'*48 not in u
        assert c.get(u).status_code==200
        assert c.get(u,headers={'Sec-Fetch-Site':'cross-site'}).status_code==200
        r=c.get(u,headers={'Origin':'https://viewer.example','Range':'bytes=0-9'});assert r.status_code==206 and r.content==b'0123456789' and r.headers['access-control-allow-origin']=='https://viewer.example'
        assert c.head(u).status_code==200
        assert c.get(u,headers={'Origin':'https://other.example'}).headers.get('access-control-allow-origin') is None
        assert c.options(u,headers={'Origin':'https://viewer.example','Access-Control-Request-Method':'GET','Access-Control-Request-Headers':'range'}).status_code==204
        assert c.options(u,headers={'Origin':'https://viewer.example','Access-Control-Request-Method':'POST'}).status_code==403
        assert c.get(u.replace('/api/media/'+str(first),'/api/media/'+str(second))).status_code==403
        assert c.get(u+'&extra=1').status_code==403
        assert c.get(u+'&expires=0').status_code==403
        assert c.get(u.replace('/api/media/'+str(first),'/api/config')).status_code==403
        assert c.post(u).status_code==403
        assert c.get('/api/media/'+str(first)).status_code==401
        assert rpc('get_video_at',{'source':'camera1','time':105},bh)['isError']
        assert c.get('/api/config',headers={**ah,'Origin':'https://viewer.example'}).status_code==403
        d=c.get('/api/config',headers=ah).json();d['users']['alice']['token']='z'*48
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        assert c.get(u).status_code==403
        d=c.get('/api/config',headers=ah).json();d['users']['alice']['token']='a'*48;d['signed_media_ttl']=1
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        short=issue();time.sleep(1.1);assert c.get(short).status_code==403
        d=c.get('/api/config',headers=ah).json();d['signed_media_ttl']=300
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        u=issue();d=c.get('/api/config',headers=ah).json();d['source_access']['camera1']['owner']='bob'
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        assert c.get(u).status_code==403
        d=c.get('/api/config',headers=ah).json();d['source_access']['camera1']['owner']='alice'
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        u=issue();d=c.get('/api/config',headers=ah).json();d['users']['alice']['enabled']=False
        assert c.put('/api/config',headers=ah,json=d).status_code==200
        assert c.get(u).status_code==403


def test_stationary_default_and_source_toggle(tmp_path):
    from chronoiris365.config import Settings,UserKey
    assert Settings().profiles['Stationary'].vision_fps==1
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.access_token='secret';s.profiles['Stationary'].vision_fps=2;s.users={'alice':UserKey(token='a'*48)};cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data')
    with TestClient(app,base_url='http://localhost') as c:
        ah={'Authorization':'Bearer secret'};lh={'Authorization':'Bearer '+'a'*48}
        assert c.put('/api/sources/camera1/enabled',headers=lh,json={'enabled':False}).status_code==403
        assert c.put('/api/sources/camera1/enabled',headers=ah,json={'enabled':'false'}).status_code==422
        assert c.put('/api/sources/camera1/enabled',headers=ah,json={'enabled':False}).status_code==200
        assert c.put('/api/sources/nope/enabled',headers=ah,json={'enabled':False}).status_code==404
        assert c.get('/api/config',headers=ah).json()['profiles']['Stationary']['vision_fps']==2


def test_removed_notifications_and_legacy_data(tmp_path):
    path=tmp_path/'config.toml'
    cfg=Config(path);s=cfg.get();s.access_token='secret';cfg.save(s)
    raw=path.read_text();path.write_text('webhook_url = "https://example.invalid"\nwebhook_secret = "old-secret"\n'+raw)
    cfg=Config(path);assert 'webhook_url' not in cfg.public();assert 'webhook_secret' not in cfg.public()
    st=Store(tmp_path/'data');oid=st.observation('camera1',100,110,{'current_scene':'old scene'},'test',{},1)
    with st.db() as db:
        db.execute('CREATE TABLE watches(id INTEGER PRIMARY KEY, condition TEXT)');db.execute("INSERT INTO watches VALUES (1,'legacy')")
        db.execute('CREATE TABLE events(id INTEGER PRIMARY KEY, data TEXT)');db.execute("INSERT INTO events VALUES (1,'legacy')")
    with TestClient(create_app(path,tmp_path/'data'),base_url='http://localhost') as c:
        h={'Authorization':'Bearer secret'}
        for url in ['/api/watches','/api/events','/api/events/stream']:
            assert c.get(url,headers=h).status_code==404
        def rpc(method,params=None):return c.post('/mcp',headers=h,json={'jsonrpc':'2.0','id':1,'method':method,'params':params or {}}).json()['result']
        names={x['name'] for x in rpc('tools/list')['tools']};assert len(names)==12;assert 'register_watch' not in names;assert 'remove_watch' not in names
        assert rpc('tools/call',{'name':'register_watch','arguments':{}})['isError']
        assert 'イベント通知' not in c.get('/',headers=h).text
        d=c.get('/api/config',headers=h).json();assert c.put('/api/config',headers=h,json=d).status_code==200
    assert st.at('camera1',105)[0]['id']==oid
    with st.db() as db:
        assert db.execute('SELECT count(*) FROM watches').fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM events').fetchone()[0]==1
    assert 'webhook_secret' not in path.read_text()
