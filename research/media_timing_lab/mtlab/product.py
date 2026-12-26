"""The shipping product on the standard scenes: its real export and its real preview EDL.

The product runs in its own Python (``bridge/product_worker.py``). This side only prepares the
jobs and judges the files that come back.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import partial
from pathlib import Path
import json
import subprocess
import sys

from . import mpv, pool, probe
from .analyze import _observed, _tokens, analyse
from .engines import FILLER, prepare
from .ff import HIDDEN, tool
from .project_io import read_project
from .scenes import all_scenes
from .synth import build
from .timebase import floor
from .timeline import SNAP

LAB = Path(__file__).resolve().parent.parent
WORKER = LAB / 'bridge' / 'product_worker.py'
SIZE = (320, 180)


def job_for(scene, sources, folder, encoder, audio, want) -> dict:
    media = {}
    for name, source in sources.items():
        track = source.video
        end = max([track.edge(len(track))] + [a.start + Fraction(a.samples, a.rate) for a in source.audio])
        media[name] = dict(path=str(Path(source.path).resolve()), duration_ms=floor(end * 1000), streams=len(source.audio),
                           fps=float(Fraction(scene.recipes[name].video.rate)))
    whole = lambda *times: [int(t * 1000) for t in times]
    return dict(id=scene.id, folder=str(Path(folder) / scene.id), media=media, size=SIZE, font_size=70, margin_v=40,
                fps=float(scene.plan.fps), encoder=encoder, audio=audio, want=want,
                codec=next(k for k, words in dict(h264=('264', 'h264'), hevc=('265', 'hevc'), av1=('av1',)).items()
                           if any(w in encoder for w in words)),
                clips=[dict(source=c.source, media=whole(c.src_in, c.src_out), timeline=whole(c.tl_in, c.tl_out), rate=float(c.rate),
                            layer=c.layer, stream=c.stream) for c in scene.plan.clips],
                cues=[dict(timeline=whole(c.begin, c.end), text=FILLER[c.index]) for c in scene.plan.cues])


def _judge(row, media):
    """One product result against the right answer."""
    if 'error' in row:
        return row
    scene = {s.id: s for s in all_scenes()}[row['id']]
    sources = prepare(scene.recipes, media)
    plan, out = scene.plan, dict(row, group=scene.group, clips=len(scene.plan.clips), fps=str(scene.plan.fps))
    saved, _ = read_project(row['project'], plan.fps)
    out['project_reads_back'] = [(c.tl_in, c.tl_out, c.src_in, c.src_out, c.rate) for c in saved.clips] == \
        [(c.tl_in, c.tl_out, c.src_in, c.src_out, c.rate) for c in sorted(plan.clips, key=lambda c: (c.layer, c.tl_in))]
    if row.get('export'):
        report = analyse(plan, sources, row['export'], captions=bool(plan.cues))
        out |= dict(verdict=report.verdict, symptoms=dict(Counter(f.symptom for f in report.findings)),
                    causes=dict(Counter(f.cause for f in report.findings)), stats=report.stats, notes=report.notes,
                    findings=[f.line() for f in report.findings[:12]])
    if row.get('edl') and any(c.layer for c in plan.clips):
        out['edl_reason'] = 'EDL 只有最底層；上層影片由產品的另一個播放器疊上，這裡不判定'
    elif row.get('edl'):
        path = Path(row['folder'] if 'folder' in row else Path(row['project']).parent) / 'preview.mkv'
        mpv.record_edl(row['edl'], path, plan.sample_rate)
        want, playing = _tokens(plan, sources, SNAP), Counter()
        early, late = (_observed(mpv.on_lattice(plan, path, Fraction(ms, 2000)).pictures) for ms in (1, 7))
        kept = [plan.kept(c, sources[c.source].video, plan.quantum) for c in plan.clips]
        for (owner, _), w, a, b in zip(plan.pictures(sources), want, early, late):
            seen = a if a == w else b
            low, high = kept[owner]
            inside = seen[0] == sources[plan.clips[owner].source].key and low <= seen[1] <= high
            playing['對' if seen == w else '差一格以上' if inside else '已刪除的畫面'] += 1
        out['preview'] = dict(frames=len(want), playing=dict(playing))
    return out


def chosen(only='') -> list:
    return [s for s in all_scenes() if only in s.id and (not s.heavy or only == s.id)]       # twelve hundred clips: only by name


def run(python, repo, folder, media, *, encoder='libx264', audio='aac', only='', want=('export', 'edl')) -> dict:
    folder, media = Path(folder).resolve(), Path(media).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    scenes = chosen(only)
    pool.run(partial(build, folder=str(media)), list({r.id: r for s in scenes for r in s.recipes.values()}.values()))
    jobs = [job_for(s, prepare(s.recipes, media), folder, encoder, audio, list(want)) for s in scenes]
    count = max(1, min(pool.workers(), len(jobs)))
    running = []
    for i in range(count):
        note, answer = folder / f'jobs-{i}.json', folder / f'results-{i}.json'
        answer.unlink(missing_ok=True)
        note.write_text(json.dumps(dict(repo=str(repo), home=str(folder / f'home-{i}'), ffmpeg=tool('ffmpeg'), ffprobe=tool('ffprobe'),
                                        jobs=jobs[i::count]), ensure_ascii=False), 'utf8')
        log = open(folder / f'log-{i}.txt', 'w', encoding='utf8')
        running.append((answer, log, subprocess.Popen([str(python), str(WORKER), str(note), str(answer)], stdout=log, stderr=log,
                                                      stdin=subprocess.DEVNULL, **HIDDEN)))
    rows = []
    for answer, log, process in running:
        code = process.wait(timeout=1800)
        log.close()
        if not answer.exists():
            raise RuntimeError(f'產品行程沒有結果（代碼 {code}）：{Path(log.name).read_text("utf8", "replace")[-1500:]}')
        rows += json.loads(answer.read_text('utf8'))
    commit = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--short', 'HEAD:twobyteasr'], capture_output=True, text=True, **HIDDEN).stdout.strip()
    judged = pool.run(partial(_judge, media=str(media)), sorted(rows, key=lambda r: r['id']))
    return dict(product_tree=commit, encoder=encoder, python=sys.version.split()[0], table=table(judged), rows=judged)


def table(rows) -> dict:
    export, preview, symptoms = Counter(), Counter(), Counter()
    for row in rows:
        export[row.get('verdict', '錯誤' if 'error' in row else '未匯出')] += 1
        symptoms.update(row.get('symptoms', {}))
        preview.update(row.get('preview', {}).get('playing', {}))
        preview['場景'] += 'preview' in row
    return dict(export=dict(export), symptoms=dict(symptoms), preview=dict(preview))
