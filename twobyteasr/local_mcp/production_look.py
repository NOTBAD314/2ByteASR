"""Seeing the edit: composited stills, a strip over a range, a short checked film (2026-12-22).

Reading only: no permission beyond MCP being on, no undo step, nothing in the project changes. The project is copied on
the GUI thread and drawn from the copy (``exports.timeline_stills``). Stills go the ticket way of ``puppet_observer``:
the answer names a ticket, the stdio process asks for it and reads the files from ``mcp/look`` in the MCP settings, so
no picture passes the pipe. The film is a job.

What an AI looks at goes to the service it runs on. That is said once in the Studio's status line.
"""
from __future__ import annotations

import json
import re
import uuid

from . import mcp_common as common
from .production_layers import _bad, _ms, _number, _seconds

LOOK_OPERATIONS = frozenset({'look_at_timeline', 'render_preview'})
MOST_PICTURES, WIDEST, NARROWEST = 12, 1280, 160
NOTE_WIDTH = 960                # of the picture beside a note
FILM_S, HEIGHTS = 30, (240, 1080)
DAYS, KEPT = 3, 300             # how long the files stay, and how many at most
ANSWER_BYTES = 1_050_000        # of pictures in one answer; base64 makes 1.4 MB of them
QUALITIES = 88, 78, 65, 50
_OURS = re.compile(r'[0-9a-f]{32}(-\d{1,2})?\.(png|jpg|mp4)')


def folder():
    return common.settings_root()/'mcp'/'look'


def _tidied():
    """The folder for a new file, without our old ones."""
    from .puppet_observer import prune
    folder().mkdir(parents=True, exist_ok=True)
    prune(folder(), days=DAYS, kept=KEPT, made=lambda path: _OURS.fullmatch(path.name))
    return folder()


def _range(start_s, end_s, project, longest_s=None):
    """``start_s`` and ``end_s`` in ms, inside the film."""
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    start, end = _ms(start_s, 'start_s'), _ms(end_s, 'end_s')
    if end <= start:
        raise _bad('end_s 要大于 start_s')
    if longest_s and end-start > longest_s*1000:
        raise _bad(f'一次最长 {longest_s} 秒，请求了 {_seconds(end-start):g} 秒')
    if end > timeline_duration_ms(project):
        raise _bad(f'超出成片：成片长 {_seconds(timeline_duration_ms(project)):g} 秒')
    return start, end


def _moments(times_s, project) -> list:
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    if not isinstance(times_s, (list, tuple)) or not times_s:
        raise _bad('times_s 要是秒数的列表')
    if len(times_s) > MOST_PICTURES:
        raise _bad(f'一次最多 {MOST_PICTURES} 张，请求了 {len(times_s)} 张')
    times = [_ms(value, 'times_s') for value in times_s]
    if max(times) >= timeline_duration_ms(project):
        raise _bad(f'超出成片：成片长 {_seconds(timeline_duration_ms(project)):g} 秒')
    return times


def _spread(start, end, count, project) -> list:
    """``count`` times from ``start`` to the last frame before ``end``, evenly."""
    from ..playback.playback_plan import project_fps
    last = max(start, end-round(1000/(project_fps(project) or 30)))
    return sorted({round(start+(last-start)*number/max(1, count-1)) for number in range(count)})


def _encoded(images, limit=ANSWER_BYTES) -> list:
    """(bytes, suffix) of each picture, PNG or JPEG, whichever is smaller; all together at most ``limit`` bytes."""
    from PySide6.QtCore import QBuffer, Qt

    def saved(image, kind, quality=-1):
        buffer = QBuffer()
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        if not image.save(buffer, kind, quality):
            raise RuntimeError('图片没有存下来')
        return bytes(buffer.data())
    drawings = [saved(image, 'PNG') for image in images]
    while True:
        for quality in QUALITIES:
            found = [min((png, 'png'), (saved(image, 'JPEG', quality), 'jpg'), key=lambda file: len(file[0]))
                     for png, image in zip(drawings, images)]
            if sum(len(data) for data, _suffix in found) <= limit:
                return found
        images = [image.scaledToWidth(max(1, image.width()*3//4), Qt.TransformationMode.SmoothTransformation) for image in images]
        drawings = [saved(image, 'PNG') for image in images]


def _filed(ticket, images) -> list:
    """The names of the files the pictures of a ticket are in."""
    directory, names = _tidied(), []
    for number, (data, suffix) in enumerate(_encoded(images)):
        names.append(f'{ticket}-{number}.{suffix}')
        (directory/names[-1]).write_bytes(data)
    return names


def ringed(image, ring):
    """The picture with a note's ring on it, red over white; a note about the whole moment has none."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPen
    if not ring:
        return image
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    points = [QPointF(x*image.width(), y*image.height()) for x, y in ring]
    thick = max(2., image.width()/240)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for colour, wide in (('#ffffff', 2*thick), ('#ff2020', thick)):
        painter.setPen(QPen(QColor(colour), wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(points if len(points) > 1 else points*2)
    painter.end()
    return image


def _noted(project, places, cancelled):
    """The work for the pictures of notes, ``places``: (ms, ring) of each."""
    def draw(ticket):
        from ..exports.timeline_stills import stills
        found = {still.time_ms: still.image for still in stills(project, sorted({ms for ms, _ring in places}), width=NOTE_WIDTH,
                                                                captions=True, cancelled=cancelled)}
        return dict(files=_filed(ticket, [ringed(found[ms], ring) for ms, ring in places]))
    return draw


def _look(project, times, width, captions, strip, cancelled):
    """The work for one ticket: the pictures of ``times``, one below the other or in one ``strip``."""
    def draw(ticket):
        from ..exports.timeline_stills import stills
        from .puppet_observer import columns_for, sheet
        columns, wide = None, width
        if strip:
            columns = columns_for(len(times), (0, 0, project.media.width or 1920, project.media.height or 1080))
            wide = (width+4)//columns-4
        found = stills(project, times, width=wide, captions=captions, cancelled=cancelled)
        images = [still.image for still in found]
        if strip:
            images = [sheet(images, [f'{_seconds(still.time_ms):g} s' for still in found], columns)]
        said = dict(files=_filed(ticket, images), pictures=[
            dict(time_s=_seconds(still.time_ms), black=still.black, black_edges=still.black_edges) for still in found])
        return dict(said, columns=columns) if strip else said
    return draw


class LookOperations:
    """Mixed into the production service next to the layer and cut operations."""
    _look_tickets = None

    def stop(self, reason=''):
        if self._look_tickets is not None:
            self._look_tickets.close()
        super().stop(reason)

    def _drawing(self, page):
        """Where pictures of the film are drawn; the person is told that somebody looks."""
        from .puppet_observer import Tickets
        if self._look_tickets is None:
            self._look_tickets = Tickets('timeline-look')
        self._say_where_pictures_go(page)
        return self._look_tickets

    def note_pictures(self, page, project, notes) -> str:
        """A ticket for one picture of each note: the film as it is at that time, with the note's ring."""
        from ..playback.playback_plan import project_fps
        from ..projects.project_snapshot import document_snapshot
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        tickets, last = self._drawing(page), timeline_duration_ms(project)-round(1000/(project_fps(project) or 30))
        places = [(max(0, min(note['at_ms'], last)), note['ring']) for note in notes]
        return tickets.submit(_noted(document_snapshot(project), places, lambda: tickets.closed))

    def op_look_at_timeline(self, times_s=None, start_s=None, end_s=None, count=6, width=960, captions=True, ticket=''):
        from ..projects.project_snapshot import document_snapshot, video_frame_snapshot
        from .puppet_observer import told
        self.require_access()
        if ticket:                                      # the stdio process asks whether the pictures are ready
            return told(self._look_tickets, ticket)
        page, project = self.bridge._project()
        width = int(_number(width, 'width', NARROWEST, WIDEST))
        strip = times_s is None
        if strip:
            if start_s is None or end_s is None:
                raise _bad('要给 times_s（每个时间一张），或者 start_s 和 end_s（一段拼成一张）')
            count = int(_number(count, 'count', 1, MOST_PICTURES))
            times = _spread(*_range(start_s, end_s, project), count, project)
        elif start_s is not None or end_s is not None:
            raise _bad('times_s 和 start_s、end_s 只能给一种')
        else:
            times = _moments(times_s, project)
        copy = document_snapshot(project) if captions else video_frame_snapshot(project)
        tickets = self._drawing(page)
        return dict(project_id=project.project_id, revision=self.bridge.revision,
                    ticket=tickets.submit(_look(copy, times, width, bool(captions), strip, lambda: tickets.closed)))

    def op_render_preview(self, start_s, end_s, height=540):
        from ..projects.project_snapshot import document_snapshot
        self.require_access()
        page, project = self.bridge._project()
        start, end = _range(start_s, end_s, project, FILM_S)
        height = 2*(int(_number(height, 'height', *HEIGHTS))//2)
        self.require_idle()
        copy = document_snapshot(project)

        def work(token, progress):
            from ..exports.timeline_stills import checked_film
            last = [-1]

            def told(percent, message):                 # each one is written to the journal of the jobs
                if int(percent) != last[0]:
                    last[0] = int(percent)
                    progress(dict(percent=last[0], message=message))
            found = checked_film(copy, start, end, _tidied()/f'{uuid.uuid4().hex}.mp4', height=height,
                                 cancelled=lambda: token.is_cancelled, progress=told)
            return dict(found, note=f'kept for {DAYS} days at most')
        return self.run_job('render_preview', self.snapshot(page, project), work, check_before_apply=False)

    def _say_where_pictures_go(self, page):
        """Once, ever: the pictures leave this computer for the service the person's AI runs on."""
        from ..i18n import bind_text
        mark = common.settings_root()/'mcp'/'look-notice.json'
        if mark.is_file():
            return
        bind_text(page.save_state, '画面会发给你用的 AI 服务')
        bind_text(page.save_state, '外部 AI 正在看成片：它看的画面会发给你自己用的那家 AI 服务。不想让它看，可以在应用设置 → 外部 AI（MCP）里关掉。这句话只说一次。',
                  property='toolTip')
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(json.dumps(dict(told=True)), encoding='utf-8')
