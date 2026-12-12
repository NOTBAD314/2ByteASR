"""Lottie files in and out (2026-12-11, motion workbench M4): what comes in, what is refused, and that an
export comes back as it was.

The samples in ``tests/fixtures/lottie`` were written by hand for these tests. Pictures are compared as the film
export draws them; with ThorVG on the machine (see ``lottie_lab``) also with how that player shows them."""
import base64
import io
import json
import os
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests import lottie_lab as lab  # noqa: E402
from twobyteasr.playback import content_layer  # noqa: E402
from twobyteasr.timeline import content_shapes as cs  # noqa: E402
from twobyteasr.timeline import easing, lottie_export, lottie_import, parenting  # noqa: E402
from twobyteasr.timeline.lottie_import import LottieError  # noqa: E402

DRAWN = ('shapes', 'groups', 'parents', 'precomp', 'pictures', 'old_format')
EFFECTS = ('effects', 'operators')          # path effects and gradients: a kernel of 2026-12-11 or later
FRAMES = (0, 8, 20, 31, 45, 58)
WIDTH, HEIGHT = lab.SIZE


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    return tmp_path_factory.mktemp('media')


def needs(call):
    if content_layer.module(call) is None:
        pytest.skip(f'the built twobyte_gpu has no {call}')


def needs_effects():
    needs('render_shapes')
    if not hasattr(content_layer.module('render_shapes'), 'shape_outlines'):
        pytest.skip('the built twobyte_gpu is from before path effects')


def still(value):
    return dict(a=0, k=value)


def keys(*rows):
    """``(frame, value, extra key fields)`` rows as an animated property."""
    return dict(a=1, k=[dict(t=row[0], s=row[1] if isinstance(row[1], list) else [row[1]], **(row[2] if len(row) > 2 else {}))
                        for row in rows])


def ks(**given):
    return {**dict(a=still([0, 0]), p=still([0, 0]), s=still([100, 100]), r=still(0), o=still(100)),
            **{name: value if isinstance(value, dict) else still(value) for name, value in given.items()}}


FILL = dict(ty='fl', c=still([1, 0, 0, 1]), o=still(100), r=1)
BOX = dict(ty='rc', d=1, p=still([0, 0]), s=still([40, 20]), r=still(0))


def group(name, *elements, **transform):
    return dict(ty='gr', nm=name, it=[*elements, dict(ty='tr', **ks(**transform))])


def shape_layer(name='形', shapes=None, **more):
    return {**dict(ty=4, nm=name, ind=1, ks=ks(p=[100, 100]), ip=0, op=60, st=0, sr=1,
                   shapes=[group('组', BOX, FILL)] if shapes is None else shapes), **more}


def animation(*layers, **more):
    return {**dict(v='5.7.0', fr=30, ip=0, op=60, w=WIDTH, h=HEIGHT, layers=list(layers), assets=[]), **more}


def plan_of(*layers, folder=None, **more):
    return lottie_import.convert(lottie_import.read(json.dumps(animation(*layers, **more)).encode(), folder=folder), lab.SIZE)


def said(plan):
    return [note.plain() for note in plan.notes]


# ---------------------------------------------------------------- reading files

@pytest.mark.parametrize('raw, reason', [
    (b'not json', '不是有效的 JSON'), (b'[]', '不是 Lottie'), (b'{"layers": []}', '不是 Lottie'), (b'\xff\xfe\x00', '不是有效的 JSON'),
    (b'{"layers":[],"w":NaN,"h":1,"fr":1,"op":1}', '不是有效的 JSON'), (b'{"a":' * 200 + b'1' + b'}' * 200, '嵌套太深'),
    (b'[' * 200_000, '嵌套太深'), (b'PK\x03\x04 broken', '打不开'),
], ids=['text', 'list', 'no size', 'bytes', 'NaN', 'deep', 'very deep', 'broken zip'])
def test_files_that_are_no_animation_are_refused_with_a_reason(raw, reason):
    with pytest.raises(LottieError, match=reason):
        lottie_import.read(raw)


@pytest.mark.parametrize('more, reason', [
    (dict(w=0), '画面尺寸'), (dict(w=1e9), '画面尺寸'), (dict(fr=0), '帧率'), (dict(fr=1e9), '帧率'), (dict(op=-5), '时长'),
    (dict(op=1e12), '时长'),
])
def test_impossible_sizes_rates_and_lengths_are_refused(more, reason):
    with pytest.raises(LottieError, match=reason):
        plan_of(shape_layer(), **more)


def test_too_many_layers_are_refused(monkeypatch):
    monkeypatch.setattr(lottie_import, 'MAX_CLIPS', 5)
    with pytest.raises(LottieError, match='图层太多'):
        plan_of(*[shape_layer(ind=number) for number in range(6)])


def nested(identity, number=1):
    return dict(ty=0, nm='预合成', ind=number, refId=identity, ks=ks(), ip=0, op=60, st=0)


def test_a_precomposition_that_holds_itself_or_multiplies_ends():
    plan = plan_of(nested('a'), assets=[dict(id='a', layers=[nested('a'), shape_layer()])])
    assert [layer.kind for layer in plan.layers] == ['shape'] and any('嵌套太深' in text for text in said(plan))
    doubling = [dict(id=str(level), layers=[nested(str(level + 1), 1), nested(str(level + 1), 2)]) for level in range(11)]
    with pytest.raises(LottieError, match='图层太多'):
        plan_of(nested('0'), assets=[*doubling, dict(id='11', layers=[shape_layer()])])


def archive(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as packed:
        for name, content in entries.items():
            packed.writestr(name, content if isinstance(content, bytes) else json.dumps(content).encode())
    return out.getvalue()


def test_a_lottie_archive_opens_the_animation_its_manifest_names():
    first, second = animation(shape_layer('一'), nm='一'), animation(shape_layer('二'), nm='二')
    for manifest in (dict(activeAnimationId='b', animations=[dict(id='a'), dict(id='b')]),
                     dict(version='2', initial=dict(animation='b'), animations=[dict(id='a')])):
        packed = archive({'manifest.json': manifest, 'animations/a.json': first, 'animations/b.json': second})
        assert lottie_import.read(packed).data['nm'] == '二'
    assert lottie_import.read(archive({'a/x.json': first})).data['nm'] == '一'
    with pytest.raises(LottieError, match='没有动画'):
        lottie_import.read(archive({'manifest.json': {}}))


def test_zip_bombs_and_paths_out_of_the_archive_are_refused(monkeypatch):
    with pytest.raises(LottieError, match='解开后太大'):
        lottie_import.read(archive({'animations/a.json': b' ' * 30_000_000}))
    packed = lottie_import.read(archive({'../animations/a.json': b'{}', 'animations/../../b.json': b'{}', 'C:/i/x.png': b'x',
                                         'a/ok.json': animation(shape_layer())}))
    assert list(packed.packed) == ['a/ok.json']
    monkeypatch.setattr(lottie_import, 'MAX_ENTRIES', 10)
    with pytest.raises(LottieError, match='文件太多'):
        lottie_import.read(archive({f'i/{number}.png': b'x' for number in range(20)}))


def png(size=(6, 4), color=(40, 130, 220, 255)):
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGBA', size, color).save(out, 'PNG')
    return out.getvalue()


def test_pictures_only_come_from_the_file_or_its_own_folder(tmp_path):
    folder, outside = tmp_path / 'lottie', tmp_path / 'secret.png'
    (folder / 'images').mkdir(parents=True)
    (folder / 'images/ok.png').write_bytes(png())
    outside.write_bytes(png())
    layers = dict(ty=2, nm='图', ind=1, refId='p', ks=ks(), ip=0, op=60, st=0), shape_layer()

    def with_picture(**asset):
        return plan_of(*layers, folder=folder, assets=[dict(dict(id='p', w=6, h=4, u='', e=0), **asset)])
    for asset in (dict(u='images/', p='ok.png'), dict(p='data:image/png;base64,' + base64.b64encode(png()).decode())):
        plan = with_picture(**asset)
        assert plan.layers[-1].image.width == 6 and not plan.notes
    for asset, reason in ((dict(u='../', p='secret.png'), '找不到'), (dict(p=str(outside)), '找不到'), (dict(p='..\\secret.png'), '找不到'),
                          (dict(p='//server/share/a.png'), '网上'), (dict(p='\\\\server\\share\\a.png'), '找不到'),
                          (dict(u='https://example.com/', p='a.png'), '网上'), (dict(p='missing.png'), '找不到'),
                          (dict(p='data:image/png;base64,AAAA'), '格式不对'), (dict(p='data:image/svg+xml;base64,AAAA'), 'SVG')):
        plan = with_picture(**asset)
        assert [layer.kind for layer in plan.layers] == ['shape'] and any(reason in text for text in said(plan)), asset


@pytest.mark.parametrize('name', ['shapes', 'parents', 'pictures', 'text', 'unsupported', *EFFECTS])
def test_odd_values_everywhere_never_crash(name):
    """Values of a full sample replaced by nonsense, one at a time: an answer or a ``LottieError``."""
    strange = (None, 'x', [], {}, -1, 1e30, [None], [[]], True)
    data = json.loads((lab.SAMPLES / f'{name}.json').read_text(encoding='utf-8'))
    places = []

    def walk(holder):
        for key in (holder if isinstance(holder, dict) else range(len(holder))):
            places.append((holder, key))
            if isinstance(holder[key], (dict, list)):
                walk(holder[key])
    walk(data)
    for number, (holder, key) in enumerate(places[::2]):
        kept, holder[key] = holder[key], strange[number % len(strange)]
        try:
            lottie_import.convert(lottie_import.read(json.dumps(data).encode()), lab.SIZE)
        except LottieError:
            pass
        finally:
            holder[key] = kept


# ---------------------------------------------------------------- what comes in

def test_time_is_exact_milliseconds_at_any_rate():
    plan = plan_of(shape_layer(ks=ks(p=keys((0, [0, 0]), (1001, [100, 0]), (24000, [200, 0]))), op=24001, ip=1), fr=23.976, op=24001)
    layer, = plan.layers
    assert [row[0] for row in layer.motion['position_x']] == [0, round(1001 * 1000 / 23.976), round(24000 * 1000 / 23.976)]
    assert layer.start == 42 and plan.duration == round(24001 * 1000 / 23.976)


def test_keys_before_the_first_frame_keep_their_place(media):
    plan = plan_of(shape_layer(ks=ks(p=keys((-30, [0, 0]), (30, [100, 0]))), ip=-30))
    assert plan.shift == 1000 and [row[0] for row in plan.layers[0].motion['position_x']] == [0, 2000]
    made = lab.project()
    lottie_import.place(made, plan, 500, media)
    clip = made.video_tracks[-1].clips[0]
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) == (500, 2500, 1000)


def test_easing_handles_holds_and_separate_dimensions():
    ease = dict(o=dict(x=[.2, .6], y=[0, 0]), i=dict(x=[.5, .9], y=[1.2, 1]))
    square = dict(o=dict(x=[.333333], y=[0]), i=dict(x=[.666667], y=[.333333]))
    plan = plan_of(shape_layer(ks=ks(s=keys((0, [100, 100], ease), (30, [150, 120], dict(h=1)), (40, [100, 80])),
                                     r=keys((0, 0, square), (20, 90)))))
    motion = plan.layers[0].motion
    assert [row[2] for row in motion['scale_x']] == ['bezier:0.2,0,0.5,1.2', 'hold', 'linear']
    assert motion['scale_y'][0][2] == 'bezier:0.6,0,0.9,1'
    assert motion['rotation'][0][2] == 'ease-in'


def test_colours_of_old_files_count_to_255():
    shapes = [group('红', BOX, dict(FILL, c=still([255, 128, 0, 255])))]
    for version, color in (('4.1.0', '#ff8000'), ('5.1.0', '#ffff00')):
        assert plan_of(shape_layer(shapes=shapes), v=version).layers[0].content['doc']['items'][0]['fill']['color'] == color


def test_a_moved_group_keeps_its_curve_and_a_turning_one_is_sampled():
    ease = dict(o=dict(x=[.42], y=[0]), i=dict(x=[.58], y=[1]))

    def baked(**transform):
        plan = plan_of(shape_layer(shapes=[group('组', BOX, FILL, **transform)]))
        return plan, plan.layers[0].content['doc']['items'][0]['paths'][0]
    plan, path = baked(p=keys((0, [0, 0], ease), (30, [60, 0])))
    assert [(ms, curve) for ms, _path, curve in path['keys']] == [(0, 'bezier:0.42,0,0.58,1'), (1000, 'linear')] and not plan.notes
    plan, path = baked(r=keys((0, 0, ease), (30, 180)))
    assert 5 < len(path['keys']) <= 31 and any('每帧取点' in text for text in said(plan))
    plan, path = baked(p=[110, 105], s=[200, 200])
    assert (path['type'], path['cx'], path['cy'], path['w'], path['h']) == ('rect', 110, 105, 80, 40)


def test_fill_and_stroke_of_one_group_are_one_shape_and_order_is_kept():
    line = dict(ty='st', c=still([0, 0, 1, 1]), o=still(50), w=still(6), lc=2, lj=1, ml=3)
    plan = plan_of(shape_layer(shapes=[group('上', BOX, line, FILL, s=[200, 200]), group('下', BOX, FILL, line)]))
    items = plan.layers[0].content['doc']['items']
    assert [(item['name'], item['fill']['on'], item['stroke']['on']) for item in items] == [
        ('下', False, True), ('下', True, False), ('上', True, True)]
    assert (items[2]['stroke']['width'], items[2]['stroke']['cap'], items[2]['stroke']['opacity']) == (12, 'round', .5)


def test_what_cannot_come_in_is_named_per_layer():
    plan = lottie_import.convert(lottie_import.load(lab.SAMPLES / 'unsupported.json'), lab.SIZE)
    found = {}
    for note in plan.notes:
        found.setdefault((note.layer, note.kind), []).append(note.plain())
    assert [layer.name for layer in plan.layers] == ['3D', '颜色在变', '渐变和中继器']
    assert any('轨道遮罩' in text for text in found['渐变和中继器', 'skipped'])
    assert any('高斯模糊' in text for text in found['渐变和中继器', 'skipped'])
    assert any('表达式' in text for text in found['颜色在变', 'skipped'])
    assert found['摄像机', 'skipped'] == ['摄像机没有带进来']
    assert found['网上的图', 'skipped'] == ['图片在网上，不会自动下载']
    assert found['3D', 'changed'] == ['3D 图层按平面放置']


def test_one_undo_step_at_the_playhead_in_a_bin_of_the_pool(media):
    made = lab.project()

    def state():
        return len(made.media_pool), len(made.video_tracks), json.dumps(made.studio_state, default=str)
    before = state()
    plan = lottie_import.convert(lottie_import.load(lab.SAMPLES / 'parents.json'), lab.SIZE)
    command, placed = lottie_import.import_command(made, plan, 1500, media)
    command.redo()
    clips = {clip.id: clip for track in made.video_tracks for clip in track.clips}
    assert [clips[clip_id].timeline_in_ms for _track, clip_id in placed] == [1500] * 7
    organization = made.studio_state['media_organization']
    assert list(organization['bins'].values()) == ['父子级'] and len(organization['members']) == len(made.media_pool) == 7
    family = parenting.Family.of(made)
    names = {clip_id: family.media[clip.asset_id].display_name for clip_id, clip in clips.items()}
    carried = sorted((names[clip_id], names[ref['clip_id']]) for clip_id in clips if (ref := family.parent_of(clip_id)))
    assert carried == sorted([('卫星', '控制'), ('镜像', '控制'), ('镜像的孩子', '镜像'), ('锚点在动', '锚点在动')])
    command.undo()
    assert state() == before


def test_tracks_are_few_and_keep_the_order():
    layers = [lottie_import.Layer('null', '', *span) for span in ((0, 10), (10, 20), (5, 15), (20, 30), (0, 30))]
    assert lottie_import.lanes(layers) == [0, 0, 1, 0, 2]


# ---------------------------------------------------------------- out, and back

SQUARE = [[20, 20, 20, 20, 20, 20], [60, 20, 60, 20, 60, 20], [60, 60, 50, 70, 60, 60], [20, 60, 20, 60, 20, 60]]
MOVED = [[value + 30 if index % 2 == 0 else value for index, value in enumerate(row)] for row in SQUARE]
ITEMS = [
    dict(name='洞', paths=[dict(type='rect', cx=60, cy=60, w=80, h=60, r=8), dict(type='ellipse', cx=60, cy=60, rx=20, ry=12, reverse=True)],
         fill=dict(on=True, color='#e8503c', opacity=.8), stroke=dict(on=True, color='#ffffff', width=2, glow=9, join='round', cap='round'),
         keys={'stroke.width': [[0, 2, 'ease-in-out'], [1500, 8, 'hold'], [2000, 3, 'linear']],
               'fill.opacity': [[0, .2, 'ease-out'], [900, 1., 'linear']]}),
    dict(name='隐藏的', visible=False, paths=[dict(type='star', cx=20, cy=20, points=5, outer=18, inner=8, outer_round=.4, inner_round=.2, rotation=12)]),
    dict(name='星', paths=[dict(type='star', cx=180, cy=40, points=7, outer=30, inner=14, outer_round=.5, inner_round=.3, rotation=20),
                          dict(type='star', cx=180, cy=100, points=5, outer=24, inner=0, outer_round=.2, inner_round=0, rotation=0, polygon=True, reverse=True)],
         fill=dict(on=False, color='#123456', rule='evenodd'), trim=dict(start=.1, end=.9, offset=0., mode='individual'),
         stroke=dict(on=True, color='#40c0f0', width=4, dash=[9, 5], cap='butt', join='miter', miter=6),
         keys={'trim.offset': [[200, 0., 'linear'], [2800, 1.5, 'linear']], 'stroke.dash_offset': [[0, 0, 'linear'], [3000, 28, 'linear']]}),
    dict(name='变形', fill=dict(on=True, color='#50c070'), paths=[dict(type='path', closed=True, pts=SQUARE, keys=[
        [300, dict(closed=True, pts=SQUARE), 'bezier:0.3,0.1,0.2,0.9'], [1700, dict(closed=True, pts=MOVED), 'ease-in-out'],
        [2600, dict(closed=True, pts=SQUARE), 'linear']])]),
    dict(name='反向', paths=[dict(type='path', closed=False, reverse=True, pts=[[20, 110, 20, 110, 60, 80], [110, 110, 80, 130, 110, 110]])],
         fill=dict(on=False), stroke=dict(on=True, width=5, color='#f0d040', cap='square'), keys={'trim.end': [[0, 0., 'ease-in'], [2000, 1., 'linear']]}),
]


def document(*items, size=(240, 135)):
    return {cs.KEY: cs.clean(dict(kind='shape', doc=dict(version=1, size=list(size), items=list(items))))}


@pytest.fixture
def everything(media):
    """A project with all a Lottie file carries both ways: (project, {name: clip}) bottom first."""
    from twobyteasr.projects.studio_project import VideoClip, VideoTransform
    from twobyteasr.timeline.media_generators import GeneratorSpec
    from twobyteasr.timeline.studio_media_pool import create_video_track
    made, clips = lab.project(), {}

    def add(name, kind, size, effects, start=1000, end=4000, source_in=0, rate=1., color='#000000', **transform):
        spec = GeneratorSpec(kind, color, width=size[0], height=size[1], duration_ms=9000, shape='path' if kind == 'shape' else '')
        asset = spec.asset(media)
        asset.display_name = name
        made.media_pool.append(asset)
        clips[name] = VideoClip(f'c{len(clips)}', asset.asset_id, source_in, source_in + int((end - start) * rate), start, end, rate,
                                audio_enabled=False, transform=VideoTransform(**transform), effects=effects)
        create_video_track(made).clips.append(clips[name])
    add('底', 'matte', (480, 270), dict(crop=dict(left=5, top=10)), color='#203040')
    add('形状', 'shape', (240, 135), dict(document(*ITEMS), blendMode='screen', video_keyframes=dict(
        position_x=[[500, .3, 'bezier:0.42,0,0.58,1'], [2000, .6, 'linear']], opacity=[[0, 0., 'ease-in-out'], [600, .9, 'linear']])),
        source_in=200, anchor_x=.25, anchor_y=.6, rotation=8, scale_x=.8, scale_y=.9)
    add('父', 'adjustment', lab.SIZE, dict(fxLayer='adjustment', affectBelow=False, video_keyframes=dict(
        rotation=[[0, 0, 'linear'], [3000, 120, 'linear']], position_x=[[0, .5, 'ease-in'], [3000, .7, 'linear']],
        position_y=[[0, .5, 'linear'], [1500, .4, 'linear']])))
    rest = dict(transform=dict(position_x=.45, position_y=.55, scale_x=1., scale_y=1., rotation=30., anchor_x=.5, anchor_y=.5, fit_mode='contain'))
    add('孩子', 'shape', (120, 120), dict(
        document(dict(name='块', paths=[dict(type='rect', cx=60, cy=60, w=80, h=80, r=0)], fill=dict(on=True, color='#a060e0')), size=(120, 120)),
        parentRef=dict(kind='clip', clip_id=clips['父'].id, rest=rest), crop=dict(left=10, right=20, top=10, bottom=0, shape='ellipse'),
        video_keyframes=dict(scale_x=[[0, .3, 'ease-out'], [2000, .5, 'linear']])), end=3500, rate=2., scale_x=.3, scale_y=.4, position_x=.7)
    add('小块', 'matte', (200, 100), dict(crop=dict(shape='pen', invert=True, path=[
        [.2, .2, .2, .2, .2, .2], [.8, .2, .8, .2, .9, .4], [.5, .9, .5, .9, .5, .9]])), start=1500, color='#f08020', scale_x=.4, scale_y=.4,
        position_y=.8)
    return made, clips


@pytest.mark.parametrize('name', [*DRAWN, *EFFECTS])
def test_a_sample_goes_out_and_comes_back_the_same(name, media):
    made, _plan, clips = lab.imported(lab.SAMPLES / f'{name}.json', media)
    for suffix in ('.json', '.lottie'):
        again, out, plan, back = lab.returned(made, clips, media, suffix=suffix)
        assert lottie_export.normalised(again, back) == lottie_export.normalised(made, clips)
        assert [note.plain() for note in (*out.notes, *plan.notes) if '描边的粗细' not in note.text] == []
    needs_effects() if name in EFFECTS else needs('render_shapes')
    assert np.abs(lab.drawn(again, 700) - lab.drawn(made, 700)).max() <= 2


def items_of(shapes, ks=None):
    """The document items of one shape layer, and what was said."""
    data = dict(v='5.7.0', fr=30, ip=0, op=60, w=400, h=300, layers=[dict(
        ty=4, nm='L', ind=1, ip=0, op=60, st=0, ks=ks or {}, shapes=shapes, x2byteasr=dict(size=[400, 300]))])
    plan = lottie_import.convert(lottie_import.read(json.dumps(data).encode()), (400, 300))
    return plan.layers[0].content['doc']['items'], said(plan)


def test_path_effects_come_in_where_their_groups_put_them():
    box, red = dict(ty='rc', p=still([0, 0]), s=still([40, 40]), r=still(0)), dict(ty='fl', c=still([1, 0, 0, 1]), o=still(50))
    pose = dict(ty='tr', p=still([100, 50]), s=still([-200, 200]), r=still(0), a=still([0, 0]), o=still(100))
    repeat = dict(ty='rp', c=still(3), o=still(1), m=1, tr=dict(p=still([10, 5]), a=still([4, 0]), s=still([50, 50]), r=still(30), so=still(80), eo=still(20)))
    # Around the painted shape: every copy has its own opacity. The group mirrors and doubles.
    (item,), notes = items_of([dict(ty='gr', it=[dict(ty='gr', it=[box, red]), repeat, pose])])
    op, = item['ops']
    assert (op['x'], op['y'], op['anchor_x'], op['anchor_y'], op['rotation'], op['scale_x'], op['copies'], op['offset']) == (-20, 10, 92, 50, -30, .5, 3, 1)
    assert (op['start_opacity'], op['end_opacity'], op['above'], op['origin'], notes) == (.8, .2, True, [0, 0], [])
    # Between the path and its colour: one path, painted once.
    (item,), _notes = items_of([box, repeat, red])
    assert [op['type'] for op in item['ops']] == ['repeater', 'merge'] and item['ops'][0]['end_opacity'] == 1 and item['ops'][1]['mode'] == 'merge'
    (item,), _notes = items_of([box, repeat, dict(red, o=still(100))])
    assert [op['type'] for op in item['ops']] == ['repeater']
    # In order from the path on; a trim always comes last here, which is said where it matters.
    trim = dict(ty='tm', s=still(0), e=still(50), o=still(0))
    (item,), notes = items_of([dict(ty='gr', it=[box, dict(ty='rd', r=still(6)), trim, dict(ty='pb', a=still(40)), red, pose])])
    assert [(op['type'], op.get('radius', op.get('amount'))) for op in item['ops']] == [('round', 12), ('pucker', .4)] and item['trim']['end'] == .5
    assert any('原来在修剪之后' in text for text in notes)
    (item,), notes = items_of([dict(ty='gr', it=[box, trim, red]), repeat])
    assert [op['type'] for op in item['ops']] == ['repeater'] and not any('修剪' in text for text in notes)
    (first, second), notes = items_of([dict(ty='gr', it=[box, dict(ty='rd', r=still(6))]), box, dict(red, o=still(100))])
    assert sorted(len(item.get('ops') or ()) for item in (first, second)) == [0, 1]
    assert any('拆成了' in text for text in notes)


def test_gradients_come_in_with_their_line():
    box = dict(ty='rc', p=still([0, 0]), s=still([40, 40]), r=still(0))

    def ramp(**more):
        return dict(dict(ty='gf', t=1, s=still([0, 0]), e=still([30, 40]), o=still(100), g=dict(p=2, k=still([0, 1, 0, 0, 1, 0, 0, 1]))), **more)
    (item,), notes = items_of([box, ramp()])
    gradient = item['fill']['gradient']
    assert gradient['stops'] == [[0, '#ff0000', 1], [1, '#0000ff', 1]] and gradient['angle'] == pytest.approx(143.1301, abs=1e-3) and not notes
    x, y, width, height = gradient['box']
    assert (x + width / 2, y + height / 2) == pytest.approx((15, 20), abs=1e-4)
    turn = np.radians(gradient['angle'])
    assert abs(width * np.sin(turn)) + abs(height * np.cos(turn)) == pytest.approx(50, abs=1e-3)
    # Opacities have places of their own; a place written twice is a hard edge.
    (item,), _notes = items_of([box, ramp(g=dict(p=3, k=still([0, 0, 0, 0, .5, 1, 0, 0, .5, 0, 1, 0, 0, 1, .25, 0])))])
    assert item['fill']['gradient']['stops'] == [[0, '#000000', 1], [.25, '#800000', 0], [.5, '#ff0000', 0], [.5, '#00ff00', 0]]
    (item,), notes = items_of([box, ramp(t=2, h=still(50))])
    assert item['fill']['gradient']['box'] == [-50, -50, 100, 100] and any('亮点' in text for text in notes)
    _items, notes = items_of([box, ramp(s=dict(a=1, k=[dict(t=0, s=[0, 0], h=1), dict(t=9, s=[9, 9])]))])
    assert any('渐变的动画' in text for text in notes)


def test_everything_that_fits_comes_back_the_same(everything, media):
    made, clips = everything
    ids = [clip.id for clip in clips.values()]
    again, out, plan, back = lab.returned(made, ids, media)
    assert [note.plain() for note in (*out.notes, *plan.notes)] == []
    ours, theirs = lottie_export.normalised(made, ids), lottie_export.normalised(again, back)
    assert len(ours) == len(theirs) == 4
    for before, after in zip(ours, theirs):
        assert after == before
    needs('render_shapes')
    for ms in (0, 400, 1000, 1700, 2300, 2900):
        difference = np.abs(lab.drawn(again, ms) - lab.drawn(made, 1000 + ms))
        assert difference.mean() < .02 and difference.max() <= 24, (ms, difference.mean(), difference.max())


def test_lanes_with_different_keys_move_the_same():
    """Scale X and Y keyed at other times: Lottie wants one set of keys, the course must not change."""
    x = [[0, 10., 'bezier:0.3,0,0.2,1.4'], [1000, 90., 'ease-in-out'], [2000, 20., 'linear']]
    y = [[400, 5., 'ease-in'], [1300, 50., 'hold'], [1700, 80., 'linear']]
    rows = lottie_export._together([lottie_export._halves(x), lottie_export._halves(y)])
    prop = lottie_import.Prop(rows[0][1], [lottie_import.Key(ms, value, tuple(
        curve if isinstance(curve, str) else easing.bezier(*curve) for curve in curves)) for ms, value, curves in rows])
    for ms in range(0, 2100, 7):
        assert prop.at(ms)[0] == pytest.approx(cs.sample_number(x, ms, 0), abs=.05), ms
        assert prop.at(ms)[1] == pytest.approx(cs.sample_number(y, ms, 0), abs=.05), ms


def test_what_cannot_go_out_is_named(everything):
    made, clips = everything
    clips['形状'].effects.update(fxStack=[dict(id='blur')], blendMode='vividLight',
                               video_keyframe_modifiers=dict(position=dict(kind='wiggle', amplitude=.05, frequency=2.)))
    out = lottie_export.export(made, [clips['形状'].id], 30)
    texts = ' '.join(note.plain() for note in out.notes)
    assert '这些没有导出：效果' in texts and '混合模式' in texts and '每帧取点' in texts
    with pytest.raises(LottieError, match='只支持形状'):
        lottie_export.export(made, [clips['父'].id], 30)


def test_a_parent_left_out_still_carries(everything, media):
    made, clips = everything
    again, out, _plan, back = lab.returned(made, [clips['孩子'].id], media)
    assert sorted(layer['ty'] for layer in out.data['layers']) == [3, 3, 4]
    assert lottie_export.normalised(again, back) == lottie_export.normalised(made, [clips['孩子'].id])


# ---------------------------------------------------------------- text layers

def test_a_title_comes_in_and_goes_back(media):
    made, plan, clips = lab.imported(lab.SAMPLES / 'text.json', media)
    title = plan.layers[-1]
    doc = title.content['doc']
    assert (title.kind, doc['text'], doc['para']['align'], doc['style']['size'], doc['style']['font']['family']) == (
        'text', '兔白 motion', 'center', 48, 'Source Han Sans SC')
    animator, = doc['animators']
    assert doc['paint']['strokes'][0]['width'] == 4 and animator['keys']['start'] == [[0, 0, 'linear'], [1000, 100, 'linear']]
    assert animator['props']['y'] == 30 and animator['props']['opacity'] == 0
    again, _out, _plan, back = lab.returned(made, clips, media)
    assert lottie_export.normalised(again, back) == lottie_export.normalised(made, clips)


# ---------------------------------------------------------------- another player

def far_off(ours, theirs, allowed=48):
    """Pixels that are not between the darkest and brightest of the other picture's 3 × 3 around them: edges a
    fraction of a pixel apart are not counted, a shape in another place is."""
    padded = np.pad(theirs, ((1, 1), (1, 1), (0, 0)), 'edge')
    around = np.stack([padded[y:y + ours.shape[0], x:x + ours.shape[1]] for y in range(3) for x in range(3)])
    return int(((ours > around.max(0) + allowed) | (ours < around.min(0) - allowed)).any(-1).sum())


@pytest.mark.parametrize('name', [*DRAWN, 'everything'])
def test_thorvg_shows_the_same(name, media, request):
    tvg = lab.thorvg()
    if tvg is None:
        pytest.skip('no ThorVG here (TWOBYTEASR_THORVG, see tests/lottie_lab.py)')
    needs('render_shapes')
    path, start, frames = lab.SAMPLES / f'{name}.json', 0, FRAMES
    if name == 'everything':
        made, clips = request.getfixturevalue('everything')
        # ThorVG rounds a star's points by a constant of its own, so dashes drift apart there (ours is lottie-web's).
        # Later than frame 70 an individual trim wraps a path's first point: ThorVG joins the two pieces there.
        for source in clips['形状'].effects[cs.KEY]['doc']['items'][2]['paths']:
            source.update(outer_round=0., inner_round=0.)
        out = lottie_export.export(made, [clip.id for clip in clips.values()], 30)
        path, start, frames = lottie_export.save(out, media / 'everything.json'), 1000, (1, 12, 31, 52, 70)
    else:
        made, _plan, _clips = lab.imported(path, media)
    for frame, theirs in zip(frames, lab.played(tvg, path, frames)):
        ours = lab.drawn(made, start + round(frame * 1000 / 30, 3))
        found = far_off(ours, theirs), float(np.abs(ours - theirs).mean())
        assert found[0] <= 30 and found[1] < 1.2, (frame, *found)


@pytest.mark.parametrize('name', EFFECTS)
def test_thorvg_draws_the_same_effects(name, media):
    """Without what ThorVG 1.1 does its own way: no twist and no boolean paths there, a repeater's first copy is
    already faded, translucent copies cover each other, and it rounds corners before a group leans."""
    tvg = lab.thorvg()
    if tvg is None:
        pytest.skip('no ThorVG here (TWOBYTEASR_THORVG, see tests/lottie_lab.py)')
    needs_effects()
    data = json.loads((lab.SAMPLES / f'{name}.json').read_text(encoding='utf-8'))
    data['layers'] = [layer for layer in data['layers'] if layer['nm'] not in ('扭转', '挖掉', '先修剪再重复')]
    for layer in data['layers']:
        for part in layer.get('shapes', []):
            for element in [part, *part.get('it', [])]:
                if element['ty'] == 'rp':
                    element['tr']['eo'] = still(100)
                    if element['c']['a']:
                        element['c'] = still(8)                 # part of a copy: drawn faintly here, whole there
                elif element['ty'] == 'fl':
                    element['o'] = still(100)
                elif element['ty'] == 'tr' and element.get('sk'):
                    element.update(sk=still(0), s=still([120, 120]))
    path = media / f'thor-{name}.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    made, _plan, _clips = lab.imported(path, media)
    for frame, theirs in zip(FRAMES, lab.played(tvg, path, FRAMES)):
        ours = lab.drawn(made, round(frame * 1000 / 30, 3))
        assert np.abs(ours - theirs).mean() < .6 and far_off(ours, theirs) < 25, (frame, np.abs(ours - theirs).mean(), far_off(ours, theirs))


def test_thorvg_puts_a_title_in_the_same_place(media):
    tvg = lab.thorvg()
    if tvg is None:
        pytest.skip('no ThorVG here (TWOBYTEASR_THORVG, see tests/lottie_lab.py)')
    needs('render_text')
    needs('layout_text')
    from twobyteasr.studio.lottie_actions import measure
    ours_font = Path(__file__).resolve().parents[1] / 'assets/fonts/JetBrainsMono-Regular.ttf'
    font = Path(shutil.copy2(ours_font, media / 'F0.ttf'))
    for justify, words in ((0, 'First line' + chr(13) + 'and two'), (1, 'Right 12'), (2, 'Middle')):
        data = json.loads((lab.SAMPLES / 'text.json').read_text(encoding='utf-8'))
        data['fonts']['list'] = [dict(fName='F0', fFamily='JetBrains Mono', fStyle='Regular', ascent=75)]
        title = data['layers'][0]['t']
        title['a'] = []
        title['d']['k'][0]['s'] = dict(s=36, f='F0', t=words, j=justify, tr=0, lh=50, ls=0, fc=[1, 1, 1])
        path = media / f'title-{justify}.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        made, _plan, _clips = lab.imported(path, media, measure=measure)
        theirs, = lab.played(tvg, path, [15], font=font)
        ours = lab.drawn(made, 500)
        assert np.abs(ours - 32).max() > 200 and far_off(ours, theirs, 64) < 12, (words, far_off(ours, theirs, 64))


# ---------------------------------------------------------------- in the studio

def test_the_studio_imports_drops_undoes_and_exports(tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMenu
    from tests.studio_layers import studio
    from tests.test_w2e_object_mask_and_tracking import await_gui
    from twobyteasr.studio import lottie_actions
    with studio(tmp_path, monkeypatch) as page:
        def drawn():
            return [clip for track in page.project.video_tracks[1:] for clip in track.clips]

        def answers():
            return [dialog for dialog in page.findChildren(QDialog, 'lottieAnswer') if dialog.isVisible()]
        menu = QMenu()
        assert lottie_actions.add_import_action(menu, page).isEnabled()
        monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *_args: ([str(lab.SAMPLES / 'unsupported.json')], ''))
        page.timeline.set_playhead(300) if hasattr(page.timeline, 'set_playhead') else None
        here = int(page.timeline.playhead_ms)
        menu.actions()[0].trigger()
        await_gui(lambda: len(drawn()) == 3, lambda: page.save_state.text())
        assert {clip.timeline_in_ms for clip in drawn()} == {here}
        dialog, = answers()
        words = dialog.findChild(QLabel, 'lottieAnswerNotes').text()
        assert '没带进来' in words and '摄像机没有带进来' in words and '换了做法' in words
        dialog.accept()
        page.undo_stack.undo()
        assert not drawn()

        # Held over the pool and taken away again: the status line is as it was.
        from PySide6.QtGui import QDragLeaveEvent
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(lab.SAMPLES / 'shapes.json'))])
        before, copy = page.save_state.text(), Qt.DropAction.CopyAction
        QApplication.sendEvent(page, QDragEnterEvent(QPointF(5, 5).toPoint(), copy, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        assert '松手导入' in page.save_state.text()
        QApplication.sendEvent(page, QDragLeaveEvent())
        assert page.save_state.text() == before and not drawn()

        # Dropped on the timeline: from where it was let go, without a message when all of it came in.
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(lab.SAMPLES / 'shapes.json'))])
        point = QPointF(page.timeline._time_to_x(400), 60)
        actions, buttons, plain = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        enter = QDragEnterEvent(point.toPoint(), actions, mime, buttons, plain)
        QApplication.sendEvent(page.timeline, enter)
        assert enter.isAccepted()
        QApplication.sendEvent(page.timeline, QDropEvent(point, actions, mime, buttons, plain, QEvent.Type.Drop))
        await_gui(lambda: len(drawn()) == 3, lambda: page.save_state.text())
        assert all(abs(clip.timeline_in_ms - 400) < 60 for clip in drawn()) and not answers()

        menu = QMenu()
        clip = drawn()[0]
        assert lottie_actions.add_export_action(page, menu, page.project.video_tracks[0].clips[0].id) is None
        action = lottie_actions.add_export_action(page, menu, clip.id, ({item.id for item in drawn()}, set()))
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_args: (str(tmp_path / 'out'), lottie_actions.SAVE_FILTERS['.lottie']))
        action.trigger()
        assert len(lottie_import.load(tmp_path / 'out.lottie').data['layers']) == 3

        broken = tmp_path / 'broken.json'
        broken.write_text('{}', encoding='utf-8')
        lottie_actions.import_files(page, [broken])
        await_gui(lambda: '不是 Lottie' in page.save_state.text(), lambda: page.save_state.text())
