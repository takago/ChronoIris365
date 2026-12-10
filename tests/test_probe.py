import json
from unittest.mock import patch
import httpx
import pytest
from chronoiris365.config import Vision
from chronoiris365.engine import inference_params
from chronoiris365.probe import run_probe

@pytest.mark.parametrize('effort',['auto','none','low','medium','high'])
def test_effort(effort):
    e=Vision(reasoning_effort=effort,extra_json='{"reasoning_effort":"high","temperature":0.1}')
    p=inference_params(e)
    assert p.get('reasoning_effort')==(None if effort=='auto' else effort)
    assert p['temperature']==0.1

@pytest.mark.parametrize('kind',['models','text','image','video'])
@pytest.mark.parametrize('effort',['auto','none','low'])
def test_probe(kind,effort):
    def handler(req):
        if req.url.path.endswith('/models'):
            return httpx.Response(200,json={'data':[{'id':'test'}]})
        p=json.loads(req.content)
        assert p['max_tokens']==512 and not p['stream']
        assert ('reasoning_effort' not in p) if effort=='auto' else p['reasoning_effort']==effort
        if kind in ('image','video'):
            assert p['messages'][0]['content'][0]['type']==kind+'_url'
        return httpx.Response(200,json={'choices':[{'message':{'content':'回答','reasoning_content':'考え'},'finish_reason':'stop'}],'usage':{'completion_tokens':2}})
    client=httpx.Client(transport=httpx.MockTransport(handler))
    with patch('chronoiris365.probe.httpx.Client',return_value=client):
        r=run_probe(Vision(model='test',reasoning_effort=effort,max_tokens=512),kind)
    assert r['ok'],r
    assert r['max_tokens']==512 and r['http_status']==200
    if kind!='models':assert r['answer']=='回答' and r['thinking']=='考え'

@pytest.mark.parametrize('mode',['images','video'])
def test_video_input_mode(mode):
    import base64, io
    from PIL import Image
    def handler(req):
        p=json.loads(req.content); content=p['messages'][0]['content']
        media=[x for x in content if x['type'] in ('image_url','video_url')]
        assert p['reasoning_effort']=='none' and p['max_tokens']==384
        if mode=='images':
            assert len(media)==6 and all(x['type']=='image_url' for x in media)
            assert [x['text'] for x in content[:-1] if x['type']=='text']==[f'Frame at {i/2:.2f} seconds' for i in range(6)]
            for x in media:
                im=Image.open(io.BytesIO(base64.b64decode(x['image_url']['url'].split(',')[1])))
                assert im.format=='JPEG' and im.size==(320,240)
        else:
            assert len(media)==1 and media[0]['type']=='video_url'
            assert base64.b64decode(media[0]['video_url']['url'].split(',')[1])[4:8]==b'ftyp'
        return httpx.Response(200,json={'choices':[{'message':{'content':'回答'}}]})
    with patch('chronoiris365.probe.httpx.Client',return_value=httpx.Client(transport=httpx.MockTransport(handler))):
        r=run_probe(Vision(model='test',mode=mode,reasoning_effort='none'),'video')
    assert r['ok'],r
    assert r['input_format']==mode and r['image_count']==(6 if mode=='images' else 0)
    assert r['media_bytes']>0 and r['sent_max_tokens']==384
