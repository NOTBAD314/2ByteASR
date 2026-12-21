"""Real-window check of the 12-21 evening daily: 新手教学, 问问兔白 beside the window, the one-box term library.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/daily_20261221c_audit.py`` on a copied sample project of 250 captions by two people.
Offline and without an AI request; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261221c_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 400
    python -X utf8 scripts/verify_daily_20261221c_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

import sys
from pathlib import Path

from verify_caption_transform_keyframes_headed import _fixture, main
from verify_daily_20261210_headed import _data_on_drive_letter


def _two_people(out: Path, tools: Path) -> Path:
    from twobyteasr.acceptance.daily_20261221c_audit import THINGS
    from twobyteasr.projects.studio_project import StudioSpeaker, load_project, save_project
    path = _fixture(out, tools)
    project = load_project(path)
    project.speakers = [StudioSpeaker('S01', '小春'), StudioSpeaker('S02', '小夏')]
    for number, cue in enumerate(project.cues):
        cue.speaker_id = ('S01', 'S02')[number // 3 % 2]
    for cue, (thing, _word) in zip(project.cues, THINGS):          # captions a translation can be told apart by
        cue.text = f'{thing}掉在地上了'
    project.validate()
    return save_project(project, path)


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261221c', _two_people, __doc__))
