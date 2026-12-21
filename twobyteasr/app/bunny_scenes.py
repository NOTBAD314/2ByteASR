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

2026-12-03 (user: entering the project library and opening a project were choppy, because she
moved while the project loaded; then: waiting for her to sit down first is too much, loading speed
comes first, she may simply stop where she is): she no longer goes to the card. The moment a
project starts loading she stops where she is (``BunnyErrands._stop_for_loading``; mid-hop she
lands straight down) and stands as one still picture (``BunnyMascot.hold_still``); the card's own
little bunny steps aside while she is on screen, and is a still picture too when she is not.
Nothing waits for her. When the card goes she stays still a little longer
(``LOADING_SETTLE_S``) while the editor or the library settles in. Sad with a failed card.
"""
from __future__ import annotations

import math
import random
import re
import time

from PySide6.QtCore import QPointF

PROGRESS_PAGE, RESULT_PAGE = '识别进度', '识别完成的结果页'
SCENES = ('progress', 'result', 'proofread', 'export')
LOADING = 'loading'              # the studio's loading card: she stands still where she is
# 2026-12-08 (user: entering the library or a project she just pauses): 2.0 s until today, on top of
# the loading itself; a short breath is enough for the page to come in under her.
LOADING_SETTLE_S = 0.7           # still this long after the card goes (the editor settles in)
REPORT_GAP_S = 32.0              # between two "how far" reports while something runs
EVENT_GAP_S = 7.0                # between two lines about events (a phase changed, a milestone)
MILESTONES = (25, 50, 75, 90)
SCENE_GAP_S = (4.0, 8.0)         # between her scene errands on these pages (they are for watching)
SUGGEST_GAP_S = 45.0             # a suggestion is knocked on at most this often
HOME_SUGGEST_IDLE_S = 40.0       # on Home, this long without input before she points at the next step

# 2026-11-28: Dual-style scene pools (>= 10 unique lively + >= 10 unique soft each), preserving test_bunny_scenes contracts.
SCENE_POOLS = {
    'enter_progress': (
        ('跑起来了，我蹲进度条边上陪你等。', '出发！好了第一个告诉你。', '占好位置了，跑完立马告诉你。',
         '你先忙别的，我陪你盯着。', '听写开了，出结果马上告诉你。', '进度动了，陪你等它跑完。',
         '稳着呢，一完事我就喊你、告诉你。', '陪你守着，希望这回别认歪太多词。', '先趴会儿，陪你熬过这条进度条。',
         '歇口气去吧，有动静我告诉你。'),
        ('开始跑了，我陪你等。', '好了我第一个告诉你。', '进度条交给我看，陪你等出炉。',
         '不着急，我坐这儿陪你。', '已经在认了，完事马上告诉你～', '陪你看着它慢慢走。',
         '先喝口水吧，好了我告诉你。', '我安安静静陪你等完。', '一点一点往前走了，我陪你呢～',
         '盯着呢，出结果就告诉你。'),
    ),
    'enter_proofread': (
        ('AI 词库校对，专揪写歪的人名，点了采用才改。', 'AI 词库校对开了，看能抓出几个离谱错字。',
         '进 AI 词库校对扫一圈，比肉眼翻省事多了。', 'AI 词库校对只列建议，不动你原稿。',
         '到 AI 词库校对了，先看看主角名有没有听岔。', '同音错字进 AI 词库校对，一般一抓一个准。',
         'AI 词库校对这页，勾好再点采用就行。', '专治游戏技能名和外号写错，AI 词库校对归你了。',
         '打开 AI 词库校对抓虫，嫌疑词全排下面。', '来 AI 词库校对过一遍，稳妥。'),
        ('这里是 AI 词库校对，采用以后才会改原文。', '到 AI 词库校对了，一起看看有没有错字吧。',
         'AI 词库校对只会给建议，改不改你说了算。', 'AI 词库校对准备好了，专有名词能核对一遍。',
         '在 AI 词库校对里慢慢挑，不勾就不会动原稿～', '进 AI 词库校对了，人名和技能名都能查一下。',
         '用 AI 词库校对省点眼力，不用一条条手翻。', '打开 AI 词库校对了，挑对的再采用就行。',
         'AI 词库校对在这边，错别字能一起理顺～', '进 AI 词库校对了，我陪你一起看。'),
    ),
    'enter_export': (
        ('要导出视频了？我先上进度条占个位。', '准备导出视频？格式和画质看一眼再开压。',
         '到导出视频这步了，希望别卡壳。', '走起，准备导出视频！',
         '导出视频页面到了，选好参数就开跑。', '终于走到导出视频，弄完这期能歇会儿。',
         '进导出视频页了，分辨率没问题就开工。', '最后一关，导出视频。我帮你盯着。',
         '要导出视频发片了？压完记得让我瞄一眼。', '导出视频就位，随时能压。'),
        ('要导出视频了吗？我帮你看着进度。', '准备导出视频了，先核对下格式吧。',
         '走到导出视频这一步了，离发片不远了～', '导出视频前再看一眼画质就好。',
         '导出视频的进度条我守着。', '马上要导出视频了，挺好的。',
         '导出视频参数确认好，剩下的我陪你等。', '已经到导出视频了，辛苦了。',
         '准备导出视频，希望一路顺顺利利～', '导出视频的时候我就在旁边。'),
    ),
    'work_export_start': (
        ('开始导出！风扇转起来了，我抓紧进度条。', '开始导出，进度条快跑！',
         '开始导出，我盯着，别卡半路就行。', '开始导出发车了，我在上头押运。',
         '开始导出，争取一遍过。', '开始导出成片了，趁这会儿去喝口水。',
         '开始导出，我老实趴条上不动。', '开始导出，放心，这时候我绝不拍进度条。',
         '帧数在往上跑了，开始导出。', '开始导出！坐等出锅。'),
        ('开始导出了，我盯着呢。', '开始导出，陪你慢慢等～',
         '开始导出，一帧一帧压出来。', '已经开始导出，先歇会儿眼睛吧。',
         '开始导出了，稳稳往前走呢。', '开始导出，我乖乖坐上面看着。',
         '开始导出，等成品出来～', '开始导出，不着急。',
         '开始导出了，希望顺顺利利。', '开始导出，我就在旁边守着。'),
    ),
    'work_proofread_start': (
        ('AI 开始校对了，我凑近帮着找错字。', 'AI 开始校对了，看能拎出几处写歪的人名。',
         'AI 开始校对了，坐等建议弹出来。', 'AI 开始校对了！我盯着它别偷懒。',
         'AI 开始校对了，看这次同音错字多不多。', 'AI 开始校对了，一会儿勾起来省事。',
         'AI 开始校对了，照词库过一遍，错字藏不住。', 'AI 开始校对了，看能翻出啥毛病。',
         'AI 开始校对了，正在逐行比对。', 'AI 开始校对了，喝口水等结果。'),
        ('AI 开始校对了，我看着呢。', 'AI 开始校对了，先喝口水等一下吧。',
         'AI 开始校对了，正在一行行对照词库。', 'AI 开始校对了，我守着进度～',
         'AI 开始校对了，写错的名字很快就能挑出来。', 'AI 开始校对了，不急，我盯着。',
         'AI 开始校对了，一会儿就能改错字了～', 'AI 开始校对了，建议会一条条列出来。',
         'AI 开始校对了，等它跑完就好。', 'AI 开始校对了，人名很快就能查完。'),
    ),
    'work_export_done': (
        ('视频导出好啦！🎉 总算不用等了。', '视频导出好啦！🎉 快去文件夹看一眼成品。',
         '视频导出好啦！🎉 一遍过，痛快。', '视频导出好啦！🎉 我可盯到最后一秒了。',
         '视频导出好啦！🎉 点开瞄瞄字幕齐不齐。', '视频导出好啦！🎉 带着字幕整整齐齐出来了。',
         '视频导出好啦，我盯进度也有功劳吧，摸下头？', '视频导出好啦，收工，歇会儿去。',
         '视频导出好啦，顺利得很。', '视频导出好啦，出锅咯～'),
        ('视频导出好啦！🎉', '视频导出好啦！🎉 辛苦了，去看看成品吧。',
         '视频导出好啦！🎉 顺顺利利做完了～', '视频导出好啦！🎉 终于完成啦。',
         '视频导出好啦，可以打开文件夹看看了～', '视频导出好啦，松了口气。',
         '视频导出好啦，又做完一条片子。', '视频导出好啦，喝口水歇一会吧。',
         '视频导出好啦，字幕都整整齐齐的～', '视频导出好啦，真好。'),
    ),
    'work_proofread_done': (
        ('校对好了！抓出几条可疑的，你点采用才改。', '校对好了，过一遍建议，对味就勾。',
         '校对好了！选好点采用立马生效。', '校对好了，建议都摊开了，改哪条你定。',
         '校对好了，不想改的一条也不用勾。', '校对好了，人名术语全对过一遍了。',
         '校对好了，比肉眼一条条找省事多了。', '校对好了，采用之后才会写进字幕。',
         '校对好了！快看抓准了多少。', '校对好了，核对一下再点采用。'),
        ('校对好了，先看看建议再采用吧。', '校对好了，要改的勾上就行～',
         '校对好了，不勾的原文不会动。', '校对好了，看看找出多少错字了。',
         '校对好了，仔细看一眼再点采用稳妥点。', '校对好了，久等了。',
         '校对好了，选好的采用后就会写进去～', '校对好了，人名和术语能整齐不少。',
         '校对好了，省了不少手翻的功夫吧。', '校对好了，挑好直接采用就行。'),
    ),
    # 2026-12-08 (user: more props, more to do in every scene): a little flag waved for the job that runs
    'cheer_on': (
        ('加油加油，进度条快点走！', '旗子摇起来了，别掉链子。', '冲！这段快过完了。',
         '我在这儿喊，你先去倒杯水。', '看着呢，一直在动，稳的。', '电脑听见我摇旗应该能跑快点吧。',
         '别死盯着条了，我举旗守着。', '跑快点跑快点！', '应援位就绪。',
         '它跑它的，我负责在边上催。', '旗子举酸了，争气点行不行。'),
        ('加油加油～', '摇一摇小旗子。', '进度条快点走。', '给它打打气。', '快好了，再等一下。', '一点一点往前走呢～',
         '摇着小旗陪你等。', '它在努力跑了，我们等等。', '马上就完了。', '加油呀，我看着呢～'),
    ),
    'ride_bar': (
        ('坐进度条上视野还挺开阔。', '跑快点，蹭个顺风车！', '趴条上歇会儿，顺便替你盯着。',
         '坐高点当监工，不捣蛋。', '往右挪了，坐稳！', '像蹲在移动扫地机上似的。',
         '跟着百分比一跳一跳的，还怪好玩。', '脚垂在半空晃着，挺凉快。', '轻踩两下……不会把它踩卡吧？',
         '顺风车推进中。'),
        ('坐进度条上看～', '往前走啦。', '搭个顺风车。',
         '坐上面陪你等～', '跟着进度慢慢晃。', '蹲在上面看着它。',
         '脚跟着条一跳一跳的。', '上面视野还不错呢。', '坐上来了，给它加加油～',
         '一点一点往前挪了。'),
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
        if self._scene_running(context):
            found.append(('cheer_on', context))               # 2026-12-08: she waves a little flag for it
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
            return (puck is not None and not puck.docked and (chat.collapsed or chat.nest.open) and self.window.isVisible()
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
            head = getattr(bar, 'head_share', None)      # a bar cut into stages says where its fill ends
            share = head() if callable(head) else None
            if share is None:
                percent = self._bar_percent(context)
                share = .5 if percent is None else percent / 100
            share = max(.04, min(.96, share))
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

    def _cheer_on(self, context):
        """2026-12-08 (user: more props, more to do in every scene): where she stands she waves a little
        flag for the job that is running, facing its progress bar."""
        mascot = self.mascot
        try:
            mascot.stop_move()
            bar = self._scene_bar(context)
            if bar is not None:
                try:
                    self._face(self._rect(bar).center().x() < self._drawn(self.puck.pos).center().x())
                except RuntimeError:
                    pass
            mascot.play('wave_flag')
            mascot.hold('flag')
            yield 1.2
            if self._may_talk():
                self._line(self._scene_pick('cheer_on'))
            yield random.uniform(2.2, 3.4)
            mascot.stop_move('wave_flag')
            mascot.put_away('flag')
            yield .5
        finally:
            self._cleanup(moves=('wave_flag',))

    def _watch_log(self, card):
        """Sit on the "current step" card with a book — or (2026-12-08) her notepad — and read out the
        newest recognised line."""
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
            prop, move = random.choice((('book', 'read'), ('notes', 'write')))
            mascot.play(move)
            mascot.hold(prop)
            self._focus((0.0, .75))
            yield 2.2
            heard = self._latest_heard()
            stage = _text(getattr(self.window, 'progress_stage', None))
            self._line(f'刚刚听到：「{heard}」' if heard else (f'现在在{stage}，认真听着呢' if stage else '让兔白看看做到哪了…'))
            yield 2.6
            mascot.stop_move(move)
            mascot.put_away(prop)
            self._focus(None)
            mascot.act(random.choice(('yes', 'idea', 'hmm')))
            yield 1.0
            yield Leap(self, self.home, height=50)
        finally:
            self._cleanup(card, moves=('read', 'write'))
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
