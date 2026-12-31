"""Round trip a copy through the last daily's own reader/writer and the Studio 2 writer."""
import json
import os
from pathlib import Path
import subprocess
import sys


TREE = Path(__file__).resolve().parents[1]
DAILY = TREE.parent / 'r2-base-daily'
OLD_HEAD = '629603ffe98e2bd9faf165baa312c12ddcd47c72'
TIMES = ('timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms')


def _daily_worker():
    # A fresh interpreter. Install the same audit fences before importing the old application.
    sys.path.insert(0, str(TREE / 'scripts'))
    import unified_sandbox
    unified_sandbox.TREE = DAILY
    home = unified_sandbox.install(os.environ['TWOBYTE_UNIFIED_HOME'])
    path = Path(sys.argv[2]).resolve()
    assert path.is_relative_to(home)
    from twobyteasr.projects import studio_project as old
    assert Path(old.__file__).resolve().is_relative_to(DAILY)
    if sys.argv[1] == 'create':
        old.save_project(old.SubtitleProject.from_dict(json.load(sys.stdin)), path)
    try:
        project = old.load_project(path)
    except old.ProjectValidationError as exc:
        if sys.argv[1] != 'probe':
            raise
        print(json.dumps({'refused': str(exc)}))
        return
    if sys.argv[1] == 'resave':
        destination = path.with_name('daily-resaved.2byteproj')
        old.save_project(project, destination)
        project = old.load_project(destination)
    print(json.dumps(project.to_dict()))


def _daily(path, action='read', payload=None):
    run = subprocess.run(
        [sys.executable, '-I', '-B', '-X', 'utf8', __file__, action, str(path)],
        input=json.dumps(payload), cwd=DAILY, text=True, encoding='utf8', timeout=30,
        env=dict(os.environ, TWOBYTE_UNIFIED_STUDIO='0'), capture_output=True,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def _content(data):
    def times(clip):
        return tuple(clip[k] for k in TIMES)

    return dict(
        captions=[(c['id'], c['text'], c['start_ms'], c['end_ms']) for c in data['cues']],
        translations=data['generation_metadata'].get('translations', {}),
        sequence=[times(s) for s in data['edit_sequence']['segments']],
        tracks={name: [(t['id'], c['id'], c['asset_id'], times(c)) for t in data[name] for c in t['clips']]
                for name in ('video_tracks', 'audio_tracks')},
        source=data['media']['path'],
    )


def test_copy_from_daily_edited_in_rust_then_read_and_saved_by_daily(tmp_path, monkeypatch):
    import pytest
    from tests.writer_desk import Desk, needs_writer, spoken
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.projects.studio_project import project_backup_path
    from twobyteasr.projects.unified_storage import save_compatible_copy
    from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
    from twobyteasr.studio.unified_open import editable_copy
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    needs_writer()
    if not DAILY.is_dir():
        pytest.skip('Requires the isolated daily checkout r2-base-daily')
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=DAILY, timeout=10, text=True).strip() == OLD_HEAD
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TUBAI_JOURNAL_MODE', 'native')
    movie = tmp_path / '原始素材.mp4'
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-nostdin', '-n', '-f', 'lavfi', '-i',
                    'color=blue:s=320x180:r=25:d=8', '-f', 'lavfi', '-i', 'sine=d=8:r=48000',
                    '-ac', '2', '-threads', '1', '-c:v', 'libx264', '-c:a', 'aac', str(movie)],
                   check=True, timeout=20)
    media_before = movie.read_bytes()
    seed = spoken(movie, [('a', 1500, 3000, [('旧稿', 1500, 3000)]),
                          ('b', 5000, 6600, [('第二句', 5000, 6600)])], count=2)
    seed['media']['duration_ms'] = seed['media_pool'][0]['duration_ms'] = 8000
    seed['edit_sequence']['source_duration_ms'] = 8000
    seed['cues'][0]['original_text'] = '旧稿'
    original = tmp_path / 'daily' / '原稿.2byteproj'
    original.parent.mkdir()
    old = _daily(original, 'create', seed)
    before = original.read_bytes()
    copy = editable_copy(original)
    assert not copy.samefile(original) and copy.read_bytes() == before
    desk = Desk(old, copy, rust=True)
    try:
        desk.reopen()  # load_project with the copied file's real disk identity
        assert _content(desk.fields()) == _content(old)
        rev = desk.session.client.revision
        desk.type(lambda p: SetCueFieldsCommand(p, 'a', {'text': '修订稿'}, '编辑字幕'),
                  lambda p: next(c for c in read_cues(p) if c.id == 'a'), '修订稿')
        desk.cut(0, 1000)
        desk.save()
        first = copy.read_bytes()
        assert first.startswith(b'2BYTES01')
        assert project_backup_path(copy).read_bytes() == before
        desk.push(lambda p: ManualTranslationCommand(p, next(c for c in read_cues(p) if c.id == 'b'), 'Second line'))
        assert desk.session.client.revision >= rev + 3
        expected = _content(desk.fields())
        assert expected['captions'] == [('a', '修订稿', 500, 2000), ('b', '第二句', 4000, 5600)]
        assert expected['translations'] == {'b': 'Second line'}
        assert expected['sequence'] == [(0, 3000, 1000, 4000), (3000, 7000, 4000, 8000)]
        for clips in expected['tracks'].values():
            assert [c[-1] for c in clips] == expected['sequence']
        head = desk.session.head
        desk.save(generation=2)
        checkpoint = copy.read_bytes()
        assert checkpoint.startswith(first) and len(checkpoint) > len(first)
        assert project_backup_path(copy).read_bytes() == first
        desk.reopen()
        assert desk.session.head == head and not desk.session.unmatched
        assert _content(desk.fields()) == expected
        assert desk.project.project_id == old['project_id']
    finally:
        desk.close()
    probe = _daily(copy, 'probe')
    assert 'could not read project' in probe['refused']
    print('Daily direct read:', probe['refused'])
    with pytest.raises(FileExistsError):
        save_compatible_copy(copy, original)
    portable = save_compatible_copy(copy, tmp_path / '兼容副本.2byteproj')
    for action in ('read', 'resave'):
        rollback = _daily(portable, action)
        assert _content(rollback) == expected
        assert rollback['project_id'] == old['project_id']
        assert rollback['asr_evidence'] == old['asr_evidence']
    assert _content(_daily(original)) == _content(old)
    assert original.read_bytes() == before
    assert movie.read_bytes() == media_before
    assert copy.read_bytes() == checkpoint


if __name__ == '__main__':
    _daily_worker()
