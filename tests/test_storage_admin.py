import os, subprocess
from pathlib import Path
from fastapi.testclient import TestClient
from chronoiris365.config import Config, Source, UserKey, SourceAccess
from chronoiris365.app import create_app
from chronoiris365.store import Store

def sample(store, source, start=100, protected=False):
    folder=store.media_root/source;folder.mkdir(exist_ok=True)
    p=folder/f'{start}.mp4';p.write_bytes(b'video')
    mid=store.add_media(source,start,start+10,'video',p)
    oid=store.observation(source,start,start+10,{'current_scene':'test archive'},'mock',{},0)
    store.put_embedding(oid,'mock',[1.,2.]);store.check(source,start+11,'unchanged_estimate',10)
    store.gap(source,start,start+10,'archive','test')
    if protected:store.protect(source,start,start+10,True)
    return p,mid,oid

def test_archive_complete_and_protected(tmp_path):
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.access_token='secret';s.users={'alice':UserKey(token='a'*32)};s.source_access={'old':SourceAccess(owner='alice')};s.sources={'active':Source(enabled=False)};cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data');store=app.state.store
    p,mid,oid=sample(store,'old',protected=True);q,_,_=sample(store,'active')
    admin={'Authorization':'Bearer secret'};user={'Authorization':'Bearer '+'a'*32}
    with TestClient(app,base_url='http://localhost') as c:
        assert c.get('/api/storage',headers=user).status_code==403
        assert c.post('/api/storage/delete',headers=user,json={'source':'old'}).status_code==403
        assert c.get('/api/sources',headers=admin).json()['old']['archived']
        body={'source':'old','complete':True}
        r=c.post('/api/storage/delete',headers=admin,json=body).json();assert r['protected_count']==1 and r['media_count']==0 and p.exists()
        assert c.post('/api/storage/delete',headers=admin,json=body|{'execute':True,'confirm':'DELETE'}).status_code==409
        assert c.post('/api/storage/delete',headers=admin,json=body|{'execute':True,'include_protected':True}).status_code==422
        r=c.post('/api/storage/delete',headers=admin,json=body|{'execute':True,'confirm':'DELETE','include_protected':True}).json();assert r['media_count']==r['observation_count']==1 and not r['failed']
        assert not p.exists() and q.exists();assert 'old' not in c.get('/api/sources',headers=admin).json()
        assert 'old' not in Config(cfg.path).get().source_access
        assert c.get(f'/api/media/{mid}',headers=admin).status_code==404
        assert not store.search('test archive','old',0,1000,10)
        store.put_embedding(oid,'mock',[1.,2.]);
        with store.db() as db:
            assert not db.execute('SELECT * FROM embeddings WHERE obs_id=?',(oid,)).fetchone()
            assert not db.execute('SELECT * FROM checks WHERE source=?',('old',)).fetchone()
            assert not db.execute('SELECT * FROM estimates WHERE source=?',('old',)).fetchone()
        p2,mid2,oid2=sample(store,'old');assert mid2>mid and oid2>oid

def test_range_and_bulk_archive(tmp_path):
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.sources={'active':Source(enabled=False)};cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data');store=app.state.store
    a,mid,_=sample(store,'old');b,_,_=sample(store,'old',200);cpath,_,_=sample(store,'active');d,_,_=sample(store,'old2')
    with TestClient(app,base_url='http://localhost') as c:
        summary=c.get('/api/storage').json();assert len(summary['sources'])==3
        body={'source':'old','start':90,'end':150,'execute':True,'confirm':'DELETE'}
        assert c.post('/api/storage/delete',json=body).json()['media_count']==1
        assert not a.exists() and b.exists() and store.observations('old',0,150)
        body={'archived_only':True,'complete':True,'execute':True,'confirm':'DELETE'}
        assert c.post('/api/storage/delete',json=body).json()['sources']==['old','old2']
        assert not b.exists() and not d.exists() and cpath.exists()
        assert list(c.get('/api/sources').json())==['active']
        assert c.post('/api/storage/delete',json={'source':'active','complete':True,'execute':True,'confirm':'DELETE'}).json()['media_count']==1
        assert c.get('/api/sources').json()=={}

def test_uninstall_defaults(tmp_path):
    home=tmp_path/'home';home.mkdir();env=dict(os.environ,HOME=str(home),XDG_DATA_HOME=str(home/'data'),XDG_CONFIG_HOME=str(home/'config'))
    app=home/'data/chronoiris365-app/headless';app.mkdir(parents=True);cfg=home/'.config/chronoiris365-client/config.json';cfg.parent.mkdir(parents=True);cfg.write_text('{}')
    server=home/'data/chronoiris365';server.mkdir();(server/'memory.sqlite3').write_text('keep')
    script=Path(__file__).resolve().parents[1]/'uninstall.sh'
    subprocess.run(['bash',str(script),'--headless','--yes'],env=env,check=True)
    assert not app.exists() and cfg.exists() and (server/'memory.sqlite3').exists()
    subprocess.run(['bash',str(script),'--headless','--yes','--purge-config'],env=env,check=True)
    assert not cfg.exists() and server.exists()

def test_individual_media_and_failed_unlink(tmp_path):
    st=Store(tmp_path);a,mid,_=sample(st,'one');b,mid2,_=sample(st,'one',200)
    r=st.delete_records(['one'],0,1000,media_id=mid,execute=True)
    assert r['media_count']==1 and not a.exists() and b.exists()
    assert st.media_id(mid) is None and st.media_id(mid2) is not None
    b.unlink();b.mkdir() # deliberate unlink failure
    r=st.delete_records(['one'],0,1000,include_memory=True,execute=True,complete=True)
    assert r['failed']==[mid2] and r['media_count']==0 and r['observation_count']==0
    assert st.observations('one',0,1000) and st.media_id(mid2)
