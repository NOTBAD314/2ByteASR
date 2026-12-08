"""Real-window check of what 1.2.3 adds on top of the 2026-12-08 14:42 daily.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/release_123_audit.py`` on a generated
project of 90 captions and 35 speaker labels. Offline; no AI.

    python -X utf8 scripts/verify_release_123_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from verify_caption_transform_keyframes_headed import main


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.speaker_organization import apply_new_project_policy
    from twobyteasr.recognition.speaker_roles import KEY, decide
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot
    folder = out / 'projects' / 'release-123'
    folder.mkdir(parents=True)
    labels = ['S01'] * 56 + [f'S{n:02d}' for n in range(35) if n != 1]
    rows = [dict(speaker=label, start=i * 1.5, end=i * 1.5 + 1.2, text=f'他说这是第 {i} 句台词', utterance_id=i + 1)
            for i, label in enumerate(labels)]
    seconds = int(len(rows) * 1.5) + 5
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=1280x720:r=30:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-g', '30', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / 'clip.mp4')],
                   check=True, timeout=200, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [StudioCue(f'c{i}', round(r['start'] * 1000), round(r['end'] * 1000), r['text'], speaker_id=r['speaker'])
            for i, r in enumerate(rows)]
    project = SubtitleProject(StudioMedia(str(folder / 'clip.mp4'), duration_ms=seconds * 1000, width=1280, height=720),
                              speakers=[StudioSpeaker(label, label) for label in dict.fromkeys(labels)], cues=cues)
    snapshot = candidate_snapshot(rows, source='filetrans')
    snapshot['allow_raw_recovery'] = False
    project.generation_metadata['speaker_recovery'] = snapshot
    apply_new_project_policy(project)
    project.studio_state[KEY] = decide(project, manual={}, cap=2)
    project.validate()
    return save_project(project, folder / 'release-123.2byteproj')


if __name__ == '__main__':
    raise SystemExit(main('release-123', _fixture, __doc__))
