"""Real-window check of the 12-15b daily: 兔白 cuts a stretch, remembers it, makes 花字 and takes it back.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/daily_20261215b_audit.py``. It talks to the real DeepSeek Flash: about a dozen paid
requests (around US$0.02) with the key saved on this computer. The key is handed to the app's own process in memory and
never written. Everything else is offline data; the user's projects, pointer and desktop are not touched.

    python -X utf8 scripts/verify_daily_20261215b_headed.py --output <project>/tmp/<new folder> --timeout 500
    python -X utf8 scripts/verify_daily_20261215b_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]


def _online(key, software):
    """The shared harness points the proxies at a dead port: this one scenario may reach the text model."""
    import isolated_windows_desktop
    run = isolated_windows_desktop.run_on_desktop

    def with_model(command, *, env, **kwargs):
        env = {k: v for k, v in env.items() if k.upper() not in ('HTTP_PROXY', 'HTTPS_PROXY')}
        env['DEEPSEEK_API_KEY'] = key
        if software:
            env['TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO'] = '1'
        return run(command, env=env, **kwargs)

    isolated_windows_desktop.run_on_desktop = with_model


def _saved_key():
    """Read before main() isolates the environment."""
    from twobyteasr.providers import llm_config
    key = llm_config.read_scoped_api_key('deepseek', 'https://api.deepseek.com')[0]
    if not key:
        raise SystemExit('没有读到 DeepSeek 的 Key：请先在 2ByteASR 的 AI 设置里设好。')
    return key


def _fixture(out: Path, tools: Path) -> Path:
    from types import SimpleNamespace
    from twobyteasr.acceptance.bunny_hands_cases import LINES
    from twobyteasr.app.sample_project import _make_video
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence
    folder = out / 'projects' / 'bunny'
    folder.mkdir(parents=True)
    media = folder / 'clip.mp4'
    _make_video(media)
    cues = [SimpleNamespace(cue_id=str(i), start=a, end=b, speaker=s, text=t) for i, (a, b, s, t) in enumerate(LINES, 1)]
    project = project_from_runtime_cues(media, cues, generation_metadata={'language': {'code': 'zh'}})
    sequence = ensure_edit_sequence(project)
    sequence.video_track_locked = False
    project.edit_sequence = sequence.to_dict()
    for track in project.video_tracks:
        track.locked = False
    return Path(save_project(project, folder / ('bunny' + PROJECT_SUFFIX)))


if __name__ == '__main__':
    from verify_caption_transform_keyframes_headed import main
    from verify_daily_20261210_headed import _data_on_drive_letter
    key = _saved_key()
    _data_on_drive_letter(sys.argv)
    software = '--software-video' in sys.argv           # this machine's graphics device does not start
    sys.argv = [a for a in sys.argv if a != '--software-video']
    _online(key, software)
    raise SystemExit(main('daily-20261215b', _fixture, __doc__))
