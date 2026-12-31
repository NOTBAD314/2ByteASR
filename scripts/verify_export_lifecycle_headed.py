"""Real-window check: nothing of an export stays when it fails, is cancelled and is asked for again.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs the
``export-lifecycle`` acceptance scenario (``twobyteasr/acceptance/export_lifecycle_audit.py``) on two 8 s 1080p60 projects made here:
``turned`` (a rotation, an object mask and captions: the card's effect route) and ``captioned`` (captions only). Offline, about four minutes.
Take the card lock first: it encodes on the card twelve times.

    python -X utf8 scripts/verify_export_lifecycle_headed.py --output <project>/tmp/<new folder> [--timeout 600] [--without-vulkan]

``--without-vulkan`` takes the route of a computer whose card offers no Vulkan device, so two versions can be compared on the same route.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS, RATE = 8, 60      # the shortest film the card's effect route takes in two lanes
VULKAN = '--without-vulkan' not in sys.argv


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import normalize_clip_effects, project_from_runtime_cues, save_project
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    import verify_smooth_dialogs_bunny_headed as shared
    ffmpeg = next(path for path in (tools / 'ffmpeg' / 'bin' / 'ffmpeg.exe', tools / 'ffmpeg' / 'ffmpeg.exe') if path.is_file())
    media = out / 'media' / 'film.mp4'
    media.parent.mkdir(parents=True)
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r={RATE}:d={SECONDS}', '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}',
                    '-c:v', 'libx264', '-preset', 'veryfast', '-g', '60', '-pix_fmt', 'yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
                    '-c:a', 'aac', '-shortest', str(media)], check=True, timeout=300, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [SimpleNamespace(cue_id=f'cue-{index}', start=index * 2.0 + .2, end=index * 2.0 + 1.8, text=f'第 {index + 1} 句：导出中途失败以后再导出', speaker='S00') for index in range(SECONDS // 2)]
    paths = []
    for name in ('turned', 'captioned'):
        project = project_from_runtime_cues(media, cues, generation_metadata={'language': {'code': 'zh', 'requested': 'zh'}})
        if name == 'turned':
            clip = project.video_tracks[0].clips[0]
            clip.effects = normalize_clip_effects(dict(clip.effects, video_keyframes={'rotation': [[0, 0, 'linear'], [SECONDS * 1000, 20, 'linear']]},
                                                       object_masks=[dict(ObjectMask.new(0, Shape.box('ellipse', (.1, .1, .4, .4)), SECONDS * 1000).to_dict(), use='replace')]))
        path = out / 'projects' / name / f'{name}.2byteproj'
        path.parent.mkdir(parents=True)
        paths.append(save_project(project, path))
    exports = out / 'exports'
    exports.mkdir()
    config = out / 'profile' / 'config'
    config.mkdir(parents=True, exist_ok=True)
    (config / '2byteasr_settings.json').write_text(json.dumps(shared.SETTINGS, ensure_ascii=False, indent=2), 'utf-8')
    (out / 'export-lifecycle.json').write_text(json.dumps(dict(projects=[str(path) for path in paths], exports=str(exports), frames=SECONDS * RATE, cancel_after=120, limit=240, vulkan=VULKAN), ensure_ascii=False, indent=1), 'utf-8')
    return paths[0]


def main() -> int:
    from verify_caption_transform_keyframes_headed import main as run
    sys.argv = [word for word in sys.argv if word != '--without-vulkan']
    return run(scenario='export-lifecycle', build=_fixture, about=__doc__)


if __name__ == '__main__':
    raise SystemExit(main())
