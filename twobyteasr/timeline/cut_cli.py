"""AI 剪辑命令行（2026-12-13）：不开窗口也能建素材索引、编剪辑稿、读回、导出、渲染。

    2ByteASR.exe --ai-cut index   素材... --out 索引目录 [--step 2] [--ocr]
    2ByteASR.exe --ai-cut compile 剪辑稿.json --project 工程.2byteproj [--out 新工程.2byteproj]
    2ByteASR.exe --ai-cut read    --project 工程 [--out 剪辑稿.json]
    2ByteASR.exe --ai-cut table   --project 工程
    2ByteASR.exe --ai-cut export  --project 工程 --out 目录
    2ByteASR.exe --ai-cut render  --project 工程 --out 成片.mp4 [--fps 60] [--height 1080]
                                  [--audio auto|copy|aac|none] [--audio-bitrate 320] [--encoder h264_nvenc]

代理交接（2026-12-14，``agent_handoff``）：外部做好的画面和字幕外观直接放进工程，放进去照样能在工作台里改。

    2ByteASR.exe --ai-cut new     视频 --out 工程.2byteproj [--subtitles 字幕.srt] [--theme 主题.json] [样式选项]
    2ByteASR.exe --ai-cut style   --project 工程 [--theme 主题.json | --no-theme] [样式选项]
    2ByteASR.exe --ai-cut overlay 透明画面.mkv --project 工程 --at 3 [--dur 5] [--in 0] [--pos 0.5,0.5] [--scale 1]
    2ByteASR.exe --ai-cut lottie  动画.json --project 工程 --at 3

样式选项：``--style 样式.json``（``SubtitleStyle`` 的字段）或 ``--font --size --color --outline-color --outline
--shadow --bold --align --position-px X,Y --margin-v``，后者盖过前者。

源码里用 ``python quick_start.py --ai-cut ...``。``compile`` 不改原工程，除非 ``--out`` 就是它：先复制
一份再编。剪辑稿存在新工程旁边（``*.aicut.json``）。``style``、``overlay``、``lottie`` 没给 ``--out`` 时改原工程。
输出是 UTF-8 文字，最后一行是 JSON 结果。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _open(path):
    from ..projects.save_ownership import bind_studio_reader
    from ..projects.studio_project import load_project
    project = load_project(path)
    bind_studio_reader(project)
    return project


def _sidecar(project_path):
    from .cut_compile import sidecar_path
    path = sidecar_path(project_path)
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def _say(text):
    sys.stdout.write(text + '\n')
    sys.stdout.flush()


def cmd_index(args):
    from ..media.footage_index import prepare_index
    out = Path(args.out)
    results = {}
    for name in args.media:
        path = Path(name)
        folder, data = prepare_index(out, path, step_ms=round(args.step * 1000), ocr=args.ocr, progress=_say)
        results[str(path)] = {'folder': str(folder), 'sheets': len(data.get('sheets', [])),
                              'cuts': len(data.get('cuts_ms', [])), 'text': len(data.get('text', []))}
        _say(f'{path.name}：{results[str(path)]}')
    return results


def cmd_compile(args):
    from . import cut_compile as cc
    from . import cut_sheet as cs
    from ..projects.outside_step import OutsideStep
    from ..projects.studio_project import save_project
    _app()
    source = Path(args.project)
    target = Path(args.out) if args.out else source
    sheet_path = Path(args.sheet)
    raw = cs.load(sheet_path)
    previous = _sidecar(source)
    if target.resolve() != source.resolve():
        target.parent.mkdir(parents=True, exist_ok=True)
    project = _open(source)
    step = OutsideStep(project)
    if target.resolve() != source.resolve():
        import uuid
        project.project_id = uuid.uuid4().hex       # a new document: the recognised one stays as it was
    generated = target.parent / 'generated-media'
    report = cc.compile_now(project, raw, base_dir=sheet_path.parent, generated_dir=generated, previous=previous)
    step.add(project, '按剪辑表剪辑')
    save_project(project, target)
    cc.write_sidecar(cc.sidecar_path(target), raw, report)
    _say(report.summary())
    return {'project': str(target), 'sidecar': str(cc.sidecar_path(target)), 'shots': report.shots,
            'clips': report.clips, 'dropped_ms': report.dropped_ms, 'end_ms': report.end_ms,
            'missing': sorted({what for _shot, what in report.missing}), 'warnings': report.warnings}


def cmd_read(args):
    from . import cut_compile as cc
    from . import cut_sheet as cs
    _app()
    project = _open(args.project)
    sidecar = _sidecar(args.project)
    if sidecar is None:
        raise SystemExit('这个工程旁边没有剪辑稿（*.aicut.json），先用 compile 编一次')
    sheet = cc.read_back(project, sidecar)
    if args.out:
        cs.dump(sheet, args.out)
        _say(f'剪辑稿写到 {args.out}')
    else:
        _say(json.dumps(sheet, ensure_ascii=False, indent=1))
    return {'shots': len(sheet['shots'])}


def cmd_table(args):
    from . import cut_compile as cc
    _app()
    project = _open(args.project)
    _say(cc.timeline_table(project, _sidecar(args.project)))
    if args.transcript:
        _say(cc.transcript_table(project))
    return {}


def cmd_export(args):
    from ..exports.cut_interchange import export_all
    _app()
    project = _open(args.project)
    sidecar = _sidecar(args.project) or {}
    fps = args.fps or sidecar.get('fps') or 30
    missing = [a.display_name.removeprefix('待替换：') for a in project.media_pool
               if a.display_name.startswith('待替换')]
    result = export_all(project, args.out, fps=fps, name=args.name or sidecar.get('title') or '', missing=missing)
    _say('\n'.join(f'{key}: {value}' for key, value in result.items() if key != 'lost'))
    return result


# ---------------------------------------------------------------- agent handoff (2026-12-14)

def _seconds(text):
    """Seconds from ``12.5``, ``1:02.5`` or ``1:00:02.5``."""
    try:
        total = 0.
        for part in str(text).split(':'):
            total = total * 60 + float(part)
        return total
    except ValueError:
        raise SystemExit(f'时间写成秒（12.5）或 分:秒（1:02.5）：{text}') from None


def _numbers(text, what, count=None):
    """``[x, y]`` from ``x,y``; without ``count`` a single number is allowed too."""
    try:
        values = [float(part) for part in str(text).replace('，', ',').split(',')]
    except ValueError:
        values = []
    if len(values) not in ((count,) if count else (1, 2)):
        raise SystemExit(f'{what} 写成 x,y：{text}')
    return values


def _style_of(args):
    from .agent_handoff import read_json
    values = dict(read_json(args.style, '样式')) if args.style else {}
    flags = {'font_family': args.font, 'font_size': args.size, 'primary_color': args.color,
             'outline_color': args.outline_color, 'outline_width': args.outline, 'shadow': args.shadow,
             'bold': args.bold, 'alignment': args.align, 'margin_v': args.margin_v}
    values.update({name: value for name, value in flags.items() if value is not None})
    if args.position_px is not None:
        if str(args.position_px).strip().lower() == 'none':
            values.update(position_x=None, position_y=None)
        else:
            x, y = _numbers(args.position_px, '--position-px', count=2)
            values.update(position_x=x, position_y=y)
    return values or None


def _theme_of(args):
    from .agent_handoff import UNSET
    if args.no_theme:
        return None
    return args.theme if args.theme else UNSET


def _edit(args, change):
    """Open --project, ``change(project, target)`` -> result, save to --out (a copy) or in place."""
    import uuid
    from ..projects.outside_step import OutsideStep
    from ..projects.studio_project import save_project
    _app()
    source = Path(args.project)
    target = Path(args.out) if args.out else source
    project = _open(source)
    step = OutsideStep(project)
    result = change(project, target)
    if target.resolve() != source.resolve():
        target.parent.mkdir(parents=True, exist_ok=True)
        project.project_id = uuid.uuid4().hex            # a new document; the original stays as it was
    project.validate()
    step.add(project, '剪辑工具的修改')
    save_project(project, target)
    return {'project': str(target), **result}


def _warn(result):
    for line in result.get('warnings') or ():
        _say('注意：' + line)
    return result


def cmd_new(args):
    from ..projects.studio_project import save_project
    from .agent_handoff import HandoffError, new_project
    _app()
    target = Path(args.out)
    if target.exists():
        raise HandoffError(f'{target} 已经存在，不覆盖；换一个 --out')
    project, report = new_project(args.media, subtitles=args.subtitles or (), style=_style_of(args),
                                  theme=_theme_of(args), style_id=args.style_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    saved = save_project(project, target)
    subtitles = report.get('subtitles') or {}
    look = report.get('look') or {}
    _say(f'工程：{saved}（{report["width"]}×{report["height"]}，{report["duration_s"]:g} 秒，'
         f'{subtitles.get("cues", 0)} 条字幕{"，Web 主题「" + look["web_theme"] + "」" if look.get("web_theme") else ""}）')
    for line in [*subtitles.get('warnings', ()), *look.get('warnings', ())]:
        _say('注意：' + line)
    return {'project': str(saved), **report}


def cmd_style(args):
    from .agent_handoff import apply_look, look_change

    def change(project, _target):
        look = look_change(project, style=_style_of(args), theme=_theme_of(args), style_id=args.style_id)
        apply_look(project, look)
        _say(f'样式 {look.style_id}：改了 {"、".join(look.changed) or "（没有变化）"}，{len(look.cue_ids)} 条字幕用它'
             + (f'，Web 主题「{look.theme}」' if look.theme else ''))
        return _warn(look.summary())
    return _edit(args, change)


def cmd_overlay(args):
    from .agent_handoff import overlay_command

    def change(project, _target):
        scale = _numbers(args.scale, '--scale')
        command, info = overlay_command(
            project, args.media, start_s=_seconds(args.at), duration_s=_seconds(args.dur) if args.dur else None,
            in_s=_seconds(args.in_), position=_numbers(args.pos, '--pos', count=2),
            scale=scale[0] if len(scale) == 1 else scale, opacity=args.opacity, fit=args.fit, audio=args.audio,
            track=args.track)
        command.redo()
        _say(f'叠加：{Path(args.media).name} 放在「{info["track"]}」{info["start_s"]:g}–{info["end_s"]:g} 秒'
             f'（透明：{ {"yes": "有", "lost": "读不到", "none": "没有", "picture": "图片"}.get(info["alpha"], info["alpha"]) }）')
        return _warn(info)
    return _edit(args, change)


def cmd_lottie(args):
    from .agent_handoff import lottie_command

    def change(project, target):
        from ..studio.lottie_actions import measure
        command, info = lottie_command(project, args.media, start_s=_seconds(args.at),
                                       directory=target.parent / 'generated-media', measure=measure)
        command.redo()
        _say(f'Lottie「{info["name"]}」：{info["layers"]} 个图层，{info["start_s"]:g}–{info["end_s"]:g} 秒')
        for line in info['left_out']:
            _say('没带进来：' + line)
        for line in info['done_otherwise']:
            _say('换了做法：' + line)
        return info
    return _edit(args, change)


def _audio_kbps(path):
    """The first audio stream's bit rate in kbps (0 when unknown)."""
    from ..system.platform_media import ffmpeg_tool
    from ..system.processes import run_hidden_subprocess
    try:
        done = run_hidden_subprocess([str(ffmpeg_tool('ffprobe')), '-v', 'error', '-select_streams', 'a:0',
                                      '-show_entries', 'stream=bit_rate', '-of', 'csv=p=0', str(path)],
                                     purpose='ai-cut audio bit rate', capture_output=True, text=True, timeout=20,
                                     check=False)
        return int(int(done.stdout.strip().splitlines()[0]) / 1000)
    except (OSError, ValueError, IndexError, TypeError):
        return 0


_SAME_SOUND = ('source_path', 'stream_index', 'stream_start_ms', 'gain_db', 'playback_rate')


def _joined_sound(mix):
    """The timeline cuts one clip's sound wherever another track starts or ends; pieces that follow each other
    in the same source unchanged are one sound again. Muted pieces add nothing and are left out."""
    joined = []
    for layer in sorted(mix, key=lambda item: item['timeline_in_ms']):
        if not layer.get('audio_enabled', True) or layer.get('track_muted'):
            continue
        last = joined[-1] if joined else None
        if (last and not last.get('audio_envelopes') and not layer.get('audio_envelopes')
                and all(last.get(key) == layer.get(key) for key in _SAME_SOUND)
                and abs(float(layer['playback_rate']) - 1) < 1e-9
                and abs(layer['timeline_in_ms'] - last['timeline_out_ms']) <= 1
                and abs(layer['source_in_ms'] - layer['timeline_in_ms']
                        - (last['source_in_ms'] - last['timeline_in_ms'])) <= 1):
            joined[-1] = {**last, 'timeline_out_ms': layer['timeline_out_ms'], 'source_out_ms': layer['source_out_ms']}
        else:
            joined.append(dict(layer))
    return joined


def _sound_as_is(ffmpeg, job, graph):
    """Where the main media's sound can go into the film untouched; else why not, in plain words."""
    from dataclasses import replace
    from ..exports.parallel_audio_export import direct_audio_copy
    mix = graph.get('audio_mix') or []
    loud = any(abs(float(layer.get('project_gain_db') or 0)) > 1e-9 for layer in mix)
    probe = replace(job, direct_video_graph={**graph, 'audio_mix': [] if loud else _joined_sound(mix)},
                    start_seconds=0.0, settings=replace(job.settings, audio_codec='copy'))
    try:
        plan = direct_audio_copy(ffmpeg, probe)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        plan = None
    if plan:
        return plan
    raise SystemExit('声音不能原样复制：时间线上的声音不是主素材的一条声音从头原样放到尾（有剪切、拼接、混音、调音量、'
                     '变速或淡入淡出），或者它的编码放不进这种文件。去掉 --audio copy 就会按原来的码率重新编码。')


def _put_sound_back(ffmpeg, film, plan, duration_s):
    """Remux: the rendered picture plus the source's audio packets, nothing re-encoded."""
    from ..system.processes import run_hidden_subprocess
    film = Path(film)
    joined = film.with_name(film.stem + '.sound' + film.suffix)
    seek = ['-ss', f"{plan['start']:.9f}"] if plan['start'] else []
    command = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-i', str(film), *seek,
               '-i', str(plan['source']), '-map', '0:v', '-map', f"1:a:{plan['stream']}", '-c', 'copy',
               '-t', f'{duration_s:.9f}']
    if film.suffix.lower() in {'.mp4', '.mov'}:
        command += ['-movflags', '+faststart']
    done = run_hidden_subprocess([*command, str(joined)], purpose='ai-cut audio copy', capture_output=True,
                                 text=True, timeout=600, check=False)
    if done.returncode or not joined.is_file():
        joined.unlink(missing_ok=True)
        raise SystemExit('画面已经渲染好，但把原来的声音放回去时失败了：' + (done.stderr or '').strip()[-400:])
    os.replace(joined, film)


def cmd_render(args):
    """The whole timeline to a video file through the workbench's own export (subtitles burned in)."""
    from ..exports.export_timeline import write_export_ass
    from ..exports.studio_render import RenderJob, RenderSettings, run_render_job, validate_export_config
    from ..exports.video_export import capture_video_graph
    from ..rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
    from ..system.platform_media import ffmpeg_tool
    from ..timeline.studio_edit_sequence import sequence_of, timeline_duration_ms
    from ..timeline.studio_sequence_mapper import export_source_slices
    _app()
    project = _open(args.project)
    sidecar = _sidecar(args.project) or {}
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    duration = timeline_duration_ms(project)
    settings = RenderSettings()
    settings.fps = float(args.fps or sidecar.get('fps') or 30)
    if args.height:
        width = int(project.media.width or 0) or 1920
        height = int(project.media.height or 0) or 1080
        settings.height = int(args.height)
        settings.width = int(round(width * args.height / height / 2) * 2)
    settings.quality = args.quality
    if args.encoder != 'auto':
        from ..exports.studio_render import VIDEO_ENCODERS, encoder_choices
        settings.codec = next(codec for codec, names in VIDEO_ENCODERS.items() if args.encoder in names)
        usable = encoder_choices(ffmpeg_tool(), settings.codec)
        if args.encoder not in usable:
            raise SystemExit(f'这台电脑用不了编码器 {args.encoder}；{settings.codec} 能用的：{"、".join(usable) or "没有"}')
        settings.encoder = args.encoder
    elif args.codec:
        settings.codec = args.codec
    source_kbps = _audio_kbps(project.media.path)
    # copy: the sound as it is whenever the export can prove it unchanged, else AAC at the source's rate
    settings.audio_codec = {'auto': 'copy', 'copy': 'copy'}.get(args.audio, args.audio)
    settings.audio_bitrate_kbps = int(args.audio_bitrate or min(512, max(192, source_kbps)))
    settings.validate()
    graph = capture_video_graph(project)
    sound = None
    if args.audio == 'copy':
        # proven before any rendering; the film is then made silent and the source's packets muxed back
        sound = _sound_as_is(Path(ffmpeg_tool()), RenderJob(project.media.path, '', str(target), settings,
                                                             duration_seconds=duration / 1000), graph)
        settings.audio_codec = 'none'
    advanced = project_requires_advanced(project, start_ms=0, end_ms=duration)
    if advanced:
        AdvancedRendererBackend().require_available()
    cache = target.parent / ('.ai-cut-render-' + target.stem)
    cache.mkdir(exist_ok=True)
    ass = cache / 'subtitles.ass'
    snapshot = write_export_ass(project, ass, fps=settings.fps or None)
    sequence = sequence_of(project)
    slices = () if sequence.is_linear_source() else tuple(export_source_slices(sequence, None, duration))
    job = RenderJob(project.media.path, str(ass), str(target), settings, duration_seconds=duration / 1000,
                    edit_segments=slices, video_graph=graph, export_project_data=snapshot.to_dict(),
                    export_context={'project_path': str(args.project),
                                    # hardware decoding stops the whole export when the GPU runs short (4K on a
                                    # shared or virtual GPU); an agent's render should rather be slow than fail
                                    'decode_backend': 'software' if args.decode == 'software' else None})
    validate_export_config(job)
    runner = (lambda *a, **k: AdvancedRendererBackend().render(snapshot, *a, **k)) if advanced else run_render_job
    last = [-1]

    def progress(*values):
        number = next((v for v in values if isinstance(v, (int, float))), None)
        if number is not None and int(number) // 5 != last[0]:
            last[0] = int(number) // 5
            _say(f'渲染 {number:.0f}%')

    result = Path(runner(Path(ffmpeg_tool()), job, progress=progress, cancelled=lambda: False))
    shutil.rmtree(cache, ignore_errors=True)
    if sound:
        _put_sound_back(ffmpeg_tool(), result, sound, duration / 1000)
    _say(f'成片：{result}（{"高级渲染" if advanced else "原生渲染"}）')
    return {'video': str(result), 'advanced': advanced, 'duration_ms': duration, 'encoder': settings.encoder,
            'audio': {'source_kbps': source_kbps, 'output_kbps': _audio_kbps(result)}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='--ai-cut', description='兔白字幕 AI 剪辑命令行')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('index', help='给素材建索引（缩略图表、镜头切点、画面文字）')
    p.add_argument('media', nargs='+')
    p.add_argument('--out', required=True)
    p.add_argument('--step', type=float, default=2.0, help='缩略图间隔秒数')
    p.add_argument('--ocr', action='store_true', help='同时读画面里的文字（慢）')
    p.set_defaults(run=cmd_index)
    p = sub.add_parser('compile', help='把剪辑稿编到工程上')
    p.add_argument('sheet')
    p.add_argument('--project', required=True)
    p.add_argument('--out')
    p.set_defaults(run=cmd_compile)
    p = sub.add_parser('read', help='把时间轴读回成剪辑稿')
    p.add_argument('--project', required=True)
    p.add_argument('--out')
    p.set_defaults(run=cmd_read)
    p = sub.add_parser('table', help='时间轴文字表')
    p.add_argument('--project', required=True)
    p.add_argument('--transcript', action='store_true', help='也列出字幕')
    p.set_defaults(run=cmd_table)
    p = sub.add_parser('export', help='导出 OTIO / Premiere XML / SRT')
    p.add_argument('--project', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--fps', type=float)
    p.add_argument('--name')
    p.set_defaults(run=cmd_export)
    p = sub.add_parser('render', help='渲染成片')
    p.add_argument('--project', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--decode', choices=('software', 'auto'), default='auto',
                   help='素材解码：auto = 和应用导出一样，能用显卡就用显卡（默认）；software = 只用 CPU')
    p.add_argument('--fps', type=float)
    p.add_argument('--height', type=int)
    p.add_argument('--quality', type=int, default=21)
    from ..exports.studio_render import VIDEO_ENCODERS
    p.add_argument('--audio', choices=('auto', 'copy', 'aac', 'none'), default='auto',
                   help='auto = 声音没改过就原样复制，改过就按原来的码率重编 AAC（默认）；copy = 一定原样复制主素材的声音，'
                        '做不到就报错；aac = 重编；none = 不要声音')
    p.add_argument('--audio-bitrate', type=int, help='重编时的码率 kbps（默认跟主素材一样，至少 192）')
    p.add_argument('--encoder', choices=('auto', *(name for names in VIDEO_ENCODERS.values() for name in names)),
                   default='auto', help='视频编码器：auto = 和应用导出一样自动选（默认）；或 h264_nvenc、libx264、hevc_nvenc…')
    p.add_argument('--codec', choices=tuple(VIDEO_ENCODERS), help='encoder 是 auto 时用哪种编码（默认 h264）')
    p.set_defaults(run=cmd_render)

    def style_options(p):
        p.add_argument('--style-id', default='default', help='改哪个样式（默认 default，字幕默认都用它）')
        p.add_argument('--style', help='样式 JSON 文件：{"font_family": …, "font_size": …}（SubtitleStyle 的字段）')
        p.add_argument('--theme', help='Web 主题 JSON 文件（2byte.web-visual-theme v1）')
        p.add_argument('--no-theme', action='store_true', help='去掉这个样式的 Web 主题和高级配方')
        p.add_argument('--font', help='字体名')
        p.add_argument('--size', type=float, help='字号（像素）')
        p.add_argument('--color', help='文字颜色 #RRGGBB')
        p.add_argument('--outline-color', help='描边颜色 #RRGGBB')
        p.add_argument('--outline', type=float, help='描边宽度')
        p.add_argument('--shadow', type=float, help='阴影')
        p.add_argument('--bold', action=argparse.BooleanOptionalAction, default=None)
        p.add_argument('--align', type=int, help='对齐，小键盘方位 1–9（2 = 底部居中，5 = 正中，8 = 顶部居中）')
        p.add_argument('--position-px', help='锚点位置 X,Y（画面像素），none = 按对齐和边距')
        p.add_argument('--margin-v', type=int, help='上下边距（像素）')

    p = sub.add_parser('new', help='从视频（加字幕和外观）建工程，不开窗口')
    p.add_argument('media')
    p.add_argument('--out', required=True)
    p.add_argument('--subtitles', nargs='+', help='字幕文件（SRT、VTT、ASS、LRC…）')
    style_options(p)
    p.set_defaults(run=cmd_new)
    p = sub.add_parser('style', help='改字幕样式或 Web 主题')
    p.add_argument('--project', required=True)
    p.add_argument('--out')
    style_options(p)
    p.set_defaults(run=cmd_style)
    p = sub.add_parser('overlay', help='在画面上方加一个叠加片段（透明的 FFV1 .mkv / ProRes 4444 .mov，或图片）')
    p.add_argument('media')
    p.add_argument('--project', required=True)
    p.add_argument('--out')
    p.add_argument('--at', default='0', help='放在时间轴第几秒')
    p.add_argument('--dur', help='放多长（秒）；默认视频放到尾，图片 5 秒')
    p.add_argument('--in', dest='in_', default='0', help='从素材第几秒开始')
    p.add_argument('--pos', default='0.5,0.5', help='中心位置 x,y（画面比例，0.5,0.5 = 正中）')
    p.add_argument('--scale', default='1', help='缩放：1 或 x,y')
    p.add_argument('--opacity', type=float, default=1.)
    p.add_argument('--fit', choices=('contain', 'cover', 'stretch'), default='contain')
    p.add_argument('--audio', action='store_true', help='也要它的声音')
    p.add_argument('--track', default='叠加', help='放在哪条轨（同名的轨被占了就用「名 2」…）')
    p.set_defaults(run=cmd_overlay)
    p = sub.add_parser('lottie', help='导入 Lottie 动画（.json / .lottie）成图层')
    p.add_argument('media')
    p.add_argument('--project', required=True)
    p.add_argument('--out')
    p.add_argument('--at', default='0', help='从时间轴第几秒开始')
    p.set_defaults(run=cmd_lottie)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    from .agent_handoff import HandoffError
    from .cut_sheet import CutSheetError
    try:
        result = args.run(args)
    except CutSheetError as exc:
        _say('剪辑稿有问题：\n' + str(exc))
        _say(json.dumps({'ok': False, 'problems': exc.problems}, ensure_ascii=False))
        return 2
    except HandoffError as exc:
        _say('没有改工程：\n' + '\n'.join(exc.problems))
        _say(json.dumps({'ok': False, 'problems': exc.problems}, ensure_ascii=False))
        return 2
    _say(json.dumps({'ok': True, **(result or {})}, ensure_ascii=False, default=str))
    return 0
