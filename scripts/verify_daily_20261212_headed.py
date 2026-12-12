"""Real-window check of the 12-12 daily: motion workbench M5.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261212_audit.py``. Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261212_headed.py --output <project>/tmp/<new folder> --timeout 400
    python -X utf8 scripts/verify_daily_20261212_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from pathlib import Path
import subprocess

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.acceptance.daily_20261212_audit import FILM, LAST, PAIRS, SIZE
    from twobyteasr.caption_style.effect_dsl import validate_effect
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle, save_project
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261212'
    folder.mkdir(parents=True)
    film = folder / 'still.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'color=c=0x%02x%02x%02x:s=%dx%d:r=30:d=12' % (*FILM, *SIZE), '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
                    '-t', '12', '-vf', 'scale=out_color_matrix=bt709:out_range=tv', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-colorspace', 'bt709',
                    '-color_primaries', 'bt709', '-color_trc', 'bt709', '-g', '30', '-c:a', 'aac', str(film)], check=True)
    rows, styles = [], [SubtitleStyle('default', '默认', font_size=64, shadow=0)]
    for number, (text, font, moving, still) in enumerate(PAIRS):
        styles.append(SubtitleStyle(f's{number}', font, font_family=font, font_size=64, shadow=0))
        rows += [(text, f's{number}', moving, 'rise'), (text, f's{number}', still, 'none')]
    rows.append((LAST, 'default', 8000, 'rise'))
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=12000, width=SIZE[0], height=SIZE[1]), styles=styles,
                              cues=[StudioCue(f'c{n}', at, at + 1990, text, style_id=style, effect_id=effect)
                                    for n, (text, style, at, effect) in enumerate(rows)])
    project.effects['rise'] = validate_effect({'entry': {'type': 'char_rise'}, 'exit': {'type': 'none'}})
    project.render_settings.update(play_res_x=SIZE[0], play_res_y=SIZE[1])
    project.validate()
    return save_project(project, folder / 'daily-20261212.2byteproj')


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261212', _fixture, __doc__))
