from chronoiris365.store import Store
from chronoiris365.engine import Manager
from types import SimpleNamespace


def test_rank_and_threshold(tmp_path):
    s=Store(tmp_path)
    a=s.observation('public',1,2,{'current_scene':'椅子に座る'},'m',{},0)
    b=s.observation('public',3,4,{'current_scene':'椅子を運ぶ'},'m',{},0)
    c=s.observation('private',5,6,{'current_scene':'椅子に座る'},'m',{},0)
    d=s.observation('public',7,8,{'current_scene':'椅子に腰掛ける'},'m',{},0)
    for oid,vec in [(a,[1,0]),(b,[0,1]),(c,[1,0])]:s.put_embedding(oid,'m',vec)
    r=s.search('椅子',None,0,10,10,[1,0],'m',{'public'},min_similarity=.5)
    assert [x['id'] for x in r]==[a]
    assert r[0]['semantic_score']==1 and r[0]['semantic_rank']==1 and r[0]['lexical_rank'] is not None
    assert s.search('無関係',None,0,10,10,[1,0],'m',{'public'},mode='semantic')[0]['id']==a
    r=s.search('椅子',None,0,10,10,allowed={'public'},mode='lexical')
    assert {x['id'] for x in r}=={a,b,d} and all(x['semantic_score'] is None for x in r)
    assert s.embedding_counts('m')=={'total':4,'indexed':3,'pending':1}
    assert s.clear_embeddings('m')==3 and s.embedding_counts('m')['total']==4


def test_unavailable_semantic(tmp_path):
    s=Store(tmp_path)
    s.observation('a',1,2,{'current_scene':'椅子'},'m',{},0)
    mgr=Manager(SimpleNamespace(get=lambda:SimpleNamespace(embedding=SimpleNamespace(enabled=False))),s)
    assert mgr.search('椅子',None,0,10,10,mode='hybrid')['method']=='lexical'
    assert mgr.search('椅子',None,0,10,10,mode='semantic')['results']==[]
    assert mgr.search('椅子',None,0,10,10,min_similarity=.5)['method']=='unavailable'


def test_embedding_admin_and_search_api(tmp_path,monkeypatch):
    from chronoiris365.config import Config,UserKey,SourceAccess
    from chronoiris365.app import create_app
    from chronoiris365.engine import embedding_key
    from fastapi.testclient import TestClient
    import chronoiris365.engine as engine
    import chronoiris365.app as api
    cfg=Config(tmp_path/'config.toml');s=cfg.get();s.access_token='admin-secret';s.users={'alice':UserKey(token='a'*48)};s.source_access={'public':SourceAccess(visibility='common')};s.embedding.enabled=True;s.embedding.model='test';cfg.save(s)
    app=create_app(cfg.path,tmp_path/'data');st=app.state.store
    a=st.observation('public',1,2,{'current_scene':'椅子'},'m',{},0);b=st.observation('private',1,2,{'current_scene':'椅子'},'m',{},0)
    key=embedding_key(s.embedding,'test');st.put_embedding(a,key,[1,0]);st.put_embedding(b,key,[1,0])
    monkeypatch.setattr(engine,'embed',lambda *args:[[1,0]])
    monkeypatch.setattr(api,'embed',lambda *args:[[1,0],[1,0],[0,1]])
    c=TestClient(app,base_url='http://localhost');admin={'Authorization':'Bearer admin-secret'};user={'Authorization':'Bearer '+'a'*48}
    r=c.get('/api/search',params={'q':'椅子','mode':'semantic','min_similarity':.9},headers=user);assert r.status_code==200,r.text
    assert [x['id'] for x in r.json()['results']]==[a]
    for method,path in [('GET','progress'),('POST','probe'),('POST','rebuild')]:assert c.request(method,'/api/embedding/'+path,headers=user).status_code==403
    assert c.get('/api/embedding/progress',headers=admin).json()['indexed']==2
    assert c.post('/api/embedding/probe',headers=admin).json()['similar']==1
    assert c.post('/api/embedding/rebuild',headers=admin).json()['deleted']==2
    assert st.embedding_counts(key)=={'total':2,'indexed':0,'pending':2}
