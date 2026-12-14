"""Real-window check of the 2026-12-12 self-repair work: what the user sees when something went wrong.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated
data folder and runs ``twobyteasr/acceptance/self_healing_audit.py``: a settings file cut short, a
project cut short, a result with unfinished steps, and an export whose encoder hangs. Offline; no AI;
the user's own data, pointer and desktop are not touched. The output goes under the project's ``tmp/``.

    python -X utf8 scripts/verify_self_healing_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 12


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.acceptance.completion_todo_audit import build_tasks
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from verify_caption_transform_keyframes_headed import _fixture as sample
    import verify_smooth_dialogs_bunny_headed as shared
    import os
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    os.environ['PATH'] = os.pathsep.join([str(ffmpeg.parent), os.environ['PATH']])
    folder = out / 'projects' / 'damaged'
    folder.mkdir(parents=True)
    media = folder / 'film.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=1280x720:r=30:d={SECONDS}', '-f', 'lavfi',
                    '-i', f'sine=f=440:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-shortest', str(media)], check=True, timeout=120)
    project = SubtitleProject(StudioMedia(str(media), duration_ms=SECONDS * 1000), speakers=[StudioSpeaker('S00')],
                              cues=[StudioCue(f'c{n}', n * 2000 + 100, n * 2000 + 1800, f'第 {n + 1} 句字幕', speaker_id='S00')
                                    for n in range(6)])
    damaged = save_project(project, folder / 'damaged.2byteproj')
    project.cues[0].text = '第二次保存'
    save_project(project, damaged)
    raw = Path(damaged).read_bytes()
    Path(damaged).write_bytes(raw[:len(raw) // 2])                           # a save the power cut short

    # A recognition whose line breaking and word times did not finish.
    (out / 'tasks').mkdir()
    (_name, busy, report_path), _quiet = build_tasks(out / 'tasks')
    report = json.loads(report_path.read_text('utf-8'))
    report['review_items'] += [dict(category='断句待重试', detail='AI 断句请求失败，保留了识别原句', timestamp=0.0, text='', severity='warning'),
                               dict(category='字级对齐失败', detail='对齐模型没有返回结果', timestamp=0.0, text='', severity='warning')]
    report['result']['grouping_pending'] = [dict(batch_id='whole-1', source_segment_ids=[1, 2], start=0, end=6,
                                                 reason='grouping_stage_failed')]
    report_path.write_text(json.dumps(report, ensure_ascii=False), 'utf-8')

    ass = out / 'caption.ass'
    ass.write_text('[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n[V4+ Styles]\nFormat: Name, Fontname, '
                   'Fontsize, PrimaryColour, OutlineColour, Outline, Alignment, MarginV\nStyle: Default,Arial,48,&H00FFFFFF,'
                   '&H00000000,2,2,40\n\n[Events]\nFormat: Layer, Start, End, Style, Text\n'
                   'Dialogue: 0,0:00:00.00,0:00:04.00,Default,caption\n', 'utf-8')
    (out / 'exports').mkdir()

    # Acceptance runs read their settings from the output folder's config/.
    config = out / 'config'
    config.mkdir(parents=True, exist_ok=True)
    settings = config / '2byteasr_settings.json'
    good = json.dumps(shared.SETTINGS, ensure_ascii=False, indent=2)
    settings.with_name(settings.name + '.last-good').write_text(good, 'utf-8')
    settings.write_text(good[:len(good) // 2], 'utf-8')
    (out / 'self-healing.json').write_text(json.dumps(dict(
        settings=str(settings), model=shared.SETTINGS['models']['qwen_asr_api_model'], damaged=str(damaged), cues=6,
        busy=str(busy), busy_report=str(report_path), busy_media=str(out / 'tasks' / 'busy.mp4'), media=str(media),
        ass=str(ass), exports=str(out / 'exports'), ffmpeg=str(ffmpeg)), ensure_ascii=False, indent=1), 'utf-8')
    return sample(out, tools)


def main() -> int:
    from verify_caption_transform_keyframes_headed import main as run
    return run(scenario='self-healing', build=_fixture, about=__doc__)


if __name__ == '__main__':
    raise SystemExit(main())
