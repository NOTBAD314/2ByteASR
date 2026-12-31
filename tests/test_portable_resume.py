"""Simulate a real process loss half way through file two. No operator storage or media."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, load_project
from twobyteasr.storage import portable_transfer as transfer
from twobyteasr.studio.media_dependencies import deliver
from twobyteasr.timeline.studio_media_pool import add_media_asset


def example(tmp_path):
    src = tmp_path/'源卷'
    src.mkdir()
    main, sound = src/'A.mp4', src/'B.wav'
    main.write_bytes(b'A'*(transfer.BLOCK+73))
    sound.write_bytes(b'B'*(transfer.BLOCK*3+17))
    project = SubtitleProject(StudioMedia(str(main), duration_ms=5000), cues=[StudioCue('u', 0, 1100, '合成')])
    project.validate()
    add_media_asset(project, sound, duration_ms=5000)
    original, dest = src/'P.2byteproj', tmp_path/'接收人 乙'
    original.write_text(json.dumps(project.to_dict(), ensure_ascii=False), encoding='utf8')
    dest.mkdir()
    return original, dest, main, sound


def run(original, dest, *, stop=lambda: False, resume=False, notify=None):
    return deliver(json.loads(original.read_bytes()), original, dest, stop, resume=resume, progress=notify)


def partial(dest):
    return any(p.stat().st_size >= transfer.BLOCK for p in dest.glob('*.wav'))


def stop_second(original, dest):
    with pytest.raises(InterruptedError):
        run(original, dest, stop=lambda: partial(dest))
    assert not list(dest.glob('*.2byteproj'))
    return next(dest.glob('*.mp4')), next(dest.glob('*.wav'))


def snapshot(dest):
    return {p.name: (p.stat().st_ino, transfer.digest(p.read_bytes())) for p in dest.iterdir()}


def child(*args):
    return subprocess.run([sys.executable, '-B', '-X', 'utf8', str(Path(__file__).absolute()), *map(str, args)],
                          timeout=40, capture_output=True, encoding='utf8',
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def test_two_fresh_processes_verify_and_resume_mid_file(tmp_path):
    original, dest, main, sound = example(tmp_path)
    before = snapshot(original.parent)
    lost = child('interrupt', original, dest)
    assert lost.returncode == 37, (lost.stderr, lost.stdout)
    assert not list(dest.glob('*.2byteproj'))
    one, two = next(dest.glob('*.mp4')), next(dest.glob('*.wav'))
    assert 0 < two.stat().st_size < sound.stat().st_size
    stable, part = one.stat(), two.stat()
    done = child('resume', original, dest)
    assert done.returncode == 0, (done.stdout, done.stderr)
    result = json.loads(done.stdout.strip().splitlines()[-1])
    print('restart', lost.stdout, result)
    assert result['reused'] == stable.st_size + part.st_size
    assert result['rate'] > 0 and result['free'] > 0 and result['left'] == 0
    assert result['estimate'] >= sound.stat().st_size-part.st_size
    assert stable.st_mtime_ns == one.stat().st_mtime_ns
    assert one.stat().st_ino == stable.st_ino and two.stat().st_ino == part.st_ino
    assert one.read_bytes() == main.read_bytes() and two.read_bytes() == sound.read_bytes()
    assert load_project(dest/'交付.2byteproj').cues[0].text == '合成'
    assert before == snapshot(original.parent)
    assert not list(dest.glob('*.part'))


@pytest.mark.parametrize('case', ['different_root', 'replacement', 'prefix', 'finished', 'foreign', 'name',
                                  'changed_original', 'same_size_source', 'same_size_replacement', 'missing', 'new_directory'])
def test_unproved_resume_never_writes(tmp_path, case):
    original, dest, main, sound = example(tmp_path)
    one, two = stop_second(original, dest)
    if case == 'different_root':
        alt = tmp_path/'other'
        shutil.copytree(dest, alt)
        dest = alt
    elif case == 'new_directory':
        saved = dest.with_name('old-original')
        dest.rename(saved)
        shutil.copytree(saved, dest)
    elif case == 'replacement':
        stage = tmp_path/'clone'
        shutil.copy2(two, stage)
        stage.replace(two)
    elif case in ('prefix', 'finished'):
        target = one if case == 'finished' else two
        s = target.stat()
        with target.open('r+b') as f:
            f.write(b'!')
        os.utime(target, ns=(s.st_atime_ns, s.st_mtime_ns))
    elif case == 'foreign':
        (dest/'keep.me').write_text('他人的文件')
    elif case == 'name':
        (dest/'交付.2byteproj').write_text('不可覆盖')
    elif case == 'changed_original':
        original.write_bytes(original.read_bytes()+b' ')
    elif case == 'same_size_source':
        s = sound.stat()
        sound.write_bytes(b'X'*s.st_size)
        os.utime(sound, ns=(s.st_atime_ns, s.st_mtime_ns))
    elif case == 'same_size_replacement':
        stage = tmp_path/'replace.wav'
        shutil.copy2(sound, stage)
        stage.replace(sound)
    else:
        one.unlink()
    before = snapshot(dest)
    with pytest.raises((ValueError, OSError)) as error:
        run(original, dest, resume=True)
    print(case, type(error.value).__name__, error.value)
    if case.startswith('same_size'):
        assert '重新复制' in str(error.value)
    assert snapshot(dest) == before


def test_concurrent_job_and_foreign_race(tmp_path):
    original, dest, _, _ = example(tmp_path)
    events = []
    def notify(progress):
        if progress.phase == '复制' and not events:
            events.append(progress)
            with pytest.raises(ValueError, match='正在运行'):
                run(original, dest, resume=True)
        if progress.phase == '复核来源':
            (dest/'foreign.txt').write_text('keep')
    with pytest.raises(ValueError, match='其他文件'):
        run(original, dest, notify=notify)
    assert events and (dest/'foreign.txt').read_text() == 'keep'
    assert not list(dest.glob('*.2byteproj'))


def test_final_publication_failure_resumes_without_rewriting_finished_files(tmp_path, monkeypatch):
    original, dest, main, sound = example(tmp_path)
    def fail(old, new):
        assert old.is_file() and not new.exists()
        raise OSError('simulated device removal')
    with monkeypatch.context() as patch:
        patch.setattr(transfer, '_no_replace', fail)
        with pytest.raises(OSError, match='device removal'):
            run(original, dest)
    assert not list(dest.glob('*.2byteproj'))
    done = next(dest.glob('*.mp4')).stat()
    target = run(original, dest, resume=True)
    assert next(dest.glob('*.mp4')).stat().st_mtime_ns == done.st_mtime_ns
    assert load_project(target).media.path == str(next(dest.glob('*.mp4')))


def test_same_size_change_after_copy_before_publish(tmp_path):
    original, dest, main, _ = example(tmp_path)
    def modify(event):
        if event.phase == '重开工程':
            s = main.stat()
            with main.open('r+b') as f:
                f.write(b'!')
            os.utime(main, ns=(s.st_atime_ns, s.st_mtime_ns))
    with pytest.raises(ValueError, match='重新复制'):
        run(original, dest, notify=modify)
    assert not list(dest.glob('*.2byteproj'))


def test_probe_completion_across_sessions_is_not_an_edit(tmp_path):
    original, dest, _, _ = example(tmp_path)
    stop_second(original, dest)
    payload = json.loads(original.read_bytes())
    payload['media_pool'][0]['audio_metadata'].update(
        stream_index=1, source_start_ms=0, sample_timeline_origin_ms=0, streams=[{'ordinal': 0, 'index': 1}])
    payload['media_pool'][1]['video_metadata'].update(width=0, height=0, fps=0.)
    target = deliver(payload, original, dest, lambda: False, resume=True)
    assert load_project(target).media_pool[0].audio_metadata['streams'][0]['index'] == 1


@pytest.mark.parametrize('change', ['stream', 'ordinal', 'text', 'gain', 'nested', 'metadata'])
def test_a_real_uncommitted_edit_cannot_resume_the_old_job(tmp_path, change):
    original, dest, _, _ = example(tmp_path)
    stop_second(original, dest)
    before = snapshot(dest)
    payload = json.loads(original.read_bytes())
    if change == 'stream':
        payload['audio_tracks'][0]['clips'][0]['stream_index'] = 2
    elif change == 'ordinal':
        payload['audio_tracks'][0]['stream_ordinal'] = 3
    elif change == 'text':
        payload['cues'][0]['text'] += ' changed'
    elif change == 'gain':
        payload['audio_tracks'][0]['clips'][0]['gain_db'] = -9
    elif change == 'nested':
        payload['studio_state']['nestedSequences'] = {'new': {'id': 'new', 'name': 'other'}}
    else:
        payload['media_pool'][0]['video_metadata']['generator'] = {'kind': 'shape'}
    with pytest.raises(ValueError, match='重新复制'):
        deliver(payload, original, dest, lambda: False, resume=True)
    assert before == snapshot(dest)


def test_remaining_capacity_is_checked_before_a_resume_can_append(tmp_path, monkeypatch):
    original, dest, _, sound = example(tmp_path)
    _, unfinished = stop_second(original, dest)
    before = snapshot(dest)
    required = sound.stat().st_size - unfinished.stat().st_size
    from types import SimpleNamespace
    with monkeypatch.context() as m:
        m.setattr(shutil, 'disk_usage', lambda _: SimpleNamespace(free=transfer.RESERVE + required - 1))
        with pytest.raises(OSError, match='空间不足'):
            run(original, dest, resume=True)
    assert snapshot(dest) == before
    result = run(original, dest, resume=True)
    assert result.exists() and sound.read_bytes() == unfinished.read_bytes()


def test_record_from_another_profile_and_a_fake_marker_grant_nothing(tmp_path, monkeypatch):
    original, dest, _, _ = example(tmp_path)
    stop_second(original, dest)
    fake = dest/'portable.json'
    fake.write_text(json.dumps({'owner': '2ByteASR', 'permission': True, 'root': str(dest)}))
    before = snapshot(dest)
    monkeypatch.setattr('twobyteasr.studio.portable_delivery.studio_data_root', lambda: tmp_path/'fresh-user')
    with pytest.raises(ValueError, match='找不到'):
        run(original, dest, resume=True)
    assert snapshot(dest) == before


def test_restarted_after_staging_keeps_verified_metadata_and_rechecks_bytes(tmp_path, monkeypatch):
    original, dest, _, _ = example(tmp_path)
    def interrupt(old, new):
        raise OSError('last step')
    with monkeypatch.context() as m:
        m.setattr(transfer, '_no_replace', interrupt)
        with pytest.raises(OSError, match='last step'):
            run(original, dest)
    ready = next(dest.glob('*.part')).read_bytes()
    data = json.loads(original.read_bytes())
    data['media_pool'][0]['audio_metadata'].update(streams=[{'index': 1}], stream_index=1)
    final = deliver(data, original, dest, lambda: False, resume=True)
    assert final.read_bytes() == ready
    assert json.loads((dest/'交付清单.json').read_bytes())['project_sha256'] == transfer.digest(ready)


def test_whole_background_metadata_batch_before_or_after_a_restart(tmp_path):
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    from twobyteasr.studio.portable_delivery import _edit_identity
    from copy import deepcopy
    original, dest, _, _ = example(tmp_path)
    stop_second(original, dest)
    old = json.loads(original.read_bytes())
    current = deepcopy(old)
    facts = dict(width=320, height=180, fps=25., has_video=True, has_audio=True,
                 audio_streams=[{'ordinal': 0, 'index': 1, 'channels': 2}], sample_rate=48000,
                 channels=2, source_start_ms=120., sample_timeline_origin_ms=80.)
    video, audio = StudioMediaPoolPanel._metadata_dicts(facts)
    current['media_pool'][0]['video_metadata'].update(video)
    current['media_pool'][0]['audio_metadata'].update(audio)
    assert _edit_identity(old) == _edit_identity(current)
    assert _edit_identity(dict(old, media_pool=[dict(old['media_pool'][0], duration_ms=1200),
                                                old['media_pool'][1]])) != _edit_identity(current)
    target = deliver(current, original, dest, lambda: False, resume=True)
    imported = load_project(target)
    assert imported.media_pool[0].audio_metadata['streams'] == facts['audio_streams']
    assert imported.media_pool[0].audio_metadata['channels'] == 2


if __name__ == '__main__':
    op, path, directory = sys.argv[1:]
    folder = Path(directory)
    def abort():
        if partial(folder):
            print('interrupted process', os.getpid(), flush=True)
            os._exit(37)
        return False
    rows = []
    run(Path(path), folder, stop=abort if op == 'interrupt' else lambda: False,
        resume=op == 'resume', notify=rows.append)
    print(json.dumps(dict(pid=os.getpid(), reused=rows[-1].reused, rate=rows[-1].rate,
                          free=rows[-1].free, left=rows[-1].remaining,
                          estimate=next(p.remaining for p in rows if p.phase == '空间核对'))))
