import json
from pathlib import Path
import pytest
from scripts.performance_lab.incidents import audit
from scripts.performance_lab.versions import seal


def test_archive_when_present():
    root=Path(__file__).resolve().parents[3]
    if not (root/'tmp/rust7/pairs/r2-lanes-ABBA/runs.json').is_file():
        pytest.skip("local production-r2 recordings unavailable")
    rows=audit(root)
    assert len(rows)==10
    assert all(x['host_cpu_mean']>=40 and x['paint_begin_ms']>x['dispatch'] for x in rows)
    assert all(x['root_cause'] is None and x['process_cpu'] is None and x['rust_ms'] is None for x in rows)
    longest=max(rows,key=lambda x:x['elapsed'])
    assert longest['id']=='old-187' and longest['elapsed']==2237.097
    assert longest['inferred_revision']==[134,135]
    assert longest['shortest_input']==['select@6000','delete','undo','redo']


def test_scheduler_data_is_numeric_and_bound_to_this_job(tmp_path,monkeypatch):
    from scripts.performance_lab import versions
    path=tmp_path/'runs.json'
    path.write_text(json.dumps([dict(job=88)]),'utf8')
    sample=dict(id=89,exit_code=0,classes=['EXCLUSIVE_PERFORMANCE'],token='private',
                stats=dict(outside_cpu=51,calm_before=False,outside_top=['private']))
    monkeypatch.setattr(versions.subprocess,'check_output',lambda *a,**kw:json.dumps(sample))
    with pytest.raises(ValueError):
        seal(tmp_path,'devq')
    sample['id']=88
    seal(tmp_path,'devq')
    assert json.loads(path.read_bytes())==[dict(job=88,outside_cpu=51,quiet=False)]
