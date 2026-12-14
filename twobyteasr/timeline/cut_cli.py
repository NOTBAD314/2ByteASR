"""AI 剪辑命令行（2026-12-13）：不开窗口也能建素材索引、编剪辑稿、读回、导出、渲染。

    2ByteASR.exe --ai-cut index   素材... --out 索引目录 [--step 2] [--ocr]
    2ByteASR.exe --ai-cut compile 剪辑稿.json --project 工程.2byteproj [--out 新工程.2byteproj]
    2ByteASR.exe --ai-cut read    --project 工程 [--out 剪辑稿.json]
    2ByteASR.exe --ai-cut table   --project 工程
    2ByteASR.exe --ai-cut export  --project 工程 --out 目录
    2ByteASR.exe --ai-cut render  --project 工程 --out 成片.mp4 [--fps 60] [--height 1080]

源码里用 ``python quick_start.py --ai-cut ...``。``compile`` 不改原工程，除非 ``--out`` 就是它：先复制
一份再编。剪辑稿存在新工程旁边（``*.aicut.json``）。输出是 UTF-8 文字，最后一行是 JSON 结果。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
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
    from ..media.footage_index import index_media
    out = Path(args.out)
    results = {}
    for name in args.media:
        path = Path(name)
        folder = out / (path.stem[:60] or 'media')
        data = index_media(path, folder, step_ms=round(args.step * 1000), ocr=args.ocr, progress=_say)
        results[str(path)] = {'folder': str(folder), 'sheets': len(data.get('sheets', [])),
                              'cuts': len(data.get('cuts_ms', [])), 'text': len(data.get('text', []))}
        _say(f'{path.name}：{results[str(path)]}')
    return results


def cmd_compile(args):
    from . import cut_compile as cc
    from . import cut_sheet as cs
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
    if target.resolve() != source.resolve():
        import uuid
        project.project_id = uuid.uuid4().hex       # a new document: the recognised one stays as it was
    generated = target.parent / 'generated-media'
    report = cc.compile_now(project, raw, base_dir=sheet_path.parent, generated_dir=generated, previous=previous)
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
    settings.validate()
    graph = capture_video_graph(project)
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
    _say(f'成片：{result}（{"高级渲染" if advanced else "原生渲染"}）')
    return {'video': str(result), 'advanced': advanced, 'duration_ms': duration}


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
    p.set_defaults(run=cmd_render)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    from .cut_sheet import CutSheetError
    try:
        result = args.run(args)
    except CutSheetError as exc:
        _say('剪辑稿有问题：\n' + str(exc))
        _say(json.dumps({'ok': False, 'problems': exc.problems}, ensure_ascii=False))
        return 2
    _say(json.dumps({'ok': True, **(result or {})}, ensure_ascii=False, default=str))
    return 0
