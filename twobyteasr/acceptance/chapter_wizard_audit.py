"""Real-window check: the 章节向导 (2026-12-10, the user chose draft 2).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=chapter-wizard`` (isolated data, started by
``scripts/verify_chapter_wizard_headed.py``). ``cases.json`` says which project: one with captions
(a six-minute PC build, 60 sentences) or one without any. The wizard is opened with Alt+C from the
studio page; every step is pictured with ``widget.grab()``. The AI models are fakes that answer like
a model would (a short pause, then chapters / three looks): what a real model writes is not checked.

The pointer is not moved: the manuscript gets mouse events sent to its viewport.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

# cue id: (title, summary) where the fake model starts a chapter. 「开场」 (18 s) is shorter than the
# shortest chapter planning keeps for a six-minute film (20 s): it joins 「开箱配件」, six chapters stay.
PLAN = dict(c0=('开场', '今天装一台白色主题的游戏主机'), c3=('开箱配件', '把所有配件拆开，对一遍清单'),
            c12=('装 CPU 散热', 'CPU 放进插槽，涂硅脂，装上散热器'), c24=('主板进机箱', '装 IO 挡板，对准铜柱，拧主板螺丝'),
            c36=('理线', '电源线从背后走，插 24 针和 CPU 供电'), c46=('装显卡', '拆挡片，插显卡，接供电'),
            c54=('点亮测试', '第一次开机，进 BIOS 看温度'))


def drawn(lit, dark, mark):
    """The drawings a design carries since 2026-12-15: a row of ``mark`` unlit, lit, and one big one to lead it."""
    row = lambda ground, ink: (f"<svg viewBox='0 0 80 60'><rect width='80' height='60' fill='{ground}'/>"
                               f"<path d='{mark}' fill='{ink}' stroke='#101420' stroke-width='3'/></svg>")
    return dict(track_svg=row('#232a3a', dark), played_svg=row(dark, lit), image_fit='tile',
                playhead_svg=f"<svg viewBox='0 0 80 60'><path d='{mark}' fill='#ffffff' stroke='{lit}' stroke-width='6'/></svg>")


BOLT, HEART, ARROW = ('M46 8 L20 34 L36 34 L30 54 L60 26 L42 26 Z', 'M40 50 L16 26 L22 14 L34 14 L40 22 L46 14 L58 14 L64 26 Z',
                      'M14 12 L44 12 L68 30 L44 48 L14 48 L34 30 Z')
LOOKS = dict(candidates=[
    dict(name='霓虹闪电', note='一格格闪电充能，青色发光，像游戏血条',
         look=dict(drawn('#00e5ff', '#0b5a6a', BOLT), played='#00e5ff', current='#b9f8ff', glow=70, plate='glass', height=30)),
    dict(name='红心血量', note='播放＝把空心格填成红心',
         look=dict(drawn('#ff3d5a', '#5a1626', HEART), title_mode='current', played='#ff3d5a', plate='none', height=28)),
    dict(name='街机箭头', note='箭头一个个亮起来，黄色，粗字',
         look=dict(drawn('#ffd400', '#6a5200', ARROW), played='#ffd400', current='#ff6b00', title_size=30, height=26,
                   plate='tint'))])


class FakePlan:
    def structured_complete(self, messages, schema, **_kwargs):
        time.sleep(1.2)
        ids = re.findall(r'^(c\d+) \| ', messages[1]['content'], flags=re.M)
        return dict(chapters=[dict(start_ref=found, title=PLAN[found][0], summary=PLAN[found][1])
                              for found in ids if found in PLAN])


class FakeLooks:
    def complete(self, _messages, on_stream_event=None, **_kwargs):
        raw = json.dumps(LOOKS, ensure_ascii=False)
        on_stream_event('public_reasoning', 'a thought')
        time.sleep(1.2)
        for start in range(0, len(raw), 400):
            on_stream_event('delta', raw[start:start + 400])
            time.sleep(.15)
        return raw


# 2026-12-14 user report: with a reference picture the answer came back as prose with a fenced block per
# look, and a design asked for another character used 兔白's face. This fake answers that way.
WORDY_LOOKS = [
    dict(name='机器人行进', note='天蓝胶囊，参考图当播放头',
         look=dict(drawn('#3fb5ff', '#1d4c70', HEART) | dict(playhead_svg=''), played='#3fb5ff', track='#e6e6e6',
                   height=26, playhead='image',
                   playhead_image='reference', playhead_size=64, playhead_offset=-30, title_mode='above')),
    dict(name='铃铛圆珠', note='天蓝圆珠，兔白头像行走',
         look=dict(drawn('#3fb5ff', '#1d4c70', BOLT) | dict(playhead_svg=''), played='#3fb5ff', current='#ffd400',
                   playhead='image', playhead_image='builtin:bunny')),
    dict(name='斜切铃轨', note='斜切分段，黄铃铛描边',
         look=dict(drawn('#ff8a1e', '#6a3408', ARROW), played='#ff8a1e', outline='#ffd400', outline_width=2))]


class FakeWordyLooks:
    def complete(self, _messages, **_kwargs):
        time.sleep(1.2)
        blocks = [f'方案{index + 1}：\n```json\n{json.dumps(row, ensure_ascii=False, indent=1)}\n```'
                  for index, row in enumerate(WORDY_LOOKS)]
        return '好的，根据参考图设计了三套：\n\n' + '\n\n'.join(blocks) + '\n\n希望你喜欢！'


def robot_picture():
    """An original reference picture: an orange box robot with antennae on a clear background."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    picture = QImage(360, 360, QImage.Format.Format_ARGB32)
    picture.fill(QColor(0, 0, 0, 0))
    paint = QPainter(picture)
    paint.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint.setPen(Qt.PenStyle.NoPen)
    for colour, rect, round_ in (('#ffe14a', (100, 20, 30, 30), 15), ('#ffe14a', (230, 20, 30, 30), 15),
                                 ('#ff8a1e', (70, 60, 220, 200), 36), ('#2a2a2a', (120, 120, 36, 36), 18),
                                 ('#2a2a2a', (204, 120, 36, 36), 18), ('#3fb5ff', (100, 260, 50, 90), 10),
                                 ('#3fb5ff', (210, 260, 50, 90), 10)):
        paint.setBrush(QColor(colour))
        paint.drawRoundedRect(QRectF(*rect), round_, round_)
    paint.end()
    return picture


def start(window, output: Path):
    from PySide6.QtCore import QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(kind=spec['kind'], steps=[], errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), shots=[])
    page = wizard = None

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def note(name, ok, **facts):
        result['steps'].append(dict(name=name, ok=bool(ok), **facts))

    def shot(name, widget=None):
        settle(400)
        widget = widget or wizard
        widget.grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def mouse(widget, kind, point, held=Qt.MouseButton.NoButton):
        button = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        point = QPointF(point)
        app.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point)), button, held,
                                          Qt.KeyboardModifier.NoModifier))

    def click(widget, point):
        mouse(widget, QMouseEvent.Type.MouseMove, point)
        mouse(widget, QMouseEvent.Type.MouseButtonPress, point, Qt.MouseButton.LeftButton)
        mouse(widget, QMouseEvent.Type.MouseButtonRelease, point)
        settle(300)

    def stored():
        return dict(page.project.studio_state.get('chapter_bar') or {})

    def ready():
        return wizard.caption_boxes is not None and not wizard.frame_loading and wizard.frame is not None

    def open_wizard():
        nonlocal wizard
        page.timeline.setFocus()
        settle(300)
        QTest.keyClick(page.timeline, Qt.Key.Key_C, Qt.KeyboardModifier.AltModifier)
        by_key = settle(3000, until=lambda: getattr(page, '_chapter_wizard', None) is not None)
        note('Alt+C opens the 章节向导', by_key)
        if not by_key:
            page.chapter_bar_edit_button.click()
        wizard = page._chapter_wizard
        loaded = settle(30000, until=ready)
        note('the wizard has the frame under the playhead and has measured the captions', loaded,
             sampled=wizard.captions_sampled, boxes=len(wizard.caption_boxes or ()),
             frame=None if wizard.frame is None else [wizard.frame.width(), wizard.frame.height()],
             size=[wizard.width(), wizard.height()])

    def manuscript_gap(view, cue_index):
        row = next(item for item in view.rows if item.kind == 'line' and item.cue == cue_index)
        view.verticalScrollBar().setValue(max(0, row.top - 140))
        settle(200)
        return QPointF(320, row.top - view.verticalScrollBar().value())

    def captions_case():
        from ..playback import chapter_progress_bar as bar
        from ..playback import chapter_bar_placement as placement
        from ..providers import llm_config
        from ..studio import chapter_plan_ai
        steps = page.undo_stack.count()
        split = wizard.split
        note('with captions the wizard starts on AI 读字幕分章 and asks for the key first',
             split.mode == 'ai' and wizard.step == 0, said=split.status.text())
        shot('01-split-no-key')
        llm_config.text_ai_key_missing = lambda *_a, **_k: False          # the fake model needs no key
        split.make_provider = lambda _settings: FakePlan()
        split.refresh()
        split.run_ai()
        shot('02-split-ai-running')
        settle(20000, until=lambda: split._job is None)
        pending = wizard.pending_chapters or []
        note('AI 分章 is a preview: the project is untouched until 采用',
             len(pending) == 6 and pending[0]['start_ms'] == 0 and pending[0]['title'] == '开箱配件'
             and 'chapter_bar' not in page.project.studio_state and page.undo_stack.count() == steps,
             titles=[row['title'] for row in pending], said=split.status.text())
        shot('03-split-ai-preview')
        split.adopt_button.click()
        settle(600)
        state = stored()
        note('采用 writes the six chapters as one undo step, the bar on and clear of the captions',
             len(state.get('chapters', ())) == 6 and page.undo_stack.count() == steps + 1 and state.get('enabled')
             and state.get('avoid_captions')
             and not placement.collisions(bar.normalized(state), wizard.caption_boxes, *wizard.film_size),
             edge=state.get('edge'), notes=[n.text for n in chapter_plan_ai.notes(state.get('chapters', ()))])
        view = split.manuscript
        point = manuscript_gap(view, 14)              # the third sentence of 「装 CPU 散热」
        mouse(view.viewport(), QMouseEvent.Type.MouseMove, point)
        settle(300)
        note('hovering between two sentences offers 「从这里分章」', bool(view.hover) and view.hover[0] == 'gap')
        shot('04-split-adopted-hover-gap')
        before = len(stored()['chapters'])
        click(view.viewport(), point)
        split_ok = len(stored()['chapters']) == before + 1 and page.undo_stack.count() == steps + 2
        header = next(item for item in view.rows if item.kind == 'header'
                      and stored()['chapters'][item.chapter]['start_ms'] == page.project.cues[14].start_ms)
        view.verticalScrollBar().setValue(max(0, header.top - 140))
        settle(200)
        mouse(view.viewport(), QMouseEvent.Type.MouseMove, QPointF(320, header.top - view.verticalScrollBar().value()))
        shot('05-split-after-click-split')
        click(view.viewport(), QPointF(320, header.top - view.verticalScrollBar().value()))
        note('a click between two sentences splits (one undo step); a click on that boundary takes it back',
             split_ok and len(stored()['chapters']) == before and page.undo_stack.count() == steps + 3)
        point = manuscript_gap(view, 37)              # the second sentence of 「理线」 (the playhead is in 「装 CPU 散热」)
        click(view.viewport(), point + QPointF(0, 14))
        settle(3000, until=ready)
        chapter = chapter_plan_ai.chapter_at(stored()['chapters'], wizard.time_ms)
        note('a click on a sentence moves the picture and 「画面停在 …（第 N 章）」, the sentence mark and the strip with it',
             wizard.time_ms == page.project.cues[37].start_ms and f'（第 {chapter + 1} 章）' in split.where.text()
             and stored()['chapters'][chapter]['title'] == '理线' and view.playing_cue == 37
             and split.strip.head == wizard.time_ms, said=split.where.text())
        shot('05b-split-after-click-sentence')

        wizard.go(1)
        settle(8000, until=ready)
        look = wizard.look
        shot('06-look')
        look.ai_input.setPlainText('热血游戏实况，霓虹感，像游戏里的血条')
        look.make_provider = lambda _settings: FakeLooks()
        look.look_up = lambda _words, cancelled=None: ''             # no network in this check
        said = []
        look.run_ai()
        shot('06b-look-ai-thinking')
        settle(20000, until=lambda: said.append(look.status.text()) or look._job is None)
        note('the wait says what the model is doing and for how long; 思考强度 starts at 高',
             any('构思' in words for words in said) and any('正在画第 3 套' in words for words in said)
             and look.effort.currentData() == 'high', said=sorted(set(said)), effort=look.effort.currentText())
        note('every candidate carries drawings of its own',
             all(card.values['track_image'] and card.values['played_image'] for card in look.candidates))
        note('AI 设计 gives three candidates and previews the first without writing it',
             len(look.candidates) == 3 and wizard.pending_look is not None
             and stored().get('look') != wizard.pending_look[1].get('look'),
             names=[card.name for card in look.candidates], said=look.status.text())
        shot('07-look-ai-candidates')

        look.set_reference(robot_picture())
        look.ai_input.setPlainText('橙色机器人主题，用参考图当播放头，沿着进度条走')
        look.make_provider = lambda _settings: FakeWordyLooks()
        look.run_ai()
        settle(20000, until=lambda: look._job is None)
        previewed = wizard.pending_look[1] if wizard.pending_look is not None else {}
        own = str(previewed.get('playhead_image') or '')
        from PySide6.QtWidgets import QLabel
        shown = [' '.join(label.text() for label in card.findChildren(QLabel)) for card in look.candidates]
        note('a reference picture and a wordy answer (a fenced block per look): three candidates, the first '
             'previews the reference picture as the playhead, no candidate uses 兔白 or mentions her',
             len(look.candidates) == 3 and previewed.get('playhead') == 'image' and bool(own) and Path(own).is_file()
             and page.chapter_bar.current().get('playhead_image') == own
             and all(card.values.get('playhead_image') != 'builtin:bunny' for card in look.candidates)
             and not any('兔白' in words for words in shown),
             names=[card.name for card in look.candidates], cards=shown,
             playheads=[card.values.get('playhead_image') for card in look.candidates], said=look.status.text())
        shot('07b-look-ai-reference-playhead')
        shot('07c-studio-reference-playhead', page)
        look.set_reference(None)
        look.tiles['neon'].click()
        settle(600)
        note('a built-in look previews (pill 「预览：…」), the project keeps its look',
             look.pill.isVisible() and stored().get('look') != 'neon' and page.chapter_bar.current().get('look') == 'neon')
        shot('08-look-tile-preview')
        count = page.undo_stack.count()
        look.apply_button.click()
        settle(400)
        note('套用 writes the look as one undo step', stored().get('look') == 'neon' and page.undo_stack.count() == count + 1)

        more_tuning(look)

        wizard.go(2)
        settle(8000, until=ready)
        place = wizard.place
        from PySide6.QtWidgets import QScrollArea
        area = place.findChild(QScrollArea, 'cwScroll')
        note('step ③: the three cards fit beside the picture without scrolling; the bar is clear of the captions',
             place.tag.property('tone') == 'good' and not place.alert.isVisible()
             and area.verticalScrollBar().maximum() == 0, said=place.tag.text(), how=place.how.text(),
             scroll=area.verticalScrollBar().maximum(), column=[area.width(), area.height()])
        shot('09-place-clear')
        place.avoid.click()
        page.chapter_bar.update('条的位置', edge=30)
        settle(600)
        note('moved onto the captions by hand with 自动避开字幕 off: red boxes, a red notice and 「让开字幕」',
             place.tag.property('tone') == 'bad' and place.alert.isVisible() and place.make_room.isVisible(),
             tag=place.tag.text(), said=place.result.text())
        shot('10-place-covering')
        count = page.undo_stack.count()
        place.make_room.click()
        settle(600)
        note('「让开字幕」 moves it off at once, one undo step, 自动避开字幕 on', place.tag.property('tone') == 'good'
             and not place.alert.isVisible() and place.avoid.isChecked() and page.undo_stack.count() == count + 1
             and not placement.collisions(bar.normalized(stored()), wizard.caption_boxes, *wizard.film_size),
             edge=stored().get('edge'))
        shot('11-place-make-room')
        times_and_colour(place)
        boundaries(place)

    def more_tuning(look):
        """Step ②'s 「更多细调」 (2026-12-10): the drawer over the looks list; a picture for the played part
        (the file dialog is answered in-process)."""
        from PySide6.QtGui import QColor, QImage, QPainter
        from PySide6.QtWidgets import QFileDialog
        look.more_button.click()
        settle(600)
        drawer = look.side.currentWidget()
        note('「更多细调」 opens the drawer in place of the looks list, grouped, on one screen',
             look.side.currentIndex() == 1 and look.tuning.isVisible() and drawer.verticalScrollBar().maximum() == 0
             and look.more_button.isChecked() and look.preview.badge.endswith('改了马上看到'),
             scroll=drawer.verticalScrollBar().maximum(), size=[drawer.width(), drawer.height()],
             badge=look.preview.badge)
        shot('08b-look-more-tuning')
        picture = output / 'stripes.png'
        image = QImage(64, 16, QImage.Format.Format_ARGB32)
        image.fill(QColor('#2fd4ff'))
        painter = QPainter(image)
        for x in range(0, 64, 16):
            painter.fillRect(x, 0, 8, 16, QColor('#ffe14d'))
        painter.end()
        image.save(str(picture))
        opener = QFileDialog.getOpenFileName
        try:
            QFileDialog.getOpenFileName = staticmethod(lambda *_a, **_k: (str(picture), ''))
            look.tuning.played_pick.click()
            settle(600)
        finally:
            QFileDialog.getOpenFileName = opener
        note('the played part is a picture', stored().get('played_image') == str(picture),
             names=look.tuning.skin_name.text())
        shot('08c-look-more-tuning-picture')
        look.tuning.back.click()
        settle(300)
        note('「‹ 回到外观列表」 goes back', look.side.currentIndex() == 0)

    def times_and_colour(place):
        """A typed start and a chapter's own colour in 「逐章看一遍」 (the colour dialog is answered
        in-process; the time is typed)."""
        from PySide6.QtGui import QColor
        from ..caption_style import studio_fill_editors
        from ..studio.chapter_bar_ui import format_ms
        rows_widget = place.rows
        count = len(stored()['chapters'])
        note('「逐章看一遍」 has every chapter in its rows, nothing runs off sideways',
             len(rows_widget.rows) == count and rows_widget.area.horizontalScrollBar().maximum() == 0
             and all(rows_widget.title(index).width() > 60 for index in range(count)),
             tag=place.rows_tag.text(), title_width=rows_widget.title(0).width())
        start = stored()['chapters'][1]['start_ms'] + 2000
        editor = rows_widget.start(1)
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        settle(300)
        editor.selectAll()
        QTest.keyClicks(editor, f'{start // 60000}:{start % 60000 / 1000:06.3f}')
        QTest.keyClick(editor, Qt.Key.Key_Return)
        settle(500)
        rows = stored()['chapters']
        note('a typed start moves the chapter and the end of the one before; the wizard stays open',
             rows[1]['start_ms'] == start and rows[0]['end_ms'] == start and wizard.isVisible()
             and rows_widget.start(1).text() == format_ms(start),
             typed=rows_widget.start(1).text(), before_end=rows_widget.end(0).text())
        editor.clearFocus()
        picker = studio_fill_editors.pick_colour
        try:
            studio_fill_editors.pick_colour = lambda *_a, **_k: QColor('#ffd400')
            place.rows.dot(1).click()
            settle(400)
        finally:
            studio_fill_editors.pick_colour = picker
        note('chapter 2 has its own colour, in the picture too', stored()['chapters'][1].get('color') == '#ffd400'
             and wizard.shown(2)['chapters'][1].get('color') == '#ffd400')
        shot('12-place-times-and-colour')

    def boundaries(place):
        """「上一个 / 下一个分界」 and 「播分界前后 3 秒」 with the real frames (ffmpeg stills every half second):
        how many arrive while it plays and whether the picture moves on, then 「连播」 for the rest."""
        player = place.player
        arrived, shown = [], set()
        wizard._mail.clip.connect(lambda token, ms, *_: arrived.append((token, ms, time.monotonic())))
        player.moved.connect(lambda: shown.add(id(wizard.frame)))
        place.boundary = 2
        place.step_boundary(-1)
        settle(3000, until=ready)
        moment = stored()['chapters'][1]['start_ms']
        note('「‹ 上一个分界」 goes to the start of chapter 2 and ticks it',
             wizard.time_ms == moment and place.strip.seen_edges == {1}, where=place.where.text())
        started = time.monotonic()
        place.play_button.click()
        playing = settle(6000, until=lambda: player.state == 'playing')
        waited = time.monotonic() - started
        settle(2500)
        badge = place.preview.badge
        shot('13-place-playing')
        done = settle(15000, until=lambda: player.state == 'idle')
        note('「▶ 播分界前后 3 秒」 plays in the picture (several frames), then stays on the boundary',
             playing and done and len(shown) >= 6 and wizard.time_ms == moment and badge.startswith('▶'),
             first_frame_s=round(waited, 2), frames=len(arrived), distinct=len(shown), badge=badge,
             where=place.where.text())
        arrived.clear()
        started = time.monotonic()
        place.all_button.click()
        settle(2000)
        total = len(player.spans)
        done = settle(90000, until=lambda: player.state == 'idle')
        count = len(stored()['chapters'])
        note('「⏩ 连播」 plays every boundary and ticks them all', done and total == count - 1
             and place.strip.seen_edges == set(range(1, count)) and place.rows_tag.text().endswith(f'{count - 1} / {count - 1}'),
             spans=total, seconds=round(time.monotonic() - started, 1), frames=len(arrived), tag=place.rows_tag.text())
        shot('14-place-all-seen')
        place._back_to_look()
        settle(600)
        note('「回第 ② 步改」 goes to the looks', wizard.step == 1 and wizard.look.side.currentIndex() == 0)
        wizard.go(2)
        settle(3000, until=ready)

    def blank_case():
        from ..timeline.studio_edit_sequence import TimelineMarker, sequence_of
        split = wizard.split
        steps = page.undo_stack.count()
        note('without captions AI is off and the markers come first',
             split.mode == 'markers' and not split.source_buttons['ai'].isEnabled(), said=split.status.text())
        shot('21-split-no-captions')
        markers = sequence_of(page.project).markers
        for index, (ms, label) in enumerate(((30_000, '开箱'), (75_000, '装机'), (130_000, '点亮'))):
            markers.append(TimelineMarker(f'chapter-demo-{index}', ms, label))
        split.choose('markers')
        settle(400)
        note('the timeline markers make a preview of four chapters',
             len(wizard.pending_chapters or ()) == 4 and page.undo_stack.count() == steps,
             titles=[row['title'] for row in wizard.pending_chapters or ()])
        shot('22-split-markers-preview')
        split.count.setValue(4)
        split.choose('even')
        settle(400)
        shot('23-split-even-preview')
        split.choose('markers')
        wizard.next()
        settle(8000, until=ready)
        note('采用并下一步 writes the markers\' chapters and goes to ②',
             wizard.step == 1 and len(stored().get('chapters', ())) == 4 and page.undo_stack.count() == steps + 1)
        wizard.look.tiles['sport'].click()
        shot('24-look-tile-preview')
        wizard.go(2)
        settle(8000, until=ready)
        note('step ③ says there are no captions to cover', wizard.place.tag.text() == '没有字幕'
             and not wizard.place.alert.isVisible() and not wizard.place.avoid.isEnabled(), said=wizard.place.how.text())
        shot('25-place-no-captions')

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            if os.environ.get('TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO') == '1':      # the graphics device does not start here
                from ..playback import mpv_graphics
                mpv_graphics.remembered = lambda identity, *, now=None: 3
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                built = studio()
                state = built is not None and dict(
                    project=built.project is not None, visible=built.isVisible(), ready=built._readiness.ready,
                    loading=window._studio_loading_session.active)
                raise RuntimeError(f'the project did not open: {state or "no studio page"}')
            page = studio()
            page.volume_slider.setValue(0)
            apply_theme(spec.get('theme', 'plum'), app)
            settle(2000)
            page._seek(spec['at_ms'] / 1000)
            settle(1500)
            track = page.project.video_tracks[0]
            if track.clips:
                page._video_clip_selected(track.id, track.clips[0].id)
            from ..studio.tool_panel_pages import show_tool_panel
            show_tool_panel(page, 'video')
            settle(1200)
            card = page.chapter_bar_card
            note('the 章节进度条 card is the first card of the video page, open, with 「打开章节向导」',
                 card.isVisible() and card.is_expanded() and page.chapter_bar_edit_button.isVisible(),
                 summary=card.summary.text())
            shot('00-card-before', page.context_panel)
            window.grab().save(str(output / '00-window.png'))
            open_wizard()
            (captions_case if spec['kind'] == 'captions' else blank_case)()
            count = page.undo_stack.count() + sum(1 for step in (0, 1) if wizard.pending_here(step))
            wizard.finish()
            settle(800)
            note('完成 closes the wizard and keeps what was written (a look still previewed is applied)',
                 page._chapter_wizard is None and page.undo_stack.count() == count and stored().get('enabled'),
                 chapters=len(stored().get('chapters', ())), look=stored().get('look'))
            settle(1500)
            path = output / '12-workbench-preview.png'
            page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
            settle(3000, until=path.is_file)
            if path.is_file():
                result['shots'].append(path.name)
            shot('13-card-after', page.context_panel)
            result['final'] = {k: v for k, v in stored().items() if k in ('enabled', 'position', 'edge', 'look',
                                                                          'avoid_captions', 'title_mode')}
            result['final']['chapters'] = [dict(title=row['title'], start_ms=row['start_ms'], summary=row.get('summary', ''))
                                           for row in stored().get('chapters', ())]
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['steps']) and not result['errors'] and all(step['ok'] for step in result['steps'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
