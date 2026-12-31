"""Portable hand-off – the persisted copy, not only the plan, is the contract."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
from twobyteasr.studio import media_dependencies as hub
from twobyteasr.timeline.studio_media_pool import add_media_asset


def fixture(root):
    origin = root/'原始用户甲'
    origin.mkdir()
    path = origin/'原件.2byteproj'
    source = origin/'A'/'同名🎬.mp4'
    source.parent.mkdir()
    source.write_bytes(b'first'*250000)
    p = SubtitleProject(StudioMedia(str(source), duration_ms=4000),
                        cues=[StudioCue('c', 100, 1200, '字幕里 E:/画面/abc.png 是文字')])
    p.validate()
    for sub, raw in [('B', b'other'), ('C', source.read_bytes())]:
        f = origin/sub/source.name
        f.parent.mkdir()
        f.write_bytes(raw)
        add_media_asset(p, f, duration_ms=4000)
    data = p.to_dict()
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
    return data, path, source


def copy(root, data, path, mode='full', **kwargs):
    root.mkdir()
    return hub.deliver(data, path, root, lambda: False, mode=mode, **kwargs)


def manifest(root):
    return json.loads((root/'交付清单.json').read_bytes())


def test_move_dedup_preserves_ids_text_and_ownership(tmp_path):
    data, original, source = fixture(tmp_path)
    data['generation_metadata']['translation_records'] = {
        'version': 1, 'records': {'c': {'origin': 'manual', 'cleared': True, 'text': '', 'previous': [{'text': '旧文'}]}}}
    data['studio_state'].update(apiKey='SYNTH-PRIVATE', credentials={'cookie': 'SYNTH-PRIVATE'},
                                account={'token': 'SYNTH-PRIVATE'}, last_export_dir=str(original.parent))
    data['generation_metadata']['private_settings'] = {'service': 'SYNTH-PRIVATE'}
    data['original_outputs'] = {'srt': str(original.parent/'输出.srt')}
    data['report_path'] = str(original.parent/'report.json')
    before, body = original.read_bytes(), json.dumps(data)
    box = tmp_path/'box'
    dst = copy(box, data, original)
    assert json.dumps(data) == body and original.read_bytes() == before
    assert dst.name == '交付.2byteproj'
    for row in box.iterdir():
        if row.suffix in ('.json', '.2byteproj', '.txt'):
            value = row.read_text('utf8')
            assert 'SYNTH-PRIVATE' not in value and '原始用户甲' not in value
    info = manifest(box)
    assert info['project_sha256'] == hashlib.sha256(dst.read_bytes()).hexdigest()
    assert all(not Path(a['canonical_source']).is_absolute()
               for a in json.loads(dst.read_bytes())['media_pool'])
    new = tmp_path/'Users'/'乙  移动后'
    new.parent.mkdir()
    box.rename(new)
    original.parent.rename(tmp_path/'source-unavailable')
    result = load_project(new/dst.name)
    assert len(result.media_pool) == 3
    files = [Path(a.canonical_source) for a in result.media_pool]
    assert all(f.parent == new for f in files)
    assert files[0] == files[2] != files[1] and files[1].read_bytes() == b'other'
    assert result.media.path == str(files[0]) and result.project_id != data['project_id']
    assert [a.asset_id for a in result.media_pool] == [a['asset_id'] for a in data['media_pool']]
    assert result.cues[0].text == data['cues'][0]['text']
    assert result.generation_metadata['translation_records'] == data['generation_metadata']['translation_records']
    assert not result.report_path and not result.original_outputs


def test_four_scopes_relative_unicode_cache_and_external_files(tmp_path):
    data, original, source = fixture(tmp_path)
    state = data['studio_state']
    paths = {'bgm_path': '开头🎧.wav', 'mask_path': '蒙版.png', 'tracking_path': '路径.track',
             'subtitle_path': '额外.srt', 'playhead_image': '兔子.png', 'cache_path': '预览.dat'}
    for field, name in paths.items():
        state[field] = name
        (original.parent/name).write_bytes(field.encode())
    state['playhead_text'] = 'hello'
    state['track_image'] = 'builtin:bunny'
    data['media']['path'] = data['media_pool'][0]['canonical_source'] = str(source.relative_to(original.parent))
    for mode, count in [('full', 3), ('used', 1), ('lean', 3)]:
        root = tmp_path/mode
        got = load_project(copy(root, data, original, mode))
        assert len(got.media_pool) == count
        assert got.studio_state['track_image'] == 'builtin:bunny'
        for field in paths:
            if field == 'cache_path' and mode != 'full':
                assert not got.studio_state.get(field)
            else:
                path = Path(got.studio_state[field])
                assert path.parent == root and path.read_bytes() == field.encode()
        info = manifest(root)
        assert info['mode'] == mode
        assert {'unused', 'required', 'cache'} <= {row['category'] for row in info['entries']}
    (original.parent/paths['mask_path']).unlink()
    report = copy(tmp_path/'report', data, original, 'report')
    assert report.name == '交付清单.json'
    assert {p.name for p in report.parent.iterdir()} == {'交付清单.json', '缺失报告.txt'}
    assert '蒙版.png' in (report.parent/'缺失报告.txt').read_text('utf8')
    assert any(r['status'] == 'missing' for r in manifest(report.parent)['entries'])
    with pytest.raises(ValueError, match='蒙版'):
        copy(tmp_path/'blocked', data, original, 'lean')
    assert not list((tmp_path/'blocked').glob('*.2byteproj'))


def test_unused_offline_does_not_block_used(tmp_path):
    data, original, _ = fixture(tmp_path)
    Path(data['media_pool'][1]['canonical_source']).unlink()
    with pytest.raises(ValueError, match='离线'):
        copy(tmp_path/'failed', data, original)
    got = load_project(copy(tmp_path/'ok', data, original, 'used'))
    assert len(got.media_pool) == 1
    assert any(x['category'] == 'unused' and x['status'] == 'missing'
               for x in manifest(tmp_path/'ok')['entries'])


def test_fonts_default_deny_individual_opt_in(tmp_path):
    data, original, _ = fixture(tmp_path)
    a, b = original.parent/'A.ttf', original.parent/'B.otf'
    a.write_bytes(b'font-example')
    b.write_bytes(b'other-font')
    data['styles'][0].update(font_file=str(a), font_family='Example unavailable')
    data['studio_state']['font_path'] = str(b)
    first = copy(tmp_path/'first', data, original, families=set())
    assert not load_project(first).styles[0].font_file
    assert not list(first.parent.glob('*.ttf')) and not list(first.parent.glob('*.otf'))
    assert 'Example unavailable' in (first.parent/'缺失报告.txt').read_text('utf8')
    got = load_project(copy(tmp_path/'second', data, original, fonts=[a]))
    assert Path(got.styles[0].font_file).read_bytes() == a.read_bytes()
    assert not got.studio_state.get('font_path')
    assert not list((tmp_path/'second').glob('*.otf'))


def test_non_media_and_network_references_never_become_attachments(tmp_path):
    data, original, _ = fixture(tmp_path)
    blocked = original.parent/'settings.json'
    blocked.write_text('private')
    for i, path in enumerate((str(blocked), '//invalid.test/secret.mp4', 'https://invalid.test/movie.mp4',
                              str(blocked)+':stream.mp4')):
        data['studio_state']['bgm_path'] = path
        with pytest.raises(ValueError):
            copy(tmp_path/str(i), data, original)
        assert not list((tmp_path/str(i)).iterdir())
    assert blocked.read_text() == 'private'


def test_long_path_content_change_and_foreign_roots(tmp_path):
    data, original, _ = fixture(tmp_path)
    deep = original.parent/('长路'*51)/('素材'*52)
    deep.mkdir(parents=True)
    image = deep/'同一名称.png'
    image.write_bytes(b'image')
    data['studio_state']['image_path'] = str(image)
    box = tmp_path/'new'
    file = copy(box, data, original)
    project = load_project(file)
    assert Path(project.studio_state['image_path']).read_bytes() == b'image'
    main = Path(project.media.path)
    old = main.stat()
    main.write_bytes(b'x'*old.st_size)
    os.utime(main, ns=(old.st_atime_ns, old.st_mtime_ns))
    with pytest.raises(ValueError, match='校验|内容|替换'):
        load_project(file)
    with pytest.raises(ValueError):
        hub.deliver(data, original, box, lambda: False, resume=True)
    with pytest.raises(ValueError):
        copy(tmp_path/'cache', data, original, service=SimpleNamespace(roots=[tmp_path]))


def test_report_only_lists_related_indexed_cache_without_private_paths(tmp_path):
    data, original, main = fixture(tmp_path)
    source = str(main)
    entries = {'C:/Users/Private/foreign.wav': ('media', 'media_proxy', 'Y:/unrelated.mov'),
               'D:/Work/Private/proxy.mp4': ('media', 'media_proxy', source),
               'D:/Work/Private/wave.dat': ('media', 'waveform', source)}
    service = SimpleNamespace(roots=(), _registered=lambda read_only: (entries, {}))
    target = copy(tmp_path/'inventory', data, original, mode='report', service=service)
    report = manifest(target.parent)
    rows = [row for row in report['entries'] if row['status'] == 'indexed']
    assert len(rows) == 2 and {row['kind'] for row in rows} == {'缓存', '代理'}
    assert {row['owner'] for row in rows} == {data['media_pool'][0]['asset_id']}
    assert 'Private' not in target.read_text('utf8') and not report['files']
