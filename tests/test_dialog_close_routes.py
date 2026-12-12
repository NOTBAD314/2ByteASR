import json
import os
import subprocess
import sys
from pathlib import Path
import pytest


@pytest.mark.parametrize('case',['smart','batch','sync','dubbing','summary','knowledge','ocr'])
def test_running_dialog_can_close_and_process_can_exit(case,tmp_path):
    env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str(tmp_path/'tmp'/'close-profile'),PYTHONUTF8='1')
    result=subprocess.run([sys.executable,'-X','utf8','-m','tests.dialog_close_probe',case],
                          cwd=Path(__file__).parents[1],env=env,text=True,encoding='utf8',errors='replace',
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=18)
    print(result.stdout)
    assert result.returncode==0,result.stdout
    rows=[json.loads(s.removeprefix('WINDOW_CLOSE ')) for s in result.stdout.splitlines() if s.startswith('WINDOW_CLOSE ')]
    assert len(rows)==1 and rows[0]['gc_running'] and rows[0]['close_ms'] < 50
    assert 'LATE_CALLS []' in result.stdout
