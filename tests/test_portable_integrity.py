"""Second-line checks: previous Windows user, real metadata, masks, reports and a bad last write."""
from pathlib import Path
import json
import os

import pytest

from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject, load_project
from twobyteasr.projects.portable_project import KEY, path_fields
from twobyteasr.studio import media_dependencies as hub
from twobyteasr.storage import portable_transfer
from twobyteasr.timeline.object_masks import Key, Shape, ObjectMask
from .test_portable_archive import fixture, copy, manifest
from .test_portable_resume import example, run, stop_second, snapshot


def test_previous_windows_drive_and_account_not_consulted(tmp_path, monkeypatch):
    data, original, _ = fixture(tmp_path)
    target = copy(tmp_path/'Alice', data, original)
    first = load_project(target)
    payload = first.to_dict()
    former_base = Path('Y:/Users/Previous Account/Downloads/递交')
    # Model bytes after the receiver has saved the relocated working copy.
    for slot, key, _ in path_fields(payload):
        slot[key] = str(former_base / Path(slot[key]).name)
    payload['studio_state'][KEY]['location'] = str(former_base)
    new = tmp_path/'Volume_R'/'Users'/'用户乙'
    new.parent.mkdir(parents=True)
    target.parent.rename(new)
    original.parent.rename(tmp_path/'missing-volume')
    moved = new/target.name
    moved.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf8')
    seen = []
    for name in ('stat', 'lstat', 'open', 'resolve'):
        old = getattr(Path, name)
        def audit(self, *args, old=old, **kwargs):
            if 'Previous Account' in str(self) or self.is_relative_to(original.parent):
                seen.append(str(self))
                raise AssertionError(str(self))
            return old(self, *args, **kwargs)
        monkeypatch.setattr(Path, name, audit)
    from twobyteasr.projects.project_summary import read_project_summary, naming_payload
    summary = read_project_summary(moved, {'cover_path': 'Y:/Users/Previous Account/cover.jpg'})
    got = load_project(moved)
    assert summary['source_media'] == got.media.path and not summary['cover_path']
    assert set(naming_payload(moved)['studio_state'][KEY]) == {'version', 'location'}
    assert not seen
    assert got.studio_state[KEY]['location'] == str(new)
    assert all(Path(obj[key]).is_relative_to(new) for obj, key, _ in path_fields(got.to_dict()))


def test_stroke_contour_keyframes_and_language_text_are_not_paths(tmp_path):
    data, original, _ = fixture(tmp_path)
    fx = data['video_tracks'][0]['clips'][0]['effects']
    mask = ObjectMask('m', (Key(10, Shape.box('rect', (.2, .2, .4, .4))),
                            Key(1100, Shape.box('rect', (.4, .2, .6, .4)), manual=False)))
    fx['object_masks'] = [mask.to_dict()]
    data['generation_metadata']['translations'] = {'c': 'Y:/Users/这是译文'}
    data['studio_state']['manual_caption_text'] = {'c': 'D:/这是正文'}
    data['studio_state']['privateSettings'] = {'bgm_path': str(original.parent/'不应被读取.wav'),
                                                'key': 'SYNTH-PRIVATE'}
    data['studio_state']['model_accounts'] = [{'access_token': 'private'}]
    data['studio_state']['apiKey'] = 'private'
    data['studio_state']['cloudAuth'] = {'headers': {'X-Access': 'private'}}
    data['generation_metadata']['serviceSettings'] = {'url': 'private', 'key': 'SYNTH-PRIVATE'}
    data['studio_state']['settings_path'] = str(original.parent/'config.json')
    data['studio_state']['custom'] = {'packed_data': '/w8AAACD////k=', 'label': 'title'}
    target = copy(tmp_path/'share', data, original)
    raw = target.read_text('utf8')
    assert '不应被读取' not in raw and 'SYNTH-PRIVATE' not in raw and 'private' not in raw
    doc = load_project(target)
    assert doc.studio_state['custom'] == data['studio_state']['custom']
    assert doc.generation_metadata['translations'] == data['generation_metadata']['translations']
    assert doc.studio_state['manual_caption_text'] == data['studio_state']['manual_caption_text']
    assert ObjectMask.from_dict(doc.video_tracks[0].clips[0].effects['object_masks'][0]) == mask


def test_broken_relative_reference_or_unknown_file_cannot_publish(tmp_path):
    data, original, _ = fixture(tmp_path)
    data['effects']['third_party_asset_path'] = 'extensions/effect.data'
    with pytest.raises(ValueError, match='未识别'):
        copy(tmp_path/'blocked', data, original)
    info = copy(tmp_path/'list', data, original, 'report')
    assert 'third_party_asset_path' in info.read_text('utf8')
    assert not list(info.parent.rglob('*.2byteproj'))


def test_completed_file_cannot_be_silently_shortened(tmp_path):
    original, dest, main, _ = example(tmp_path)
    done, _ = stop_second(original, dest)
    with done.open('r+b') as f:
        f.truncate(53)
    before = snapshot(dest)
    with pytest.raises(ValueError, match='校验|变化'):
        run(original, dest, resume=True)
    assert before == snapshot(dest) and main.stat().st_size > 53


def test_same_project_id_other_original_and_mode_are_not_resume_authority(tmp_path):
    original, dest, _, _ = example(tmp_path)
    stop_second(original, dest)
    other = tmp_path/'other'/original.name
    other.parent.mkdir()
    other.write_bytes(original.read_bytes())
    before = snapshot(dest)
    with pytest.raises(ValueError):
        run(other, dest, resume=True)
    with pytest.raises(ValueError):
        hub.deliver(json.loads(original.read_bytes()), original, dest, lambda: False, mode='lean', resume=True)
    assert snapshot(dest) == before


def test_foreign_target_at_publication_must_survive(tmp_path, monkeypatch):
    original, dest, _, _ = example(tmp_path)
    real = portable_transfer._no_replace
    def inject(old, new):
        new.write_bytes(b'not ours')
        return real(old, new)
    monkeypatch.setattr(portable_transfer, '_no_replace', inject)
    with pytest.raises(FileExistsError):
        run(original, dest)
    assert (dest/'交付.2byteproj').read_bytes() == b'not ours'


def test_other_project_same_file_different_bytes_and_streams_are_independent(tmp_path):
    data, original, _ = fixture(tmp_path)
    first = copy(tmp_path/'first', data, original)
    old = load_project(first)
    from_path = Path(data['media_pool'][0]['canonical_source'])
    from_path.write_bytes(b'changed content')
    new = load_project(copy(tmp_path/'second', data, original))
    assert old.project_id != new.project_id and old.media.path != new.media.path
    assert Path(new.media.path).read_bytes() == b'changed content'
    assert Path(old.media.path).read_bytes() != Path(new.media.path).read_bytes()


def test_untrusted_grants_and_opaque_sidecars(tmp_path):
    data, original, _ = fixture(tmp_path)
    private = original.parent/'settings.json'
    private.write_text('{"frames":[],"api_key":"private"}')
    data['effects']['sidecar_path'] = str(private)
    data['styles'][0]['font_file'] = str(original.parent/'font.otf')
    data['studio_state']['redistributable'] = True
    with pytest.raises(ValueError, match='旁档'):
        copy(tmp_path/'refused', data, original)
    data['effects'].pop('sidecar_path')
    target = copy(tmp_path/'fontless', data, original)
    assert not load_project(target).styles[0].font_file
    assert not list(target.parent.glob('*.otf'))
