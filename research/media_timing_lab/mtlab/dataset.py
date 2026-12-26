"""The standard dataset: recipes, plans and correct answers as text. Media is made on demand.

``write``  measures freshly generated sources and files the answers (only when the model or a
           scene is changed on purpose).
``verify`` regenerates everything on this computer and compares it with what is on file.
"""
from __future__ import annotations

from functools import partial
from pathlib import Path
import json

from . import ff, pool, probe
from .engines import prepare
from .scenes import Scene, all_scenes, answers
from .synth import Recipe, build
from .timeline import RULES, Source, dump_audio, dump_plan, dump_track, load_audio, load_plan, load_track

HOME = Path(__file__).resolve().parent.parent / 'dataset'
SCHEMA = 'mtlab.scene/1'


def _dump_source(source: Source, recipe: Recipe) -> dict:
    return dict(recipe=recipe.to_dict(), video=dump_track(source.video) if source.video else None,
                audio=[dump_audio(a) for a in source.audio])


def load_scene(name: str, home=HOME) -> dict:
    data = json.loads((Path(home) / 'scenes' / f'{name}.json').read_text('utf8'))
    data['plan'] = load_plan(data['plan'])
    data['recipes'] = {k: Recipe.from_dict(v['recipe']) for k, v in data['sources'].items()}
    data['tracks'] = {k: Source(load_track(v['video']) if v['video'] else None, tuple(load_audio(a) for a in v['audio']),
                                key=v['recipe']['key']) for k, v in data['sources'].items()}
    return data


def _document(scene: Scene, media) -> dict:
    sources = prepare(scene.recipes, media)
    correct = answers(scene.plan, sources)
    pictures = {rule: scene.plan.pictures(sources, rule) for rule in RULES}
    return dict(schema=SCHEMA, id=scene.id, group=scene.group, title=scene.title, question=scene.question,
                plan=dump_plan(scene.plan), sources={k: _dump_source(sources[k], r) for k, r in scene.recipes.items()},
                answers=correct,
                other_rules={rule: dict(total_frames=len(rows), frames_unlike_the_answer=sum(
                    a != b for a, b in zip(rows, pictures['snap'])) + abs(len(rows) - len(pictures['snap'])))
                    for rule, rows in pictures.items() if rule != 'snap'})


def _write(name, media, home):
    scene = {s.id: s for s in all_scenes()}[name]
    data = _document(scene, media)
    path = Path(home) / 'scenes' / f'{name}.json'
    path.write_text(json.dumps(data, ensure_ascii=False, indent=None if scene.heavy else 1, sort_keys=False) + '\n', 'utf8')
    return dict(id=name, group=scene.group, title=scene.title, question=scene.question, clips=len(scene.plan.clips),
                fps=str(scene.plan.fps), frames=data['answers']['total_frames'], sources=[r.id for r in scene.recipes.values()])


def make_media(media, scenes=None) -> list:
    """Generate every source once; returns the failures."""
    recipes = {r.id: r for s in scenes or all_scenes() for r in s.recipes.values()}
    Path(media).mkdir(parents=True, exist_ok=True)
    made = pool.run(partial(build, folder=str(media)), list(recipes.values()))
    return [m for m in made if isinstance(m, dict)]


def write(media, home=HOME) -> list:
    home = Path(home)
    (home / 'scenes').mkdir(parents=True, exist_ok=True)
    failed = make_media(media)
    if failed:
        raise RuntimeError(f'產生素材失敗：{failed[0]}')
    rows = pool.run(partial(_write, media=str(media), home=str(home)), [s.id for s in all_scenes()])
    bad = [r for r in rows if 'error' in r]
    if bad:
        raise RuntimeError(str(bad[0]))
    index = dict(schema='mtlab.dataset/1', made_with=ff.version(), scenes=rows)
    (home / 'index.json').write_text(json.dumps(index, ensure_ascii=False, indent=1) + '\n', 'utf8')
    return rows


def _source_problems(recipe: Recipe, media) -> dict:
    """Is every picture of this file readable, once, in order, at the time the recipe says?"""
    path, problems = build(recipe, media), []
    file = probe.read(path)
    expected, track = recipe.expected(path).video, file.source().video
    pictures = file.pictures
    order = sorted(range(len(pictures)), key=lambda i: pictures.pts[i])
    if [int(pictures.frames[i]) for i in order] != list(range(len(expected))):
        problems.append('影格編號不連續')
    if (pictures.keys != recipe.key).any():
        problems.append('來源編號不符')
    if len(track) == len(expected) and max(abs((track.edge(i) - track.edge(0)) - (expected.edge(i) - expected.edge(0)))
                                           for i in range(len(track))) > track.time_base:
        problems.append('PTS 與配方不符')
    return dict(source=recipe.id, frames=len(pictures), problems=problems)


def _verify(name, media, home):
    data = load_scene(name, home)
    sources, problems = prepare(data['recipes'], media), []
    for key, filed in data['tracks'].items():
        here = sources[key]
        if filed.video and dump_track(filed.video) != dump_track(here.video):
            off = max((abs(filed.video.edge(i) - here.video.edge(i)) for i in range(min(len(filed.video), len(here.video)))), default=0)
            problems.append(f'來源 {key} 的影格時間與存檔不同（最大 {float(off) * 1000:.3f} ms）')
        for i, (a, b) in enumerate(zip(filed.audio, here.audio)):
            if abs(a.start - b.start) * a.rate > 1:
                problems.append(f'來源 {key} 音軌 {i} 的起點與存檔差 {float(b.start - a.start) * 1000:+.3f} ms')
    if answers(data['plan'], data['tracks']) != data['answers']:
        problems.append('用存檔的來源重算，答案與存檔不同：參考模型已改變')
    here = answers(data['plan'], sources)
    if here['clips'] != data['answers']['clips']:
        problems.append('用本機素材重算，影格答案不同：本機 FFmpeg 產生的檔案時脈不同')
    return dict(scene=name, frames=data['answers']['total_frames'], problems=problems)


def verify(media, home=HOME) -> dict:
    index = json.loads((Path(home) / 'index.json').read_text('utf8'))
    failed = make_media(media)
    recipes = {r.id: r for s in all_scenes() for r in s.recipes.values()}
    files = pool.run(partial(_source_problems, media=str(media)), list(recipes.values()))
    scenes = pool.run(partial(_verify, media=str(media), home=str(home)), [s['id'] for s in index['scenes']])
    bad = failed + [r for r in files + scenes if r.get('problems') or 'error' in r]
    return dict(schema='mtlab.dataset-check/1', made_with=index['made_with'], here=ff.version(), sources=len(files),
                source_frames=sum(f.get('frames', 0) for f in files), scenes=len(scenes),
                scene_frames=sum(s.get('frames', 0) for s in scenes), problems=bad, verdict='fail' if bad else 'pass')
