"""Only an export's own pieces may be cleaned, including after a crash."""
from pathlib import Path
import os

import pytest

from twobyteasr.exports import export_scratch as scratch


def put(path, body=b'fixture'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def abandoned(notes, monkeypatch):
    monkeypatch.setattr(scratch, 'owner_alive', lambda _: False)
    monkeypatch.setattr(scratch, 'encoder_uses', lambda _: False)
    scratch.recover(notes=notes)


@pytest.mark.parametrize('kind', scratch.FOLDERS)
def test_foreign_project_survives_normal_exit_and_restart(tmp_path, monkeypatch, kind):
    output = put(tmp_path / 'final.mp4', b'published')
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(output, kind, notes=notes) as folder:
        project = put(folder / 'user-project.2byteproj')
        record, = notes.glob('*.json')
        body = record.read_bytes()
    assert project.read_bytes() == b'fixture' and record.read_bytes() == body
    abandoned(notes, monkeypatch)
    assert project.read_bytes() == b'fixture' and record.read_bytes() == body
    assert output.read_bytes() == b'published'


@pytest.mark.parametrize('kind, name', [
    ('.parallel-video-', 'inner/segment.mp4'),
    ('.native-effects-', 'deep/piece.mkv'),
    ('.cuda-effects-', 'part.nut'),
])
def test_generic_media_names_are_not_ownership_proof(tmp_path, monkeypatch, kind, name):
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'film.mp4', kind, notes=notes) as folder:
        unknown = put(folder / name)
        record, = notes.glob('*.json')
    assert unknown.is_file() and record.exists()
    abandoned(notes, monkeypatch)
    assert unknown.read_bytes() == b'fixture' and record.exists()


@pytest.mark.parametrize('kind, names', [
    ('.parallel-video-', ('segment-000.mp4', 'video.ffconcat', 'continuous-audio.mka', 'audio-source.mp4',
                          'continuous-audio.ffgraph', 'output.partial.mp4', 'nv-2-1.txt', 'tmp1a2b3c4d/cuts.ffconcat')),
    ('.static-captions-', ('caption-4.png', 'captions-48.ffconcat', 'scene-' + 'a'*24 + '.png', 'native.ass',
                           'caption-stream.json', 'output.mkv', 'captions.ffgraph')),
    ('.cuda-effects-', ('cuda-lane-1.nut', 'cuda-captions-32.ffgraph', 'mix-0001.w64', 'mix-0001.ffgraph')),
    ('.gpu-index-', ('video-0.mp4',)),
    ('.native-effects-', ('alpha.pgm', 'foreground.ass', 'tmpa1234567.hook', 'tmpa1234567.spv/program-' + '0'*16,
                          'caption-layers.nut', 'caption-layers-' + 'f'*64 + '.sha256')),
    ('.2byteasr-audio-', ('audio.flac',)),
    ('2byteasr-advanced-', ('recipe.json', 'html-segments.json', 'still-2-crop.png', 'moving-overlays.ffconcat',
                            'native-subtitles.ass', 'overlay-seg0-0-200.mov', 'overlay-native-1-2.mov')),
    ('.export-audio-', ('mix-0002.w64', 'graph.ffgraph', 'colour.mkv', 'tempo-0.wav')),
    ('.studio-fast-', ('plan.json', 'movie.mp4')),
])
def test_generated_pieces_and_only_their_receipt_are_retired(tmp_path, kind, names):
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'film.mp4', kind, notes=notes) as folder:
        for name in names:
            put(folder / name)
    assert not folder.exists() and not list(notes.iterdir())


@pytest.mark.parametrize('problem', ['unknown_child', 'wrong_route', 'hard_link', 'reparse'])
def test_refusal_keeps_the_entire_group_and_its_receipt(tmp_path, monkeypatch, problem):
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'out.mp4', '.parallel-video-', notes=notes) as folder:
        segment = put(folder / 'segment-000.mp4')
        if problem == 'hard_link':
            os.link(segment, tmp_path / 'kept.mp4')
        elif problem == 'unknown_child':
            put(folder / 'tmp1a2b3c4d' / 'user.mkv')
        elif problem == 'wrong_route':
            put(folder / 'audio.flac')
        else:
            from types import SimpleNamespace
            original = Path.lstat
            def marked(path):
                info = original(path)
                return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400) if path == segment else info
            monkeypatch.setattr(Path, 'lstat', marked)
    abandoned(notes, monkeypatch)
    assert segment.read_bytes() == b'fixture' and len(list(notes.glob('*.json'))) == 1


def test_replacement_during_cleanup_cannot_be_unlinked(tmp_path, monkeypatch):
    original = Path.unlink
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'out.mp4', '.parallel-video-', notes=notes) as folder:
        pieces = {put(folder / f'segment-{i:03}.mp4') for i in range(2)}
        replacement = put(tmp_path / 'new.mp4', b'user file')
        def changed(path, **kw):
            if path in pieces and replacement.exists():
                replacement.replace(next(iter(pieces - {path})))
            original(path, **kw)
        monkeypatch.setattr(Path, 'unlink', changed)
    assert [p.read_bytes() for p in pieces if p.exists()] == [b'user file']
    assert len(list(notes.glob('*.json'))) == 1


def test_retry_does_not_adopt_a_replacement(tmp_path, monkeypatch):
    original = Path.unlink
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'out.mp4', '.parallel-video-', notes=notes) as folder:
        piece = put(folder / 'segment-000.mp4')
        new = put(tmp_path / 'user.mp4', b'unrelated')
        def occupied(path, **kw):
            if path == piece and new.exists():
                new.replace(piece)
                raise PermissionError('busy')
            original(path, **kw)
        monkeypatch.setattr(Path, 'unlink', occupied)
    assert piece.read_bytes() == b'unrelated' and len(list(notes.glob('*.json'))) == 1


def test_changed_receipt_is_not_removed(tmp_path):
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'out.mp4', '.studio-fast-', notes=notes) as folder:
        piece = put(folder / 'movie.mp4')
        record, = notes.glob('*.json')
        put(tmp_path / 'other.json', b'changed receipt').replace(record)
    assert piece.is_file() and record.read_bytes() == b'changed receipt'


def test_other_directory_in_the_same_place_is_not_adopted(tmp_path, monkeypatch):
    notes = tmp_path / 'notes'
    with scratch.temporary_artifact(tmp_path / 'out.mp4', '.gpu-index-', notes=notes) as folder:
        folder.rename(tmp_path / 'elsewhere')
        replacement = put(folder / 'video-0.mp4')
    abandoned(notes, monkeypatch)
    assert replacement.read_bytes() == b'fixture' and len(list(notes.glob('*.json'))) == 1
