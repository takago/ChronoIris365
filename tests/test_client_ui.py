import json, os, socket, subprocess, sys, time, urllib.request
from pathlib import Path


def test_client_webui_and_sender(tmp_path):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
    path=tmp_path/'client.json'
    proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1]/'client'/'chronoiris365_client.py'),'--config',str(path),'--port',str(port)],env={k:v for k,v in os.environ.items() if k!='CHRONOIRIS365_CLIENT_TOKEN'},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def get(url):
        return urllib.request.urlopen(f'http://127.0.0.1:{port}'+url,timeout=12).read()
    def post(url,data):
        return urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}'+url,data=json.dumps(data).encode(),headers={'Content-Type':'application/json'}),timeout=12).read()
    try:
        for _ in range(50):
            try: page=get('/');break
            except OSError: time.sleep(.1)
        else: raise AssertionError('client did not start')
        assert b'id="form"' in page and b'client.js' in page
        assert b'function build' in get('/client.js')
        assert 'encoders' in json.loads(get('/api/capabilities'))
        original=json.loads(get('/api/config'));assert not original['sources']['camera1']['enabled']
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as receiver:
            receiver.bind(('127.0.0.1',0));receiver.settimeout(10)
            dest=receiver.getsockname()[1]
            cfg={'sources':{'test':{'enabled':False,'input_args':'-re -f lavfi -i testsrc2=size=160x120:rate=5','destination':f'udp://127.0.0.1:{dest}','encoder':'libx264','bitrate':'256k','format':'mpegts','extra_args':''}}}
            post('/api/config',cfg)
            post('/api/source_enabled',{'source':'test','enabled':True})
            assert receiver.recv(65536)
            for _ in range(30):
                status=json.loads(get('/api/status')).get('test',{})
                if status.get('state')=='running' and 'fps' in status:break
                time.sleep(.2)
            else:raise AssertionError(status)
            post('/api/source_enabled',{'source':None,'enabled':False})
            assert not json.loads(path.read_text())['sources']['test']['enabled']
            assert json.loads(get('/api/status'))['test']['state']=='stopped'
    finally:
        proc.terminate();proc.wait(timeout=15)
