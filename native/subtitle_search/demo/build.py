"""Puts the engine and the example stream into one page that opens without a server or a network.

    cargo build --release -p ss-cli
    cargo build --profile wasm -p ss-wasm --target wasm32-unknown-unknown
    python demo/build.py            # writes demo/subtitle-search.html
"""
import base64
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STREAM = ROOT / "scenarios/stream.2byteproj"

program = next(p for name in ("subsearch", "subsearch.exe") if (p := ROOT / "target/release" / name).exists())
rows = [json.loads(line) for line in subprocess.run([program, "rows", STREAM], check=True, capture_output=True).stdout.decode("utf-8").splitlines()]
project = json.loads(STREAM.read_text("utf-8"))
data = {
    "rows": rows, "speakers": [{"id": s["id"], "name": s["name"]} for s in project["speakers"]],
    "events": project["studio_state"]["sound_event_notes"], "glossary": json.loads((HERE / "glossary.json").read_text("utf-8")),
}
wasm = base64.b64encode((ROOT / "target/wasm32-unknown-unknown/wasm/ss_wasm.wasm").read_bytes()).decode()
page = (HERE / "page.html").read_text("utf-8")
for mark, value in (("/*DATA*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")), ("/*WASM*/", wasm)):
    assert page.count(mark) == 1
    page = page.replace(mark, value)
out = HERE / "subtitle-search.html"
out.write_text(page, encoding="utf-8")
print(out, f"{out.stat().st_size / 1e6:.2f} MB")
