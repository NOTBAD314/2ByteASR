"""兔白 on the pages where people wait or decide what to do next (2026-11-27).

User (2026-11-27): while recognising, give her more scenes and moves, so there is something to
watch and it is never boring; the same on the finished-result page, the AI glossary proofreading
page and the video export. She should also report on her own where things stand and suggest what
to do next, hop over there to play and draw the eye; on Home too.

``SceneErrands`` is mixed into ``bunny_errands.BunnyErrands`` and uses its steps (Hop, Leap, Wait)
and helpers. Four scenes besides Home and the studio:

- 'progress' — the recognition progress page: she rides the progress bar (hopping on as it
  grows), hops along the four phase cards, reads the newest recognised line from a book on the
  "current step" card; every so often, at a phase change and at 25/50/75/90 % she says how far it
  is and roughly how long is left.
- 'result' — the finished page: a cheer on arrival with what came out, hops over the action cards,
  then goes to the card worth doing next (AI glossary proofreading when it is ready, else the
  studio, then export) and knocks on it with a suggestion.
- 'proofread' — AI glossary proofreading: points at what to press (AI 校对 / 按词库匹配 / 套用),
  rides its progress bar while the AI works and reports the count.
- 'export' — the studio's video export: rides the render bar, reports the percentage, cheers
  when the file is out and suggests opening its folder.

On Home ``_suggestion('home')`` is the next step there (choose a file, then start).
Nothing here presses anything: the suggestions are words, a knock and a wobble.

A scene of its own, 'loading' (2026-11-27, user: while a project opened she still roamed as on
Home, and a second bunny sat on the loading card): while the studio's loading card shows she
does no errands, fidgets or pounces. She hops over and sits on the card's top edge where its own
little bunny sat (that one steps aside while she is there), watches it, and is sad with the
card when opening fails; when the card goes she is free again.
"""
from __future__ import annotations

import math
import random
import re
import time

from PySide6.QtCore import QPointF

PROGRESS_PAGE, RESULT_PAGE = '识别进度', '识别完成的结果页'
SCENES = ('progress', 'result', 'proofread', 'export')
LOADING = 'loading'              # the studio's loading card: she sits on it and stays put
LOADING_LOOK_S = 0.5             # how often she checks the card while sitting on it
REPORT_GAP_S = 32.0              # between two "how far" reports while something runs
EVENT_GAP_S = 7.0                # between two lines about events (a phase changed, a milestone)
MILESTONES = (25, 50, 75, 90)
SCENE_GAP_S = (4.0, 8.0)         # between her scene errands on these pages (they are for watching)
SUGGEST_GAP_S = 45.0             # a suggestion is knocked on at most this often
HOME_SUGGEST_IDLE_S = 40.0       # on Home, this long without input before she points at the next step

# 2026-11-28: Dual-style scene pools (>= 10 unique lively + >= 10 unique soft each), preserving test_bunny_scenes contracts.
SCENE_POOLS = {
    'enter_progress': (
        ('开始跑字幕咯，我蹲在进度条旁边陪你看着～', '出发！跑完了我第一个跳出来告诉你！', '我先去进度条占个位，做好了马上告诉你～',
         '坐稳等出炉就行，有动静了我陪你盯着呢。', '全速听写中，出了结果第一时间喊你、告诉你！', '先蹲这儿看着，陪你等整条片子认完。',
         '进度条动了！我蹲在上面帮你数着，做好立刻告诉你。', '我就在旁边守着陪你等～希望这次别歪太多词。', '刚找好舒服地方趴下，这就陪你盯着进度。',
         '有动静我会大声告诉你的，先歇口气吧～'),
        ('开始做字幕咯！兔白陪你守在这里～', '出发！做好了兔白第一个告诉你！', '交给我盯进度，兔白陪你等出炉～',
         '别着急，兔白坐在这里陪着你等呀～', '已经在努力识别啦，完成就第一时间告诉你～', '陪你一起看着进度条慢慢往前走～',
         '小兔纸喝口水歇会儿，好消息马上告诉你哦～', '兔白会安安静静陪你等它做完的！', '每听完一小段就会离完成更近一点，陪着你呢～',
         '乖乖看着进度中，出炉立刻大声告诉你！'),
    ),
    'enter_proofread': (
        ('这里是 AI 词库校对：专门揪人名错字，你点了采用才改原文。', 'AI 词库校对开张！待会儿看能拎出多少写歪的角色名。',
         '进 AI 词库校对扫一圈，藏起来的错词挺好找的。', '欢迎来到 AI 词库校对，这活比逐条自己翻省力多啦。',
         '这里是 AI 词库校对，只给建议不动原稿，放心看。', '到 AI 词库校对了，顺便看看它有没有把主角名字听岔。',
         '进 AI 词库校对瞧瞧，同音写错的名字一般一抓一个准。', '这里是 AI 词库校对：勾完再点采用就行，不怕乱改。',
         'AI 词库校对上线～专治各种游戏技能名和外号写错。', '打开 AI 词库校对准备抓虫咯，写错的都会列在下面。'),
        ('这里是 AI 词库校对：专治人名错字，采用后才会写进去～', '来到 AI 词库校对页面啦，一起检查有没有写错的名字吧～',
         '这里是 AI 词库校对，它会给出修改建议，由你决定要不要采用哦～', 'AI 词库校对准备好了，温柔帮你核对专有名词呀～',
         '在 AI 词库校对里慢慢挑选，不勾选就不会改动原文字幕呢～', '进 AI 词库校对啦，主角名和技能名都可以仔细查一遍哦！',
         '这里是 AI 词库校对，帮小兔纸省掉一条条手翻的时间～', '打开 AI 词库校对了呢，挑出真正需要改的再采用就行啦～',
         'AI 词库校对陪你一起把错别字轻轻修好～', '欢迎进到 AI 词库校对，兔白就在旁边帮你一起看！'),
    ),
    'enter_export': (
        ('要导出视频啦？我先去进度条上面蹲好位置。', '准备导出视频了？我在旁边帮你盯着画质和进度条。',
         '到导出视频这一步咯，希望一路顺滑别卡壳。', '走起！准备导出视频，坐等看这次成片啥样。',
         '导出视频页面报到～参数选好就开压吧，我看着呢。', '坐等导出视频大功告成，这期弄完能歇一会儿了。',
         '进导出视频页面了，看看分辨率和格式没毛病就走起～', '进入导出视频最后一关，我占好座位帮你看着进度。',
         '要导出视频发片啦？出来记得让我瞧一眼成片。', '最后一站：导出视频！兔白就位盯紧了。'),
        ('要导出视频啦？兔白坐在进度条上帮你督工！', '准备好导出视频了吗？兔白盯着进度条呢～',
         '来到导出视频这一步啦，离发片就差最后一点点！', '准备导出视频咯，检查一下格式和画质就好啦～',
         '导出视频的进度条由兔白乖乖守着哦～', '马上要导出视频了呢，真是令人开心的一刻～',
         '导出视频前再看一眼设置，剩下的交给兔白陪着你！', '哇，已经走到导出视频啦，小兔纸好厉害！',
         '坐稳等导出视频啦～希望一路顺顺利利！', '导出视频中兔白也会在旁边加油打气的哦～'),
    ),
    'work_export_start': (
        ('开始导出！显卡风扇转起来了，我抓紧进度条坐稳～', '开始导出咯～进度条快跑，我要搭个顺风车！',
         '开始导出！我蹲这儿盯着，别卡在半路就行。', '嘟——开始导出发车了！我在上头押运～',
         '开始导出！这次顺顺利利一遍过吧。', '走起！开始导出成片，趁这会儿可以喝口水歇下。',
         '开始导出啦，我老老实实趴在渲染条上面看着。', '开始导出！放心，这时候我绝不手欠去拍进度条。',
         '画面帧数在往上跑了～开始导出大工程咯。', '开始导出！坐等成品出锅。'),
        ('开始导出！兔白盯着呢～', '开始导出咯，兔白陪着你慢慢等呀～',
         '开始导出啦！一步一步压成漂漂亮亮的视频～', '已经开始导出，小兔纸先去歇会儿眼睛吧～',
         '开始导出咯，进程稳稳往前走呢！', '开始导出！兔白乖乖坐在上面帮你看着～',
         '开始导出啦～期待马上就能见到成品！', '开始导出咯，不着急不着急，加油～',
         '开始导出！风调雨顺，稳稳压制出炉～', '开始导出！一帧一帧都在认真画出来呢～'),
    ),
    'work_proofread_start': (
        ('AI 开始校对了，兔白凑过来一起帮着找错字～', 'AI 开始校对了！看能抓出几处写歪了的角色名！',
         'AI 开始校对了，坐等一排修改建议跳出来～', '嗡嗡——AI 开始校对了！我帮小兔纸盯着它认真干活！',
         'AI 开始校对了～看看这次有多少同音错字要被找出来！', 'AI 开始校对了，一会儿勾勾点点肯定超解压！',
         'AI 开始校对了！照着词库对一遍，错字别想蒙混过去～', 'AI 开始校对了，我也看着能挑出啥好东西！',
         'AI 开始校对了！正在一行行比对呢，应该很快就好～', 'AI 开始校对了～先喝口水等结果排出来！'),
        ('AI 开始校对了，兔白帮你看着～', 'AI 开始校对了哦，先喝口茶等它跑完吧～',
         'AI 开始校对了！正在一行一行认真对照词库呢～', 'AI 开始校对了，兔白守在这里看着进度～',
         'AI 开始校对了，马上就能把写错的名字揪出来咯！', 'AI 开始校对了，先不用急，有兔白盯着呀～',
         'AI 开始校对了，一会儿就能挑挑拣拣改掉错字了～', 'AI 开始校对了～每条建议都会干干净净列出来的～',
         'AI 开始校对了，认真工作中的小帮手真可靠～', 'AI 开始校对了，很快就能轻松搞定人名检查！'),
    ),
    'work_export_done': (
        ('视频导出好啦！🎉 太棒啦，终于不用再等了！', '视频导出好啦！🎉 顺顺利利，快去文件夹看看成品吧！',
         '视频导出好啦！🎉 一次就做出来了，真开心！', '视频导出好啦！🎉 兔白从头陪你盯到最后一秒哦～',
         '视频导出好啦！🎉 赶紧点开瞄一眼怎么样！', '视频导出好啦！🎉 带着字幕整整齐齐出来咯！',
         '视频导出好啦！🎉 我盯进度也有功劳吧，摸一下头当奖励呗～', '视频导出好啦！🎉 搞定收工，可以去歇一会儿啦！',
         '视频导出好啦！🎉 咻——圆满完成，厉害厉害！', '视频导出好啦！🎉 叮当叮当～出锅咯！'),
        ('视频导出好啦！🎉', '视频导出好啦！🎉 辛苦啦，快去欣赏成品吧～',
         '视频导出好啦！🎉 太棒了，顺顺利利完成咯～', '视频导出好啦！🎉 撒花撒花，成就感满满呢！',
         '视频导出好啦！🎉 好耶，可以打开文件夹看看成果啦～', '视频导出好啦！🎉 兔白跟着你一起欢呼～',
         '视频导出好啦！🎉 又完成一部作品啦，小兔纸真厉害！', '视频导出好啦！🎉 喝口热茶休息一下吧～',
         '视频导出好啦！🎉 整整齐齐带着字幕出来咯！', '视频导出好啦！🎉 恭喜大功告成，太开心啦！'),
    ),
    'work_proofread_done': (
        ('校对好了！抓出几条嫌疑错词，你点了采用才会改进去。', '校对好了！过一遍建议，对味的话直接勾上采用就行。',
         '校对好了！揪出不少可疑用词，选好点采用立马生效。', '校对好了！建议都摊开摆好啦，改哪条你说了算。',
         '校对好了！瞅瞅结果吧，不想改的一条也不用勾。', '校对好了！人名和术语都帮忙对过一遍，省心多啦。',
         '校对好了！挑挑看，省得自己一条条肉眼找了。', '校对好了！我都码齐了等你过目，采用之后才改字幕。',
         '校对好了！快看看抓准了多少错别字～', '校对好了！核对一下再点采用，稳稳的。'),
        ('校对好了！先检查建议，采用要改的用词～', '校对好了哦，一条条看看要改的勾上就好啦～',
         '校对好了！不勾选的原文都乖乖留着，放心挑吧～', '校对好了呢，看看这次帮小兔纸找出了多少错字～',
         '校对好了！仔细看一眼建议再采用会更稳妥哦～', '校对好了，辛苦等待啦，现在可以轻松改词咯～',
         '校对好了！选好的条目采用之后就会写进字幕啦～', '校对好了呢，这下人名和术语就能整齐多啦～',
         '校对好了！有兔白看着是不是省心好多呀～', '校对好了，选好要改的地方直接采用就行咯～'),
    ),
    'ride_bar': (
        ('坐到进度条上看～这高处视野确实不错。', '进度条跑快点～我蹭个顺风车！', '悄悄趴到进度条上歇会儿，顺便帮你看着。',
         '居高临下当个监工，不乱动不捣蛋～', '呀吼～进度条往右挪了，坐稳抓牢！', '搭便车咯～感觉像蹲在移动的小扫地机上！',
         '跟着百分比一跳一跳挪动，还怪好玩的。', '小脚丫垂在半空晃悠～陪进度条慢慢往前走。', '踩在上面轻晃两下……就晃一下，不至于把它踩卡吧？',
         '坐好扶稳，顺风车往前推进中～'),
        ('坐到进度条上看～', '进度条，冲呀！', '兔白搭个顺风车～',
         '坐在进度条上陪着你呀～', '晃呀晃，跟着进度往前走一走～', '乖乖蹲在上面当小加油站哦！',
         '小脚丫跟着进度条一跳一跳的～', '上面风光不错呢，一起等它跑到终点吧～', '轻飘飘坐上来啦，帮进度条加加油！',
         '一点一点往前推进中，真开心呀～'),
    ),
}


def percent_of(text) -> int | None:
    match = re.search(r'(\d{1,3})\s*%', str(text or ''))
    return max(0, min(100, int(match.group(1)))) if match else None


def seconds_of(text) -> float | None:
    match = re.search(r'(\d+):(\d{2})(?::(\d{2}))?', str(text or ''))
    if not match:
        return None
    a, b, c = match.group(1), match.group(2), match.group(3)
    return int(a) * 3600 + int(b) * 60 + int(c) if c is not None else int(a) * 60 + int(b)


def eta_words(elapsed: float | None, percent: int | None) -> str:
    """Roughly how long is left, from the time spent and the share done ('' when too early to say)."""
    if elapsed is None or percent is None or percent < 4 or percent >= 100 or elapsed < 20:
        return ''
    left = elapsed * (100 - percent) / percent
    if left < 60:
        return '不到一分钟'
    if left < 3600:
        return f'大约 {max(1, round(left / 60))} 分钟'
    return f'大约 {left / 3600:.1f} 小时'


def _shown(widget) -> bool:
    try:
        return widget is not None and widget.isVisible() and widget.width() > 4 and widget.height() > 4
    except RuntimeError:
        return False


def _text(widget) -> str:
    try:
        return ' '.join(str(widget.text() or '').split()) if widget is not None else ''
    except (RuntimeError, AttributeError):
        return ''


class SceneErrands:
    """Mixed into BunnyErrands: the waiting-and-deciding pages."""

    # ------------------------------------------------------------ where she is
    def scene(self) -> str:
        """'loading', 'progress', 'result', 'proofread', 'export' or ''."""
        window = self.window
        try:
            if self.loading_view() is not None:
                return LOADING
            pages = getattr(window, 'pages', None)
            current = pages.currentWidget() if pages is not None else None
            if current is not None and current is getattr(window, 'glossary_proofread_page', None):
                return 'proofread'
            page = self.page()
            if page == PROGRESS_PAGE:
                return 'progress'
            if page == RESULT_PAGE:
                return 'result'
            studio = self._studio() if page == '字幕工作台' else None
            if studio is not None and _shown(getattr(studio, 'export_workspace', None)):
                return 'export'
        except RuntimeError:
            return ''
        return ''

    def loading_view(self):
        """The studio's loading card while it shows (opening a project, or its failure), else None."""
        session = getattr(self.window, '_studio_loading_session', None)
        view = getattr(session, 'view', None) if session is not None else None
        if view is None or getattr(session, 'state', '') not in ('preparing', 'failed'):
            return None
        return view if _shown(view) else None

    def _loading_seat_spot(self, view):
        """Her card-sized top-left sitting on the loading card's top edge where its bunny sits."""
        from PySide6.QtCore import QPoint
        from .bunny_errands import SEAT
        card, perch = view.card, getattr(view, 'perch', None)
        if not _shown(card):
            return None
        top_left = card.mapTo(self.window, QPoint(0, 0))
        left, right = top_left.x(), top_left.x() + card.width()
        if perch is not None:
            x = perch.mapTo(self.window, QPoint(perch.width() // 2, 0)).x()
        else:
            x = right - 140
        x = max(left + 60, min(x, right - 60))
        spot = self.puck.spot_for(SEAT, QPointF(x, top_left.y() + 3))
        # A card high in a small window leaves no room above it: she sits a little lower, over the
        # card's empty top-right corner, rather than nowhere.
        return spot if self._fits(spot) else self.puck._clamp(spot)

    def _loading_seat(self, view):
        """The 'loading' errand: over to the card, sit on it, stay there until the card goes."""
        from .bunny_errands import Hop, Leap
        mascot, puck = self.mascot, self.puck
        session = getattr(self.window, '_studio_loading_session', None)
        seated = False
        sad = False
        try:
            while True:
                spot = self._loading_seat_spot(view)
                if spot is not None and math.hypot(spot.x() - puck.pos.x(), spot.y() - puck.pos.y()) > 3:
                    if seated:                         # the card moved (the window was resized)
                        mascot.stop_move('sit')
                        view.set_live_bunny(False)
                        seated = False
                    if math.hypot(spot.x() - puck.pos.x(), spot.y() - puck.pos.y()) > 260:
                        side = 1 if spot.x() >= puck.pos.x() else -1
                        yield Hop(self, QPointF(spot.x() - 90 * side, spot.y() + 60))
                    yield Leap(self, spot, height=36)
                    self._face(False)
                    mascot.play('sit')
                    view.set_live_bunny(True)          # the card's own little bunny steps aside
                    self.home = QPointF(puck.pos)
                    seated = True
                failed = getattr(session, 'state', '') == 'failed'
                if failed != sad:
                    sad = failed
                    mascot.set_mood('sad' if failed else 'idle')
                    if failed:
                        self._line(random.choice(('没打开……按「重试」再试一次？', '呜，没能打开工程')))
                self._focus((-.3, .55) if seated else None)   # looking down at the card
                yield LOADING_LOOK_S
        finally:
            self._focus(None)
            mascot.stop_move('sit')
            mascot.set_mood('idle')
            try:
                view.set_live_bunny(False)
            except RuntimeError:
                pass
            self.home = QPointF(puck.pos)

    def _proofread_page(self):
        return getattr(self.window, 'glossary_proofread_page', None)

    def _export_page(self):
        studio = self._studio()
        return getattr(studio, 'export_workspace', None) if studio is not None else None

    def _scene_bar(self, context):
        """The progress bar of this scene, when it is shown (and something runs)."""
        if context == 'progress':
            bar = getattr(self.window, 'progress_bar', None)
        elif context == 'proofread':
            page = self._proofread_page()
            bar = getattr(page, 'ai_progress_bar', None)
        elif context == 'export':
            page = self._export_page()
            bar = getattr(page, 'progress', None) if page is not None and getattr(page, '_running', False) else None
        else:
            bar = None
        return bar if _shown(bar) and bar.width() >= 120 else None

    def scene_cards(self, context) -> list:
        window = self.window
        if context == 'progress':
            return list(getattr(window, 'phase_cards', []) or [])
        if context == 'result':
            names = ('result_ai_card', 'open_studio_result_button', 'export_result_button', 'result_return_button')
            return [getattr(window, name, None) for name in names]
        return []

    def _bar_percent(self, context) -> int | None:
        if context == 'progress':
            value = percent_of(_text(getattr(self.window, 'progress_percent', None)))
            if value is not None:
                return value
        bar = self._scene_bar(context)
        if bar is None:
            return None
        try:
            span = bar.maximum() - bar.minimum()
            return round(100 * (bar.value() - bar.minimum()) / span) if span > 0 else None
        except (RuntimeError, AttributeError):
            return None

    # ------------------------------------------------------------ what she can do here
    def scene_candidates(self, context) -> list:
        found = []
        bar = self._scene_bar(context)
        if bar is not None and self._seat_spot(bar) is not None:
            found += [('ride_bar', (bar, context))] * 2       # the favourite while something runs
        if context == 'progress':
            card = getattr(self.window, 'current_stage_card', None)
            if _shown(card) and self._seat_spot(card, point=self._feet()) is not None:
                found.append(('watch_log', card))
        suggestion = self._suggestion(context)
        if suggestion is not None and time.monotonic() - getattr(self, '_suggested_at', -1e9) > SUGGEST_GAP_S:
            found += [('suggest', suggestion)] * 2
        return found

    @staticmethod
    def _feet():
        from .bunny_errands import FEET
        return FEET

    def _suggestion(self, context):
        """(widget, words) worth doing next here, or None."""
        window = self.window

        def usable(widget):
            return _shown(widget) and widget.isEnabled()
        if context == 'result':
            ai = getattr(window, 'result_ai_card', None)
            if usable(ai):
                return ai, random.choice(('下一步推荐「AI 词库校对」：让 AI 找出写错的人名和术语，你勾选的才会改～',
                                          '先做一次「AI 词库校对」吧，角色名写错的话一下就能找出来！'))
            studio = getattr(window, 'open_studio_result_button', None)
            export = getattr(window, 'export_result_button', None)
            if usable(studio) and (not usable(export) or random.random() < .65):
                return studio, random.choice(('打开「字幕工作台」看看吧：可以逐句检查、调时间轴和换字幕样式～',
                                              '想做成带字幕的视频？先去「字幕工作台」，样式调好就能导出！'))
            if usable(export):
                return export, '急着用的话，按「导出字幕」就能存成 SRT、ASS 这些文件～'
            return None
        if context == 'proofread':
            page = self._proofread_page()
            if page is None:
                return None
            adopt = getattr(page, 'batch_adopt', None)
            if usable(adopt):
                return adopt, '看过的改法勾上以后，按「采用所选」才会写进字幕哦～'
            ai = getattr(page, 'ai_button', None)
            if usable(ai) and not self._scene_running('proofread'):
                return ai, random.choice(('按「AI 校对」，兔白帮你把写错的人名、术语都找出来！',
                                          '词库里有的词，也可以先按「按词库匹配」免费查一遍～'))
            return None
        if context == 'export':
            page = self._export_page()
            if page is None or getattr(page, '_running', False):
                return None
            folder = getattr(page, 'open_folder_button', None)
            if usable(folder):
                return folder, '视频导出好啦！按「打开文件夹」去看看成品吧～'
            go = getattr(page, 'export_button', None)
            if usable(go):
                return go, '格式和画质选好了就按「导出」，兔白在这里帮你盯着进度！'
            return None
        if context == 'home':
            start = getattr(window, 'start_button', None)
            if usable(start):
                return start, random.choice(('素材准备好了！按「开始生成字幕」就出发吧～', '一切就绪，开始生成字幕吧！'))
            button = getattr(window, 'choose_media_button', None)
            if usable(button):
                return button, '先把视频拖进来，或者按「选择素材」挑一个～'
        return None

    def _scene_running(self, context) -> bool:
        if context == 'progress':
            return True
        if context == 'proofread':
            page = self._proofread_page()
            return _shown(getattr(page, 'ai_progress_bar', None))
        if context == 'export':
            page = self._export_page()
            return bool(page is not None and getattr(page, '_running', False))
        return False

    # ------------------------------------------------------------ what she says on her own
    def scene_report(self, context: str) -> None:
        """Called on every check: progress and outcome lines in the bubble over her head."""
        now = time.monotonic()
        state = self.__dict__.setdefault('_scene_state', {})
        if state.get('context') != context:
            state.clear()
            state.update(context=context, entered=now, said=-1e9, event=-1e9, milestone=0, stage='', done=False)
            self._scene_entered(context)
            return
        if context == 'progress':
            self._report_progress(state, now)
        elif context in ('proofread', 'export'):
            self._report_work(context, state, now)

    def _say_scene(self, state, words: str, now: float, event: bool = True) -> None:
        if not words or not self._may_talk():
            return
        self._line(words)
        state['said'] = now
        if event:
            state['event'] = now

    def _may_talk(self) -> bool:
        chat, puck = self.chat, self.puck
        try:
            return (puck is not None and not puck.docked and chat.collapsed and self.window.isVisible()
                    and not self.window.isMinimized() and not chat.busy)
        except RuntimeError:
            return False

    def _scene_pick(self, key: str) -> str:
        from . import bunny_permissions
        lively, soft = SCENE_POOLS[key]
        pool = soft if bunny_permissions.current_style() == 'soft' else lively
        recent = self.__dict__.setdefault('_recent_picks', {}).get(key, ())
        choices = [item for item in pool if item not in recent]
        if not choices and recent:
            choices = [item for item in pool if item != recent[-1]]
        picked = random.choice(choices or list(pool))
        self._recent_picks[key] = (*recent, picked)[-4:]
        return picked

    def _scene_entered(self, context) -> None:
        state = self._scene_state
        now = time.monotonic()
        self.next_at = min(self.next_at, now + random.uniform(2.0, 3.5))   # something to watch soon
        if context == 'progress':
            self._say_scene(state, self._scene_pick('enter_progress'), now)
        elif context == 'result':
            title = _text(getattr(self.window, 'result_title', None)) or '字幕做好了'
            summary = _text(getattr(self.window, 'result_summary', None))
            words = f'{title}！{summary}' if summary else f'{title}！辛苦小兔纸啦～'
            self._say_scene(state, words[:60], now)
            mascot = self.mascot
            if mascot is not None and not mascot.current_move:
                mascot.act('cheer')
                mascot.stick('confetti')
            self.next_at = min(self.next_at, now + random.uniform(3.0, 4.5))
        elif context == 'proofread':
            self._say_scene(state, self._scene_pick('enter_proofread'), now)
        elif context == 'export':
            self._say_scene(state, self._scene_pick('enter_export'), now)

    def _report_progress(self, state, now: float) -> None:
        window = self.window
        percent = self._bar_percent('progress')
        stage = _text(getattr(window, 'progress_stage', None))
        elapsed = seconds_of(_text(getattr(window, 'stage_elapsed', None)))
        if stage and stage != state['stage']:
            first = not state['stage']
            state['stage'] = stage
            if not first and now - state['event'] >= EVENT_GAP_S:
                self._say_scene(state, f'现在到「{stage}」了～', now)
                return
        if percent is not None:
            passed = [mark for mark in MILESTONES if percent >= mark > state['milestone']]
            if passed:
                state['milestone'] = passed[-1]
                if now - state['event'] >= EVENT_GAP_S:
                    eta = eta_words(elapsed, percent)
                    cheer = {25: '四分之一了！', 50: '过半啦！', 75: '只剩四分之一！', 90: '快好了快好了！'}[passed[-1]]
                    self._say_scene(state, f'{cheer}已经 {percent}%' + (f'，还要{eta}' if eta else ''), now)
                    return
        if now - state['said'] >= REPORT_GAP_S and percent is not None:
            eta = eta_words(elapsed, percent)
            heard = self._latest_heard()
            if heard and random.random() < .4:
                self._say_scene(state, f'刚刚听到：「{heard}」', now, event=False)
            else:
                where = f'正在「{stage}」，' if stage else ''
                self._say_scene(state, f'{where}进度 {percent}%' + (f'，大概还要{eta}' if eta else '，慢慢来～'),
                                now, event=False)

    def _latest_heard(self) -> str:
        preview = getattr(self.window, 'recognition_preview', None)
        try:
            rows = preview.rows() if preview is not None else []
        except RuntimeError:
            return ''
        text = rows[-1][1].strip() if rows else ''
        return text[:22] + ('…' if len(text) > 22 else '') if text else ''

    def _report_work(self, context, state, now: float) -> None:
        running = self._scene_running(context)
        was = state.get('running', False)
        state['running'] = running
        if running and not was:
            self._say_scene(state, self._scene_pick('work_proofread_start' if context == 'proofread' else 'work_export_start'), now)
            return
        if was and not running:
            if context == 'export':
                page = self._export_page()
                finished = _shown(getattr(page, 'open_folder_button', None))
                cancel = getattr(page, '_cancelled', None)
                was_cancelled = cancel is not None and cancel.is_set()
                if finished:
                    self._say_scene(state, self._scene_pick('work_export_done'), now)
                elif was_cancelled:
                    self._say_scene(state, '导出已取消。', now)
                else:
                    self._say_scene(state, '导出好像没成功…看看下面的提示？', now)
                if finished and self.mascot is not None:
                    self.mascot.act('cheer')
                    self.mascot.stick('confetti')
            else:
                page = self._proofread_page()
                outcome = getattr(page, 'ai_review_outcome', '')
                if outcome == 'complete':
                    self._say_scene(state, self._scene_pick('work_proofread_done'), now)
                else:
                    words = {
                        'partial': '有些字幕还没校对完，可以先看已有的建议。',
                        'failed': '这次 AI 校对没完成，可以看看页面上的提示。',
                        'cancelled': 'AI 校对已取消，已有建议会保留。',
                    }
                    self._say_scene(state, words.get(outcome, ''), now)
            self.next_at = min(self.next_at, now + random.uniform(2.5, 4.0))
            return
        if running and now - state['said'] >= REPORT_GAP_S:
            percent = self._bar_percent(context)
            if percent is not None:
                what = '导出' if context == 'export' else 'AI 校对'
                self._say_scene(state, f'{what}进度 {percent}%，继续加油～', now, event=False)

    # ------------------------------------------------------------ the scene errands
    def _ride_bar(self, target):
        """Sit on the progress bar where it has got to and hop on along it as it grows."""
        from .bunny_errands import Hop, Leap
        bar, context = target
        mascot = self.mascot

        def seat_x():
            rect = self._rect(bar)
            percent = self._bar_percent(context)
            share = .5 if percent is None else max(.04, min(.96, percent / 100))
            return rect.left() + rect.width() * share

        def landed():
            self.fx.kick(bar, pivot=(.5, .5), y=36, squash=1.6)
        def seat_near(x):
            rect = self._rect(bar)
            center = rect.center().x()
            for part in (0.0, .25, .5, .75, 1.0):
                spot = self._seat_spot(bar, x + part * (center - x))
                if spot is not None:
                    return spot
            return None

        spot = seat_near(seat_x())
        if spot is None:
            return
        self._line(self._scene_pick('ride_bar'))
        try:
            here = self.puck.pos
            if math.hypot(spot.x() - here.x(), spot.y() - here.y()) > 300:
                yield Hop(self, QPointF(spot.x() - 60, spot.y() + 60))
            yield Leap(self, spot, height=44, on_land=landed)
            mascot.play('sit')
            self._focus((random.choice((-.6, .6)), .4))
            last_x = seat_x()
            for beat in range(1, random.randint(8, 12) + 1):
                if self._scene_bar(context) is not bar:
                    break                                     # done (or the page changed)
                yield 1.2
                x = seat_x()
                if abs(x - last_x) >= 14:                     # it grew: hop on to the new end
                    moved = seat_near(x)
                    if moved is not None:
                        mascot.stop_move('sit')
                        yield Leap(self, moved, height=26, crouch=.1, on_land=landed)
                        mascot.play('sit')
                        last_x = x
                        if random.random() < .4:
                            mascot.stick(random.choice(('notes', 'sparkle')))
                elif beat % 3 == 0:
                    self.fx.kick(bar, pivot=(.5, .5), y=14)   # a kick of her feet sets it swaying
                    if random.random() < .35:
                        mascot.stop_move('sit')
                        mascot.act(random.choice(('yes', 'hmm', 'stretch')))
                        yield 1.4
                        mascot.play('sit')
            mascot.stop_move('sit')
            yield Leap(self, self.home, height=46)
        finally:
            self._cleanup(bar, moves=('sit',), prop=False)
        yield .3

    def _watch_log(self, card):
        """Sit on the "current step" card with a book and read out the newest recognised line."""
        from .bunny_errands import FEET, Leap
        mascot = self.mascot
        spot = self._seat_spot(card, point=FEET)
        if spot is None:
            return
        side = random.choice((-1, 1))

        def sat():
            self.fx.kick(card, pivot=(.5, 1.0), squash=1.4, y=30, angle=4 * side)
        try:
            yield Leap(self, spot, height=50, on_land=sat)
            mascot.hold('book')
            mascot.play('read')
            self._focus((0.0, .75))
            yield 2.2
            heard = self._latest_heard()
            stage = _text(getattr(self.window, 'progress_stage', None))
            self._line(f'刚刚听到：「{heard}」' if heard else (f'现在在{stage}，认真听着呢' if stage else '让兔白看看做到哪了…'))
            yield 2.6
            mascot.stop_move('read')
            mascot.put_away('book')
            self._focus(None)
            mascot.act(random.choice(('yes', 'idea', 'hmm')))
            yield 1.0
            yield Leap(self, self.home, height=50)
        finally:
            self._cleanup(card, moves=('read',))
        yield .3

    def _suggest(self, target):
        """Go to what is worth doing next, knock on it so it wobbles, and say why."""
        from .bunny_errands import FEET, Hop, Leap
        from ..design.bunny_moves import KNOCK_PAW
        widget, words = target
        mascot = self.mascot
        self._suggested_at = time.monotonic()
        try:
            big = widget.height() >= 120
            if big and self._seat_spot(widget, point=FEET) is not None:
                spot = self._seat_spot(widget, point=FEET)                # a card: hop on it and bounce
                side = random.choice((-1, 1))

                def bounce(power):
                    def hit():
                        self.fx.kick(widget, pivot=(.5, 1.0), squash=2.4 * power, y=55 * power, angle=10 * side * power)
                    return hit
                here = self.puck.pos
                if math.hypot(spot.x() - here.x(), spot.y() - here.y()) > 280:
                    yield Hop(self, QPointF(spot.x() - 70 * side, spot.y() + 60))
                yield Leap(self, spot, height=50, on_land=bounce(1.0))
                yield Leap(self, spot, height=28, crouch=.1, on_land=bounce(.8), face=False)
                mascot.stick('exclaim')
                self._line(words)
                mascot.act(random.choice(('idea', 'excited', 'yes')))
                yield 2.6
                mascot.play('wave')
                yield 1.6
                mascot.stop_move('wave')
                yield Leap(self, self.home, height=48)
            else:
                side = yield from self._approach(widget, self._contact(KNOCK_PAW))
                if not side:
                    return
                yield from self._knocks(widget, 2, side)
                self._line(words)
                mascot.stick('bulb')
                mascot.act('idea')
                yield 2.0
                self.fx.shake(widget, .5, self.clock(), px=2.0, degrees=4, pivot=(.5, .5))
                mascot.play('wave')
                yield 1.6
                mascot.stop_move('wave')
                yield Hop(self, self.home)
        finally:
            self._cleanup(widget, moves=('wave', 'knock'), prop=False)
        yield .3


__all__ = ['SceneErrands', 'eta_words', 'percent_of', 'seconds_of']
