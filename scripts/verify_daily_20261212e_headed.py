"""Real-window check of the fifth 12-12 daily: the puppet's new card, MAI's long turns, static captions on the card.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261212e_audit.py``. Offline; the pointer and the user's desktop are not touched. The
layered character is the app's own mascot, written by ``scripts/puppet_samples/bunny_psd.py`` (PUPPET_SAMPLES names a folder
that already has ``bunny.psd``). ``--output`` has to be on a local disk: the card's caption route reads no network files.

    python -X utf8 scripts/verify_daily_20261212e_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 500
    python -X utf8 scripts/verify_daily_20261212e_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter

SECONDS = 20


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.caption_design.visual_design_graph import graph_from_style_recipe
    from twobyteasr.caption_style.style_recipe import StyleRecipe
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle, save_project
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261212e'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    f'gradients=s=1920x1080:r=60:d={SECONDS}:c0=0x16324f:c1=0x2f6f73:c2=0x5b4b8a:n=3:seed=7:speed=0.008',
                    '-f', 'lavfi', '-i', f'sine=frequency=220:sample_rate=48000:duration={SECONDS}', '-c:v', 'libx264', '-preset',
                    'ultrafast', '-pix_fmt', 'yuv420p', '-g', '60', '-c:a', 'aac', '-ac', '2', '-shortest', str(film)], check=True)
    samples = Path(os.environ.get('PUPPET_SAMPLES') or out / 'samples')
    if not (samples / 'bunny.psd').is_file():
        samples.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__).resolve().parent / 'puppet_samples' / 'bunny_psd.py'),
                        str(samples)], check=True, timeout=120)
    shutil.copyfile(samples / 'bunny.psd', folder / 'bunny.psd')
    style = SubtitleStyle('soft', '柔影', font_family='Source Han Sans SC', font_size=54, primary_color='#FFFFFFFF',
                          outline_width=4, shadow=0)
    recipe = StyleRecipe('柔影', engine='remotion', typography={'fontFamily': style.font_family, 'fontSize': 54},
                         motion={'mode': 'none'}, outline={'width': 4, 'shadow': dict(
                             enabled=True, color='#FF000000', opacity=.8, offset_x=5, offset_y=6, blur_radius=8)})
    recipe.visual_graph = graph_from_style_recipe(recipe).to_dict()
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=SECONDS * 1000, width=1920, height=1080), styles=[style],
                              cues=[StudioCue(f'c{n}', n * 1000, n * 1000 + 850, f'第 {n:02d} 条  大家好，我是兔白', style_id='soft')
                                    for n in range(SECONDS)])
    project.style_recipes['soft'] = recipe.to_dict()
    project.validate()
    return save_project(project, folder / 'daily-20261212e.2byteproj')


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261212e', _fixture, __doc__))
