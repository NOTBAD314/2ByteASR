"""W14 portable .2bytebundle validation, entirely in synthetic project folders."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import stat
import subprocess
import zipfile

import pytest

from twobyteasr.exports.output_collection import Collection
from twobyteasr.projects import portable_bundle as bundle
from twobyteasr.projects import portable_project as portable
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, load_project, save_project,
)
from twobyteasr.timeline.studio_media_pool import add_media_asset


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _source(root):
    folder = root / '发送端'
    folder.mkdir()
    movie = folder / '主片.MP4'
    movie.write_bytes(b'primary' * 180000)
    project = SubtitleProject(
        StudioMedia(str(movie), duration_ms=4400, width=1280, height=720),
        cues=[StudioCue('first', 125, 973, '字幕中的 D:/archive/abc.mp4 是原话', speaker_id='s1'),
              StudioCue('next', 1456, 3660, '下一行\n第二排', speaker_id='s1')],
        speakers=[StudioSpeaker('s1', name='甲', color='#996633', name_font='微软雅黑')],
        styles=[SubtitleStyle('default', '原样式', font_family='微软雅黑', font_size=42,
                              position_x=540, position_y=645, alignment=6, margin_v=56)],
        generation_metadata={'translations': {'first': 'Kept', 'next': ''},
                             'translation_records': {'version': 1, 'records': {
                                 'first': {'text': 'Kept', 'origin': 'manual'},
                                 'next': {'origin': 'manual', 'cleared': True, 'text': ''}}}},
        asr_evidence={'words': [{'start_ms': 125, 'token': '甲'}], 'details': ['长' * 25000]})
    project.validate()
    source = save_project(project, folder / '项目.2byteproj')
    return source, movie, project


def _archive_bytes(path):
    if path.is_file():
        with zipfile.ZipFile(path) as archive:
            return {name: archive.read(name) for name in archive.namelist()}
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob('*') if p.is_file()}


def _digest_tree(path):
    return {name: _hash(data) for name, data in _archive_bytes(path).items()}


@pytest.mark.parametrize('archive, sender, recipient, old_font, new_font, platform', [
    (True, PureWindowsPath('Z:/Studio'), PurePosixPath('/Volumes/剪辑'), '微软雅黑', 'PingFang SC', 'darwin'),
    (False, PurePosixPath('/Volumes/Studio'), PureWindowsPath('E:/剪辑'), 'PingFang SC', 'Microsoft YaHei', 'win32'),
])
def test_real_project_cross_platform_after_sender_goes_offline(
        tmp_path, archive, sender, recipient, old_font, new_font, platform):
    source, movie, project = _source(tmp_path)
    proxy = source.parent / '预览.mp4'
    proxy.write_bytes(b'cine proxy')
    (source.parent / 'private.wav').write_bytes(b'private')
    other = source.parent / 'B' / movie.name
    other.parent.mkdir()
    other.write_bytes(b'other content')
    add_media_asset(project, other, duration_ms=1000)
    project.media_pool[0].video_metadata['proxy_path'] = str(proxy)
    project.styles[0].font_family = project.speakers[0].name_font = old_font
    project.studio_state['account'] = {'secret': 'private'}
    project.studio_state['bgm_path'] = 'music\\主题曲.wav'
    (source.parent / 'music').mkdir()
    (source.parent / 'music' / '主题曲.wav').write_bytes(b'bgm')
    before_assets = {a.asset_id: Path(a.canonical_source).read_bytes() for a in project.media_pool}
    # Build a foreign, still-valid schema with a case mismatch and a common basename.
    data = project.to_dict()
    for obj, key, _ in list(portable.path_fields(data)):
        if Path(obj[key]).is_absolute():
            obj[key] = str(sender / Path(obj[key]).relative_to(source.parent).as_posix().lower())
    source.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
    collection = Collection(SubtitleProject.from_dict(data), source.with_name(source.name + portable.OUTPUTS))
    film = collection.add('横版')
    collection.edit(gain=-4)
    settings = collection.settings(film)
    before = _digest_tree(source.parent)
    remap = {str(sender): source.parent}
    mapped = bundle.read_bundle_source(source, path_map=remap)
    assert Path(mapped.media.path).read_bytes() == movie.read_bytes()
    result = bundle.pack_bundle(source, tmp_path / '移动.2bytebundle', archive=archive, path_map=remap)
    assert _digest_tree(source.parent) == before
    members = _archive_bytes(result)
    assert all(b'private' not in content for content in members.values())
    manifest = bundle.verify_bundle(result)
    assert manifest == json.loads(members['manifest.json'])
    assert manifest['source_sha256'] == before[source.name]
    assert manifest['files'].keys() == members.keys() - {'manifest.json'}
    for name, row in manifest['files'].items():
        assert row['sha256'] == _hash(members[name]) and row['bytes'] == len(members[name])
        assert '\\' not in name and not PurePosixPath(name).is_absolute() and not PureWindowsPath(name).drive
    stored = json.loads(members[manifest['project']])
    assert 'recognition_evidence_files' in stored
    assert stored['styles'][0]['font_family'] == old_font
    for obj, key, _ in portable.path_fields(stored):
        path = recipient / obj[key]
        assert path.is_relative_to(recipient)
        assert path.relative_to(recipient).as_posix() in members
    source.parent.rename(tmp_path / '原盘离线')
    target = bundle.unpack_bundle(result, tmp_path / '收件', platform=platform, available_fonts=[new_font])
    assert members == _archive_bytes(result)
    got = load_project(target)
    assert got.project_id != project.project_id
    assert all(not a.offline and a.relink_state == 'linked' for a in got.media_pool)
    assert {a.asset_id: Path(a.canonical_source).read_bytes() for a in got.media_pool} == before_assets
    assert Path(got.media.path).read_bytes() == before_assets[project.media_pool[0].asset_id]
    assert Path(got.media_pool[0].video_metadata['proxy_path']).read_bytes() == b'cine proxy'
    assert Path(got.studio_state['bgm_path']).read_bytes() == b'bgm'
    assert got.asr_evidence == project.asr_evidence
    assert got.generation_metadata['translation_records'] == project.generation_metadata['translation_records']
    assert got.cues == project.cues
    assert asdict(got.styles[0]) == dict(asdict(project.styles[0]), font_family=new_font)
    assert got.speakers[0].name_font == new_font
    assert json.loads((target.parent / bundle.FONT_REPORT).read_bytes())['substitutions'] == {old_font: new_font}
    assert Collection(got, target.with_name(target.name + portable.OUTPUTS)).settings(film) == settings
    got.cues[0].text = '复核后修改'
    save_project(got, target)
    new_root = target.parent.rename(tmp_path / '再次移动')
    reopened = load_project(new_root / target.name)
    assert reopened.cues[0].text == '复核后修改'
    assert Path(reopened.media.path).parent == new_root
    assert _digest_tree(tmp_path / '原盘离线') == before


@pytest.mark.parametrize('include_proxy', [True, False])
def test_thin_bundle_relinks_only_matching_content(tmp_path, include_proxy):
    source, movie, project = _source(tmp_path)
    proxy = source.parent / 'proxy.mp4'
    proxy.write_bytes(b'proxy')
    uid = project.media_pool[0].asset_id
    if not include_proxy:
        project.media_pool[0].video_metadata['proxy_path'] = str(proxy)
        save_project(project, source)
    result = bundle.pack_bundle(source, tmp_path / '精简.2bytebundle', include_media=False,
                                include_proxies=include_proxy, proxies={uid: proxy} if include_proxy else {})
    files = _archive_bytes(result)
    manifest = bundle.verify_bundle(result)
    missing, = manifest['external']
    assert missing not in files and manifest['external'][missing]['sha256'] == _hash(movie.read_bytes())
    assert (b'proxy' in files.values()) is include_proxy
    root = tmp_path / '接收素材'
    root.mkdir()
    wrong = root / movie.name
    wrong.write_bytes(b'x' * movie.stat().st_size)
    out = tmp_path / '恢复'
    with pytest.raises(ValueError, match='media_roots'):
        bundle.unpack_bundle(result, out, media_roots=[root])
    assert not out.exists()
    real = root / 'Sub' / 'renamed.mp4'
    real.parent.mkdir()
    shutil.copyfile(movie, real)
    source.parent.rename(tmp_path / '旧盘')
    target = bundle.unpack_bundle(result, out, media_roots=[root])
    got = load_project(target)
    assert Path(got.media.path) == out / missing and Path(got.media.path).read_bytes() == real.read_bytes()
    path = got.media_pool[0].video_metadata.get('proxy_path')
    assert bool(path) is include_proxy
    if path:
        assert Path(path).read_bytes() == b'proxy'


def test_font_approval_exact_face_and_unresolved_report(tmp_path):
    source, _, project = _source(tmp_path)
    font = Path(__file__).resolve().parents[1] / 'assets/fonts/JetBrainsMono-Regular.ttf'
    project.styles[0].font_family = 'JetBrains Mono'
    project.styles[0].font_file = str(font)
    project.styles[0].latin_font_family = 'Missing decorative'
    save_project(project, source)
    denied = bundle.pack_bundle(source, tmp_path / 'no-copy')
    assert all(not name.endswith('.ttf') for name in bundle.verify_bundle(denied)['files'])
    with pytest.raises(ValueError, match='授权'):
        bundle.pack_bundle(source, tmp_path / 'wrong', fonts={font: '0' * 64})
    package = bundle.pack_bundle(source, tmp_path / 'with-font', fonts={font: _hash(font.read_bytes())})
    listing = bundle.verify_bundle(package)['files']
    assert any(k.startswith('licenses/') for k in listing)
    target = bundle.unpack_bundle(package, tmp_path / 'new', platform='darwin', available_fonts=['PingFang SC'])
    reopened = load_project(target)
    assert reopened.styles[0].font_family == 'JetBrains Mono'
    face = Path(reopened.styles[0].font_file)
    assert face.parent == target.parent and face.read_bytes() == font.read_bytes()
    report = json.loads((target.parent / bundle.FONT_REPORT).read_bytes())
    assert report['unresolved'] == {'Missing decorative': ['Missing decorative']}
    assert report['substitutions'] == {'微软雅黑': 'PingFang SC'}


def test_studio_checkpoint_and_corrupt_tail(tmp_path):
    from twobyteasr.projects.unified_storage import _Encoder
    source, _, project = _source(tmp_path)
    data = project.to_dict()
    encoder = _Encoder({})
    index = dict(revision=1, head='root', project_id=project.project_id, count=len(project.cues),
                 cues=[encoder.put(data.pop('cues'))])
    for key in ('studio_state', 'generation_metadata'):
        index[key] = {name: encoder.put(value) for name, value in data.pop(key).items()}
    index['fields'] = {name: encoder.put(value) for name, value in data.items()}
    index['live_bytes'] = encoder.total
    raw = encoder.frame(index, bytes(32))
    assert raw.startswith(b'2BYTES01')
    source.write_bytes(raw)
    assert load_project(source).cues == project.cues
    result = bundle.pack_bundle(source, tmp_path / 'checkpoint')
    assert source.read_bytes() == raw
    reopened = load_project(bundle.unpack_bundle(result, tmp_path / 'open'))
    assert reopened.cues == project.cues and reopened.asr_evidence == project.asr_evidence
    source.write_bytes(raw[:-1])
    with pytest.raises(ValueError):
        bundle.pack_bundle(source, tmp_path / 'corrupt')
    assert source.read_bytes() == raw[:-1] and not (tmp_path / 'corrupt').exists()


def test_rust_document_worker_when_available_and_missing_worker_refusal(tmp_path, monkeypatch):
    from twobyteasr.studio.document_client import DocumentClient, executable
    source, _, project = _source(tmp_path)
    worker = executable()
    native = source.with_name('native.2byteproj')
    if worker.is_file():
        with DocumentClient(source, exe=worker) as client:
            client.save(native)
        raw = native.read_bytes()
        assert raw.startswith(b'2BYTED01')
        result = bundle.pack_bundle(native, tmp_path / 'native')
        assert native.read_bytes() == raw
        reopened = load_project(bundle.unpack_bundle(result, tmp_path / 'open'))
        assert reopened.cues == project.cues and reopened.asr_evidence == project.asr_evidence
    else:
        native.write_bytes(b'2BYTED01')
    monkeypatch.setenv('TWOBYTE_DOCUMENT_EXE', str(tmp_path / 'no-worker.exe'))
    with pytest.raises(FileNotFoundError, match='Rust'):
        bundle.pack_bundle(native, tmp_path / 'refused')
    assert not (tmp_path / 'refused').exists()


def test_rejects_missing_evidence_and_never_repairs_source_in_place(tmp_path):
    source, _, _ = _source(tmp_path)
    blob, = source.parent.glob('recognition_evidence.*.json.gz')
    for action in ('damaged', 'missing'):
        if action == 'damaged':
            blob.write_bytes(b'bad')
        else:
            blob.unlink()
        before = _digest_tree(source.parent)
        with pytest.raises((ValueError, FileNotFoundError)):
            bundle.pack_bundle(source, tmp_path / action)
        assert _digest_tree(source.parent) == before
        assert not (tmp_path / action).exists()


def test_source_replaced_during_verification_and_no_overwrite(tmp_path, monkeypatch):
    source, movie, _ = _source(tmp_path)
    before = source.read_bytes()
    stamp = movie.stat()
    verify = bundle.verify_bundle
    dest = tmp_path / 'output'
    def swap(package):
        manifest = verify(package)
        movie.write_bytes(b'z' * stamp.st_size)
        os.utime(movie, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        return manifest
    with monkeypatch.context() as patch:
        patch.setattr(bundle, 'verify_bundle', swap)
        with pytest.raises(ValueError, match='变化|替换'):
            bundle.pack_bundle(source, dest)
    assert not dest.exists() and source.read_bytes() == before
    dest.write_bytes(b'keep this')
    with pytest.raises(FileExistsError):
        bundle.pack_bundle(source, dest)
    assert dest.read_bytes() == b'keep this'
    good = bundle.pack_bundle(source, tmp_path / 'good')
    with pytest.raises(FileExistsError):
        bundle.unpack_bundle(good, source.parent)
    assert source.read_bytes() == before


@pytest.mark.parametrize('issue', ['extra', 'duplicate', 'traversal', 'absolute', 'link', 'backslash', 'crc'])
def test_zip_members_are_validated_before_publication(tmp_path, issue):
    source, _, _ = _source(tmp_path)
    result = bundle.pack_bundle(source, tmp_path / 'source.zip')
    if issue == 'crc':
        old = result.read_bytes()
        offset = old.index(b'primaryprimary')
        result.write_bytes(old[:offset] + b'X' + old[offset + 1:])
    else:
        with zipfile.ZipFile(result, 'a') as out:
            if issue == 'duplicate':
                with pytest.warns(UserWarning, match='Duplicate'):
                    out.writestr('manifest.json', b'{}')
            elif issue == 'link':
                info = zipfile.ZipInfo('tb-' + '0' * 64 + '.mp4')
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                out.writestr(info, 'other')
            else:
                bad = {'extra': 'extra.json', 'absolute': 'C:/outside', 'traversal': '../outside',
                       'backslash': r'unsafe\..\outside'}[issue]
                out.writestr(bad, b'unexpected')
    with pytest.raises(ValueError):
        bundle.unpack_bundle(result, tmp_path / 'new')
    assert not (tmp_path / 'new').exists() and not (tmp_path / 'outside').exists()
    assert not list(tmp_path.glob('.unpack-*'))


@pytest.mark.parametrize('issue', ['missing', 'changed', 'manifest', 'foreign-reference', 'linked', 'extra'])
def test_directory_payload_and_identity_checked_even_if_document_hash_is_updated(tmp_path, issue):
    source, _, _ = _source(tmp_path)
    folder = bundle.pack_bundle(source, tmp_path / 'directory', archive=False)
    doc = folder / bundle.PROJECT
    file = next(folder.glob('tb-*.mp4'))
    manifest = folder / 'manifest.json'
    if issue == 'missing':
        file.unlink()
    elif issue == 'changed':
        file.write_bytes(b'!' * file.stat().st_size)
    elif issue == 'manifest':
        raw = manifest.read_text('utf8')
        manifest.write_text('{"version":1,' + raw[1:], encoding='utf8')
    elif issue == 'foreign-reference':
        data = json.loads(doc.read_bytes())
        data['media']['path'] = '../outside.mp4'
        doc.write_bytes(json.dumps(data).encode())
        info = json.loads(manifest.read_bytes())
        info['files'][doc.name].update(sha256=_hash(doc.read_bytes()), bytes=doc.stat().st_size)
        manifest.write_bytes(json.dumps(info).encode())
    elif issue == 'linked':
        os.link(file, tmp_path / 'linked')
    else:
        (folder / 'private').write_bytes(b'not in manifest')
    with pytest.raises(ValueError):
        bundle.verify_bundle(folder)
    with pytest.raises(ValueError):
        bundle.unpack_bundle(folder, tmp_path / 'opened')
    assert not (tmp_path / 'opened').exists()


def test_mapped_paths_require_unique_component_and_do_not_escape(tmp_path):
    # Exercise case-sensitive and Unicode-normalized lookup even on Windows.
    root = tmp_path / 'media'
    root.mkdir()
    first = root / 'ÉDIT.mp4'
    first.write_bytes(b'1')
    routing = bundle._Locations(tmp_path / 'project.2byteproj', {r'F:\v': root})
    assert routing.resolve('f:/V/e\u0301dit.mp4').read_bytes() == b'1'
    with pytest.raises(ValueError, match='越过'):
        routing.resolve('f:/V/../hidden.mp4')
    with pytest.raises(ValueError, match='盘符'):
        routing.resolve('D:relative.mp4')
    with pytest.raises(ValueError, match='本地'):
        routing.resolve('//server/remote.mp4')
    with pytest.raises(ValueError, match='唯一'):
        bundle._Locations(tmp_path / 'x', {'C:/word': root, 'c:/WORD': root})


def test_verified_program_media_fingerprint_follows_real_video(tmp_path, request, monkeypatch):
    from twobyteasr.media.media_availability import probe_sources, shutdown_probe_worker
    from twobyteasr.media.relocation_identity import fingerprint_at_source
    from twobyteasr.system.processes import run_hidden_subprocess

    request.addfinalizer(shutdown_probe_worker)
    executable = shutil.which('ffmpeg')
    ffprobe = shutil.which('ffprobe')
    if not executable or not ffprobe:
        pytest.skip('FFmpeg and FFprobe required for the source fingerprint test')
    # The installed service intentionally never searches PATH. Give its subprocess
    # an isolated tool directory as it would have in a complete installation.
    install = tmp_path / 'install'
    tool = install / 'tools' / 'ffmpeg' / 'bin' / Path(ffprobe).name
    tool.parent.mkdir(parents=True)
    shutil.copy2(ffprobe, tool)
    request.addfinalizer(tool.unlink)
    shutdown_probe_worker()
    monkeypatch.setenv('2BYTEASR_INSTALL_ROOT', str(install))
    source, movie, project = _source(tmp_path)
    run_hidden_subprocess([executable, '-nostdin', '-hide_banner', '-v', 'error', '-y',
                           '-f', 'lavfi', '-i', 'color=blue:size=128x72:rate=25',
                           '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000',
                           '-t', '4.4', '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', str(movie)],
                          purpose='portable-fixture', timeout=20, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    probe = probe_sources([movie], timeout=8, decode=True)[str(movie)]
    assert probe['status'] == 'available', probe
    identity = probe['identity']
    fingerprint = fingerprint_at_source(identity, movie)
    assert fingerprint
    project.media.fingerprint = project.media_pool[0].fingerprint = fingerprint
    save_project(project, source)
    result = bundle.pack_bundle(source, tmp_path / 'real.2bytebundle')
    original = _hash(movie.read_bytes())
    source.parent.rename(tmp_path / 'offline')
    path = bundle.unpack_bundle(result, tmp_path / 'restored')
    reopened = load_project(path)
    new = Path(reopened.media.path)
    after = probe_sources([new], timeout=8, decode=True)[str(new)]['identity']
    assert _hash(new.read_bytes()) == original
    assert fingerprint != reopened.media.fingerprint == reopened.media_pool[0].fingerprint
    assert reopened.media.fingerprint == fingerprint_at_source(after, new)


def test_family_only_style_binds_explicit_font_and_real_alias(tmp_path):
    from twobyteasr.caption_style.font_metadata import resolve_local_face

    source, _, project = _source(tmp_path)
    font = Path(__file__).resolve().parents[1] / 'assets/fonts/JetBrainsMono-Regular.ttf'
    project.styles[0].font_family = 'JetBrains Mono'
    save_project(project, source)
    package = bundle.pack_bundle(source, tmp_path / 'family', fonts=font)
    target = bundle.unpack_bundle(package, tmp_path / 'copy', available_fonts=['PingFang SC'])
    style = load_project(target).styles[0]
    face, warning = resolve_local_face(style.font_family, filename=style.font_file, index=style.font_face_index)
    assert not warning and Path(face.file).parent == target.parent
    assert _hash(Path(face.file).read_bytes()) == _hash(font.read_bytes())


def test_imported_subtitle_companion_moves_and_stale_output_is_rejected(tmp_path):
    from twobyteasr.exports.srt_codec import SIDECAR_FORMAT, sidecar_path
    from twobyteasr.projects.subtitle_import import prepare_import, read_subtitles
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand

    source, _, project = _source(tmp_path)
    sub = source.parent / '补充.srt'
    sub.write_text('1\n00:00:00,150 --> 00:00:00,890\n引用字幕\n\n', encoding='utf8')
    side = sidecar_path(sub)
    side.write_bytes(json.dumps(dict(
        format=SIDECAR_FORMAT, version=1, sha256=_hash(sub.read_bytes()), export_id='real-export',
        rows=[dict(number=1, start_ms=150, end_ms=890, speaker='乙', language='zh', track_id='补充',
                   cue_id='old', role='independent')])).encode())
    imported = prepare_import(project, [sub])
    ImportSubtitlesCommand(project, imported).redo()
    save_project(project, source)
    result = bundle.pack_bundle(source, tmp_path / 'subtitles')
    assert len([k for k in bundle.verify_bundle(result)['files'] if k.startswith('subtitles/')]) == 2
    project.cues[0].text = '别的版本'
    Collection(project, source.with_name(source.name + portable.OUTPUTS)).add('错误来源')
    with pytest.raises(ValueError, match='多成片'):
        bundle.pack_bundle(source, tmp_path / 'stale')
    source.parent.rename(tmp_path / 'offline')
    got = load_project(bundle.unpack_bundle(result, tmp_path / 'copy'))
    info, = got.generation_metadata['subtitle_imports']['instances'].values()
    moved = Path(info['path'])
    assert moved.is_relative_to(tmp_path / 'copy') and read_subtitles(moved).export_id == 'real-export'


def test_no_rehashed_evidence_without_original_inner_digest(tmp_path):
    import gzip
    source, _, _ = _source(tmp_path)
    directory = bundle.pack_bundle(source, tmp_path / 'original', archive=False)
    blob = next(directory.glob('recognition_evidence.*.json.gz'))
    blob.write_bytes(gzip.compress(b'{}'))
    listing = directory / bundle.MANIFEST
    manifest = json.loads(listing.read_bytes())
    manifest['files'][blob.name].update(sha256=_hash(blob.read_bytes()), bytes=blob.stat().st_size)
    listing.write_bytes(json.dumps(manifest).encode())
    with pytest.raises(ValueError, match='证据'):
        bundle.verify_bundle(directory)
    with pytest.raises(ValueError, match='证据'):
        bundle.unpack_bundle(directory, tmp_path / 'bad')
    assert not (tmp_path / 'bad').exists()


@pytest.mark.parametrize('locale', ['ja', 'pt-BR'])
def test_manual_language_and_cleared_history_survive_private_target_cleanup(tmp_path, locale):
    from twobyteasr.subtitle_rules import subtitle_translation as tr

    source, _, project = _source(tmp_path)
    project.generation_metadata = {tr.RECORDS_KEY: tr._empty_container(locale)}
    tr.set_manual(project, 'first', '前の訳', target=locale)
    tr.set_manual(project, 'first', '編集済み', target=locale)
    tr.set_manual(project, 'next', '残さない', target=locale)
    tr.set_manual(project, 'next', '', target=locale)
    expected = tr.translation_view(project)
    records = project.generation_metadata[tr.RECORDS_KEY]
    # Existing translation imports may also identify the previous version's locale.
    records['records']['first']['previous'][0]['target'] = 'zh-Hant'
    assert records['records']['next']['cleared'] is True
    project.studio_state['target'] = 'D:/Private/old.mp4'
    project.generation_metadata['translation_records']['history'].append(
        {'kind': 'export', 'target': 'C:/Private/old.mp4', 'token': 'private-secret'})
    save_project(project, source)
    before = source.read_bytes()
    package = bundle.pack_bundle(source, tmp_path / 'translation.2bytebundle')
    raw = _archive_bytes(package)[bundle.PROJECT]
    assert b'Private/' not in raw and b'private-secret' not in raw
    target = bundle.unpack_bundle(package, tmp_path / 'open')
    doc = load_project(target)
    actual = doc.generation_metadata[tr.RECORDS_KEY]
    assert tr.translation_view(doc) == expected
    assert actual['target'] == locale
    assert actual['records'] == records['records']
    assert actual['history'][:-1] == records['history'][:-1]
    assert actual['history'][-1]['target'] == ''
    assert source.read_bytes() == before


@pytest.mark.parametrize('mismatch', ['family', 'weight', 'index', 'style'])
def test_mismatched_explicit_face_is_cleared_before_fallback(tmp_path, mismatch):
    source, _, project = _source(tmp_path)
    font = Path(__file__).resolve().parents[1] / 'assets/fonts/JetBrainsMono-Regular.ttf'
    style = project.styles[0]
    style.font_file = str(font)
    if mismatch != 'family':
        style.font_family = 'JetBrains Mono'
    if mismatch == 'weight':
        style.font_weight = 800
    if mismatch == 'index':
        style.font_face_index = 3
    if mismatch == 'style':
        style.font_style_name = 'Italic'
    save_project(project, source)
    package = bundle.pack_bundle(source, tmp_path / 'provided', fonts=[font])
    target = bundle.unpack_bundle(package, tmp_path / 'relocated', available_fonts=['PingFang SC'], platform='darwin')
    got = load_project(target)
    assert not got.styles[0].font_file and got.styles[0].font_face_index == 0
    assert got.styles[0].font_family == ('PingFang SC' if mismatch == 'family' else 'JetBrains Mono')
    report = json.loads((target.parent / bundle.FONT_REPORT).read_bytes())
    assert style.font_family in report['invalid_bindings']
    if mismatch != 'family':
        assert style.font_family in report['unresolved']


@pytest.mark.parametrize('explicit', [True, False])
def test_cue_font_multi_output_recipient_ownership(tmp_path, explicit):
    from twobyteasr.caption_style.font_metadata import resolve_local_face
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual

    source, _, project = _source(tmp_path)
    font = Path(__file__).resolve().parents[1] / 'assets/fonts/JetBrainsMono-Regular.ttf'
    # A sparse face override must not inherit the unrelated base face's weight.
    project.styles[0].font_style_name = 'Heavy'
    project.styles[0].font_weight = 900
    patch = {'font_family': 'JetBrains Mono'}
    if explicit:
        patch['font_file'] = str(font)
    project.cues[0].appearance_override = patch
    project.cues[1].appearance_override = {'translation': {'style': {'font_family': 'JetBrains Mono'}}}
    save_project(project, source)
    films = Collection(project, source.with_name(source.name + portable.OUTPUTS))
    film = films.add('保留')
    films.edit(gain=-7)
    package = bundle.pack_bundle(source, tmp_path / 'project', fonts=[font])
    packed = bundle.verify_bundle(package)
    packed_id = json.loads(_archive_bytes(package)[packed['project']])['project_id']
    ids = {project.project_id, packed_id}
    copies = []
    for folder in ('A', 'B'):
        output = bundle.unpack_bundle(package, tmp_path / folder, available_fonts=['PingFang SC'], platform='darwin')
        got = load_project(output)
        ids.add(got.project_id)
        copies.append(output)
        style = resolve_cue_visual(got, got.cues[0]).style
        face, warning = resolve_local_face(style.font_family, style.font_weight, style.font_style_name,
                                           style.bold, style.font_file, style.font_face_index)
        assert not warning and Path(face.file).parent == output.parent
        assert got.cues[1].appearance_override['translation']['style']['font_file'] == face.file
        report = json.loads((output.parent / bundle.FONT_REPORT).read_bytes())
        assert 'JetBrains Mono' not in report['unresolved']
        assert Collection(got, output.with_name(output.name + portable.OUTPUTS)).settings(film) == films.settings(film)
    assert len(ids) == 4
    first = load_project(copies[0])
    first.cues[0].text = '仅改副本 A'
    save_project(first, copies[0])
    assert load_project(copies[1]).cues[0].text == project.cues[0].text


@pytest.mark.parametrize('foreign', [False, True])
def test_timeline_stash_and_nested_span_references_only_reconnect_known_assets(tmp_path, foreign):
    from copy import deepcopy

    source, movie, project = _source(tmp_path)
    second = source.parent / 'B.mp4'
    second.write_bytes(b'other')
    asset = add_media_asset(project, second, duration_ms=2000)
    project.render_settings['_cue_domain'] = 'timeline'
    receipt = {'source_path': str(second), 'source_start_ms': 120, 'source_end_ms': 973,
               'source_spans': [{'start_ms': 135, 'end_ms': 960, 'instances': [
                   {'source_path': str(movie), 'source_start_ms': 210},
                   {'source_path': 'Z:/Private/retired.mp4'}]}]}
    project.studio_state['caption_timeline'] = dict(version=1, instances={'first': receipt})
    project.studio_state['generated_edit_caption_stash'] = dict(version=1, entries=[
        {'receipt': deepcopy(receipt), 'translation': {'target': 'ja', 'text': '残した'}}])
    data = project.to_dict()
    mapping = None
    raw = json.dumps(data, ensure_ascii=False)
    if foreign:
        mapping = {'Z:/Studio': source.parent}
        raw = raw.replace(json.dumps(str(source.parent), ensure_ascii=False)[1:-1], r'Z:\\Studio')
    source.write_text(raw, encoding='utf8')
    original = source.read_bytes()
    package = bundle.pack_bundle(source, tmp_path / 'stash', path_map=mapping)
    assert source.read_bytes() == original
    packed = _archive_bytes(package)[bundle.PROJECT]
    assert b'Private' not in packed and b'Studio\\' not in packed
    source.parent.rename(tmp_path / 'off')
    target = bundle.unpack_bundle(package, tmp_path / 'received')
    got = load_project(target)
    other = next(a.canonical_source for a in got.media_pool if a.asset_id == asset.asset_id)
    stash = got.studio_state['generated_edit_caption_stash']['entries'][0]
    for ref in (got.studio_state['caption_timeline']['instances']['first'], stash['receipt']):
        assert ref['source_path'] == other
        span = ref['source_spans'][0]
        assert span['instances'][0] == {'source_path': got.media.path, 'source_start_ms': 210}
        assert not span['instances'][1].get('source_path')
        assert (span['start_ms'], span['end_ms']) == (135, 960)
    assert stash['translation'] == {'target': 'ja', 'text': '残した'}


def test_packaged_face_preserves_authored_libass_pixels_without_the_sender(tmp_path):
    """Use the same decoder and renderer with the actual face from each side."""
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess

    root = Path(__file__).resolve().parents[1]
    ffmpeg = ffmpeg_tool(root=root)
    if not ffmpeg.is_file():
        ffmpeg = Path(shutil.which('ffmpeg') or 'ffmpeg')

    def draw(p, name):
        work = tmp_path / name
        (work / 'fonts').mkdir(parents=True)
        face = Path(p.styles[0].font_file)
        assert face.is_file()
        shutil.copy2(face, work / 'fonts/face.ttf')
        (work / 'text.ass').write_text(compile_ass(p), encoding='utf8')
        picture = run_hidden_subprocess(
            [str(ffmpeg), '-v', 'verbose', '-nostdin', '-f', 'lavfi', '-i',
             'color=black:s=960x540:r=30:d=1', '-vf', 'ass=text.ass:fontsdir=fonts',
             '-frames:v', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1'],
            cwd=work, timeout=20, capture_output=True, check=True, purpose='W14 portable face pixels')
        assert b'Cubic_11' in picture.stderr or b'Cubic 11' in picture.stderr
        assert len(picture.stdout) == 960 * 540 and max(picture.stdout) > 210
        return picture.stdout

    source, _, p = _source(tmp_path)
    font = source.parent / '中文.ttf'
    shutil.copy2(root / 'assets/fonts/Cubic11.ttf', font)
    p.styles[0] = SubtitleStyle('default', '搬家', font_family='Cubic 11', font_file=str(font),
                                font_weight=400, font_size=68, position_x=772, position_y=695)
    p.cues = [StudioCue('first', 0, 1000, '字幕位置\nA 01', speaker_id='s1')]
    p.generation_metadata.clear()
    save_project(p, source)
    pixels = draw(load_project(source), 'before')
    package = bundle.pack_bundle(source, tmp_path / 'pixel.2bytebundle', fonts=[font])
    source.parent.rename(tmp_path / 'offline')
    target = bundle.unpack_bundle(package, tmp_path / 'mac', platform='darwin', available_fonts=[])
    reopened = load_project(target)
    assert Path(reopened.styles[0].font_file).parent == target.parent
    assert draw(reopened, 'after') == pixels


def test_bundle_module_entry_cli(tmp_path):
    import sys
    from twobyteasr.system.processes import hidden_subprocess_kwargs

    source, movie, _ = _source(tmp_path)
    root = Path(__file__).resolve().parents[1]
    package = tmp_path / 'cli.2bytebundle'
    folder = tmp_path / 'new'

    def run(*args):
        return subprocess.run([sys.executable, '-X', 'utf8', '-m', 'twobyteasr.projects.portable_bundle', *args],
                              cwd=root, capture_output=True, timeout=40, **hidden_subprocess_kwargs())

    for args in [('pack', source, package, '--directory'), ('verify', package), ('unpack', package, folder)]:
        result = run(*args)
        assert result.returncode == 0, result.stderr
    loaded = load_project(folder / bundle.PROJECT)
    assert Path(loaded.media.path).read_bytes() == movie.read_bytes()
    assert run('unpack', package, folder).returncode != 0
