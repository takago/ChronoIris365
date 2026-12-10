import json
from fastapi.testclient import TestClient
from chronoiris365.app import create_app, mcp_seconds
from chronoiris365.config import Config


def test_mcp_seconds_only_absolute_times():
    original={'start':100.123,'end':110.987,'latency':1.234,'parts':[{'requested_start':100.123,'url':'http://localhost/media?time=100.123&signature=abc'}],'detail':{'start':0.123},'checked':None,'x-chronoiris365-timestamp':'100.123'}
    result=mcp_seconds(original)
    assert result['start']==100 and result['end']==110
    assert result['latency']==1.234 and result['detail']=={'start':0.123}
    assert result['parts'][0]=={'requested_start':100,'url':original['parts'][0]['url']}
    assert result['checked'] is None and result['x-chronoiris365-timestamp']=='100'
    assert original['start']==100.123


def test_mcp_observation_precision_vs_rest(tmp_path):
    import time
    path=tmp_path/'config.toml';cfg=Config(path);settings=cfg.get();settings.access_token='secret';cfg.save(settings)
    app=create_app(path,tmp_path/'data');now=int(time.time());app.state.store.observation('camera1',now-10+.123,now-1+.789,{'current_scene':'test'},'mock',{},1.234)
    h={'Authorization':'Bearer secret'}
    with TestClient(app,base_url='http://localhost') as c:
        result=c.post('/mcp',headers=h,json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'get_recent_activity','arguments':{'source':'camera1','seconds':60}}}).json()['result']
        data=json.loads(result['content'][0]['text']);assert data[0]['start']==now-10 and data[0]['end']==now-1 and data[0]['latency']==1.234
        assert app.state.store.observations('camera1')[0]['start']==now-10+.123
        result=c.get('/api/observations?source=camera1',headers=h).json();assert result[0]['start']==now-10+.123
