"""Where the time of one puppet frame goes, from a picture hook to the engine and back.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/measure_puppet_frame_path.py [--json <file>]

Builds the core pack from the measured source tree (``scripts/build_puppet_pack.py`` and its local lock
override: no network) into a fresh work folder, installs it into that folder's isolated model folder
(``TWOBYTEASR_TEST_ROOT`` there: no user data is read or written), stores the puppet of
``scripts/verify_puppet_picture_headed.py`` (768 x 432 texture, a generated mesh of about 2500
triangles, a fixed pin and a position pin) with keys that move the position pin on every frame, and
times frames drawn by the real engine through the real hooks:

  preview  1090 x 613, purpose 'preview', ``puppet_layer.layer_picture`` with a QImage over decoder
           bytes in ARGB32_Premultiplied, as the playback thread hands over an opaque film's frame
  export   1920 x 1080, purpose 'export', ``puppet_layer.frame_bytes`` with BGRA bytes, as the export
           decoder hands them over

Each round draws ``--warmup`` frames, then ``--frames`` timed ones, for each size; every frame has a
pose of its own. The stages of one frame (ms), from timestamps taken by wrappers this script puts
around the hooks' collaborators (nothing in the product is changed for it) and from the engine's own
``timings`` in the render reply (the request asks for them):

  hook_in          hook called -> the lane is asked (binding, lane state, the source picture handed over)
  lane_handover    the lane is asked -> the lane thread takes the job
  request_written  the lane thread took the job -> the render request is written (core pack check,
                   document, pose, request line, pipe write)
  engine_solve     the engine: pose read, deformation, mapping onto the output
  engine_raster    the engine: surface and drawMesh
  engine_bytes     the engine: surface to BGRA bytes
  engine_other     request written -> reply line read, less the three engine stages (request parsing,
                   reply, pipe and reader-thread latency)
  read_back        reply line read -> the frame's last byte taken by the caller of call_frame
  painter_out      call_frame returned -> the painter returned (its checks and the array over the bytes)
  hand_back        the painter returned -> the lane's caller has the picture
  convert_back     the lane's caller has the picture -> the hook returned (the picture made the caller's)
  hook_total       hook called -> hook returned

Also: ``frame_key`` for the measured binding and for a binding carrying 18,000 keyframes (ten channels
of 1800, a minute of five baked pins at 30 fps), one full read of the core pack's install record
(``picture._read_identity``), and one call of ``renderer_identity`` that looks again (what one call
in every ``IDENTITY_FRESH_S`` costs).

Prints Markdown tables (median and p90 over every timed frame of every round, and each round's own
median of hook_total, for the spread); ``--json`` writes everything. ``--tree`` measures another source
tree (its ``twobyteasr`` and its ``puppet/engine``) with this script's yardstick, e.g. a copy of an
older commit, for a before/after comparison run back to back. Every engine process is ended when the
script ends, whatever happened; the whole run is limited to ``--timeout`` seconds.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT
CORE = 'puppet-core-pack'
LOCK_ENV = 'TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK'
MODEL_ENV = '2BYTEASR_MODEL_ROOT'
FPS = 30
SIZES = {'preview': (1090, 613), 'export': (1920, 1080)}
STAGES = ('hook_in', 'lane_handover', 'request_written', 'engine_solve', 'engine_raster', 'engine_bytes',
          'engine_other', 'read_back', 'painter_out', 'hand_back', 'convert_back', 'hook_total')
BAKED_CHANNELS, BAKED_POINTS = 10, 1800
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


# ---------------------------------------------------------------- figures

def percentile(values, share: float) -> float:
    """Linear interpolation between closest ranks (numpy's default)."""
    ordered = sorted(values)
    if not ordered:
        return float('nan')
    position = (len(ordered) - 1) * share
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def summary(values) -> dict:
    values = list(values)
    return {'median': percentile(values, .5), 'p90': percentile(values, .9), 'n': len(values)}


# ---------------------------------------------------------------- the probe

class Probe:
    """Timestamps of the frame being drawn, filled in by wrappers on the caller's and the lane's threads.
    Frames are drawn one at a time, so one record at a time is enough."""

    def __init__(self):
        self.current: dict | None = None

    def mark(self, key: str) -> None:
        record = self.current
        if record is not None:
            record[key] = time.perf_counter()


def instrument(probe: Probe) -> None:
    from twobyteasr.puppet import engine_process, engine_renderer, picture

    def around(owner, name, before, after):
        original = getattr(owner, name)

        def wrapper(*args, **kwargs):
            probe.mark(before)
            try:
                return original(*args, **kwargs)
            finally:
                probe.mark(after)
        setattr(owner, name, wrapper)

    around(picture._Lane, 'ask', 'ask_in', 'ask_out')
    around(picture._Lane, '_serve', 'serve_in', 'serve_out')
    around(engine_renderer.EngineRenderer, 'render', 'render_in', 'render_out')
    call_frame = engine_process.Engine.call_frame

    def timed_call_frame(self, op, **params):
        params.setdefault('timings', True)
        result, frame = call_frame(self, op, **params)
        record = probe.current
        if record is not None:
            record['call_out'] = time.perf_counter()
            record['last_timing'] = self.last_timing
            record['engine'] = dict(result.get('timings') or {})
        return result, frame
    engine_process.Engine.call_frame = timed_call_frame


def stages_of(record: dict) -> dict | None:
    """The stages of one drawn frame in ms, or None when the record is not whole."""
    need = ('hook_in', 'hook_out', 'ask_in', 'ask_out', 'serve_in', 'render_out', 'call_out', 'last_timing', 'engine')
    if not record.get('drawn') or any(key not in record for key in need):
        return None
    to_reply, to_frame = record['last_timing']
    engine = record['engine']
    solve, raster, to_bytes = (float(engine.get(key, 'nan')) for key in ('solve_ms', 'raster_ms', 'bytes_ms'))
    written = record['call_out'] - to_frame - to_reply
    ms = 1000.0
    return {
        'hook_in': (record['ask_in'] - record['hook_in']) * ms,
        'lane_handover': (record['serve_in'] - record['ask_in']) * ms,
        'request_written': (written - record['serve_in']) * ms,
        'engine_solve': solve,
        'engine_raster': raster,
        'engine_bytes': to_bytes,
        'engine_other': to_reply * ms - (solve + raster + to_bytes),
        'read_back': to_frame * ms,
        'painter_out': (record['render_out'] - record['call_out']) * ms,
        'hand_back': (record['ask_out'] - record['render_out']) * ms,
        'convert_back': (record['hook_out'] - record['ask_out']) * ms,
        'hook_total': (record['hook_out'] - record['hook_in']) * ms,
    }


# ---------------------------------------------------------------- the puppet

def moving_keys(frames: int) -> dict:
    """Keys that move the position pin on every frame: a zigzag of linear segments, 400 ms each."""
    from verify_puppet_picture_headed import TIP
    corners = [(-40, 40), (40, -40), (-20, -30), (30, 30)]
    xs, ys = [], []
    for k in range(int(frames * 1000 / FPS / 400) + 2):
        dx, dy = corners[k % len(corners)]
        xs.append([k * 400, TIP[0] + dx, 'linear'])
        ys.append([k * 400, TIP[1] + dy, 'linear'])
    return {'pin:tip.x': xs, 'pin:tip.y': ys}


def store_puppet() -> str:
    from twobyteasr.puppet import store
    from twobyteasr.puppet.document import new_document
    from verify_puppet_picture_headed import BASE, TEXTURE, TIP, texture_png
    texture = store.put_texture(texture_png())
    document = new_document(puppet_id='p-measure', name='计时木偶', width=TEXTURE[0], height=TEXTURE[1], texture_sha=texture)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 16, 'simplify': 1}}]
    document['pins'] = [{'id': 'tip', 'mesh': 'm0', 'position': list(TIP), 'kind': 'position'},
                        {'id': 'base', 'mesh': 'm0', 'position': list(BASE), 'kind': 'fixed'}]
    return store.put_document(document)


# ---------------------------------------------------------------- one phase

class OutOfTime(Exception):
    pass


def run_phase(purpose: str, effects: dict, probe: Probe, warmup: int, frames: int, deadline: float) -> list[dict]:
    """``warmup`` + ``frames`` frames through the hook for ``purpose``; the timed frames' records."""
    import numpy as np
    from PySide6.QtGui import QImage
    from twobyteasr.playback import puppet_layer
    width, height = SIZES[purpose]
    film = np.zeros((height, width, 4), np.uint8)
    film[..., 0], film[..., 1], film[..., 2], film[..., 3] = 120, 80, 40, 255      # an opaque film frame
    pixels = film.tobytes()

    def draw(ms: float) -> dict:
        if purpose == 'preview':
            image = QImage(pixels, width, height, width * 4, QImage.Format.Format_ARGB32_Premultiplied)
            record = probe.current = {}
            record['hook_in'] = time.perf_counter()
            out = puppet_layer.layer_picture(image, effects, ms, purpose='preview')
            record['hook_out'] = time.perf_counter()
            record['drawn'] = out is not image
        else:
            given = ((width, height, pixels), {'source_opaque': True})
            record = probe.current = {}
            record['hook_in'] = time.perf_counter()
            out = puppet_layer.frame_bytes(given, effects, ms, purpose='export')
            record['hook_out'] = time.perf_counter()
            record['drawn'] = out is not given
        probe.current = None
        return record

    # The first frames start the engine and open the document (the preview hands back the source meanwhile).
    started = time.monotonic()
    while not draw(0.0)['drawn']:
        if time.monotonic() - started > 60 or time.monotonic() > deadline:
            raise OutOfTime(f'the {purpose} lane drew nothing within {time.monotonic() - started:.0f} s')
        time.sleep(0.05)
    records = []
    for index in range(1, warmup + frames + 1):
        if time.monotonic() > deadline:
            raise OutOfTime(f'{purpose}: out of time after {index - 1} frames')
        record = draw(index * 1000 / FPS)
        if index > warmup:
            records.append(record)
    return records


def extras(effects: dict) -> dict:
    """frame_key for the measured binding and for 18,000 keyframes; one read of the install record."""
    import copy
    from twobyteasr.playback import puppet_layer
    from twobyteasr.puppet import picture
    baked = copy.deepcopy(effects)
    baked['puppet']['keys'] = {f'pin:n{k // 2}.{"xy"[k % 2]}': [[i * 1000 / FPS, 100.0 + i % 7, 'linear']
                                                                for i in range(BAKED_POINTS)]
                               for k in range(BAKED_CHANNELS)}

    def timed(function, count):
        values = []
        for _ in range(count):
            began = time.perf_counter()
            function()
            values.append((time.perf_counter() - began) * 1000)
        return summary(values)
    fresh = picture.IDENTITY_FRESH_S
    picture.IDENTITY_FRESH_S = 0.0         # every call looks again, as one call every IDENTITY_FRESH_S does
    try:
        picture.renderer_identity()
        look = timed(picture.renderer_identity, 40)
    finally:
        picture.IDENTITY_FRESH_S = fresh
    return {
        'frame_key_measured_binding': timed(lambda: puppet_layer.frame_key(effects, 500.0), 400),
        f'frame_key_{BAKED_CHANNELS * BAKED_POINTS}_keys': timed(lambda: puppet_layer.frame_key(baked, 500.0), 60),
        'install_record_read': timed(picture._read_identity, 20),
        'renderer_identity_look_again': look,
    }


# ---------------------------------------------------------------- report

def table(result: dict) -> str:
    phases = result['phases']
    lines = ['| stage (ms) | ' + ' | '.join(f'{name} {SIZES[name][0]}×{SIZES[name][1]} median | p90'
                                             for name in phases) + ' |',
             '| --- |' + ' ---: | ---: |' * len(phases)]
    for stage in STAGES:
        cells = []
        for name in phases:
            row = phases[name]['stages'][stage]
            cells += [f"{row['median']:.2f}", f"{row['p90']:.2f}"]
        lines.append(f'| {stage} | ' + ' | '.join(cells) + ' |')
    lines.append('')
    for name, phase in phases.items():
        rounds = ', '.join(f'{value:.2f}' for value in phase['round_medians'])
        lines.append(f"- {name}: {phase['drawn']} frames drawn, {phase['missed']} not drawn; hook_total median per "
                     f"round {rounds} ms (spread {max(phase['round_medians']) - min(phase['round_medians']):.2f}); "
                     f"{1000 / phase['stages']['hook_total']['median']:.1f} frames/s at the median")
    for name, row in result['extras'].items():
        lines.append(f"- {name}: median {row['median']:.3f} ms, p90 {row['p90']:.3f} ms ({row['n']} calls)")
    return '\n'.join(lines)


# ---------------------------------------------------------------- main

def build_pack(tree: Path, target: Path, seconds: float) -> Path:
    done = subprocess.run([sys.executable, '-X', 'utf8', str(tree / 'scripts' / 'build_puppet_pack.py'), '--out', str(target)],
                          cwd=str(target.parent), capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=max(10.0, seconds), creationflags=NO_WINDOW)
    if done.returncode != 0:
        raise RuntimeError('build_puppet_pack.py failed: ' + (done.stdout + done.stderr)[-2000:])
    return target / 'optional_components.local.json'


def end_children() -> list[int]:
    """End any Node process this script started that is still running; their pids."""
    try:
        import psutil
    except ImportError:
        return []
    left = []
    for child in psutil.Process().children(recursive=True):
        try:
            if child.name().lower().startswith('node'):
                left.append(child.pid)
                child.kill()
        except psutil.Error:
            pass
    return left


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--json', type=Path, help='write the figures here')
    parser.add_argument('--tree', type=Path, default=ROOT, help='the source tree to measure (default: this one)')
    parser.add_argument('--label', default='', help='a name for the measured tree in the output')
    parser.add_argument('--work', type=Path, help='a new folder under a tmp/ folder (default: the checkout\'s tmp/)')
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--frames', type=int, default=200, help='timed frames per size and round (at least 200)')
    parser.add_argument('--warmup', type=int, default=20)
    parser.add_argument('--only', choices=tuple(SIZES), help='measure one size only')
    parser.add_argument('--timeout', type=float, default=175.0, help='whole run, seconds')
    parser.add_argument('--keep', action='store_true', help='keep the work folder')
    args = parser.parse_args()
    deadline = time.monotonic() + args.timeout
    tree = args.tree.resolve()
    work = (args.work or CHECKOUT / 'tmp' / 'puppet-animation' / 'm13' / 'measure' / time.strftime('%Y%m%d-%H%M%S')).resolve()
    if work.exists():
        raise SystemExit(f'--work must be a new folder: {work}')
    if 'tmp' not in (part.lower() for part in work.parts):
        raise SystemExit('--work must be under a tmp folder')
    work.mkdir(parents=True)
    (work / 'pack').mkdir()
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(work / 'profile')
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    os.environ[MODEL_ENV] = str(work / 'profile' / 'models')
    os.environ.pop('NODE_OPTIONS', None)
    sys.path.insert(0, str(ROOT / 'scripts'))     # the puppet: this script's yardstick, whatever tree is measured
    sys.path.insert(0, str(tree))
    result = {'tree': str(tree), 'label': args.label, 'frames': args.frames, 'warmup': args.warmup,
              'rounds': args.rounds, 'phases': {}, 'extras': {}}
    picture = None
    try:
        os.environ[LOCK_ENV] = str(build_pack(tree, work / 'pack', min(120.0, deadline - time.monotonic())))
        from twobyteasr.test_isolation import install as isolate, require_isolated_paths
        isolate()
        require_isolated_paths('measure', emit=lambda line: None)
        from twobyteasr import runtime_paths
        from twobyteasr.local_models import optional_components
        from twobyteasr.puppet import picture
        runtime_paths.reset_runtime_paths()
        picture.reset()
        optional_components.install(CORE)
        result['renderer'] = picture.renderer_identity()
        sha = store_puppet()
        effects = {'puppet': {'id': 'p-measure', 'doc': sha, 'fps': float(FPS),
                              'keys': moving_keys(args.warmup + args.frames + 1)}}
        probe = Probe()
        instrument(probe)
        purposes = (args.only,) if args.only else tuple(SIZES)
        collected = {name: [] for name in purposes}
        round_medians = {name: [] for name in purposes}
        for _ in range(args.rounds):
            for name in purposes:
                records = run_phase(name, effects, probe, args.warmup, args.frames, deadline)
                staged = [stages for stages in map(stages_of, records) if stages is not None]
                collected[name].append((records, staged))
                round_medians[name].append(percentile([row['hook_total'] for row in staged], .5))
        for name in purposes:
            staged = [row for _records, rows in collected[name] for row in rows]
            drawn = sum(len(rows) for _records, rows in collected[name])
            total = sum(len(records) for records, _rows in collected[name])
            result['phases'][name] = {
                'size': SIZES[name], 'drawn': drawn, 'missed': total - drawn, 'round_medians': round_medians[name],
                'stages': {stage: summary(row[stage] for row in staged) for stage in STAGES}}
        result['extras'] = extras(effects)
    finally:
        if picture is not None:
            picture.reset()
        result['node_left_running'] = end_children()
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    print(f"tree {tree}{' (' + args.label + ')' if args.label else ''}; renderer {result.get('renderer')}; "
          f'{args.rounds} rounds x {args.frames} timed frames per size after {args.warmup} warm-up frames')
    print(table(result))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    return 0 if not result['node_left_running'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
