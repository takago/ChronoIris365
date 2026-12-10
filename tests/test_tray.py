import sys, time, socket, json
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from chronoiris365_desktop import Sender, build_command, save_settings, load_settings, DEFAULT


def test_desktop_config(tmp_path):
    p=tmp_path/'desktop.json'; save_settings(p,{**DEFAULT,'enabled':True})
    assert 'enabled' not in json.loads(p.read_text())
    assert p.stat().st_mode & 0o777 == 0o600
    assert 'srt://server:9001?mode=caller' in build_command({**DEFAULT,'url':'srt://server:9001?mode=caller'},True)
    with pytest.raises(ValueError): build_command({**DEFAULT,'url':'https://server/'},True)
    assert 'pipe:1' in build_command(DEFAULT,False)


def test_desktop_preview_and_send():
    sender=Sender(); cfg={**DEFAULT,'camera':'demo','resolution':'160x120','fps':5,'bitrate':256}
    def wait_frame():
        for _ in range(100):
            if sender.frame: return
            time.sleep(.1)
        raise AssertionError((sender.state,sender.error))
    try:
        sender.start(cfg,False); wait_frame(); assert not sender.sending; sender.stop(); assert sender.proc is None
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.bind(('127.0.0.1',0));sock.settimeout(10)
            sender.start({**cfg,'url':f'udp://127.0.0.1:{sock.getsockname()[1]}'},True)
            assert sock.recv(65536);wait_frame();assert sender.sending
            proc=sender.proc;sender.stop();assert proc.poll() is not None;assert sender.state=='idle'
    finally: sender.stop()


def test_desktop_default_and_restore(tmp_path):
    p=tmp_path/'config.json'
    assert load_settings(p)['url']=='srt://127.0.0.1:9001?mode=caller'
    cfg={**DEFAULT,'url':'srt://example.org:9002?mode=caller','camera':'/dev/video2','fps':15,'bitrate':512,'resolution':'640x480'}
    save_settings(p,cfg)
    assert load_settings(p)==cfg
    assert 'enabled' not in load_settings(p)


def test_low_latency_and_command_modes(tmp_path):
    cfg={**DEFAULT,'fps':15}
    a=build_command(cfg,True)
    assert a.index('-fflags') < a.index('-i')
    assert a[a.index('-g')+1]=='15'
    for opt in ('-bf','-flush_packets','-muxdelay','-tune'): assert opt in a
    assert a[-1]=='pipe:1'
    assert build_command(cfg,True,preview=False)[-1]==cfg['url']
    b=build_command({**cfg,'low_latency':False},True)
    for opt in ('-fflags','-flags','-bf','-flush_packets','-muxdelay','-tune'): assert opt not in b
    p=tmp_path/'old.json'; p.write_text(json.dumps({'fps':15})); assert load_settings(p)['low_latency'] is True
    save_settings(p,{**cfg,'low_latency':False}); assert load_settings(p)['low_latency'] is False
    assert '-muxdelay' not in build_command({**cfg,'url':'rtp://127.0.0.1:9001'},True)


def test_quit_only_in_tray():
    source=(Path(__file__).resolve().parents[1]/'client'/'chronoiris365_desktop.py').read_text()
    assert "Gtk.Button(label='終了')" not in source
    assert 'quitbtn' not in source
    assert "item('終了（送信も停止）',shutdown)" in source
    assert "win.connect('delete-event',close_window)" in source
