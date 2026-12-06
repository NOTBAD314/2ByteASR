import json
import os
from pathlib import Path
import sys

import psutil

from twobyteasr.recognition import resident_worker


def test_completed_caller_cannot_cancel_a_new_tasks_worker(tmp_path,monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_TEST_ROOT",str(tmp_path))
    root=Path(__file__).resolve().parents[1]
    script=tmp_path/"moss_worker.py"
    script.write_text(
        "import json,os,sys\nfrom pathlib import Path\n"
        +f"sys.path.append({str(root)!r})\n"
        +"from twobyteasr.recognition.resident_protocol import serve\n"
        +"def run(weights):\n"
        +"    weights.acquire('same',object)\n"
        +"    out=Path(sys.argv[sys.argv.index('--output')+1])\n"
        +"    out.write_text(json.dumps(os.getpid()))\n"
        +"serve(run)\n","utf8")
    out=tmp_path/"out.json"
    command=[sys.executable,"-I","-B",str(script),"--output",str(out),"--model","same","--device","cpu"]
    def dispatch():
        ticket=resident_worker.open_request(command,environment=dict(os.environ),protect_caller=True)
        assert ticket.wait(4)==0
        return ticket,json.loads(out.read_text())
    resident_worker.close_workers()
    try:
        old,first=dispatch()
        current,second=dispatch()
        assert first!=second and not psutil.pid_exists(first)
        assert old.poll()==0
        del current
        last,third=dispatch()
        assert second==third
        del last
    finally:
        resident_worker.close_workers()
    assert not psutil.pid_exists(third)


def test_residency_identity_tracks_real_model_files_and_language_policy(tmp_path):
    script=tmp_path/"qwen_asr_worker.py"
    script.write_text("# fixture")
    folder=tmp_path/"weights"
    folder.mkdir()
    weights=folder/"model.pth.tar"
    weights.write_bytes(b"one")
    manifest=tmp_path/"input.json"
    def key(lang="Chinese",context="A",device="cuda",dtype="auto",runtime=sys.executable):
        manifest.write_text(json.dumps(dict(policy=dict(language=lang,batch_size=2,max_new_tokens=256),
                                            jobs=[dict(context=context,language=lang)])),"utf8")
        command=[runtime,str(script),"--manifest",str(manifest),"--model-dir",str(folder),"--device",device,"--dtype",dtype]
        return resident_worker._identity(command,1,{})
    original=key()
    assert original==key(context="B")
    assert all(value!=original for value in (key(lang="Japanese"),key(device="cpu"),key(dtype="fp16"),key(runtime="another-python")))
    weights.write_bytes(b"different weights")
    assert key()!=original
