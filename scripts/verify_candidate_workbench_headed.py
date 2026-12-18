"""Real-window check of 「字幕候选作品工作台」: three made-up candidates over the user's own film, no AI request.

Starts the real app (this source tree) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/candidate_workbench_audit.py``. The film, the candidates' designs and their 144 transparent
frames are drawn here; the two revision routes and the renderer are stand-ins in the audit, everything between a click
and them is the app's own. Offline. ``--software-video`` is for a machine whose graphics device does not start.

    python -X utf8 scripts/verify_candidate_workbench_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]
FONTS = ROOT / 'assets' / 'fonts'
WORDS = '这一镐下去，全是金子！'
SIZE, FRAMES = (960, 540), 144


def _scene():
    """An evening over a mine: sky, sun, hills, ground in blocks, two lamps."""
    import random
    from PIL import Image, ImageDraw
    rng, side = random.Random(7), 4
    wide, high = 320, 180
    picture = Image.new('RGB', (wide, high))
    draw = ImageDraw.Draw(picture)
    stops = ((38, 24, 74), (92, 48, 110), (196, 92, 92), (246, 164, 96))
    for y in range(120):
        at = y / 120 * (len(stops) - 1)
        low, part = stops[int(at)], at - int(at)
        top = stops[min(int(at) + 1, len(stops) - 1)]
        draw.line((0, y, wide, y), fill=tuple(round(a + (b - a) * part) for a, b in zip(low, top)))
    draw.ellipse((204, 56, 250, 102), fill=(255, 226, 150))
    for x in range(wide):
        draw.line((x, 92 + 12 * math.sin(x / 38) + 5 * math.sin(x / 11), x, 130), fill=(78, 44, 92))
    for x in range(0, wide, 8):
        ground = 118 + 8 * (x // 8 % 13 < 4)
        for y in range(ground, high, 8):
            base = (106, 70, 46) if y < 150 else (74, 72, 92)
            shade = rng.randint(-12, 12)
            draw.rectangle((x, y, x + 7, y + 7), fill=tuple(max(0, min(255, part + shade)) for part in base), outline=tuple(part - 18 for part in base))
            if rng.random() < .05:
                draw.rectangle((x + 2, y + 3, x + 4, y + 5), fill=(250, 200, 70))
        draw.rectangle((x, ground, x + 7, ground + 2), fill=(96, 168, 62))
    for x, y in ((206, 150), (268, 158)):
        draw.ellipse((x - 13, y - 13, x + 13, y + 13), fill=(120, 80, 54))
        draw.rectangle((x - 2, y - 3, x + 2, y + 3), fill=(255, 196, 84))
    return picture.resize((wide * side, high * side), Image.Resampling.NEAREST)


def _lettering(face, size, fill, outline, width, plate=None, lit=None):
    """The caption as one picture: filled, outlined, perhaps glowing or on a plate."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    font = ImageFont.truetype(str(FONTS / face), size)
    pad = 34
    box = font.getbbox(WORDS, stroke_width=width)
    area = (box[2] - box[0] + 2 * pad, box[3] - box[1] + 2 * pad)
    place = (pad - box[0], pad - box[1])

    def mask(stroke):
        found = Image.new('L', area)
        ImageDraw.Draw(found).text(place, WORDS, font=font, fill=255, stroke_width=stroke)
        return found
    letters, around = mask(0), mask(width)
    picture = Image.new('RGBA', area)
    if plate:
        ground, edge = plate
        ImageDraw.Draw(picture).rounded_rectangle((6, 8, area[0] - 7, area[1] - 9), 12, fill=ground, outline=edge, width=6)
    if lit:
        glow = Image.new('RGBA', area, lit)
        glow.putalpha(around.filter(ImageFilter.GaussianBlur(9)))
        picture.alpha_composite(glow)
    if outline:
        edge = Image.new('RGBA', area, outline)
        edge.putalpha(around)
        picture.alpha_composite(edge)
    surface = Image.new('RGBA', area)
    draw = ImageDraw.Draw(surface)
    for y in range(area[1]):
        part = min(1., max(0., (y - pad) / max(1, area[1] - 2 * pad)))
        draw.line((0, y, area[0], y), fill=tuple(round(a + (b - a) * part) for a, b in zip(*fill)) + (255,))
    surface.putalpha(letters)
    picture.alpha_composite(surface)
    return picture


def _frames(art, folder, enter, leave, build, resolve):
    from PIL import Image
    folder.mkdir(parents=True)
    left, top = (SIZE[0] - art.width) // 2, SIZE[1] - 24 - art.height
    for index in range(FRAMES):
        ms, pose, alpha = index * 1000 / 24, 0., 1.
        if ms < build:
            away = (1 - ms / build) ** 2
            pose, alpha = enter * away, 1 - away
        elif ms > 6000 - resolve:
            away = ((ms - 6000 + resolve) / resolve) ** 2
            pose, alpha = leave * away, 1 - away
        else:
            pose = 2 * math.sin((ms - build) / 600)
        frame = Image.new('RGBA', SIZE)
        frame.paste(art, (left, round(top + pose)))
        if alpha < 1:
            frame.putalpha(frame.getchannel('A').point(lambda value: int(value * alpha)))
        frame.save(folder / f'{index:04}.png', compress_level=1)
    return [left, top, left + art.width, top + art.height]


def _candidates(folder: Path):
    """Three finished candidates and two changed versions of the first, with designs that say what the pictures show."""
    def motion(build, resolve, enter, hold, leave):
        def rest(state):
            return {name: {'opacity': 1}.get(name, 0) for name in state}
        return dict(version=2, runtime='gsap', buildMs=build, resolveMs=resolve, tracks=[
            {'selector': '.wt-w', 'phase': 'build', 'start': 0, 'end': 1, 'ease': 'power2.out', 'stagger': dict(amountMs=160), 'from': enter, 'to': rest(enter)},
            {'selector': '.cap', 'phase': 'breathe', 'start': 0, 'end': 1, 'ease': 'sine.inOut', 'from': dict(rotation=0), 'to': hold},
            {'selector': '.wt-w', 'phase': 'resolve', 'start': 0, 'end': 1, 'ease': 'power2.in', 'from': rest(leave), 'to': leave}])
    turf = '.cap{text-align:center;font-family:var(--wt-font)}.wt-w{display:inline-block;color:#8A5A34;-webkit-text-stroke:%s;text-shadow:0 4px 0 #33231B}'
    rows = (
        ('A', '草皮方块', '泥土', 72, turf % '4px #F2E6C8', dict(text='#8A5A34', primary='#F2E6C8', accent='#6CAE3C'), motion(520, 400, dict(y=40, opacity=0), dict(rotation=1.2), dict(y=30, opacity=0)),
         ('ZCOOLQingKeHuangYou-Regular.ttf', 82, ((108, 174, 60), (138, 90, 52)), '#F2E6C8', 5), (40, 60), '每个字都用土块砌成，朝天的一边长着草。外面一圈米白细边，压在泥土和夜空上都认得清。入场时从下面顶上来，停留时轻轻晃，退场时整排往下掉回土里。'),
        ('B', '熔岩锻造', '熔岩', 76, '.cap{text-align:center;font-family:var(--wt-font)}.wt-w{display:inline-block;background:linear-gradient(#FFD75E,#E0472F);-webkit-background-clip:text;-webkit-text-stroke:5px #2A1220;text-shadow:0 0 18px rgba(255,110,40,.8)}',
         dict(text='#FFB347', primary='#2A1220', accent='#E0472F'), motion(700, 400, dict(y=-60, opacity=0), dict(rotation=0), dict(y=-40, opacity=0)),
         ('SourceHanSansSC-Heavy.otf', 72, ((255, 215, 94), (224, 71, 47)), '#2A1220', 6, None, (255, 110, 40, 255)), (-60, -40), '烧红的铁字，边上一圈冷却的黑壳，字缝里透着火光。'),
        ('C', '矿洞木牌', '木牌', 56, '.plate{font-family:var(--wt-font);background:#8F5B33;border-radius:12px}.wt-w{display:inline-block;color:#FFF1C9}',
         dict(text='#FFF1C9', primary='#8F5B33', background='#5F3A1F'), motion(600, 500, dict(y=-120), dict(rotation=-1.5), dict(y=-140)),
         ('ZCOOLKuaiLe-Regular.ttf', 60, ((255, 241, 201), (255, 226, 160)), None, 0, ('#8F5B33', '#5F3A1F')), (-120, -140), '一块吊在链子上的旧木牌，字是刷上去的浅色漆。'),
        ('A-gold', '草皮方块', '泥土', 72, turf % '8px #FFD45E', dict(text='#8A5A34', primary='#FFD45E', accent='#6CAE3C'), None,
         ('ZCOOLQingKeHuangYou-Regular.ttf', 82, ((108, 174, 60), (138, 90, 52)), '#FFD45E', 9), (40, 60), ''),
    )
    found = {}
    for key, name, material, size, css, palette, moves, look, (enter, leave), about in rows:
        moves = moves or found['A']['authored_theme']['motionSpec']
        box = _frames(_lettering(*look), folder / key, enter, leave, moves['buildMs'], moves['resolveMs'])
        ledger = folder / f'{key}.json'
        ledger.write_text('{}', 'utf-8')
        found[key] = dict(
            id=key[0], name=name, composition=about or found['A']['composition'], ledger_path=str(ledger), materials=[material], palette=palette,
            technical_status='passed', preview_integrity_verified=True, picture_notes=['衬着字的底板偏大，会挡住较多画面'] if key == 'C' else [],
            authored_theme=dict(name=name, cueHtml='<div class="cap"><div class="plate">{{words}}</div></div>' if key == 'C' else '<div class="cap">{{words}}</div>',
                                cueCss=css, appearance=dict(fontSize=size, fontWeight=900), palette=palette, motionSpec=moves),
            motion_preview=dict(status='motion_ready', transparent_frames=str(folder / key), fps=24, frame_count=FRAMES, duration_ms=6000, subject_bbox=box))
    (folder / 'candidates.json').write_text(json.dumps(found, ensure_ascii=False, indent=1), 'utf-8')


def _fixture(out: Path, tools: Path) -> Path:
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    folder = out / 'projects' / 'mine'
    folder.mkdir(parents=True)
    _scene().save(folder / 'scene.png')
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-loop', '1', '-framerate', '30', '-t', '10', '-i', str(folder / 'scene.png'), '-f', 'lavfi', '-i',
                    'anullsrc=r=48000:cl=stereo', '-shortest', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                    str(folder / 'mine.mp4')], check=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    _candidates(out / 'candidates')
    cues = [SimpleNamespace(cue_id='1', start=1., end=7., speaker='S00', text=WORDS),
            SimpleNamespace(cue_id='2', start=7.2, end=9., speaker='S00', text='再往下挖一层看看')]
    project = project_from_runtime_cues(folder / 'mine.mp4', cues, generation_metadata={'language': {'code': 'zh'}})
    return Path(save_project(project, folder / ('mine' + PROJECT_SUFFIX)))


if __name__ == '__main__':
    from verify_canvas_fixes_headed import _pass_on
    from verify_caption_transform_keyframes_headed import main
    from verify_daily_20261210_headed import _data_on_drive_letter
    more = {}
    if '--software-video' in sys.argv:
        sys.argv.remove('--software-video')
        more.update(TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO='1', TWOBYTEASR_DIAGNOSTIC_HWDEC='no', QT_FFMPEG_DECODING_HW_DEVICE_TYPES=',',
                    TWOBYTEASR_VIDEO_DECODE_BACKEND='cpu')
    _data_on_drive_letter(sys.argv)
    _pass_on(**more)
    raise SystemExit(main('candidate-workbench', _fixture, __doc__))
