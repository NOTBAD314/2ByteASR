"""Windows paired benchmark. Run from the W12 worktree with the Studio Python.

python native/tb_caption_fx/bench/compare.py <new-output-under-tmp> <path-to-shipped-renderer>

Precompile BOTH contracts from one materialized project. Each measurement
starts a new child, reuses that child for its sequential and parallel tests,
and consumes full straight RGBA frames. Never writes to the renderer.
"""
import argparse
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import statistics
import subprocess
import sys
import threading
from time import perf_counter, sleep

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))


def encode(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_project(width, height):
    from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject
    lines = [
        ("列车穿过山谷", "The train crosses the valley."),
        ("海面亮了起来", "The sea catches the light."),
        ("远处有一座灯塔", "A lighthouse in the distance."),
        ("等下一阵风", "Wait for the next breeze."),
        ("我们到家了", "We're home."),
    ]
    rows = [StudioCue(str(i), 0 if not i else 2000*i+250, 2000*(i+1)+250, text,
                      style_id="sky", effect_id="spring") for i, (text, _) in enumerate(lines)]
    p = SubtitleProject(media=StudioMedia("synthetic.mp4", duration_ms=10250, width=width, height=height),
        cues=rows, generation_metadata={"translations": {str(i): line for i, (_, line) in enumerate(lines)}},
        studio_state={"bilingual": {"mode": "bilingual", "order": "translation_first",
                      "layout": "ink_v1", "original_scale": 1.0, "translation_scale": .78}})
    p.styles[0].font_family = "Source Han Sans SC Heavy"
    p.styles[0].font_weight = 900
    p.styles[0].font_size = 68
    p.styles[0].margin_v = 124
    p.style_recipes["sky"] = dict(name="Sky", engine="remotion",
        typography=dict(fontFamily="Source Han Sans SC Heavy", fontSize=68, bold=True),
        layout=dict(alignment=2, marginV=124),
        outline=dict(color="#FF112440", width=3,
            shadow=dict(color="#BD090D19", offset_x=3, offset_y=5, blur=7)),
        colors=dict(fill="#FFFFFCF0"), effects=dict(glow=dict(color="#FF2DCFFF", radius=14, opacity=.66)))
    p.effects["spring"] = dict(entry=dict(type="char_pop", duration=580),
        loop=dict(type="loop_wave", duration=880), exit=dict(type="char_drop_out", duration=320))
    return p


def prepare(out, width, height):
    from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_project
    from twobyteasr.rendering.advanced_renderer import compile_composition_data, overlay_render_pages
    from twobyteasr.caption_style.bilingual_layout import materialize_display_project
    p = materialize_display_project(make_project(width, height))
    # Bilingual materialization leaves the translation static by default.
    # Select the same catalog effect explicitly on BOTH displayed layers.
    for row in p.cues:
        row.effect_id = "spring"
    # Start 250 ms into the first entrance, so "cold" is not a blank frame.
    options = dict(width=width, height=height, fps=60)
    t = perf_counter()
    scene = compile_caption_fx_project(p, **options, start_ms=250, duration_ms=10000, advanced_only=True)
    compiler_ms = 1000*(perf_counter()-t)
    if scene.reason:
        raise ValueError(scene.reason)
    t = perf_counter()
    props = compile_composition_data(p, **options, start_seconds=.25, duration_seconds=10)
    props_ms = 1000*(perf_counter()-t)
    assert props["durationInFrames"] == 600 and scene.duration_us == 10_000_000
    assert len(scene.cues) == len(props["cues"]) == 10
    identity = []
    for a, b in zip(scene.cues, props["cues"]):
        assert a["text"] == b["text"], (a["text"], b["text"])
        assert (a["start_us"], a["end_us"], a["offset_us"]) == tuple(
            1000*b[k] for k in ("startMs", "endMs", "localOffsetMs"))
        visual = b["visual"]
        assert {"shadow", "glow"}.issubset(l["kind"] for l in a["layers"])
        assert visual["shadow"]["enabled"] and visual["glow"]["opacity"] > 0
        assert len(a["units"]) == len(visual["wordAnimation"]["units"]) > 1
        assert any(u["cycle"] for u in a["units"])
        assert a["runs"][0]["family"] == visual["typography"]["fontFamily"]
        identity.append(dict(text=a["text"], interval=[a["start_us"], a["end_us"]],
            offset=a["offset_us"], family=a["runs"][0]["family"], px=a["runs"][0]["size"],
            position=a["position"], units=len(a["units"])))
    info = dict(**options, compiler_ms=compiler_ms, props_ms=props_ms, cues=identity,
                ir_sha256=encode(out/"scene.json", scene.to_dict()),
                props_sha256=encode(out/"props.json", props), pages=overlay_render_pages(width, height))
    encode(out/"inputs.json", info)
    return info


def emit(event, **values):
    print(json.dumps(dict(type=event, **values), ensure_ascii=False), flush=True)


def native_worker(manifest):
    # Use the actual consumer API. Time starts at OS process spawn in the parent.
    import zlib
    from twobyteasr.rendering.native_caption_fx import NativeCaptionFxRenderer, CaptionFxSceneIR
    scene = CaptionFxSceneIR(**json.loads(Path(manifest["scene"]).read_text("utf8")))
    renderer = NativeCaptionFxRenderer(scene)
    size = scene.width*scene.height*4
    crc = {}
    samples = manifest["samples"]
    scratch = Path(manifest["scratch"])
    first = renderer.preview_frame(0)
    assert len(first) == size
    emit("first", adapter=renderer.adapter, bytes=len(first))
    crc["preview-0"] = zlib.crc32(first)
    assert first[3::4].strip(b"\x00"), "first image is empty"
    del first
    latencies = []
    start = last = perf_counter()
    for n in range(1, manifest["previewFrames"]):
        frame = renderer.preview_frame(n)
        assert len(frame) == size
        now = perf_counter()
        latencies.append(1000*(now-last))
        last = now
        if n in samples:
            crc["preview-"+str(n)] = zlib.crc32(frame)
        if (n+1) % 100 == 0:
            emit("progress", kind="preview", done=n+1, total=manifest["previewFrames"])
        del frame
    elapsed = last-start
    emit("preview", frames=len(latencies), ms=1000*elapsed, fps=len(latencies)/elapsed,
         latencies_ms=latencies, bytes=len(latencies)*size)
    start, n = perf_counter(), -1
    for n, frame in enumerate(renderer.frames(0, manifest["exportFrames"])):
        assert len(frame) == size
        if n in samples:
            crc["export-"+str(n)] = zlib.crc32(frame)
        if (n+1) % 100 == 0:
            emit("progress", kind="export", done=n+1, total=manifest["exportFrames"])
        del frame
    elapsed = perf_counter()-start
    assert n+1 == manifest["exportFrames"]
    emit("export", frames=n+1, fps=(n+1)/elapsed, ms=elapsed*1000, bytes=(n+1)*size)
    # Do not charge evidence PNGs or the extra verification session to either backend.
    from PIL import Image
    for n in samples:
        frame = renderer.preview_frame(n)
        assert crc["preview-"+str(n)] == crc["export-"+str(n)] == zlib.crc32(frame)
        Image.frombytes("RGBA", (scene.width, scene.height), frame).save(scratch/f"preview-{n}.png")
    if manifest["verify"]:
        verify = NativeCaptionFxRenderer(scene)
        checked = 0
        for n, frame in enumerate(renderer.frames(0, manifest["exportFrames"])):
            if frame != verify.preview_ms(n*1000/60):
                raise AssertionError(f"GPU byte mismatch {n}")
            checked += 1
        emit("verified", frames=checked, bytes=checked*size, differences=0)
    emit("complete", rgba_crc32=crc, uploads=renderer.glyph_uploads)


class Dedicated:
    """Windows Display Driver Model per-process dedicated bytes (all adapters)."""
    class Value(ct.Structure):
        _fields_ = [("status", ct.c_uint32), ("value", ct.c_int64)]

    class Item(ct.Structure):
        pass

    def __init__(self):
        if not hasattr(self.Item, "_fields_"):
            self.Item._fields_ = [("name", ct.c_wchar_p), ("counter", self.Value)]
        self.matches = 0
        self.api = ct.WinDLL("pdh")
        self.query, self.counter = ct.c_void_p(), ct.c_void_p()
        if self.api.PdhOpenQueryW(None, 0, ct.byref(self.query)):
            raise OSError("PdhOpenQueryW")
        if self.api.PdhAddEnglishCounterW(self.query, r"\GPU Process Memory(*)\Dedicated Usage",
                                           0, ct.byref(self.counter)):
            raise OSError("GPU Process Memory is unavailable")
        self.read(set())

    def read(self, pids):
        if self.api.PdhCollectQueryData(self.query):
            return None
        size, count = ct.c_uint32(), ct.c_uint32()
        args = (self.counter, 0x400, ct.byref(size), ct.byref(count))
        self.api.PdhGetFormattedCounterArrayW(*args, None)
        if not size.value:
            return None
        buffer = ct.create_string_buffer(size.value)
        if self.api.PdhGetFormattedCounterArrayW(*args, buffer):
            return None
        total, observed = 0, False
        for item in ct.cast(buffer, ct.POINTER(self.Item))[:count.value]:
            match = re.match(r"pid_(\d+)_", item.name or "")
            if match and int(match[1]) in pids and item.counter.status in (0, 1):
                self.matches += 1
                observed = True
                total += item.counter.value
        return total if observed else None

    def close(self):
        self.api.PdhCloseQuery(self.query)


def gpu_state():
    return subprocess.check_output(["nvidia-smi", "--query-gpu=name,driver_version,utilization.gpu,"
        "memory.used,memory.free", "--format=csv,nounits,noheader"], encoding="utf8", timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW).strip()


def observe(out, renderer, engine, info, count, verify, browser=None, gl=None):
    import psutil
    folder = out/engine
    folder.mkdir()
    scratch = folder/"samples"
    scratch.mkdir()
    samples = sorted({0, min(60, count-1), min(306, count-1), min(538, count-1), count-1})
    spec = dict(renderer=str(renderer), scratch=str(scratch), scene=str(out/"scene.json"),
                props=str(out/"props.json"), samples=samples, previewFrames=count, exportFrames=count,
                pages=info["pages"], verify=verify)
    if browser:
        spec["browser"] = str(browser.resolve())
    if gl:
        spec["gl"] = gl
    path = folder/"manifest.json"
    encode(path, spec)
    args = ([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--worker", str(path)]
            if engine == "native" else [str(renderer.parent/"tools"/"node"/"node.exe"),
                                        str(HERE/"remotion.mjs"), str(path)])
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(folder/"user"), TWOBYTEASR_NATIVE_CAPTION_FX="1",
               QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1", TWOBYTEASR_RENDERER_DISABLE_DISK_CACHE="1")
    for key in ("NODE_OPTIONS", "NODE_PATH", "ELECTRON_RUN_AS_NODE"):
        env.pop(key, None)
    status = dict(backend=engine, gpu_before=gpu_state(), command=args, pid_count=0)
    dedicated = Dedicated()
    events, errors = queue.Queue(), []
    measures = []
    known = {}

    def read(proc):
        for line in proc.stdout:
            at = perf_counter()
            try:
                payload = json.loads(line)
                if isinstance(payload, dict) and "type" in payload:
                    events.put((at, payload))
                else:
                    errors.append(line)
            except ValueError:
                errors.append(line)

    def collect(t0):
        while not events.empty():
            at, row = events.get()
            name = row["type"]
            if name != "progress":
                status[name] = row
            if name == "first":
                status["cold_ms"] = round(1000*(at-t0), 3)
            if name == "preview":
                values = sorted(row["latencies_ms"])
                status.update(p50_ms=statistics.median(values), p95_ms=values[(95*len(values)+99)//100-1],
                              max_ms=values[-1], over_budget=sum(v > 1000/60 for v in values))
            line = {k: v for k, v in row.items() if k not in ("latencies_ms", "bundle", "rgba_crc32")}
            print(out.name, engine, line, flush=True)
            encode(folder/"timing.json", status)

    with (folder/"stderr.log").open("w", encoding="utf8") as log:
        print("START", out.name, engine, status["gpu_before"], flush=True)
        t0 = perf_counter()
        proc = subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=log,
            text=True, encoding="utf8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        root = psutil.Process(proc.pid)
        reader = threading.Thread(target=read, args=(proc,), daemon=True)
        reader.start()
        try:
            while proc.poll() is None:
                if perf_counter()-t0 > 590:
                    raise TimeoutError("benchmark child exceeded 590 seconds")
                collect(t0)
                if "export" not in status:
                    rss, pids = 0, set()
                    try:
                        group = [root, *root.children(recursive=True)]
                    except psutil.NoSuchProcess:
                        group = []
                    for child in group:
                        try:
                            rss += child.memory_info().rss
                            pids.add(child.pid)
                            known[child.pid] = child
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            continue
                    if pids:
                        vram = dedicated.read(pids)
                        measures.append([round(perf_counter()-t0, 5), rss, vram, len(pids)])
                sleep(.05)
            reader.join(timeout=3)
            collect(t0)
            if proc.returncode or "complete" not in status:
                raise RuntimeError(f"{engine} failed ({proc.returncode}), see {log.name}")
        finally:
            # Retain creation-time-aware Process handles: Chromium workers
            # sometimes survive an abnormal exit of the process that owns them.
            if proc.poll() is None:
                try:
                    known.update((p.pid, p) for p in root.children(recursive=True))
                except psutil.NoSuchProcess:
                    pass
                proc.kill()
                proc.wait(timeout=5)
            owned = [p for p in known.values() if p.pid != proc.pid and p.is_running()]
            _, alive = psutil.wait_procs(owned, timeout=3)
            for child in alive:
                try:
                    if child.is_running():
                        child.kill()
                except psutil.NoSuchProcess:
                    pass
            psutil.wait_procs(alive, timeout=3)
            dedicated.close()
            encode(folder/"samples.json", measures)
            if errors:
                (folder/"extra.log").write_text("".join(errors), encoding="utf8")
    assert status["preview"]["frames"] == count-1 and status["export"]["frames"] == count
    assert status["export"]["bytes"] == info["width"]*info["height"]*4*count
    assert status["first"]["bytes"] == info["width"]*info["height"]*4
    if engine == "native":
        assert "DiscreteGpu" in status["first"]["adapter"]
    from PIL import Image
    if not Image.open(scratch/"preview-0.png").getbbox():
        raise RuntimeError("empty first frame")
    if not measures:
        raise RuntimeError("missing memory samples")
    status.update(rss_peak=max(r[1] for r in measures),
                  dedicated_peak=max((r[2] for r in measures if r[2] is not None), default=None),
                  gpu_after=gpu_state(), dedicated_counter_hits=dedicated.matches,
                  pid_count=len(known), samples=len(measures))
    if engine == "remotion":
        status["browser_preview_export_differences"] = [
            i for i in samples if status["complete"]["rgba_crc32"][f"preview-{i}"] !=
            status["complete"]["rgba_crc32"][f"export-{i}"]]
    encode(folder/"timing.json", status)
    print("COMPLETE", engine, "rss", status["rss_peak"], "vram", status["dedicated_peak"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--rounds", type=int, choices=(1, 2), default=2)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--heights", nargs="+", type=int, choices=(1080, 2160), default=[1080, 2160])
    parser.add_argument("--order", choices=("native", "remotion"), default="native")
    parser.add_argument("--browser", type=Path, help="optional installed executable for a separate hardware run")
    parser.add_argument("--gl", choices=("angle", "vulkan"), help="explicit Remotion Chromium graphics API")
    parser.add_argument("--reuse", type=Path, help="reuse the exact scene and props of a prior comparison")
    args = parser.parse_args()
    if args.browser and not args.browser.is_file():
        raise SystemExit("Configured browser does not exist")
    out = args.output.resolve()
    if "tmp" not in out.parts or not 2 <= args.frames <= 600:
        raise SystemExit("Expected a new directory under tmp and 2..600 frames")
    out.mkdir(parents=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out/"user"), QT_QPA_PLATFORM="offscreen")
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication([])
    for h in args.heights:
        for r in range(args.rounds):
            pair = out/f"{h}-{r+1}"
            pair.mkdir()
            if r == 0 and not args.reuse:
                info = prepare(pair, h*16//9, h)
            else:
                source = (args.reuse or out)/f"{h}-1"
                for name in ("scene.json", "props.json", "inputs.json"):
                    (pair/name).write_bytes((source/name).read_bytes())
                info = json.loads((pair/"inputs.json").read_text("utf8"))
                for file, key in [("props.json", "props_sha256"), ("scene.json", "ir_sha256")]:
                    assert hashlib.sha256((pair/file).read_bytes()).hexdigest() == info[key]
            first, second = ("native", "remotion") if args.order == "native" else ("remotion", "native")
            for which in ((second, first) if r else (first, second)):
                observe(pair, args.renderer.resolve(), which, info, args.frames, r == 0 and not args.reuse,
                        args.browser, args.gl)
    app.quit()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        native_worker(json.loads(Path(sys.argv[2]).read_text("utf8")))
    else:
        main()
