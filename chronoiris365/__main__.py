import argparse, os, logging, sys, json
from pathlib import Path
import uvicorn
from .config import Config
from .app import create_app

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description='ChronoIris365');p.add_argument('--config');p.add_argument('--data');p.add_argument('--host');p.add_argument('--port',type=int);p.add_argument('--demo',action='store_true');p.add_argument('--check-ffmpeg',action='store_true');a=p.parse_args();logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    if sys.platform!='linux':p.error('ChronoIris365 Server requires Linux')
    if a.check_ffmpeg:
        from .media import capabilities
        print(json.dumps(capabilities(),indent=2));return
    cfgpath=Path(a.config or os.getenv('CHRONOIRIS365_CONFIG',Path(os.getenv('XDG_CONFIG_HOME',Path.home()/'.config'))/'chronoiris365'/'config.toml'))
    if a.demo:
        if a.config or a.data:p.error('--demo uses its own configuration and data directory; omit --config and --data')
        cfgpath=Path(os.getenv('XDG_CACHE_HOME',Path.home()/'.cache'))/'chronoiris365-demo'/'config.toml'
        a.data=str(cfgpath.parent/'data')
    cfg=Config(cfgpath);s=cfg.get()
    if a.demo:
        from .config import Source
        s.sources={'demo':Source(kind='demo',profile='Stationary',label='Demo (synthetic)')};s.vlm.mode='mock';s.profiles['Stationary'].capture_width=640;s.profiles['Stationary'].capture_height=360;s.profiles['Stationary'].capture_fps=5
        cfg.save(s)
    host=a.host or s.host;port=a.port or s.port
    if host not in ('127.0.0.1','localhost','::1') and not (s.access_token or os.getenv('CHRONOIRIS365_TOKEN')):p.error('Non-loopback requires CHRONOIRIS365_TOKEN or access_token')
    if host!=s.host: # pass actual binding into security settings, not persist
        os.environ['CHRONOIRIS365_BIND_HOST']=host
    uvicorn.run(create_app(cfgpath,a.data),host=host,port=port,workers=1,access_log=False)
if __name__=='__main__':main()
