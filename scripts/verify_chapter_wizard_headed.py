"""Real-window check: the 章节向导 (2026-12-10, the user chose draft 2 of three).

Builds two projects on a six-minute 1080p test video: one with 60 caption sentences (a PC build,
seven topics) and one without captions. For each, the real app from this source tree starts on a
private desktop with an isolated data folder and runs the ``chapter-wizard`` scenario
(``twobyteasr/acceptance/chapter_wizard_audit.py``): the tool panel's card, Alt+C, the three steps
pictured with ``widget.grab()``, AI 分章 and AI 设计 answered by fake models (no network, no key),
采用 / 套用 and their undo steps, 自动避开字幕, the workbench picture after 完成.

    python -X utf8 scripts/verify_chapter_wizard_headed.py --output <project>/tmp/<task>/<new folder>
    ... --kinds blank --media-dir C:/local/folder
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 360
STEP_MS = 6000
# Seven topics, as the fake model splits them (cue numbers in chapter_wizard_audit.PLAN).
SENTENCES = [
    '大家好，今天我们来装一台白色主题的游戏主机', '配置单我放在简介里了，预算一万出头', '先说结论：装起来比想象中简单',
    '先把所有盒子拆开，配件摆在桌上', '主板盒子里有说明书、螺丝和天线', '机箱附带的螺丝分三种，先分好类',
    '电源是全模组的，线材都在这个袋子里', '内存两根，注意看一下插槽的方向', '固态硬盘很小，别和螺丝一起弄丢',
    '散热器的扣具有两套，我们用 AM5 这一套', '硅脂是散热器自带的，不用另外买', '工具就一把十字螺丝刀，够了',
    '好，先装 CPU，把插槽的拉杆抬起来', 'CPU 角上有个小三角，对准插槽上的三角', '轻轻放进去，不要按，放平就行',
    '拉杆压下去会有点紧，这是正常的', '保护盖会自己弹出来，收好留着', '硅脂挤一颗豌豆大小就够了',
    '散热器压上去，它自己会摊开', '螺丝对角拧，每颗拧几圈再换下一颗', '风扇线插在主板 CPU_FAN 这个口',
    '内存插第二和第四槽，两边卡扣都要扣上', '固态硬盘插在 CPU 下面这个槽，拧上卡扣', 'CPU 和散热都装好了，主板这边就差不多了',
    '接下来把主板放进机箱', '先把机箱侧板拆下来，螺丝放在小碗里', 'IO 挡板要先装，很多人会忘记这一步',
    '先看一下机箱里的铜柱，和主板上的孔对不对得上', '主板斜着放进去，先对准后面的接口', '这几颗螺丝是主板自带的，别用错',
    '从中间那颗开始拧，不要一次拧死', '九颗螺丝都拧上了，再统一紧一遍', '机箱前面板的线先插上：开机键、重启键',
    'USB 和音频的线插在主板下面', '这里的针脚很小，看说明书再插', '主板就算装完了，检查一下有没有螺丝掉在里面',
    '主板装好了，下面开始理线', '电源先装进机箱底部，风扇朝下', '电源线先从背后走，正面尽量看不到线',
    '24 针这根最粗，先插它，插到听见咔一声', 'CPU 供电在主板左上角，8 针的', '这根线要从机箱顶上的孔穿过去',
    '风扇线都接到集线器上，只占一个口', '背后用扎带把线束一束一束捆好', '侧板能不能盖上，就看这一步理得好不好',
    '正面看过去很干净，满意', '最后装显卡，先拆掉机箱后面两块挡片', '显卡对准最上面那条长槽',
    '插下去之前看一下卡扣是不是打开的', '插到底，卡扣会自己扣上', '后面两颗螺丝把显卡固定住',
    '显卡供电是 16 针的，插到底', '这张卡很重，装一个支架防止下垂', '显卡装好，所有硬件都齐了',
    '插上电源和显示器，准备第一次开机', '按下开机键……风扇转了，灯亮了', '屏幕上出来了主板的标志，点亮成功',
    '进 BIOS 看一下，内存和硬盘都认到了', 'CPU 温度三十多度，散热没问题', '今天就到这里，下期装系统和跑分',
]


def run(ffmpeg, *arguments):
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', *arguments], check=True, timeout=300,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def media(ffmpeg: Path, folder: Path) -> Path:
    """A six-minute 1080p test picture with a tone (made once, on a local disk)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'chapter-demo-{SECONDS}s.mp4'
    if not path.is_file():
        partial = path.with_suffix('.partial.mp4')
        run(ffmpeg, '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r=10:d={SECONDS}',
            '-f', 'lavfi', '-i', f'sine=f=330:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'ultrafast',
            '-g', '50', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(partial))
        partial.replace(path)
    return path


def fixture(data: Path, video: Path, kind: str) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    cues = [StudioCue(f'c{index}', index * STEP_MS + 300, index * STEP_MS + 5300, text, 'S0')
            for index, text in enumerate(SENTENCES)] if kind == 'captions' else []
    project = SubtitleProject(StudioMedia(str(video), duration_ms=SECONDS * 1000, width=1920, height=1080), cues=cues)
    project.validate()
    path = data / 'project' / f'chapter-wizard-{kind}.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def main() -> int:
    from verify_overlay_playback_headed import launch
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--kinds', default='captions,blank')
    parser.add_argument('--media-dir', type=Path, help='a local folder for the generated test video (default: temp)')
    parser.add_argument('--tools', type=Path, help="a folder with ffmpeg/ and mpv/ (default: the tree's, then the project's tools/)")
    parser.add_argument('--theme', default='plum')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=300)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    base = (args.media_dir or Path(tempfile.gettempdir()) / '2byteasr-chapter-wizard').resolve()
    video = media(ffmpeg, base)
    scratch = base / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    summary = {}
    for kind in [k for k in args.kinds.split(',') if k]:
        data = Path(tempfile.mkdtemp(prefix=f'{kind}-', dir=scratch)).resolve()
        profile = data / 'profile'
        os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
        from twobyteasr.test_isolation import install
        install()
        project = fixture(data, video, kind)
        (data / 'cases.json').write_text(json.dumps(dict(
            kind=kind, project=str(project), at_ms=125_000 if kind == 'captions' else 100_000, theme=args.theme,
            window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
        target = out / kind
        target.mkdir()
        code = launch('chapter-wizard', data, profile, project, target, tools, ffmpeg, scratch, args.timeout, args.exe)
        found = target / 'result.json'
        result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
        print(f'== {kind}: exit {code}, passed {result["passed"]}')
        for step in result['steps']:
            print(f"  {'ok ' if step['ok'] else 'BAD'} {step['name']}")
        for error in result['errors']:
            print(error[-1500:])
        summary[kind] = bool(result['passed']) and code == 0
    print(json.dumps(summary))
    return 0 if summary and all(summary.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
