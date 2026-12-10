import json, subprocess, sys
from pathlib import Path
import pytest
from chronoiris365.config import Source, Profile
from chronoiris365.media import capture_command, JPEGParser, extract
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from chronoiris365_client import command
from chronoiris365_desktop import DEFAULT, build_command


def test_audio_sender():
    s=dict(input_args='-f lavfi -i testsrc2=size=160x120:rate=5',destination='srt://localhost:9001?mode=caller')
    assert '-an' in command(s)
    a=command({**s,'audio_enabled':True,'audio_device':'my_mic'})
    assert a[a.index('pulse')+1:a.index('pulse')+3]==['-i','my_mic']
    assert '1:a:0' in a and 'aac' in a and '-an' not in a
    with pytest.raises(ValueError):command({**s,'audio_enabled':True,'format':'rtp'})
    d={**DEFAULT,'audio_enabled':True}
    assert 'pulse' not in build_command(d,False)
    a=build_command(d,True)
    assert a.count('pulse')==1 and a.count('-an')==1 and '1:a:0' in a


def streams(path):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(path)]))['streams']

@pytest.mark.parametrize('audio_input,save_audio,codec',[(True,True,'copy'),(True,True,'h264'),(True,False,'copy'),(False,True,'copy')])
def test_audio_archive(tmp_path,audio_input,save_audio,codec):
    path=tmp_path/'input.mp4'
    a=['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x120:rate=5']
    if audio_input:a+=['-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-c:a','aac']
    subprocess.run(a+['-t','2','-c:v','libx264','-threads','1','-g','5','-pix_fmt','yuv420p',str(path)],check=True,timeout=15)
    out=tmp_path/'archive';out.mkdir()
    src=Source(kind='network',uri=str(path),archive_codec=codec,record_audio=save_audio)
    p=Profile(capture_width=160,capture_height=120,capture_fps=5,vision_width=160,vision_height=120,vision_fps=1)
    r=subprocess.run(capture_command(src,p,'pipe:1',out),capture_output=True,timeout=20)
    assert r.returncode==0,r.stderr.decode()
    assert JPEGParser().feed(r.stdout)
    clip=next(out.glob('*.mp4')); ss=streams(clip)
    assert any(s['codec_type']=='video' for s in ss)
    aud=[s for s in ss if s['codec_type']=='audio']
    assert bool(aud)==(audio_input and save_audio)
    if aud:assert aud[0]['codec_name']=='aac' and aud[0]['channels']==1 and aud[0]['sample_rate']=='48000'
