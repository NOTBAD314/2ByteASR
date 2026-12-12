import os
from pathlib import Path
import subprocess
import sys


def test_only_abandoned_artifacts_of_the_exact_export_are_cleaned(tmp_path, monkeypatch):
    from twobyteasr.exports.export_scratch import recover, temporary_artifact
    notes = tmp_path / 'queue-state'
    output = tmp_path / 'master.mp4'
    output.write_bytes(b'keep final output')
    foreign = tmp_path / '.video-composition-unknown'
    foreign.mkdir()
    (foreign / 'video.mkv').write_text('keep')
    script = """
import os, sys
from pathlib import Path
from twobyteasr.exports.export_scratch import temporary_artifact
out, notes = map(Path,sys.argv[1:])
with temporary_artifact(out, 'partial', notes=notes) as p, temporary_artifact(out,'composition',notes=notes) as folder:
    p.write_bytes(b'incomplete')
    (folder / 'video.mkv').write_bytes(b'incomplete')
    os._exit(19)
"""
    with temporary_artifact(output, 'partial', notes=notes) as live:
        assert subprocess.run([sys.executable,'-c',script,str(output),str(notes)],timeout=12).returncode==19
        assert len(list(notes.glob('*.json')))==3
        recover(notes=notes)
        assert live.is_file() and len(list(notes.glob('*.json')))==1
    assert output.read_bytes()==b'keep final output'
    assert (foreign/'video.mkv').read_text()=='keep'
    assert not list(tmp_path.glob('.*.partial.mp4'))
    assert list(tmp_path.glob('.video-composition-*')) == [foreign]


def test_extra_files_inside_temporary_folder_are_preserved(tmp_path):
    from twobyteasr.exports.export_scratch import temporary_artifact
    notes = tmp_path / 'queue-state'
    with temporary_artifact(tmp_path/'master.mp4', 'composition', notes=notes) as folder:
        authored = folder / 'my-file.wav'
        authored.write_bytes(b'private')
    assert authored.read_bytes() == b'private' and list(notes.glob('*.json'))
