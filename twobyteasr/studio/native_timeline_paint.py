"""Qt's responsibility on a native timeline: header controls, font shaping
on atlas misses and consuming the existing asynchronous filmstrip cache.
"""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPixmap

from ..caption_style.subtitle_visibility import translation_key
from ..design.timeline_theme import mix, rgba_color
from ..i18n import current_language, tr
from ..playback.audio_playback_graph import tracks_with_solo
from ..timeline.studio_track_gain import audio_track_locked
from .native_timeline_projection import AUDIO, DIGIT, MARKER, ORIGINAL, THUMB, TRANSLATION, VIDEO
from .studio_cue_table import _speaker_color, _speaker_name
from .studio_track_header import CONTENT_LEFT, CONTROL_LEFT, paint_button, paint_track_tag, paint_track_title
from .studio_video_track import video_track_accent
from .timeline_geometry import adaptive_timeline_ticks
from .timeline_track_gain import shown_gain
from .video_filmstrip import FilmstripView


def _client_size(surface, dpr):
    # On a fractional scale Qt snaps the outer edges independently. Repeated
    # Vulkan Outdated frames result even from a one-pixel width discrepancy.
    import ctypes
    from ctypes import wintypes as W

    bounds = W.RECT()
    if not ctypes.windll.user32.GetClientRect(W.HWND(surface.lease.hwnd), ctypes.byref(bounds)):
        raise OSError('cannot read timeline client area')
    return bounds.right, bounds.bottom, dpr


def _rgba(*colors):
    return [color.rgba() if isinstance(color, QColor) else rgba_color(color).rgba() for color in colors]


def _tokens(p):
    return _rgba(
        p.background,
        p.ruler,
        p.grid_major,
        p.grid_minor,
        p.time_label,
        p.clip_selected_border,
        p.waveform,
        p.playhead,
        p.playhead_label_text,
        p.selection_rect,
        p.selection_fill,
        p.waveform_center,
    )


def _rows(t, p):
    tracks, translation, _ = t._track_layout()
    view = t._track_viewport()
    bottom = t._canvas_bottom()
    for index, (speaker, row) in enumerate(tracks.items()):
        cue = SimpleNamespace(speaker_id=speaker)
        base = p.track_alternate if index % 2 else p.track_background
        color = _speaker_color(t.project, speaker, p)
        if t._subtitle_cue_visible(cue):
            yield (
                's:' + speaker,
                ORIGINAL,
                row.top(),
                row.height(),
                view.top(),
                view.bottom(),
                0.0,
                _rgba(base, p.clip_fill(color), p.clip_border(color), p.clip_text),
            )
        if translation and t._subtitle_cue_visible(cue, 'translation'):
            yield (
                's:' + speaker,
                TRANSLATION,
                translation.top(),
                translation.height(),
                view.top(),
                view.bottom(),
                0.0,
                _rgba(
                    mix(p.track_background, p.translation_clip, 0.3),
                    p.translation_clip,
                    p.translation_clip_border,
                    p.translation_clip_text,
                ),
            )
    videos = t._video_track_rects()
    audio = t._audio_track_rects()
    for track in t.project.video_tracks:
        row = videos.get(track.id)
        if row is not None and track.enabled:
            hue = video_track_accent(p, track.id)
            yield (
                'v:' + track.id,
                VIDEO,
                row.top(),
                row.height(),
                t.RULER_HEIGHT,
                bottom,
                0.0,
                _rgba(p.background, p.video_clip or mix(hue, p.background, 0.53), hue, '#ffffff'),
            )
    for track in t.project.audio_tracks:
        row = audio.get(track.id)
        if row is not None and track.enabled:
            hue = video_track_accent(p, 'V' + track.id.lstrip('A'))
            yield (
                'a:' + track.id,
                AUDIO,
                row.top(),
                row.height(),
                t.RULER_HEIGHT,
                bottom,
                shown_gain(t, track.id),
                _rgba(
                    p.background,
                    mix(hue, p.waveform_background, 0.83),
                    mix(hue, p.waveform_background, 0.4),
                    p.clip_text,
                ),
            )


def _text(t, projection, request):
    kind, lane, key, _, _ = request
    if kind == DIGIT:
        return key
    if kind == VIDEO:
        return projection.media_titles.get((lane, key), '')
    if kind == MARKER:
        return projection.marker_titles.get(key, '')
    cue = t._timeline_cue_by_id.get(key)
    if cue is None:
        return ''
    translation = kind == TRANSLATION
    text = projection.translations.get(key, '') if translation else cue.text
    if translation and not text:
        return str(tr('＋ 添加译文'))
    return t._caption_display_text(cue, str(text), translation).replace('\n', ' ')


def _mask(text, font, dpr):
    # Keep Qt font fallback, shaping, kerning and bidi. The GPU samples
    # coverage only, so changing the palette doesn't invalidate these tiles.
    metrics = QFontMetrics(font)
    limit = min(1800, round(640 * dpr))
    width = min(limit, max(1, metrics.horizontalAdvance(text) + 4))
    image = QImage(width, metrics.height() + 2, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        painter.setFont(font)
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(
            image.rect(),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextSingleLine,
            metrics.elidedText(text, Qt.TextElideMode.ElideRight, width),
        )
    return image


def _fill_tiles(t, projection, requests, dpr):
    canvas = projection.canvas
    fonts, wanted = {}, defaultdict(list)
    cache = t._thumbnails
    for request in requests:
        kind, _, key, at, lod = request
        if kind == THUMB:
            source = projection.assets.get(key)
            if not source:
                continue
            # A coarse neighbour is not a permanent replacement for a newly
            # requested cell. Use the exact LOD and let the cache notify us.
            identity = cache.key(source, at, lod_ms=lod)
            tile = cache.memory.get(identity)
            if tile is None:
                wanted[source, lod].append(at)
                tile = cache.get(source, at, request_missing=False, lod_ms=lod)
                if tile is None:
                    continue
                # Replace immediately when the asynchronous exact cell lands.
                projection.soft_thumbnails[identity] = request
            image = tile.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        else:
            if kind not in fonts:
                font = QFont(t.font())
                if kind in (ORIGINAL, TRANSLATION):
                    font = t._timeline_text_font(t._speaker_track_height())
                    font.setPixelSize(round(14 * dpr))
                else:
                    font.setPixelSize(round((11 if kind == DIGIT else 12) * dpr))
                font.setBold(kind == DIGIT)
                fonts[kind] = font
            image = _mask(_text(t, projection, request), fonts[kind], dpr)
        if not image.isNull():
            canvas.upload(request, image.width(), image.height(), bytes(image.constBits()))
    if projection.soft_thumbnails:
        visible = set(canvas.visible_thumbnails())
        for identity, request in tuple(projection.soft_thumbnails.items()):
            if request not in visible:
                del projection.soft_thumbnails[identity]
                canvas.forget(request)
    if t.thumbnail_requests_enabled and (wanted or cache.views or projection.soft_thumbnails):
        for _, _, key, at, lod in projection.soft_thumbnails.values():
            if key in projection.assets:
                wanted[projection.assets[key], lod].append(at)
        cache.set_view(
            [
                FilmstripView(
                    source,
                    tuple(dict.fromkeys(values)),
                    owner=source,
                    lod_ms=lod,
                    focus_ms=values[len(values) // 2],
                )
                for (source, lod), values in wanted.items()
            ],
            retain_identity=True,
        )


def _label_context(t, projection, dpr):
    """Display rules can change pixels without publishing any new cue IDs."""
    from ..projects.document_read import read_fields
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.punctuation_style import (
        math_enabled,
        mode_from_state,
        protected_terms_of,
        punctuation_epoch,
    )

    state = read_fields(t.project, 'studio_state')
    key = (
        t.font().key(),
        dpr,
        current_language(),
        mode_from_state(state),
        punctuation_epoch(state),
        math_enabled(t.project),
        project_language(t.project),
        protected_terms_of(t.project),
        t._speaker_track_height(),
    )
    if t._native_font != key:
        for kind in (DIGIT, ORIGINAL, TRANSLATION, VIDEO, MARKER):
            projection.canvas.invalidate(kind)
        t._native_font = key


def prepare(t, projection, surface, *, moving=False):
    projection.sync(t)
    dpr = surface.devicePixelRatioF()
    if not moving or t._native_font is None or t._native_font[1] != dpr:
        _label_context(t, projection, dpr)
    p = t._timeline_palette()
    w = surface.width()
    size = _client_size(surface, dpr)
    ticks = (t.RULER_HEIGHT, *adaptive_timeline_ticks(t.visible_duration_ms, w))
    time = t.visible_start_ms, t.visible_duration_ms, t._duration_ms()
    if not moving or t._native_rows is None:
        t._native_rows = list(_rows(t, p)), _tokens(p)
    rows, tokens = t._native_rows
    requests = projection.canvas.prepare(size, time, ticks, rows, tokens, t.filmstrip_visible)
    _fill_tiles(t, projection, requests, dpr)
    return size


def _draw_headers(t, painter, p):
    painter.setFont(t.font())
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setClipRect(QRect(0, 0, t.TRACK_HEADER_WIDTH, t._canvas_bottom()))
    t._paint_header_cards(painter, p)
    t._paint_video_lane_headers(painter, p, t.rect())
    tracks = {track.id: track for track in t.project.audio_tracks}
    solos = tracks_with_solo(t.project)
    for key, rect in t._audio_track_rects().items():
        track = tracks.get(key)
        if not track:
            continue
        t._paint_audio_lane_label(painter, p, key, track, rect)
        locked = audio_track_locked(t.project, key)
        for action, icon, checked in (
            ('muted', 'fa5s.volume-mute' if track.muted else 'fa5s.volume-up', track.muted),
            ('solo', 'S', key in solos),
            ('locked', 'fa5s.lock' if locked else 'fa5s.unlock', locked),
            ('delete', 'fa5s.trash-alt', False),
        ):
            paint_button(
                painter,
                p,
                'audio',
                action,
                rect,
                icon,
                active=checked or t._hover_header_action == ('audio:' + key, action),
                solo=action == 'solo' and checked,
                disabled=action == 'delete' and locked,
            )
    painter.setClipRect(t._track_viewport(), Qt.ClipOperation.IntersectClip)
    tracks, translation, _ = t._track_layout()
    for i, (key, rect) in enumerate(tracks.items()):
        x = paint_track_tag(painter, p, chr(65 + i % 26), CONTENT_LEFT, rect.center().y()) + 7
        title = _speaker_name(t.project, key)
        paint_track_title(painter, p, x, CONTROL_LEFT - 6, rect, title)
        t._paint_subtitle_header_buttons(painter, p, 'speaker', key, rect)
    if translation:
        paint_track_title(painter, p, CONTENT_LEFT, CONTROL_LEFT - 6, translation, str(tr('翻译')))
        hidden = not t.project.studio_state.get('subtitle_track_visibility', {}).get(
            translation_key(t.project), True
        )
        paint_button(
            painter,
            p,
            'subtitle',
            'visibility',
            translation,
            'fa5s.eye-slash' if hidden else 'fa5s.eye',
            active=hidden,
            pill_slots=1,
        )


def paint_headers(t):
    """Reuse actual header controls without painting a second copy of any lane."""
    p = t._timeline_palette()
    dpr = t.devicePixelRatioF()
    key = t._edit_header_key((dpr, p.key, t.font().key(), t.height(), t._canvas_bottom()))
    if key is None or t._native_headers is None or t._native_headers[0] != key:
        image = QPixmap(round(t.TRACK_HEADER_WIDTH * dpr), round(t.height() * dpr))
        image.setDevicePixelRatio(dpr)
        image.fill(QColor(p.header))
        with QPainter(image) as painter:
            _draw_headers(t, painter, p)
        t._native_headers = key, image
    with QPainter(t) as painter:
        # The child owns the centre. Only paint the parts of the margins not
        # covered by the scroll bars, including the lower-right corner.
        painter.fillRect(t._content_right(), 0, t.width() - t._content_right(), t.height(), QColor(p.background))
        painter.drawPixmap(0, 0, t._native_headers[1])
