"""把多轨时间轴导出给别的剪辑软件（2026-12-13）：OTIO、Premiere XML（xmeml）、SRT 和一份说明。

只导出剪辑软件之间都认的东西：素材片段（源入出点、时间轴位置）、视频轨叠放顺序、音量、图片的
位置和缩放。工作台自己的文字图层、形状图层先按画布大小渲染成带透明的 PNG 再当图片放进去，
到对方软件里看得到但不能改字；这些和其他压平、丢掉的东西都写进 ``导出说明.md``。字幕另存 SRT。
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from ..storage.half_characters import whole
from ..projects.studio_project import SubtitleProject


def file_url(path) -> str:
    text = str(path).replace('\\', '/')
    if text.startswith('//'):
        return 'file:' + quote(text, safe='/:')
    return 'file:///' + quote(text.lstrip('/'), safe='/:')


def _frames(ms, fps) -> int:
    return int(round(ms * fps / 1000))


def _rate(fps):
    base = round(fps)
    return base, abs(fps - base) > 0.01


def render_stills(project, folder) -> dict:
    """``{clip id: png}`` for every text or shape layer, drawn at the canvas size at the clip's first frame."""
    from PySide6.QtGui import QImage
    from ..playback import content_layer
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    width, height = int(project.media.width or 0) or 1920, int(project.media.height or 0) or 1080
    stills = {}
    for track in project.video_tracks:
        for clip in track.clips:
            if not content_layer.has_content(clip.effects):
                continue
            image = QImage(width, height, QImage.Format.Format_ARGB32)
            image.fill(0)
            drawn = content_layer.layer_picture(image, clip.effects, clip.source_in_ms, purpose='export')
            if drawn is image:
                continue                    # the kernel could not draw it; reported as lost
            target = folder / f'{clip.id}.png'
            drawn.save(str(target))
            stills[clip.id] = target
    return stills


def _rows(project, stills):
    """``(video tracks, audio tracks)`` as plain rows, bottom track first; a layer becomes its PNG."""
    assets = {asset.asset_id: asset for asset in project.media_pool}
    video, audio, lost = [], [], []
    for track in project.video_tracks:
        clips = []
        for clip in sorted(track.clips, key=lambda c: c.timeline_in_ms):
            asset = assets.get(clip.asset_id)
            if asset is None or not clip.enabled:
                continue
            generator = (asset.video_metadata or {}).get('generator')
            if generator:
                still = stills.get(clip.id)
                if still is None:
                    lost.append(f'{track.name} {clip.timeline_in_ms / 1000:.2f}s：{asset.display_name}（画不出来，没导出）')
                    continue
                clips.append(dict(name=asset.display_name, path=str(still), still=True, start=clip.timeline_in_ms,
                                  end=clip.timeline_out_ms, src_in=0, src_out=clip.timeline_out_ms - clip.timeline_in_ms,
                                  duration=clip.timeline_out_ms - clip.timeline_in_ms, transform=None, layer=True))
                continue
            if not (asset.video_metadata or {}).get('has_video'):
                continue                    # the narration sits on V1 as sound only; it goes out on its audio track
            from ..media.animated_gif import is_frame_image
            still = is_frame_image(asset.canonical_source)
            clips.append(dict(name=asset.display_name, path=asset.canonical_source, still=still,
                              start=clip.timeline_in_ms, end=clip.timeline_out_ms, src_in=clip.source_in_ms,
                              src_out=clip.source_out_ms, duration=asset.duration_ms, rate=clip.playback_rate,
                              transform=clip.transform, layer=False,
                              has_audio=bool((asset.audio_metadata or {}).get('has_audio'))))
            if abs((clip.playback_rate or 1.) - 1.) > 1e-6:
                lost.append(f'{track.name} {clip.timeline_in_ms / 1000:.2f}s：{asset.display_name} 变速 '
                            f'{clip.playback_rate:g}× 没写进交换文件，按原速放')
            if clip.effects.get('chromaKey', {}).get('enabled') or clip.effects.get('redactions'):
                lost.append(f'{track.name} {clip.timeline_in_ms / 1000:.2f}s：{asset.display_name} 的抠像或打码没导出')
        if clips:
            video.append(dict(name=track.name, clips=clips, enabled=track.enabled))
    for track in project.audio_tracks:
        clips = []
        for clip in sorted(track.clips, key=lambda c: c.timeline_in_ms):
            asset = assets.get(clip.asset_id)
            if asset is None or not clip.enabled:
                continue
            clips.append(dict(name=asset.display_name, path=asset.canonical_source, start=clip.timeline_in_ms,
                              end=clip.timeline_out_ms, src_in=clip.source_in_ms, src_out=clip.source_out_ms,
                              duration=asset.duration_ms, gain=clip.gain_db))
        if clips:
            audio.append(dict(name=track.name, clips=clips, muted=track.muted))
    return video, audio, lost


def to_otio(project, fps, stills, name='') -> dict:
    """An OpenTimelineIO document (``Timeline.1``) as a mapping, ready for ``json.dump``."""
    video, audio, _lost = _rows(project, stills)

    def time(frames):
        return {'OTIO_SCHEMA': 'RationalTime.1', 'rate': float(fps), 'value': float(frames)}

    def span(start, length):
        return {'OTIO_SCHEMA': 'TimeRange.1', 'start_time': time(start), 'duration': time(length)}

    def track(row, kind, enabled):
        # A clip's place is the sum of the lengths before it. Round the positions and take the lengths from
        # them: lengths rounded one by one drift further off with every cut.
        children, cursor = [], 0
        for clip in row['clips']:
            start, stop = _frames(clip['start'], fps), _frames(clip['end'], fps)
            if start > cursor:
                children.append({'OTIO_SCHEMA': 'Gap.1', 'name': '', 'source_range': span(0, start - cursor),
                                 'effects': [], 'markers': [], 'metadata': {}})
            reference = {'OTIO_SCHEMA': 'ExternalReference.1', 'target_url': file_url(clip['path']),
                         'available_range': None if clip.get('still') else span(0, _frames(clip.get('duration') or 0, fps)),
                         'metadata': {}, 'name': Path(clip['path']).name}
            metadata = {'2byteasr': {k: clip[k] for k in ('gain',) if k in clip}}
            if clip.get('layer'):
                metadata['2byteasr']['flattened_layer'] = True
            children.append({'OTIO_SCHEMA': 'Clip.2', 'name': clip['name'],
                             'source_range': span(0 if clip.get('still') else _frames(clip['src_in'], fps), stop - start),
                             'media_references': {'DEFAULT_MEDIA': reference},
                             'active_media_reference_key': 'DEFAULT_MEDIA',
                             'effects': [], 'markers': [], 'metadata': metadata, 'enabled': True})
            cursor = stop
        return {'OTIO_SCHEMA': 'Track.1', 'name': row['name'], 'kind': kind, 'children': children,
                'source_range': None, 'effects': [], 'markers': [], 'metadata': {}, 'enabled': enabled}

    tracks = ([track(row, 'Video', row['enabled']) for row in video]
              + [track(row, 'Audio', not row['muted']) for row in audio])
    return {'OTIO_SCHEMA': 'Timeline.1', 'name': name or Path(project.media.path).stem, 'global_start_time': None,
            'metadata': {'2byteasr': {'fps': fps}},
            'tracks': {'OTIO_SCHEMA': 'Stack.1', 'name': 'tracks', 'children': tracks, 'source_range': None,
                       'effects': [], 'markers': [], 'metadata': {}, 'enabled': True}}


def to_xmeml(project, fps, stills, name='') -> str:
    """A Final Cut Pro 7 XML (xmeml v5) sequence that Premiere Pro imports."""
    video, audio, _lost = _rows(project, stills)
    base, ntsc = _rate(fps)
    width, height = int(project.media.width or 0) or 1920, int(project.media.height or 0) or 1080
    rate = f'<rate><timebase>{base}</timebase><ntsc>{"TRUE" if ntsc else "FALSE"}</ntsc></rate>'
    files, out, counter = {}, [], [0]
    end = max([c['end'] for row in video + audio for c in row['clips']] + [0])

    def file_tag(clip):
        key = clip['path']
        if key in files:
            return f'<file id="{files[key]}"/>'
        files[key] = f'file-{len(files) + 1}'
        length = _frames(clip.get('duration') or 0, fps) if not clip.get('still') else _frames(86_400_000, fps)
        media = f'<video><samplecharacteristics>{rate}<width>{width}</width><height>{height}</height></samplecharacteristics></video>'
        if clip.get('has_audio') or 'gain' in clip:
            media += '<audio><channelcount>2</channelcount></audio>'
        return (f'<file id="{files[key]}"><name>{escape(Path(key).name)}</name><pathurl>{escape(file_url(key))}</pathurl>'
                f'{rate}<duration>{length}</duration><media>{media}</media></file>')

    def clip_tag(clip, kind):
        counter[0] += 1
        start, stop = _frames(clip['start'], fps), _frames(clip['end'], fps)
        source_in = 0 if clip.get('still') else _frames(clip['src_in'], fps)
        body = (f'<clipitem id="clipitem-{counter[0]}"><name>{escape(clip["name"])}</name><enabled>TRUE</enabled>'
                f'{rate}<start>{start}</start><end>{stop}</end><in>{source_in}</in><out>{source_in + stop - start}</out>'
                + file_tag(clip))
        if kind == 'audio':
            body += '<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>'
            level = 10 ** (float(clip.get('gain') or 0) / 20)
            body += ('<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid>'
                     '<effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype>'
                     '<mediatype>audio</mediatype><parameter><parameterid>level</parameterid><name>Level</name>'
                     f'<valuemin>0</valuemin><valuemax>3.98109</valuemax><value>{level:.5f}</value></parameter>'
                     '</effect></filter>')
        transform = clip.get('transform')
        if kind == 'video' and transform is not None and (abs(transform.scale_x - 1) > 1e-3 or abs(transform.position_x - .5) > 1e-3
                                                          or abs(transform.position_y - .5) > 1e-3):
            body += ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory>'
                     '<effecttype>motion</effecttype><mediatype>video</mediatype>'
                     f'<parameter><parameterid>scale</parameterid><name>Scale</name><value>{transform.scale_x * 100:.2f}</value></parameter>'
                     f'<parameter><parameterid>center</parameterid><name>Center</name><value><horiz>{(transform.position_x - .5) * 2:.4f}</horiz>'
                     f'<vert>{(transform.position_y - .5) * 2:.4f}</vert></value></parameter></effect></filter>')
        return body + '</clipitem>'

    out.append('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5">')
    out.append(f'<sequence id="sequence-1"><name>{escape(name or Path(project.media.path).stem)}</name>'
               f'<duration>{_frames(end, fps)}</duration>{rate}<media><video><format><samplecharacteristics>{rate}'
               f'<width>{width}</width><height>{height}</height><pixelaspectratio>square</pixelaspectratio>'
               '</samplecharacteristics></format>')
    for row in video:
        out.append(f'<track><enabled>{"TRUE" if row["enabled"] else "FALSE"}</enabled>'
                   + ''.join(clip_tag(c, 'video') for c in row['clips']) + '</track>')
    out.append('</video><audio>')
    for row in audio:
        out.append(f'<track><enabled>{"FALSE" if row["muted"] else "TRUE"}</enabled>'
                   + ''.join(clip_tag(c, 'audio') for c in row['clips']) + '</track>')
    out.append('</audio></media></sequence></xmeml>\n')
    return '\n'.join(out)


def to_srt(project) -> str:
    def clock(ms):
        hours, rest = divmod(max(0, int(ms)), 3_600_000)
        minutes, rest = divmod(rest, 60_000)
        seconds, millis = divmod(rest, 1000)
        return f'{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}'
    rows = sorted((c for c in project.cues if c.text.strip()), key=lambda c: c.start_ms)
    return ''.join(f'{n}\n{clock(c.start_ms)} --> {clock(c.end_ms)}\n{c.text.strip()}\n\n' for n, c in enumerate(rows, 1))


def export_all(project: SubtitleProject, folder, *, fps, name='', missing=()) -> dict:
    """Write ``<name>.otio``, ``<name>.xml``, ``<name>.srt`` and ``导出说明.md`` into ``folder``."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = whole(name or Path(project.media.path).stem)
    stills = render_stills(project, folder / 'layers')
    _video, _audio, lost = _rows(project, stills)
    paths = {'otio': folder / f'{stem}.otio', 'xml': folder / f'{stem}.xml', 'srt': folder / f'{stem}.srt',
             'notes': folder / '导出说明.md'}
    paths['otio'].write_text(whole(json.dumps(to_otio(project, fps, stills, stem), ensure_ascii=False, indent=1)), encoding='utf-8')
    paths['xml'].write_text(whole(to_xmeml(project, fps, stills, stem)), encoding='utf-8')
    paths['srt'].write_text(whole(to_srt(project)), encoding='utf-8')
    layers = len(stills)
    notes = [f'# {stem} 导出说明', '',
             f'- {paths["xml"].name}：Premiere Pro「文件 → 导入」（Final Cut Pro 7 XML），帧率 {fps}。',
             f'- {paths["otio"].name}：DaVinci Resolve「文件 → 导入时间线」或其他认 OpenTimelineIO 的软件。',
             f'- {paths["srt"].name}：字幕（旁白识别结果，已跟着配音删段前移），在对方软件里当字幕轨导入。', '',
             '## 压平和丢掉的东西', '',
             f'- 文字图层、方框、占位卡 {layers} 个：按画布大小渲成透明 PNG（layers 文件夹），到对方软件里不能改字；'
             '要改字回兔白字幕改了再导出。',
             '- 字幕样式（字体、描边、位置）不随 XML / OTIO 走，只有 SRT 的文字和时间。',
             '- 图片的位置和缩放写进了 Premiere XML 的「运动」，OTIO 里没有；Resolve 里要自己摆。',
             '- PV 原声的音量写成「音频电平」，OTIO 里只在 metadata。']
    notes += [f'- {line}' for line in lost]
    if missing:
        notes += ['', '## 还在用占位卡的素材', ''] + [f'- {what}' for what in sorted(set(missing))]
    paths['notes'].write_text(whole('\n'.join(notes)) + '\n', encoding='utf-8')
    return {key: str(value) for key, value in paths.items()} | {'layers': layers, 'lost': lost}
