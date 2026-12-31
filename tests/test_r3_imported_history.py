"""Old index-only undo must not turn one '好' into the preceding caption."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from scripts.verify_document_matched import fixture


def worker(tmp_path, commands, duplicate=True):
    exe = os.environ.get('TWOBYTE_DOCUMENT_EXE')
    if not exe:
        pytest.skip('Release document worker required')
    data=fixture('movie.mp4',3,3)
    data['cues']=data['cues'][1:]  # first caption removed by an older reader
    data['cues'][0]['text']='好' if duplicate else '另一句'
    data['cues'][1]['text']='好'
    path=tmp_path/'old.2byteproj'
    original=json.dumps(data).encode()
    path.write_bytes(original)
    requests=[dict(op='studio_bind',head='second',revision=0),dict(op='studio_snapshot',revision=0),
              *commands,dict(op='studio_status',revision=0),dict(op='studio_snapshot',revision=0)]
    result=subprocess.run([exe,path],input=b''.join(json.dumps(c).encode()+b'\n' for c in requests),
                          capture_output=True,timeout=15,cwd=tmp_path,check=True)
    assert not result.stderr and path.read_bytes()==original
    rows=[json.loads(line) for line in result.stdout.splitlines()]
    assert len(rows)==len(requests)
    return rows


def jump(reverse=True, fields=False):
    before, after = (['原来第二句'],['好']) if reverse else (['好'],['别的字'])
    node,parent=('second','first') if reverse else ('third','second')
    return dict(op='studio_checkout',revision=0,parent='second',target=parent if reverse else node,
                route=[dict(node=node,parent=parent,reverse=reverse,rust_fields_v1=fields,
                            delta=[[['cues',1,'text'],before,after]])])


@pytest.mark.parametrize('fields',[False,True])
@pytest.mark.parametrize('reverse',[False,True])
def test_reject_ambiguous_rank_before_publishing_any_edge(tmp_path, reverse, fields):
    start, before, result, status, after=worker(tmp_path,[jump(reverse,fields)])
    assert not result['ok'], result
    assert 'ambiguous' in result['error']
    assert status['result']==start['result'] and after['result']==before['result']
    assert status['revision']==0


def test_ambiguity_on_second_step_is_atomic(tmp_path):
    cmd=jump()
    cmd['route'][0]['delta']=[[['cues',1,'start_ms'],[86667],[86666]]]
    cmd['target']='root'
    cmd['route'].append(dict(node='first',parent='root',reverse=True,delta=jump()['route'][0]['delta']))
    start,before,result,status,after=worker(tmp_path,[cmd])
    assert not result['ok'] and 'ambiguous' in result['error'],result
    assert status['result']==start['result'] and after['result']==before['result']


def test_unique_legacy_text_is_still_reachable(tmp_path):
    cmd=jump()
    rows=worker(tmp_path,[cmd,dict(op='get',id='cue:c2',revision=1)],duplicate=False)
    assert rows[2]['ok'] and rows[2]['revision']==1
    assert rows[3]['result']['text']=='原来第二句'
