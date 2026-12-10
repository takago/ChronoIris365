import subprocess, sys
from pathlib import Path
import pytest
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from chronoiris365_client import TIMESTAMP_FILTER, command
from chronoiris365_desktop import DEFAULT, build_command


def test_sender_timestamp_options():
    s=dict(input_args='-f lavfi -i color=black:s=640x480',destination='udp://127.0.0.1:9001')
    assert TIMESTAMP_FILTER in command(s)
    assert TIMESTAMP_FILTER not in command({**s,'timestamp_overlay':False})
    assert '-vf' not in command({**s,'encoder':'copy'})
    with pytest.raises(ValueError):command({**s,'encoder':'copy','timestamp_overlay':True})
    a=command({**s,'extra_args':'-vf scale=320:240'})
    assert a[a.index('-vf')+1]=='scale=320:240,'+TIMESTAMP_FILTER
    for sending,preview in ((True,True),(True,False),(False,True)):
        a=build_command(DEFAULT,sending,preview)
        assert sum(TIMESTAMP_FILTER in x for x in a)==int(sending)+int(preview)
        assert not any(TIMESTAMP_FILTER in x for x in build_command({**DEFAULT,'timestamp_overlay':False},sending,preview))


def test_drawtext_actual_frames(tmp_path):
    out=tmp_path/'frame.png'
    p=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=640x480','-vf',TIMESTAMP_FILTER,'-frames:v','1','-update','1','-y',str(out)],capture_output=True,timeout=15)
    assert p.returncode==0 and not p.stderr,p.stderr
    im=Image.open(out).convert('L'); bbox=im.point(lambda v:255 if v>100 else 0).getbbox()
    assert bbox and bbox[0]>400 and bbox[1]>440 and bbox[2]<640 and bbox[3]<480,bbox
