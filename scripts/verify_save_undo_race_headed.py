"""Real-window check: undo while Ctrl+S or the recovery autosave is being written (2026-12-09).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/save_undo_race_audit.py`` on a generated
project of 20 captions on the sample clip: after each race, leaving the project asks to save when
the file differs from the screen, and otherwise reopening shows the screen. Offline; no AI.

    python -X utf8 scripts/verify_save_undo_race_headed.py --output <project>/tmp/<new folder> --timeout 300
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from verify_caption_transform_keyframes_headed import main

COUNT = 20


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.app.sample_project import SAMPLE_SECONDS, ensure_sample_project, sample_root
    from twobyteasr.projects.studio_project import project_from_runtime_cues, save_project
    ensure_sample_project()
    step = SAMPLE_SECONDS / COUNT
    cues = [SimpleNamespace(cue_id=f'asr-{index}', start=index * step, end=index * step + step * .9,
                            text=f'第 {index + 1} 句原来的字', speaker='S00') for index in range(COUNT)]
    project = project_from_runtime_cues(sample_root() / '范例影片.mp4', cues,
                                        generation_metadata={'language': {'code': 'zh', 'requested': 'zh'}})
    path = out / 'projects' / 'save-undo-race' / 'save-undo-race.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


if __name__ == '__main__':
    raise SystemExit(main('save-undo-race', _fixture, __doc__))
