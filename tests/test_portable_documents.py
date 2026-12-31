"""Use the product stores, nested sequence model and multi-film editor in a synthetic home."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from twobyteasr.exports.output_collection import Collection
from twobyteasr.playback import code_store, paint_store
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, load_project
from twobyteasr.projects.portable_project import OUTPUTS, KEY
from twobyteasr.puppet import store as puppet
from twobyteasr.puppet.clip_binding import bound
from twobyteasr.puppet.document import new_document
from twobyteasr.studio.media_dependencies import deliver
from twobyteasr.studio.unified_open import editable_copy
from twobyteasr.timeline import content_paint, code_clips, nested_sequences
from twobyteasr.timeline import studio_media_pool as pool
from .test_nested_instances import make_nest
from .test_paint_store import stroke


def sample(folder):
    folder.mkdir()
    video = folder/'现场.mp4'
    video.write_bytes(b'synthetic picture')
    p = SubtitleProject(StudioMedia(str(video), duration_ms=2600, width=320, height=180),
                        cues=[StudioCue('cue', 0, 800, '原话')])
    p.validate()
    original = folder/'现场.2byteproj'
    return p, original


def write(project, original):
    payload = project.to_dict()
    original.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf8')
    return payload


def archive(box, original, data, mode='full'):
    box.mkdir()
    return deliver(data, original, box, lambda: False, mode=mode)


def test_paint_puppets_code_and_multifilm_own_their_bytes(tmp_path, monkeypatch):
    first = tmp_path/'用户甲'
    p, path = sample(first)
    library = tmp_path/'素材库甲'
    monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda base=None: library)
    paint_store.forget()
    texture = puppet.put_texture(b'\x89PNG\r\n\x1a\nsynthetic pixels')
    puppet_id = puppet.put_document(new_document(puppet_id='doll', name='木偶',
                                                width=64, height=64, texture_sha=texture))
    p.video_tracks[0].clips[0].effects['puppet'] = bound({}, puppet_id='doll', doc_sha=puppet_id)
    strokes = [stroke(i) for i in range(19)]
    layer = paint_store.set_strokes(content_paint.new_layer(64, 64), 'd1', strokes)
    drawing = layer['doc']['drawings'][0]['strokes']
    lane = pool.create_video_track(p, synchronize=False)
    clip = pool.add_video_clip(p, lane.id, p.media_pool[0].asset_id, timeline_in_ms=50, source_in_ms=0,
                               source_out_ms=900, audio_enabled=False)
    clip.effects['contentLayer'] = layer
    card = '<style>@font-face{font-family:x;src:url(https://tubai.invalid/JetBrainsMono-Regular.ttf)}</style><b>合成文字</b>'
    source = code_store.keep_source(card)
    digest = hashlib.sha256(b'no-browser').hexdigest()
    film = code_store.library()/(digest+'.mkv')
    film.write_bytes(b'only-for-storage')
    made = dict(digest=digest, width=320, height=180, fps='25', duration_ms=500, browser='test')
    record = code_clips.record_for('文字', source, {}, [], made)
    code_clips.place(p, record, film, start_ms=300)
    p.validate()
    payload = write(p, path)
    (first/'secret.txt').write_text('do not carry')
    (first/'puppets').mkdir()
    (first/'puppets/private.png').write_bytes(b'not referenced')
    side = path.with_name(path.name+OUTPUTS)
    book = Collection(p, side)
    a = book.add('横版')
    book.edit(gain=-4, more=[[800, 1400]])
    b = book.add('竖版', duplicate=True)
    book.edit(width=180, height=320)
    book.correct('cue', '勘误')
    config = [book.settings(k) for k in book.ids]
    body = json.loads(side.read_bytes())
    body['films'][a].update(status='done', output=str(first/'old.mp4'), target='D:/Users/old.mov', job_id='secretjob')
    side.write_text(json.dumps(body, ensure_ascii=False), encoding='utf8')
    before = [f.read_bytes() for f in (side, path)]
    target = archive(tmp_path/'handoff', path, payload)
    assert [f.read_bytes() for f in (side, path)] == before
    assert not list(target.parent.rglob('private.png')) and not list(target.parent.rglob('secret.txt'))
    assert len(list((target.parent/'paints').glob('*.2bpaint'))) == 2
    assert (target.parent/'puppets/textures'/(texture+'.png')).read_bytes().startswith(b'\x89PNG')
    assert (target.parent/'codeclips'/(source+'.html')).read_text('utf8') == card
    assert '代码字体' in (target.parent/'交付清单.json').read_text('utf8')
    assert (target.parent/'codeclips'/film.name).read_bytes() == film.read_bytes()
    assert not list(target.parent.glob('*.mkv')), 'do not duplicate rendered code'
    # Both the original folder and the originating library disappear.
    first.rename(tmp_path/'旧盘下线')
    paint_store.forget()
    library.rename(tmp_path/'旧素材库下线')
    library = tmp_path/'用户乙'/'全新库'
    moved = tmp_path/'用户乙'/'接收'
    moved.parent.mkdir()
    target.parent.rename(moved)
    for new in [moved/target.name, editable_copy(moved/target.name)]:
        doc = load_project(new)
        assert len(paint_store.get_strokes(drawing)) == 19
        assert puppet.get_document(puppet_id)['name'] == '木偶'
        assert code_store.read_source(source) == card
        assert all(Path(a.canonical_source).is_relative_to(new.parent) for a in doc.media_pool)
        new_side = new.with_name(new.name+OUTPUTS)
        assert b'secretjob' not in new_side.read_bytes() and b'Users/old' not in new_side.read_bytes()
        films = Collection(doc, new_side)
        assert list(films.ids) == [a, b] and films.active == b
        assert [films.settings(k) for k in films.ids] == config
        assert all(films.receipt(k)['status'] == 'draft' and not films.receipt(k)['output'] for k in films.ids)
        films.undo()
        assert films.settings(b) != config[1]
        films.redo()
        assert films.settings(b) == config[1]
    paint_store.forget()


def test_wrong_source_film_settings_and_damaged_paint_are_not_published(tmp_path, monkeypatch):
    p, path = sample(tmp_path/'A')
    side = path.with_name(path.name+OUTPUTS)
    old = deepcopy(p)
    old.cues[0].text = '另一版'
    Collection(old, side).add('不可冒用')
    data = write(p, path)
    with pytest.raises(ValueError, match='多成片'):
        archive(tmp_path/'wrong', path, data)
    side.rename(side.with_suffix('.saved'))
    folder = path.parent/'paints'
    folder.mkdir()
    key = '0'*64
    (folder/(key+'.2bpaint')).write_bytes(b'damaged')
    clip = data['video_tracks'][0]['clips'][0]
    clip['effects']['contentLayer'] = content_paint.with_strokes(content_paint.new_layer(640, 360),
                                                               'd1', key, [stroke(3)])
    with pytest.raises(ValueError, match='画笔'):
        archive(tmp_path/'damage', path, data)
    assert not list((tmp_path/'damage').iterdir())
    report = archive(tmp_path/'list', path, data, 'report')
    assert '画笔' in report.read_text('utf8')


def test_used_closure_does_not_flatten_nest_or_retain_provenance(tmp_path):
    folder = tmp_path/'old'
    folder.mkdir()
    p, sid = make_nest(folder)
    extra = folder/'unused.wav'
    extra.write_bytes(b'unused')
    unused = pool.add_media_asset(p, extra, duration_ms=4000, materialize_audio=False)
    assert not any(c.asset_id == unused.asset_id for t in p.audio_tracks+p.video_tracks for c in t.clips)
    p.validate()
    path = folder/'片.2byteproj'
    data = write(p, path)
    nested = data['studio_state']['nestedSequences'][sid]
    nested['projectReference'] = {'kind': 'sequence', 'project': str(folder/'another.2byteproj')}
    nested['video_tracks'][0]['clips'][0]['effects'].update(
        object_masks=[{'id': 'm', 'keys': [{'at_ms': 50, 'x': .2}, {'at_ms': 600, 'x': .5}]}])
    combo = {'mode': 'image', 'image': str(folder/'background.png')}
    Path(combo['image']).write_bytes(b'canvas')
    data['studio_state']['canvas_background'] = combo
    lut = folder/'grade.cube'
    lut.write_bytes(b'LUT_3D_SIZE 2')
    nested['video_tracks'][0]['clips'][0]['effects']['colorGradeV1'] = {'lut': {'path': str(lut)}}
    expected = {row['asset_id'] for row in data['media_pool'] if row['canonical_source'] != str(extra)}
    target = archive(tmp_path/'used', path, data, 'used')
    lean = archive(tmp_path/'lean', path, data, 'lean')
    folder.rename(tmp_path/'offline')
    got = load_project(target)
    assert {a.asset_id for a in got.media_pool} == expected
    record = nested_sequences.record_of(got, sid)
    assert 'projectReference' not in record
    assert len(nested_sequences.subproject(got, sid).video_tracks) == 2
    assert Path(record['render']['path']).is_file()
    assert Path(got.studio_state['canvas_background']['image']).read_bytes() == b'canvas'
    fx = record['video_tracks'][0]['clips'][0]['effects']
    assert Path(fx['colorGradeV1']['lut']['path']).read_bytes() == lut_bytes()
    assert len(fx['object_masks'][0]['keys']) == 2
    info = json.loads((target.parent/'交付清单.json').read_bytes())
    assert {'跟踪轨迹', '嵌套序列', '蒙版', '调色 LUT'} <= {r['kind'] for r in info['entries']}
    lighter = load_project(lean)
    pending = next(a for a in lighter.media_pool if a.video_metadata.get('nestedSequence') == sid)
    assert pending.offline and not Path(pending.canonical_source).exists()
    assert Path(pending.canonical_source).parent == lean.parent
    assert all(Path(a.canonical_source).is_file() for a in lighter.media_pool if a is not pending)


def lut_bytes():
    return b'LUT_3D_SIZE 2'


def test_changed_marker_cannot_read_outside_package(tmp_path):
    p, path = sample(tmp_path/'A')
    data = write(p, path)
    project = archive(tmp_path/'share', path, data)
    body = json.loads(project.read_bytes())
    files = body['studio_state'][KEY]['files']
    files['../source.mp4'] = next(iter(files.values()))
    project.write_text(json.dumps(body), encoding='utf8')
    with pytest.raises(ValueError, match='非法'):
        load_project(project)
    with pytest.raises(ValueError, match='非法'):
        editable_copy(project)


@pytest.mark.parametrize('change', ['wrong-host', 'extra-time', 'retimed', 'missing-cue', 'opaque-parent'])
def test_pre_timeline_attachment_cannot_erase_timing_or_unknown_data(tmp_path, change):
    from .test_nested_instances import bound_caption
    project, sid = make_nest(tmp_path)
    lane, host = nested_sequences.host_clips(project, sid)[0]
    parents = bound_caption(project, host.id)
    expected = parents.ref_of(project, 'line')
    data = project.to_dict()
    path = tmp_path/'source.2byteproj'
    path.write_text(json.dumps(data), encoding='utf8')
    intact = path.read_bytes()
    if change == 'wrong-host':
        moved = load_project(archive(tmp_path/'with-parent', path, data))
        assert parents.ref_of(moved, 'line') == expected
    rows = data['studio_state']['caption_timeline']['instances']
    ref = rows['line']['parentRef']
    if change == 'wrong-host':
        ref['clip_id'] = 'absent-host'
    elif change == 'extra-time':
        rows['line']['words'] = [{'start_ms': 410, 'end_ms': 470, 'manual': True}]
    elif change == 'retimed':
        data['edit_sequence']['segments'][0]['timeline_out_ms'] -= 50
    elif change == 'missing-cue':
        rows['missing'] = rows.pop('line')
    else:
        ref['unknown'] = True
    broken = tmp_path/'unsafe.2byteproj'
    broken.write_text(json.dumps(data), encoding='utf8')
    with pytest.raises(ValueError):
        load_project(broken)
    assert path.read_bytes() == intact



def test_imported_subtitle_track_with_matched_companion_reopens_after_move(tmp_path):
    from twobyteasr.exports.srt_codec import SIDECAR_FORMAT, sidecar_path
    from twobyteasr.projects.subtitle_import import prepare_import, read_subtitles
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    p, path = sample(tmp_path/'recording')
    text = path.parent/'另一轨.srt'
    text.write_text('1\n00:00:00,150 --> 00:00:00,890\n保留这行\n\n', encoding='utf8')
    sha = hashlib.sha256(text.read_bytes()).hexdigest()
    record = dict(format=SIDECAR_FORMAT, version=1, sha256=sha, export_id='checked-subtitles',
                  rows=[dict(number=1, start_ms=150, end_ms=890, speaker='甲', language='zh',
                             track_id='A', cue_id='old', role='independent')])
    side = sidecar_path(text)
    side.write_text(json.dumps(record, ensure_ascii=False), encoding='utf8')
    plan = prepare_import(p, [text])
    assert plan.cues and not plan.failures and next(iter(plan.instances.values()))['export_id'] == 'checked-subtitles'
    ImportSubtitlesCommand(p, plan).redo()
    data = write(p, path)
    other = path.parent/'private.json'
    other.write_bytes(b'not part of the project')
    main = archive(tmp_path/'exported', path, data, 'used')
    assert not list(main.parent.rglob('private.json'))
    assert len(list((main.parent/'subtitles').iterdir())) == 2
    side.write_text(json.dumps(dict(record, export_id='other-version')))
    with pytest.raises(ValueError, match='字幕旁档'):
        archive(tmp_path/'replaced', path, data)
    path.parent.rename(tmp_path/'sender-offline')
    new = tmp_path/'recipient'
    main.parent.rename(new)
    moved = load_project(new/main.name)
    entry, = moved.generation_metadata['subtitle_imports']['instances'].values()
    source = Path(entry['path'])
    assert source.is_relative_to(new) and hashlib.sha256(source.read_bytes()).hexdigest() == sha
    assert read_subtitles(source).export_id == 'checked-subtitles'
    imported = [(row.id, row.start_ms, row.end_ms, row.text) for row in plan.cues]
    assert [(a, b, v) for _, a, b, v in imported] == [(150, 890, '保留这行\n')]
    assert [(c.id, c.start_ms, c.end_ms, c.text) for c in moved.cues if c.id in plan.cue_sources] == imported
    assert moved.generation_metadata['subtitle_imports']['cues'] == data['generation_metadata']['subtitle_imports']['cues']


def test_lean_copy_after_local_redraw_never_points_back_at_previous_users_cache(tmp_path):
    folder = tmp_path/'sender'
    folder.mkdir()
    p, sid = make_nest(folder)
    raw = write(p, folder/'test.2byteproj')
    source = archive(tmp_path/'lean', folder/'test.2byteproj', raw, 'lean')
    first = load_project(source).to_dict()
    after = 'Y:/Users/FormerOwner/AppData/Local/Cache/new.mkv'
    host = next(a for a in first['media_pool'] if a['video_metadata'].get('nestedSequence') == sid)
    host.update(canonical_source=after, offline=False)
    first['studio_state']['nestedSequences'][sid]['render']['path'] = after
    source.write_text(json.dumps(first), encoding='utf8')
    new = tmp_path/'received'
    source.parent.rename(new)
    got = load_project(new/source.name)
    asset = next(a for a in got.media_pool if a.video_metadata.get('nestedSequence') == sid)
    assert asset.offline and Path(asset.canonical_source).parent == new
    assert nested_sequences.record_of(got, sid)['render']['path'] == asset.canonical_source
