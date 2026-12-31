"""「问问兔白」: the keychain 兔白 answers in a little chat card (2026-11-14).

User (2026-11-14): 「需要帮忙吗」 gets its own 「问问兔白」 entry. 兔白 comes out at the
window's lower right, types her answers one character at a time with the tutorial's babble
voice, can point at the place she is talking about (an outline that pulses on it) and offers
「带我去」 to open it — only when the user presses it. An AI plays her (persona and world book
in ``bunny_persona`` / ``bunny_lore``), using the text AI the user set up for 字幕校对; without
one she still points at features by their words.

Layout (2026-11-14, user picked B and wants A as a switch): by default a big round dialog box
(B) where she says one sentence at a time, the 「兔白」 name tag tilted on its edge and a bouncing
▼ when there is more (a click or Enter goes on); or a chat thread (A) with one bubble per line
that scrolls back. 兔白 stands beside either, never over the words; her lines use 猫啃什锦黑
and wrap evenly (``balanced_width``). On Windows the main window's pages are a native child
window that would cover a child overlay, so the card and the outline are frameless tool
windows above the main window (like the tutorial), following it when it moves.
"""
from __future__ import annotations

import json
import math
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QThread, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ..i18n import tr
from . import bunny_lore, bunny_persona
from .bunny_side import SideView as ThreadView
from .bunny_nest import Nest
from .bunny_side_chat import SideChat, _built_studio
from .bunny_side_parts import ChatButton, Detail, SideLabel
from .tour_mascot import MarkedLabel, MascotVoice, Typewriter, marker_colors

AI_STAGE = 'polish'          # the 字幕校对 service, the one key AI 断句 / 校对 / 翻译 share
HISTORY_TURNS = 6            # earlier question/answer pairs sent along
NOTICE_KEY = 'bunny_chat_round4_notice'
NOTICE_START = '聊天、请求的电脑配置'    # the first conversation's privacy note, written small in the column
MOOD_FACE = {'happy': 'happy', 'excited': 'happy', 'teasing': 'happy', 'surprised': 'happy',
             'sorry': 'sad', 'shy': 'idle', 'thinking': 'idle', 'comfort': 'idle', 'scared': 'sad'}
HOPS = {'excited', 'surprised'}
# 2026-11-14: the reaction a mood brings when the AI picks none (``act`` wins); plain happy needs none.
MOOD_ACT = {'excited': 'excited', 'surprised': 'startled', 'sorry': 'sorry', 'shy': 'shy',
            'thinking': 'wonder', 'comfort': 'bloom', 'teasing': 'smirk', 'scared': 'scared'}
# D (2026-11-14): the expression layers a mood asks for once the user has drawn them. A layer in
# rig.json whose role is "<role>:<name>" (e.g. "eyes:cry", "mouthClosed:cat") is drawn instead of
# the plain one; until it exists nothing changes.
MOOD_EXPRESSION = {'sorry': {'eyes': 'cry', 'blink': 'cry'}, 'excited': {'eyes': 'star'},
                   'surprised': {'eyes': 'round'}, 'teasing': {'mouthClosed': 'cat'}, 'shy': {'mouthClosed': 'pout'},
                   'comfort': {'eyes': 'smile'}, 'scared': {'eyes': 'round'}}
IDLE_DOZE_S = 75.0           # no talk, typing or pointer nearby for this long: she dozes off
BUBBLE_MIN_HEIGHT = 34       # a chat bubble's two 16 px corners on one side need this much height
POKES_FOR_HMPH = 4           # this many pokes within POKE_WINDOW_S and she turns away
POKE_TIP_SHARE = 0.45        # 2026-11-28: balanced mix of useful tips and rich poke lines
IDLE_TIP_AFTER_S = (50.0, 70.0)    # quiet this long (just before she dozes) and she may say a tip
IDLE_TIP_GAP_S = (180.0, 360.0)    # ... but not more often than this
# 2026-11-19 (user): a tip came while her answer was still being read and pushed it out. An answer
# to the user's question stays until it could have been read at a slow pace (counted from when it
# was all on screen) and the user has been back since (pointer at her, typing, a click).
READ_CHARS_PER_S = 4.0       # slow reading of mixed Chinese and button names
READ_BASE_S = 8.0
READ_MIN_S = 20.0
POKE_WINDOW_S = 5.0
LATE_NIGHT_KEY = 'bunny_late_night'


def _theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


def _rgba(color: str, alpha: float) -> str:
    c = QColor(color)
    return f'rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})'


def runtime_settings(window) -> dict | None:
    import copy
    legacy = getattr(window, 'legacy', None)
    settings = getattr(legacy, 'RUNTIME_SETTINGS', None)
    return copy.deepcopy(settings) if isinstance(settings, dict) else None


def ai_readiness(settings) -> tuple[bool, str]:
    """(ready, service label) without any request, as the diagnosis dialog decides it."""
    from .run_diagnosis_dialog import AiAnalysisPanel
    try:
        ready, service, _gate = AiAnalysisPanel._readiness(settings)
    except Exception:  # noqa: BLE001 - an unreadable configuration counts as not set up
        return False, ''
    return bool(ready), str(service or '')


JSON_EXCERPT = 3000


def json_attachment_text(path, *, only_problems: bool = False) -> str:
    """What goes to 兔白 for a dropped JSON (2026-12-01): its full path, the program's check of the
    whole file (bunny_json_repair) and its first lines. '' when it is no JSON, or — ``only_problems``
    — a valid JSON that is neither subtitles nor a project (it then goes as plain text)."""
    from . import bunny_json_repair
    file = Path(path)
    if file.suffix.casefold() not in ('.json', '.2byteproj'):
        return ''
    try:
        data = bunny_json_repair.read_bytes(file)
        text, _encoding = bunny_json_repair.decode(data)
        report = bunny_json_repair.diagnose_file(file)
    except (bunny_json_repair.RepairError, OSError, ValueError, RecursionError):
        return ''
    if only_problems and '语法没问题' in report.split('\n', 1)[0] and '不是字幕 JSON' in report:
        return ''
    excerpt = text[:JSON_EXCERPT] + ('……（后面省略，程序已经读完整份）' if len(text) > JSON_EXCERPT else '')
    return (f'（小兔纸拖进来的文件，完整路径：{file}。程序已经读完整份并检查好了，下面是检查结果；'
            f'要修就用 repair_json，path 填这个完整路径，不用授权文件夹）\n{report}\n【文件开头一段】\n{excerpt}')


def current_page(window) -> str:
    pages = getattr(window, 'pages', None)
    current = pages.currentWidget() if pages is not None else None
    if current is None:
        return ''
    built = getattr(window, 'built_page', lambda _name: None)
    known = ((getattr(window, 'settings_scroll', None), '首页'), (pages.widget(1), '识别进度'),
             (pages.widget(2), '识别完成的结果页'), (getattr(window, 'term_library_page', None), '术语库'),
             (built('workshop'), '模型工坊'), (built('history'), '识别记录'), (built('film'), '新手教学'),
             (built('studio'), '字幕工作台'))
    return next((name for widget, name in known if widget is not None and widget is current), '')


def app_state(window, ready: bool) -> dict:
    """What 兔白 may know about this moment; ``bunny_persona.format_state`` drops anything else."""
    from ..i18n import current_language
    state = {'page': current_page(window), 'text_ai_ready': ready, 'ui_language': current_language()}
    studio = getattr(window, 'built_page', lambda _name: None)('studio')
    if studio is not None:
        state['project_open'] = getattr(studio, 'project', None) is not None
    try:
        from .run_diagnosis_dialog import current_app_version
        state['app_version'] = current_app_version()
    except Exception:  # noqa: BLE001 - the version is a nicety
        pass
    try:                                     # 2026-11-15 agent step 1: what she can see of the moment
        from .bunny_tools import snapshot
        state.update(snapshot(window))
    except Exception:  # noqa: BLE001 - seeing less is never a failure
        pass
    try:                                     # 2026-11-22: what the windows are saying (bunny_screen)
        from . import bunny_permissions
        from .bunny_screen import read_screen
        # the same permission as ui_snapshot, which reads the same windows
        screen = read_screen(window) if bunny_permissions.load().get('read_diagnostics') else ''
        if screen:
            state['screen'] = screen
    except Exception:  # noqa: BLE001 - seeing less is never a failure
        pass
    try:                                     # step 3: what she is allowed to do now
        from .bunny_permissions import describe
        state['permission'] = describe()
    except Exception:  # noqa: BLE001
        pass
    try:                                     # 2026-11-16: whether she can look at the screen, and why not
        state['vision'] = vision_state(runtime_settings(window))[1]
    except Exception:  # noqa: BLE001
        pass
    try:                                     # 2026-11-18: error boxes and finished recognitions of this start
        from . import bunny_events, bunny_permissions
        recent = bunny_events.recent_text() if bunny_permissions.load().get('read_diagnostics') else ''
        if recent:
            state['recent'] = recent
    except Exception:  # noqa: BLE001
        pass
    return state


def vision_state(settings) -> tuple[bool, str]:
    """(may she call look_screen now, the words for her state) — bunny_vision + 「兔白权限」."""
    from . import bunny_permissions, bunny_vision
    able, advice = bunny_vision.support(settings)
    if not able:
        return False, '不能：' + ('' if bunny_permissions.load().get('see_screen') else '截图权限没打开。') + advice
    if not bunny_permissions.load().get('see_screen'):
        return False, '没打开（小兔纸可以在「设置 → 兔白权限」打开“让兔白截图看 2ByteASR 的画面”）'
    return True, '能（用 look_screen 截 2ByteASR 的窗口）'


def _visible(widget):
    return widget if widget is not None and widget.isVisible() and widget.width() > 0 else None


def reveal_widget(widget) -> None:
    """Scroll every scroll area around ``widget`` so it is on screen before she points or floats there.

    (2026-11-14: the home page's language dropdowns sit below the fold; outlining one that was
    scrolled away put the outline, and 兔白, over the bottom bar instead.)
    """
    from PySide6.QtWidgets import QScrollArea
    parent = widget.parentWidget() if widget is not None else None
    while parent is not None:
        if isinstance(parent, QScrollArea):
            parent.ensureWidgetVisible(widget, 40, 60)
        parent = parent.parentWidget()


def target_widget(window, key: str):
    """The control 兔白 outlines for a feature key, if it is on screen now."""
    studio = getattr(window, 'built_page', lambda _name: None)('studio')
    settings_button = getattr(window, 'app_settings_button', None)
    help_button = getattr(window, 'help_button', None)
    targets = {
        'model_workshop': getattr(window, 'model_workshop_button', None),
        'check_update': getattr(window, 'update_button', None),
        'punctuation_new_task': getattr(window, 'subtitle_punctuation', None),
        'subtitle_language': getattr(window, 'recognition_language', None),
        'punctuation_project': getattr(studio, 'punctuation_button', None),
        'math_formula': getattr(studio, 'punctuation_button', None),
        **dict.fromkeys(('shortcuts', 'mcp', 'theme', 'project_save', 'storage_cache'), settings_button),
        **dict.fromkeys(('tutorial', 'sample_project', 'recognition_mode', 'diagnostics'), help_button),
    }
    # 2026-11-22: any key whose place is on screen right now by its own name (a settings section that is
    # open, a page's button) is found in the live widget tree first; the hand map is the way in.
    try:
        from .bunny_pointing import best_matches, visible_targets
        from .feature_search import entries
        entry = next((item for item in entries(window) if item.key == key), None)
        if entry is not None:
            name = entry.title.split('（')[0].strip()
            exact = [target for score, target in best_matches(visible_targets(window), name)
                     if score >= 100 and target.kind not in ('label', 'group', 'tab', 'item')]
            if exact:
                return exact[0].widget
    except Exception:  # noqa: BLE001 - the hand map still works
        pass
    return _visible(targets.get(key))


def _floating() -> bool:
    return sys.platform == 'win32' if BunnyChat.FLOATING is None else bool(BunnyChat.FLOATING)


# Only automatic mode can escalate. Manual choices also apply to retries.
def route_effort(level, question):
    if level != 'auto':
        return level
    import re
    if re.search(r'工程|排查|故障|错误|报错|崩溃|失败|为什么|分析|代码|特效|主题|动效|设计|分章|章节|剪辑|规划|策划|JSON|MCP', question, re.I):
        return 'high'
    return 'low'


REASONING_LEVELS = ('auto', 'off', 'low', 'medium', 'high', 'max')
REASONING_KEY = 'bunny_chat_reasoning'
REASONING_BUDGET = {'low': (3400, 100), 'medium': (6000, 150), 'off': (1400, 90), 'high': (8000, 180), 'max': (16000, 300)}
# 2026-11-15 (user): a brain icon lit for two levels and grey for one was hard to read; the chip
# says the level in a word, and a click lists all levels with what each means.
REASONING_CHIPS = {'auto': '自动', 'low': '低', 'medium': '中', 'off': '快速', 'high': '深思', 'max': '最深'}
REASONING_LABELS = {'auto': '自动：简单问题快答，复杂问题深思', 'low': '低', 'medium': '中', 'off': '快速：不思考，回得最快', 'high': '深思：先想再答', 'max': '最深：难题用，会慢一点'}
EMPTY_ANSWER = {'reasoning_only', 'empty_content', 'provider_no_body', 'empty_response',
                'output_truncated', 'structured_output_truncated', 'structured_output_truncated_before_answer'}
MAX_SHOTS = 2                    # look_screen pictures per question (2026-11-16)
# 2026-11-17: windows and places that open mid-turn, so her next round can work inside them.
OPEN_MID_TURN = frozenset({'open_place', 'open_window', 'open_project'})
UI_TOOLS = frozenset({'ui_snapshot', 'ui_press', 'ui_set', 'run_command'})
from .bunny_progress import LIMIT as UI_ROUNDS, SECONDS as MODEL_SECONDS
# 2026-11-22: once this many seconds have gone, she stops calling tools and answers from what she has.
QUESTION_SECONDS = dict.fromkeys(('plain','ui','task'),MODEL_SECONDS)
# What her tools are doing, in words beside the thinking dots (instead of dots alone for minutes).
TOOL_WORDS = {'look_screen': '看画面', 'ui_snapshot': '看窗口里的按钮', 'search_knowledge': '翻资料',
              'last_task': '查上次识别', 'history': '查识别记录', 'diagnostics': '查诊断', 'hardware': '查电脑配置',
              'settings': '查设置', 'models': '查模型', 'exports': '查导出记录', 'pairings': '查模型搭配', 'look': '看软件状态',
              'web_search': '上网查', 'read_page': '读网页', 'point_at': '找按钮', 'analyze_recognition': '分析识别结果'}


class BunnyChatWorker(QThread):
    """One answer from the user's text AI; the result comes back on the GUI thread."""

    gui_call = Signal(object)
    batch_done = Signal(object)
    progress = Signal(str)
    stalled = Signal()
    sentence = Signal(str)
    answered = Signal(str)
    failed = Signal(str)
    looked_up = Signal(dict)     # the lookup turn handed to the AI (kept in the chat history)

    def __init__(self, settings: dict, messages: list[dict], parent=None, *, lookup: str = '', ai_ready=None,
                 receipts=None, background=(), state_text: str = '', effort: str = 'high', images=(),
                 recognition_job_id: str = '', session=None):
        super().__init__(parent)
        self._settings = settings
        self._messages = messages
        from .bunny_native import Session
        self.session = session or Session('')
        self._images = tuple(images)         # bunny_vision.Capture: sent with this request only
        self._lookup = lookup
        self._ai_ready = ai_ready
        self._recognition_job_id = recognition_job_id
        self._receipts = receipts            # tool receipts from the GUI thread, sent with the background reads
        self._background = tuple(background)
        self._state_text = state_text
        self.effort = effort if effort in REASONING_BUDGET else 'high'

    def run(self):  # noqa: D401 - QThread override
        from ..providers.ai_providers import AIProviderError, provider_for_stage
        try:
            if self.isInterruptionRequested():
                return
            if self._receipts is not None or self._background:
                # Agent step 2: the slow reads run here, beside the request, then go back as one result turn.
                from .bunny_tools import run_background
                receipts = [*(self._receipts or []), *run_background(self._background, ai_ready=self._ai_ready,
                                                                     settings=self._settings,
                                                                     recognition_job_id=self._recognition_job_id, worker=self)]
                if getattr(self,'_hands_only',False):
                    self.batch_done.emit(receipts)
                    return
                if any(isinstance(item, tuple) and item[0] == 'local_mcp' for item in self._background):
                    from .bunny_mcp import on_gui
                    self._state_text = on_gui(self, '_state')
                tracker=getattr(self,'_clock',None)
                if tracker and not tracker.observe(receipts, tracker.state):
                    self.stalled.emit()
                    return
                self.session.receipts = list(receipts)
                turn = bunny_persona.tool_results_message(receipts, self._state_text)
                from .bunny_vision import with_images
                self._messages = [*self._messages, with_images(turn, self._images)]
                self.looked_up.emit(turn)       # the history keeps the words, never the picture
            elif self._lookup:
                from .bunny_lookup import run_check
                from . import bunny_permissions
                from .bunny_tools import TOOLS
                auto = self._lookup.startswith(bunny_persona.AUTO_PREFIX)     # looked up before she asked
                name = self._lookup[len(bunny_persona.AUTO_PREFIX):] if auto else self._lookup
                refused = bunny_permissions.refusal(TOOLS[name], bunny_permissions.load())
                if refused:
                    found = '没有读取：' + refused
                elif TOOLS[name].run is not None:          # a background tool of its own (analyze_recognition)
                    from .bunny_tools import ToolError
                    try:
                        settings = self._settings
                        if name == 'analyze_recognition':
                            settings = {'_bunny_recognition_job_id': self._recognition_job_id}
                        found = TOOLS[name].run(settings, {})
                    except ToolError as error:
                        found = f'没查到：{error}'
                else:
                    found = run_check(name, ai_ready=self._ai_ready, settings=self._settings)
                turn = bunny_persona.lookup_message(name, found, auto=auto)
                self._messages = [*self._messages, turn]
                self.looked_up.emit(turn)
            if self.isInterruptionRequested():
                return
            provider = provider_for_stage(self._settings, AI_STAGE)
            # A thinking model now and then puts everything in its reasoning and leaves no answer
            # The retry keeps the level explicitly chosen for this conversation.
            quick = (getattr(self,'auto_quick',False) and getattr(provider,'provider_id','')=='deepseek'
                     and getattr(provider,'model','')=='deepseek-flash' and getattr(provider,'native_chat_tools',False))
            efforts = ['off' if quick else self.effort, self.effort]
            from .bunny_native import BadCall, correction
            messages = self._messages
            for attempt, effort in enumerate(efforts):
                budget, read_s = REASONING_BUDGET[effort]
                if quick:
                    budget = max(budget,REASONING_BUDGET['low'][0])
                if attempt:
                    budget = max(budget, 12000)
                diagnostics = {}
                try:
                    from .bunny_progress import Progress
                    clock = getattr(self,'_clock',None) or Progress()
                    from .bunny_lines import Reader
                    reader = Reader(self.sentence.emit)
                    self.session.stream_event = reader.event
                    clock.begin()
                    try:
                        text = self.session.complete(provider, messages, max_tokens=budget, temperature=0.8,
                            timeout=(15, min(read_s, max(1,clock.left()))),
                            cancel_check=lambda:self.isInterruptionRequested() or clock.left()<=0, stage='bunny_chat',
                            enable_thinking=False if effort == 'off' else effort, reasoning_user_override=True,
                            operation_kind='bunny_chat', request_diagnostics=diagnostics)
                    finally:
                        self.session.stream_event = None
                        clock.end()
                    if diagnostics.get('finish_reason') in {'length', 'max_tokens'} or not str(text or '').strip():
                        if attempt < len(efforts) - 1:
                            continue
                        raise ValueError('模型连续返回空正文或截断结果；没有执行不完整的动作')
                    break
                except Exception as exc:  # noqa: BLE001 - LLMRequestError or AIProviderError, both carry a category
                    if (getattr(exc, 'category', '') not in EMPTY_ANSWER | {BadCall.category}
                            or attempt == len(efforts) - 1 or self.isInterruptionRequested()):
                        raise
                    if getattr(exc, 'category', '') == BadCall.category:     # 2026-12-15: a wrong tool name used to end the question
                        messages = [*self._messages, correction(exc)]
        except Exception as exc:  # noqa: BLE001 - any provider surprise is a readable failure
            from .bunny_native import BAD_CALL_SAID, BadCall
            said = str(exc) if isinstance(exc, AIProviderError) else f'{type(exc).__name__}: {exc}'
            self.failed.emit(BAD_CALL_SAID if getattr(exc, 'category', '') == BadCall.category else
                             ' '.join(said.split())[:200])
        else:
            self.answered.emit(str(text or ''))


class ChoicesWorker(QThread):
    """2026-11-17: the quick request for her two choices when an answer forgot them — no thinking,
    a few tokens; a failure only means the page's own choices stay."""

    answered = Signal(str)

    def __init__(self, settings: dict, messages: list[dict], parent=None):
        super().__init__(parent)
        self._settings = settings
        self._messages = messages

    def run(self):  # noqa: D401 - QThread override
        try:
            from ..providers.ai_providers import provider_for_stage
            provider = provider_for_stage(self._settings, AI_STAGE)
            text = provider.complete(self._messages, max_tokens=300, temperature=0.7, timeout=(10, 40),
                                     cancel_check=self.isInterruptionRequested, stage='bunny_chat',
                                     enable_thinking=False, operation_kind='bunny_chat')
        except Exception:  # noqa: BLE001 - no choices this time
            return
        self.answered.emit(str(text or ''))


def covered_by(old, new) -> bool:
    """A waiting change_terms whose every change is in a newer one for the same library: the newer one
    replaces it, so 「帮我做」 does not run the same removal twice (live run 2026-11-16)."""
    (old_name, old_args), (new_name, new_args) = old, new
    if old_name != 'change_terms' or new_name != 'change_terms' or old_args.get('library') != new_args.get('library'):
        return False
    def items(args):
        changes = args.get('changes')
        changes = [changes] if isinstance(changes, dict) else changes if isinstance(changes, list) else []
        return [json.dumps(item, ensure_ascii=False, sort_keys=True) for item in changes]
    newer = set(items(new_args))
    return bool(items(old_args)) and all(item in newer for item in items(old_args))


RESULT_MARK = '【兔白操作结果】'
COMPACT_CHARS = 60000      # a long task's messages above this: older tool results are shortened
KEEP_RESULTS = 3           # the newest tool results always go whole
SHORT_RESULT = 400


PICTURE_MARK = '[图]'      # 2026-11-17: what the chat shows and keeps for a picture the user pasted


def _words(content) -> str:
    if isinstance(content, list):
        return ''.join(str(part.get('text') or '') for part in content if isinstance(part, dict))
    return str(content or '')


def compact_messages(messages: list[dict]) -> list[dict]:
    """2026-11-16 (harness plan P4): in a long task (up to 20 rounds of web pages and files) the
    request would outgrow her input budget; older tool results keep their first lines only."""
    from .bunny_context import talk_size as size     # her fixed instructions are not the conversation
    if size(messages) <= COMPACT_CHARS:
        return messages
    results = [index for index, row in enumerate(messages)
               if row.get('role') == 'user' and str(row.get('content') or '').startswith(RESULT_MARK)]
    rows = list(messages)
    for index in results[:-KEEP_RESULTS]:
        content = str(rows[index].get('content') or '')
        if len(content) > SHORT_RESULT:
            rows[index] = dict(rows[index], content=content[:SHORT_RESULT]
                               + '\n（较早一轮的结果太长，已省略后面部分；需要的话重新查）')
        if size(rows) <= COMPACT_CHARS:
            break
    return rows


_LIVE_WORKERS: set[BunnyChatWorker] = set()   # a worker outlives a closed card until its request returns


class Spotlight(QWidget):
    """A rounded outline that pulses three times around one control, then goes away."""

    PULSES = 3
    PULSE_MS = 1100

    def __init__(self, window):
        floating = _floating()
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput
                 ) if floating else Qt.WindowType.Widget
        super().__init__(window, flags)
        self.floating = floating
        self.window_ = window
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        if floating:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.color = QColor(_theme().accent)
        self.target = QRect()
        self.level = 0.0
        self.anim = QVariantAnimation(self)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.setDuration(self.PULSE_MS)
        self.anim.setLoopCount(self.PULSES)
        self.anim.valueChanged.connect(self._pulse)
        self.anim.finished.connect(self.hide)
        self.hide()

    def show_on(self, widget, rect: QRect | None = None) -> bool:
        """Outline ``widget`` (or ``rect`` inside it: a tab, a list row) on whichever window it is in.

        2026-11-22 (user: every button can be pointed at): a control in a dialog is outlined by that
        dialog's own Spotlight (``BunnyChat.spotlight_for``); this one only takes its own window's."""
        if widget is None or widget.window() is not self.window_:
            return False
        reveal_widget(widget)
        window = self.window_
        area = rect if rect is not None else widget.rect()
        top_left = widget.mapTo(window, area.topLeft()) if widget is not window else area.topLeft()
        self.target = QRect(top_left, area.size())
        if self.floating:
            self.setGeometry(QRect(window.mapToGlobal(QPoint(0, 0)), window.size()))
        else:
            self.setGeometry(window.rect())
        self.show()
        self.raise_()
        self.anim.stop()
        self.anim.start()
        return True

    def global_target(self) -> QRect:
        """Where the outline's control is, in screen coordinates (bunny_pointing.covered checks it)."""
        if self.target.isNull():
            return QRect()
        return QRect(self.window_.mapToGlobal(self.target.topLeft()), self.target.size())

    def _pulse(self, value):
        self.level = math.sin(math.pi * float(value))
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if self.target.isNull():
            return
        from . import ui_zoom
        pad = ui_zoom.px(6)
        rect = QRectF(self.target.adjusted(-pad, -pad, pad, pad))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        glow = QColor(self.color)
        glow.setAlphaF(0.10 + 0.16 * self.level)
        painter.setBrush(glow)
        pen = QPen(self.color, ui_zoom.px(2) + ui_zoom.px(2) * self.level)
        painter.setPen(pen)
        radius = ui_zoom.px(12)
        painter.drawRoundedRect(rect, radius, radius)


CHAT_MODES = ('dialog', 'thread')
# 2026-11-14 (user: a click gave the same short blip every time): what she says when poked, with
# the mood her voice takes. 2026-11-16 (user): a click now mostly brings a tip (bunny_tips,
# POKE_TIP_SHARE); these jokes are the rest. 2026-11-28: split into soft/lively pools and expanded.
SOFT_POKE_LINES = (
    ('被你发现了～', 'happy'),
    ('别戳了，耳朵会痒。', 'teasing'),
    ('%%呜哇%%，吓我一跳……', 'surprised'),
    ('眼镜……没歪吧？', 'shy'),
    ('再戳要收费的，一次一根胡萝卜。', 'teasing'),
    ('钥匙扣响了一下。', 'happy'),
    ('怎么了，找我？', 'teasing'),
    ('摸头可以，别戳脸。', 'shy'),
    ('累了就歇一会，喝口水。', 'comfort'),
    ('^^哇^^，我在这儿。', 'excited'),
    ('刚啃了一口 Token，嘘～', 'teasing'),
    ('地球占领计划 0.01%……你什么都没看见！', 'teasing'),
    ('今天也要顺顺利利。', 'happy'),
    ('我就在旁边，有事叫我。', 'comfort'),
    ('耳朵垂下来了，现在很放松～', 'happy'),
    # 2026-12-08 (user: more preset lines, more natural)
    ('在呢，怎么了？', 'happy'),
    ('轻一点，耳朵软。', 'shy'),
    ('想聊天的话，我有空。', 'comfort'),
    ('再摸一下也行……', 'shy'),
    ('坐久了起来走两步吧。', 'comfort'),
    ('刚在数窗口上有几个按钮。', 'thinking'),
)
LIVELY_POKE_LINES = (
    ('干嘛突然戳我。', 'teasing'),
    ('再拿光标点我，我抱住鼠标不还了啊！', 'teasing'),
    ('哇！戳人前好歹打声招呼。', 'surprised'),
    ('光戳不说话，想玩会儿？', 'happy'),
    ('痒，别拿箭头一直点～', 'teasing'),
    ('哎哟，差点把刚踩稳的地方蹬空了。', 'surprised'),
    ('再点两下我就躲角落去了。', 'teasing'),
    ('活干完了？拿我当开关按呢。', 'teasing'),
    ('在呢，啥事？', 'happy'),
    ('别戳镜框，歪了看不清错字。', 'happy'),
    ('刚发会儿呆就被你戳醒了。', 'surprised'),
    ('摸头还行，光拿指头戳算怎么回事。', 'happy'),
    ('点点点，想让我陪你聊两句直说嘛。', 'teasing'),
    ('有正事喊我，我晃归晃，听得见。', 'comfort'),
    ('只准戳一下，再戳我抓你光标咯！', 'teasing'),
    # 2026-12-08 (user: more preset lines, more natural)
    ('到！有事说事，没事……陪我待会儿。', 'happy'),
    ('戳一下一根胡萝卜，记账上了。', 'teasing'),
    ('怎么，我脸上有灰？', 'teasing'),
    ('别闹，正帮你盯着进度呢。', 'happy'),
    ('手这么闲，倒杯水去。', 'comfort'),
    ('再戳耳朵要打结了！', 'surprised'),
    ('行吧，就三下，多了不干。', 'shy'),
)
POKE_LINES = (*SOFT_POKE_LINES, *LIVELY_POKE_LINES)
_ORIG_POKE_LINES = POKE_LINES
# 2026-11-17 (user): still uneasy after frightening words — a poke gets a wary answer until they make up.
UNEASY_POKE_LINES = (
    ('%%呜%%……别突然戳我……', 'scared'),
    ('……我还在躲着呢。', 'scared'),
    ('先说对不起……我才出来。', 'scared'),
)
MODE_KEY = 'bunny_chat_look'     # 2026-12-21: a new key, so everyone starts with the column at the side
LINE_PAUSE_MS = 300          # the breath between two of her sentences
# 2026-11-18 (user: a few words, then another click for the next sentence): the box now goes on by
# itself and keeps this answer's sentences together; the old click-for-each stays as a choice.
CLICK_LINES_KEY = 'bunny_click_lines'
DIALOG_LINES_HEIGHT = 300    # the box keeps this answer's sentences up to this height; older ones leave first
DETAIL_HEIGHT = 220          # the card of steps and causes scrolls above this
MEMO_PACE = 0.32             # she writes her memo about three times as fast as she speaks
MEMO_ROW_PAUSE_MS = 220      # a breath between two rows of the memo
DETAIL_HISTORY_CHARS = 300   # what later questions still carry of a card


def click_lines() -> bool:
    from .onboarding import load_state
    return load_state().get(CLICK_LINES_KEY) is True


def set_click_lines(on: bool) -> None:
    from .onboarding import load_state, save_state
    save_state(dict(load_state(), **{CLICK_LINES_KEY: bool(on)}))


def reading_seconds(chars: int) -> float:
    """How long an answer of ``chars`` characters is given to be read (2026-11-19)."""
    return max(READ_MIN_S, READ_BASE_S + max(0, int(chars)) / READ_CHARS_PER_S)


def answer_may_give_way(now: float, shown_at, chars: int, active_at: float) -> bool:
    """May an idle tip take the place of the answer on screen? ``shown_at``: when her last answer to
    the user was all there (None: no answer on screen); ``active_at``: the user's last sign of life.
    Only once it could have been read and the user has come back since it was all there."""
    if shown_at is None:
        return True
    return now >= shown_at + reading_seconds(chars) and active_at > shown_at


def detail_html(rows, colors: dict) -> str:
    from .tour_mascot import marked_html
    return ''.join(f'<p style="margin:0 0 5px 0;">{marked_html(row, colors, keep_words=True)}</p>' for row in rows)


def chat_font_family() -> str:
    """猫啃什锦黑 (user, 2026-11-14: cuter), the bundled loading font; '' falls back to the app font."""
    try:
        from ..design.loading_font import loading_font
        return loading_font().family()
    except Exception:  # noqa: BLE001 - a missing font file leaves the app font
        return ''


def chat_sheet(t, family: str) -> str:
    """2026-11-26 (user: readability first, 猫啃什锦黑 only a cute accent): what she says, the
    cards, the input and the buttons read in 思源黑体; 猫啃 stays on her name tag (painted by
    DialogBox), the thread's title and the memo's little heading.

    2026-11-26 (user, after trying 俐方体11号, which was too thin to read): what she says (her box,
    the thread bubbles, the hint and her notes) reads in 猫啃什锦黑, a size up; 思源黑体 fills any
    character it lacks. The input, chips and buttons stay in 思源黑体."""
    from ..design.typography import UI_FONT_STACK
    fam = f'font-family: "{family}";' if family else ''
    body = f'font-family: {UI_FONT_STACK};'
    talk = f'font-family: "{family}", {UI_FONT_STACK};' if family else body
    on_accent = t.text_on_accent or '#ffffff'
    radius = 13                  # under half of the 30-38 px the main window sheet gives these controls
    return (
        f"QLabel#bunnyDialogText {{ {talk} font-size: 18px; color: {t.text}; background: transparent; border: 0; }}"
        f"QLabel#bunnyBubbleText {{ {talk} font-size: 16px; color: {t.text}; background: transparent; border: 0; }}"
        f"QLabel#bunnyBubbleText[user=\"true\"] {{ color: {on_accent}; }}"
        f"QFrame#bunnyHint {{ background: {t.surface_elevated}; border: 2px solid {t.accent}; border-radius: 18px; }}"
        f"QLabel#bunnyHintText {{ {talk} font-size: 15px; color: {t.text}; background: transparent; border: 0; }}"
        f"QPushButton#bunnyHintClose {{ {fam} background: transparent; color: {t.text_muted}; border: 0;"
        f" border-radius: 11px; font-size: 15px; padding: 0; }}"
        f"QPushButton#bunnyHintClose:hover {{ background: {_rgba(t.accent, 0.18)}; color: {t.text}; }}"
        f"QFrame#bunnyDetail {{ background: {_rgba(t.accent, 0.08)}; border: 1px solid {_rgba(t.accent, 0.30)};"
        f" border-radius: 14px; }}"
        f"QLabel#bunnyDetailText {{ {talk} font-size: 15px; color: {t.text}; background: transparent; border: 0; }}"
        # 2026-11-26 (user picked draft D 边说边写): her notes on a little memo inside her own box.
        f"QFrame#bunnyMemo {{ background: {_rgba(t.accent, 0.06)}; border: 1px solid {_rgba(t.accent, 0.26)};"
        f" border-radius: 14px; }}"
        f"QLabel#bunnyMemoHead {{ {fam} font-size: 13px; color: {t.accent}; background: transparent; border: 0; }}"
        f"QScrollArea#bunnyDetailScroll, QWidget#bunnyDetailBody {{ background: transparent; border: 0; }}"
        f"QLabel#bunnyCount {{ {body} font-size: 12px; color: {t.text_muted}; background: transparent; border: 0; }}"
        f"QFrame#bunnyThread {{ background: {t.surface_elevated}; border: 2px solid {t.accent}; border-radius: 22px; }}"
        f"QLabel#bunnyThreadTitle {{ {fam} color: {t.accent}; font-size: 16px; background: transparent; border: 0; }}"
        f"QLabel#bunnyThreadHint {{ {body} color: {t.text_muted}; font-size: 11px; background: transparent; border: 0; }}"
        f"QFrame#bunnyBubble {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 16px;"
        f" border-bottom-left-radius: 6px; }}"
        f"QFrame#bunnyBubbleUser {{ background: {t.accent}; border: 0; border-radius: 16px; border-bottom-right-radius: 6px; }}"
        f"QScrollArea#bunnyScroll, QWidget#bunnyScrollBody {{ background: transparent; border: 0; }}"
        f"QFrame#bunnyChatBar {{ background: transparent; border: 0; }}"
        f"QFrame#bunnyChatBar[framed=\"true\"] {{ background: {t.surface_elevated}; border: 2px solid {t.accent};"
        f" border-radius: 20px; }}"
        f"QPushButton#bunnyChatIcon {{ background: transparent; border: 0; border-radius: 12px; padding: 3px; }}"
        f"QPushButton#bunnyChatIcon:hover {{ background: {_rgba(t.accent, 0.16)}; }}"
        f"QPushButton#bunnyChatGo {{ {body} background: {_rgba(t.accent, 0.16)}; color: {t.accent}; border: 0;"
        f" border-radius: {radius}px; padding: 0 14px; min-height: 28px; font-size: 14px; }}"
        f"QPushButton#bunnyChatGo:hover {{ background: {_rgba(t.accent, 0.26)}; }}"
        f"QPushButton#bunnyChatChip {{ {body} background: {_rgba(t.accent, 0.12)}; color: {t.accent}; border: 0;"
        f" border-radius: 12px; padding: 0 10px; min-height: 24px; font-size: 13px; }}"
        f"QPushButton#bunnyChatChip:hover {{ background: {_rgba(t.accent, 0.24)}; }}"
        # 2026-11-17 (user): a light border and fill showed as white rims and corners on her dark box;
        # the chips now take the box's own colours (an accent tint, no border until hovered).
        f"QPushButton#bunnySuggest {{ {body} background: {_rgba(t.accent, 0.16)}; color: {t.text}; border: 1px solid transparent;"
        f" border-radius: 12px; padding: 3px 12px; min-height: 26px; font-size: 13px; text-align: left; }}"
        f"QPushButton#bunnySuggest:hover {{ background: {_rgba(t.accent, 0.26)}; border: 1px solid {t.accent}; color: {t.text}; }}"
        f"QWidget#bunnySuggestRow, QWidget#bunnyAttachRow {{ background: transparent; border: 0; }}"
        f"QPushButton#bunnyAttach {{ {body} background: {_rgba(t.accent, 0.14)}; color: {t.text}; border: 1px solid transparent;"
        f" border-radius: 10px; padding: 2px 8px; min-height: 26px; font-size: 12px; text-align: left; }}"
        f"QPushButton#bunnyAttach:hover {{ border: 1px solid {t.danger}; }}"
        f"QLabel#bunnySteps {{ {body} background: {_rgba(t.accent, 0.08)}; color: {t.text}; border: 0; border-radius: 10px;"
        f" padding: 5px 10px; font-size: 13px; }}"
        f"QLineEdit#bunnyChatInput, QPlainTextEdit#bunnyChatInput {{ {body} background: {t.input_surface}; color: {t.text};"
        f" border: 1px solid {t.border}; border-radius: {min(radius, 14)}px; padding: 2px 8px; font-size: 14px; }}"
        f"QLineEdit#bunnyChatInput:focus, QPlainTextEdit#bunnyChatInput:focus {{ border: 1px solid {t.accent}; }}"
        f"QPushButton#bunnyChatSend {{ {body} background: {t.accent}; color: {on_accent}; border: 0;"
        f" border-radius: {radius}px; padding: 0 9px; min-height: 28px; font-size: 14px; }}"
        f"QPushButton#bunnyChatSend:disabled {{ background: {t.disabled}; }}")


INPUT_LIMIT = 20000          # 2026-11-17 (user): long pastes (a JSON, a log) instead of 300 characters
BUBBLE_CHARS = 600           # a long paste shows its start in the chat; the whole text goes to her
CHOICE_MARK = '▸ '           # 2026-11-17 (user): her two next steps read like a galgame's choices


def _droppable(mime) -> bool:
    """A drop the chat takes: pictures and text files (2026-11-17)."""
    if mime is None:
        return False
    from .bunny_attachments import is_text_file
    from .bunny_vision import IMAGE_SUFFIXES
    if mime.hasImage():
        return True
    return mime.hasUrls() and any(url.toLocalFile().casefold().endswith(IMAGE_SUFFIXES) or is_text_file(url.toLocalFile())
                                  for url in mime.urls())


def bubble_text(text: str) -> str:
    text = str(text or '')
    if len(text) <= BUBBLE_CHARS:
        return text
    return text[:BUBBLE_CHARS] + f'…（共 {len(text)} 字，已完整发给兔白）'
INPUT_MAX_LINES = 6          # the box grows with the text up to this many lines, then scrolls


class ChatInput(QPlainTextEdit):
    """2026-11-17 (user): the chat's input, many lines long, on its own row above the buttons.

    Speaks the small part of QLineEdit the card uses (``text``, ``setText``, ``returnPressed``,
    ``textEdited``, ``setMaxLength``, ``end``), so the rest of the card is unchanged. Enter sends,
    Shift+Enter starts a new line; it grows from one line to ``INPUT_MAX_LINES`` and then scrolls.
    """

    returnPressed = Signal()
    textEdited = Signal(str)
    heightChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._limit = INPUT_LIMIT
        self._quiet = False
        self.on_long_paste = None       # (text) -> bool: the card takes a long paste as an attachment
        self.on_image_paste = None      # (QImage) -> bool
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)     # _fit turns it on past the last line
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(4)
        self.textChanged.connect(self._changed)
        self._fit()

    # -- the QLineEdit-like part
    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text) -> None:
        self._quiet = True
        try:
            self.setPlainText(str(text or ''))
        finally:
            self._quiet = False
        self.end(False)

    def clear(self) -> None:          # like QLineEdit: only the user's own typing counts as textEdited
        self._quiet = True
        try:
            super().clear()
        finally:
            self._quiet = False

    def setMaxLength(self, limit: int) -> None:
        self._limit = max(1, int(limit))

    def maxLength(self) -> int:
        return self._limit

    def end(self, _mark: bool = False) -> None:
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.setTextCursor(cursor)

    # -- behaviour
    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.insertPlainText('\n')
            else:
                self.returnPressed.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):  # noqa: N802 - Qt override: pasted text arrives as plain text
        from .bunny_attachments import is_long
        from .bunny_vision import image_from_mime
        if source is not None and callable(self.on_image_paste) and not source.hasText():
            image = image_from_mime(source)
            if image is not None:               # the right-click 「粘贴」 of a picture
                self.on_image_paste(image)
                return
        if source is not None and source.hasText():
            text = source.text()
            if is_long(text) and callable(self.on_long_paste) and self.on_long_paste(text):
                return                          # 2026-11-17 (user): a long paste becomes a file, not a wall of text
            self.insertPlainText(text)
            return
        super().insertFromMimeData(source)

    def _changed(self):
        text = self.toPlainText()
        if len(text) > self._limit:
            cursor = self.textCursor()
            self.blockSignals(True)
            self.setPlainText(text[:self._limit])
            self.blockSignals(False)
            cursor.movePosition(cursor.MoveOperation.End)
            self.setTextCursor(cursor)
            text = text[:self._limit]
        self._fit()
        self.ensureCursorVisible()      # a paste or Shift+Enter past the last visible line left the caret out of view
        if not self._quiet:
            self.textEdited.emit(text)

    def _lines(self) -> int:
        return int(self.document().size().height() + 0.5)        # a plain-text document counts its height in lines

    def _fit(self):
        """One line high when empty, growing with the text up to INPUT_MAX_LINES.

        2026-12-08 (user: a long question kept re-wrapping): no scroll bar while the box can still grow.
        A new line used to show the bar for a moment before the box grew; the bar took width, the text
        wrapped anew at the narrower width, and the box was fitted to that."""
        line = self.fontMetrics().lineSpacing()
        policy = (Qt.ScrollBarPolicy.ScrollBarAsNeeded if self._lines() > INPUT_MAX_LINES
                  else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if policy != self.verticalScrollBarPolicy():
            self.setVerticalScrollBarPolicy(policy)               # may wrap the lines anew: counted again below
        lines = max(1, min(INPUT_MAX_LINES, self._lines()))
        frame = 2 * self.frameWidth() + 2 * int(self.document().documentMargin()) + 8
        height = max(30, lines * line + frame)
        if height != self.height() or self.minimumHeight() != height:
            self.setFixedHeight(height)
            self.heightChanged.emit()

    def resizeEvent(self, event):  # noqa: N802 - Qt override: a new width wraps the lines anew
        super().resizeEvent(event)
        self._fit()


class DialogBox(QWidget):
    """B, the user's pick (2026-11-14): one big round box, one sentence at a time, like a village
    neighbour talking. Painted here: the box, a little tail toward 兔白, the 「兔白」 name tag
    tilted on its top-left edge, and the bouncing ▼ when there is more to say (a click goes on)."""

    TAG_H = 26
    TAIL_W = 18
    RADIUS = 34
    PAD = (26, 18, 26, 30)       # inside the border: left, top, right, bottom (room for ▼ and the count)

    def __init__(self, theme, family: str, parent=None):
        super().__init__(parent)
        self.setObjectName('bunnyDialog')
        self.theme = theme
        self.family = family
        self.more = False
        self.flipped = False         # 2026-11-15: 兔白 on the left of the box (the tail points left)
        self._bounce = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(self.PAD[0], self.TAG_H // 2 + self.PAD[1], self.PAD[2] + self.TAIL_W,
                                  self.PAD[3])
        layout.setSpacing(10)
        self.label = MarkedLabel()
        self.label.setObjectName('bunnyDialogText')
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.go_row = QHBoxLayout()
        self.go_row.addStretch(1)
        layout.addLayout(self.go_row)
        layout.addStretch(1)
        self.count = QLabel(self)
        self.count.setObjectName('bunnyCount')

    def text_width(self, width: int) -> int:
        return max(60, width - self.PAD[0] - self.PAD[2] - self.TAIL_W)

    def set_flipped(self, flipped: bool):
        if bool(flipped) == self.flipped:
            return
        self.flipped = bool(flipped)
        top, bottom = self.TAG_H // 2 + self.PAD[1], self.PAD[3]
        if self.flipped:
            self.layout().setContentsMargins(self.PAD[0] + self.TAIL_W, top, self.PAD[2], bottom)
        else:
            self.layout().setContentsMargins(self.PAD[0], top, self.PAD[2] + self.TAIL_W, bottom)
        self._place_count()
        self.update()

    def set_count(self, index: int, total: int):
        self.count.setText(f'{index} / {total}' if total > 1 else '')
        self.count.adjustSize()
        self._place_count()

    def set_more(self, more: bool):
        from ..design.ui_motion import reduced_motion
        self.more = bool(more)
        if self.more and not reduced_motion():
            self._timer.start()
        else:
            self._timer.stop()
            self._bounce = 0.0
        self.update()

    def _tick(self):
        self._bounce = (self._bounce + 0.18) % (2 * math.pi)
        self.update()

    def box_rect(self) -> QRectF:
        if self.flipped:
            return QRectF(self.rect()).adjusted(self.TAIL_W + 2, self.TAG_H / 2 + 1, -2, -2)
        return QRectF(self.rect()).adjusted(2, self.TAG_H / 2 + 1, -self.TAIL_W - 2, -2)

    def _place_count(self):
        box = self.box_rect()
        self.count.move(int(box.right() - self.count.width() - 44), int(box.bottom() - self.count.height() - 12))

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place_count()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QFont, QFontMetricsF, QPainterPath, QPolygonF
        t = self.theme
        box = self.box_rect()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(box, self.RADIUS, self.RADIUS)
        tail = QPainterPath()
        if self.flipped:
            tail.addPolygon(QPolygonF([QPointF(box.left() + 6, box.bottom() - 50), QPointF(box.left() - self.TAIL_W, box.bottom() - 18),
                                       QPointF(box.left() + 10, box.bottom() - 24)]))
        else:
            tail.addPolygon(QPolygonF([QPointF(box.right() - 6, box.bottom() - 50), QPointF(box.right() + self.TAIL_W, box.bottom() - 18),
                                       QPointF(box.right() - 10, box.bottom() - 24)]))
        path = path.united(tail)
        painter.setPen(QPen(QColor(t.accent), 3))
        painter.setBrush(QColor(t.surface_elevated))
        painter.drawPath(path)
        # The name tag, tilted, half over the top edge.
        font = QFont(self.family) if self.family else QFont(self.font())
        font.setPixelSize(14)
        font.setBold(True)
        name = str(tr('兔白'))
        width = QFontMetricsF(font).horizontalAdvance(name) + 30
        painter.save()
        painter.translate(box.left() + 26, box.top())
        painter.rotate(-4)
        tag = QRectF(0, -self.TAG_H / 2, width, self.TAG_H)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent))
        painter.drawRoundedRect(tag, self.TAG_H / 2, self.TAG_H / 2)
        painter.setPen(QColor(t.text_on_accent or '#ffffff'))
        painter.setFont(font)
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, name)
        painter.restore()
        if self.more:
            x, y = box.right() - 30, box.bottom() - 22 + 3 * math.sin(self._bounce)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawPolygon(QPolygonF([QPointF(x - 7, y - 5), QPointF(x + 7, y - 5), QPointF(x, y + 5)]))


class DetailCard(QFrame):
    """The longer half of an answer (2026-11-18): steps, causes, points. Shown at once under her
    words, never voiced; the text can be selected, 「复制」 takes it without the marks."""

    def __init__(self, rows, colors: dict, width: int, sheet: str = '', parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QApplication, QScrollArea
        from . import ui_zoom
        from .tour_mascot import plain
        self.setObjectName('bunnyDetail')
        self.rows = tuple(rows)
        self.setStyleSheet(sheet)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 6, 6)
        layout.setSpacing(2)
        self.label = MarkedLabel()
        self.label.setObjectName('bunnyDetailText')
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.label.setText(detail_html(self.rows, colors))
        self.scroll = QScrollArea()
        self.scroll.setObjectName('bunnyDetailScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.label)
        self.scroll.viewport().setAutoFillBackground(False)
        layout.addWidget(self.scroll, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 4, 0)
        foot.addStretch(1)
        self.copy_button = QPushButton(str(tr('复制')))
        self.copy_button.setObjectName('bunnyChatChip')
        self.copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.copy_button.clicked.connect(
            lambda: QApplication.clipboard().setText('\n'.join(plain(row) for row in self.rows)))
        foot.addWidget(self.copy_button)
        layout.addLayout(foot)
        self.ensurePolished()
        self.label.ensurePolished()
        inner = max(80, width - 12 - 6 - ui_zoom.px(12))        # the margins and room for a scroll bar
        text_h = self.label.heightForWidth(inner)
        self.scroll.setFixedHeight(min(max(text_h, 20), ui_zoom.px(DETAIL_HEIGHT)))
        self.setFixedWidth(width)
        self.setFixedHeight(layout.sizeHint().height())           # rows in the thread squeeze otherwise


class MemoCard(DetailCard):
    """Draft D 边说边写 (user, 2026-11-26): the steps and points of an answer are written on a memo
    inside her dialog box while she speaks, a row at a time, instead of a card that arrives after
    her words (the draft before it put a notebook outside the box, which did not look like her
    talking). A small heading in her hand, a margin line down the left, the text in 思源黑体."""

    MARGIN = 26          # the margin line's room on the left

    def __init__(self, rows, colors: dict, width: int, sheet: str = '', parent=None):
        super().__init__(rows, colors, width, sheet, parent)
        self.setObjectName('bunnyMemo')
        layout = self.layout()
        left, top, right, bottom = 12, 8, 6, 6
        layout.setContentsMargins(left + self.MARGIN - 6, top, right, bottom)
        self.head = QLabel(str(tr('兔白的便条')))
        self.head.setObjectName('bunnyMemoHead')
        layout.insertWidget(0, self.head)
        self.setStyleSheet(sheet)
        self.ensurePolished()
        from . import ui_zoom
        inner = max(80, width - left - self.MARGIN - right - ui_zoom.px(12))
        text_h = self.label.heightForWidth(inner)
        self.scroll.setFixedHeight(min(max(text_h, 20), ui_zoom.px(DETAIL_HEIGHT)))
        self.setFixedHeight(layout.sizeHint().height())

    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.palette().color(self.foregroundRole()))
        accent = QColor(getattr(self, 'accent', '') or color)
        accent.setAlphaF(0.45)
        painter.setPen(QPen(accent, 1.6))
        x = 12 + self.MARGIN / 2
        painter.drawLine(QPoint(round(x), 8), QPoint(round(x), self.height() - 8))
        painter.end()


class BunnyChat(SideChat, QWidget):
    """「问问兔白」: a column at the side of the window ('thread', ``bunny_side_chat``) or the small dialog box beside
    兔白 ('dialog'); the user switches between them."""

    FLOATING = None              # None: floating on Windows (tests may pin it)
    DIALOG_WIDTH = 500
    _laying_out = _layout_again = False        # relayout under way / asked for again meanwhile
    MASCOT_HEIGHT = 150
    MARGIN = 16
    DRAG_SLOP = 4

    closed = Signal()
    _report_attachment_loaded = Signal(object, str, str, str)

    def __init__(self, window, *, defer_panel=False):
        floating = _floating()
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                 ) if floating else Qt.WindowType.Widget
        super().__init__(window, flags)
        self.floating = floating
        if floating:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setObjectName('bunnyChat')
        self.window_ = window
        self._chat_maximized = False
        self.theme = _theme()
        self._colors = marker_colors(self.theme)
        self._offset = QPoint()          # where the user dragged the card, from its corner place
        self._press = None
        self._dragging = False
        from .floating_anchor import Coalesced
        self._follower = Coalesced(self, self._follow_window)   # drags and window moves: one place per frame
        self._window_moved = False
        self._owner_suspended = False
        self._card_visible_before_suspend = False
        self._defer_panel = defer_panel
        self._initial_mode_steps = None
        self._expand_after_layout = None
        self._resident_still = None
        self._worker = None
        self._report_attachment = None
        self._report_attachment_loaded.connect(self._finish_report_attachment)
        self._generation = 0
        self._history: list[dict] = []   # what the AI sees
        # 2026-11-17 (user): how she is herself, kept here so it holds when old turns are dropped.
        self._uneasy = 0                 # questions she stays uneasy after frightening or hurtful words
        self._since_meme = bunny_persona.MEME_GAP   # questions since her last meme
        self._tricked = False            # the cat-girl act was played once in this chat
        self.transcript: list[tuple] = []   # what was said on screen: ('bunny' | 'user' | 'detail', marked text)
        self._said_now: list = []           # this answer's sentences the dialog box is showing together
        self._detail_after: tuple = ()      # the card that comes when she has finished speaking
        self._detail_card = None            # the dialog box's card of the answer on screen
        # 2026-11-26 draft D: the memo is written while she speaks (dialog box, lines going on by themselves).
        self._memo_waiting = None           # (card, rows): laid out and its height reserved, shown after her first sentence
        self._memo_rows: list = []          # rows still to write
        self._memo_done_rows: list = []     # rows written
        self._lines_over = False            # her sentences are all said; the answer completes once the memo is written
        self._memo_said = ()                # the memo's rows, for the transcript once the answer is complete
        self.memo_typer = None
        self._click_lines = click_lines()   # the old way: one sentence, a click, the next
        # 2026-11-16: the tutorial's written answers (question -> BunnyReply): no AI, nothing billed or kept.
        self.stand_in = None
        self._pending: list[str] = []
        self._line_total = 0
        self._offer_after = ''
        self._offer_key = ''
        self._dots_row = None
        self.mascot_docked = True          # False while she is out on her own (BunnyPuck)
        self.collapsed = False             # 2026-11-26: picked up, the card folds away (collapse / expand)
        # 2026-11-26 (user, later): why the card is folded: 'carry' (picked up and carried off: it comes
        # back by itself), 'user' (its fold button or Esc) or 'start' (the software opens with only her).
        self.fold_reason = ''
        self._greeted = False              # her hello waits until the card is first shown
        self.errands = None                # folded, she gets busy with the page's parts (bunny_errands)
        self.mascot_slot = QPoint()       # her place beside the card, in card coordinates
        self.nest = Nest(self)            # 2026-12-21: where she is while the column is open
        self.flipped = False              # 2026-11-15: carried to the left edge, she stands left of the box
        self._do_after = ()
        self._do = ()
        self.action_log: list[str] = []   # every tool receipt this chat (agent step 1)
        self.log_entries: list[dict] = []  # 「兔白做过什么」: one row per round of her actions (2026-11-16)
        self.steps: tuple = ()             # a goal she walks the user through, and where they are
        self.step_now = 0
        self._chat_key = None              # which project's saved chat this is (bunny_memory.save_chat)
        self._ticks = 0
        self._question = ''
        self._later = []
        self._tool_rounds = 0
        self._pending_edits = []          # her edits waiting for 「帮我做」 (agent step 3)
        self._undo_batch = []             # UndoRecords of the edits she made for this question
        self._last_undo = []              # what 「撤销兔白刚才做的」 takes back
        self._show_pending = False
        self._show_undo = False
        self.puck = None
        self.touch = None                 # 2026-11-26: taps, rubs and pulls on her parts (bunny_touch)
        self._pokes = []
        self._active_at = time.monotonic()
        self._dozing = False
        self._last_idle_tip = time.monotonic()     # no tip right after opening: the greeting is enough
        self._idle_tip_after = IDLE_TIP_AFTER_S[0]
        self._idle_tip_gap = IDLE_TIP_GAP_S[0] / 3
        # 2026-11-19 (user): an idle tip never pushes out an answer still being read (answer_may_give_way).
        self._asked = False               # the user asked; what she says next answers it
        self._answering = False           # the reply being said is such an answer
        self._reply_chars = 0
        self._answer_shown_at = None      # when her last answer was all on screen
        self._answer_chars = 0
        # 2026-11-19 (user): the box twitched at her 2nd and 3rd sentence. It takes the height the whole
        # reply needs at once, so later sentences fill it instead of growing the card each time.
        self._reserve_h = 0
        self._window_at = window.pos()
        self._ear_hold_until = 0.0
        from .onboarding import load_state
        mode = load_state().get(MODE_KEY, 'thread')
        self.mode = mode if mode in CHAT_MODES else 'thread'
        reasoning = load_state().get(REASONING_KEY, 'auto')
        self.reasoning = reasoning if reasoning in REASONING_LEVELS else 'high'
        self._escalated = False          # she asked for the deepest thinking once for this question
        self.settings = runtime_settings(window)
        self.ready, self.service = ai_readiness(self.settings)
        # 2026-11-26: what she knows about the window is read the first time she needs it, so the
        # software's start (only her, card folded) is not held up by it.
        self._features = self._keys = self._feature_entries = self._lore = None
        self.spotlight = Spotlight(window)
        self.voice = MascotVoice(self)       # the tutorial's own babble voice
        # 2026-11-27 (user): a cute sound for each of her actions, through the same output.
        from .bunny_sfx import BunnySfx
        self.sfx = BunnySfx(self.voice)
        self.typer = Typewriter(self)
        self.typer.keep_words = True          # words never break across lines
        self.typer.spoke_marked.connect(self._spoke_marked)
        self.typer.finished.connect(self._line_done)
        self.memo_typer = Typewriter(self)      # silent: her hand, not her voice
        self.memo_typer.keep_words = True
        self.memo_typer.pace = MEMO_PACE
        self.memo_typer.finished.connect(self._memo_row_done)
        self._voice_mood = ''
        from .tour_mascot import warm_words
        warm_words()
        self._think = QTimer(self)
        self._think.setInterval(320)
        self._think.timeout.connect(self._think_tick)
        self._think_step = 0
        self._beat = QTimer(self)
        self._beat.setInterval(120)
        self._beat.timeout.connect(self._heartbeat)
        self._startup_steps = None
        if defer_panel:
            self._startup_steps = self._resident_start_steps()
        else:
            self._build()
            self._start_chat_events()

    def _start_chat_events(self):
        if self.ready and getattr(self,'settings',None):
            from .bunny_native import warm_catalog
            warm_catalog()
        self.window_.installEventFilter(self)
        self._beat.start()
        self.input.textEdited.connect(self._typing)

    # ------------------------------------------------------------ what she knows (read when first needed)
    @property
    def features(self):
        if self._features is None:
            self._features = bunny_lore.feature_index(self.window_)
        return self._features

    @features.setter
    def features(self, value):
        self._features, self._keys = value, None

    @property
    def keys(self):
        if self._keys is None:
            self._keys = [key for key, _title, _where in self.features]
        return self._keys

    @keys.setter
    def keys(self, value):
        self._keys = value

    @property
    def feature_entries(self):
        if self._feature_entries is None:
            from .feature_search import entries
            self._feature_entries = [entry for entry in entries(self.window_) if entry.key]
        return self._feature_entries

    @feature_entries.setter
    def feature_entries(self, value):
        self._feature_entries = value

    @property
    def lore(self):
        if self._lore is None:
            self._lore = bunny_lore.build_entries(self.window_)
        return self._lore

    @lore.setter
    def lore(self, value):
        self._lore = value

    # ------------------------------------------------------------ building
    def _build(self):
        from ..design.gui_slices import finish
        finish(self._build_steps())

    def _build_steps(self):
        from . import ui_zoom
        from ..design.themed_icons import themed_icon
        from ..design.gui_slices import GuiSlice
        budget = GuiSlice()
        t = self.theme
        self.family = chat_font_family()
        self.sheet = chat_sheet(t, self.family)
        self.box = DialogBox(t, self.family, self)
        yield from budget.checkpoint()
        self.thread = ThreadView(self)
        yield from budget.checkpoint()
        self.thread.sheet = self.sheet
        dialog = self.mode == 'dialog'
        host = self.box if dialog else self.thread
        self.bar = QFrame(self if dialog else self.thread)
        self.bar.setObjectName('bunnyChatBar')
        self.bar.setProperty('framed', dialog)
        # 2026-11-17 (user): the input on its own full-width row (many lines, long pastes), the buttons below.
        rows = QVBoxLayout(self.bar)
        rows.setContentsMargins(8, 6, 8, 6)
        rows.setSpacing(4)
        self.input = ChatInput(self.bar)
        self.input.setObjectName('bunnyChatInput')
        self.input.setPlaceholderText(str(tr('问兔白点什么吧～（Enter 发送，Shift+Enter 换行）')))
        self.input.setMaxLength(INPUT_LIMIT)
        self.input.returnPressed.connect(self.send)
        self.input.heightChanged.connect(lambda: self.relayout() if getattr(self, 'mascot', 0) != 0 else None)
        self.input.setAcceptDrops(True)
        self.input.setToolTip(str(tr('可以贴很长的文字（日志、JSON 都行）；Ctrl+V 贴图或把图片拖进来，兔白会看图回答')))
        self.input.installEventFilter(self)   # 2026-11-17: pasted / dropped pictures (eventFilter)
        self.input.on_long_paste = self.attach_text          # a long paste becomes a .txt / .json attachment
        self.input.on_image_paste = self.attach_picture
        yield from budget.checkpoint()
        self._attachments = []
        self.attach_row = QWidget()
        self.attach_row.setObjectName('bunnyAttachRow')
        attach = QGridLayout(self.attach_row)
        attach.setContentsMargins(0, 0, 0, 0)
        attach.setSpacing(6)
        attach.setColumnStretch(0, 1)
        attach.setColumnStretch(1, 1)
        self.attach_row.hide()
        rows.addWidget(self.attach_row)
        rows.addWidget(self.input)
        self.icon_row = QWidget()                # the dialog box's small buttons; the column has its own (side_tools)
        self.icon_row.setObjectName('bunnyIconRow')
        bar = QHBoxLayout(self.icon_row)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(3)
        rows.addWidget(self.icon_row)
        self._build_side(rows)
        self.mode_button = self._icon_button(self.toggle_mode)
        bar.addWidget(self.mode_button)
        yield from budget.checkpoint()
        # 2026-11-16: a paper plane instead of the word, so the input keeps its width next to 「新对话」.
        import qtawesome as qta
        self.send_button = QPushButton(self.bar)
        self.send_button.setIcon(qta.icon('fa5s.paper-plane', color=t.text_on_accent or '#ffffff'))
        self.send_button.setIconSize(QSize(15, 15))
        self.send_button.setAccessibleName(str(tr('发送')))
        self.send_button.setObjectName('bunnyChatSend')
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self.send)
        self.voice_button = self._icon_button(self._toggle_voice)
        bar.addWidget(self.voice_button)
        yield from budget.checkpoint()
        self.reasoning_button = QPushButton(self.bar)
        self.reasoning_button.setObjectName('bunnyChatChip')
        self.reasoning_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reasoning_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reasoning_button.clicked.connect(self._reasoning_menu)
        bar.addWidget(self.reasoning_button)
        # 2026-11-16 (user): start over when the conversation went astray; only this project's chat goes.
        self.new_button = self._icon_button(self.new_conversation)
        self.new_button.setIcon(themed_icon('fa5s.plus-circle', 'muted'))
        self.new_button.setToolTip(str(tr('新对话：现在这一段收到「以前的」里，重新开始（记住的习惯、知识库和配方都留着）')))
        self.new_button.setAccessibleName(str(tr('新对话')))
        bar.addWidget(self.new_button)
        yield from budget.checkpoint()
        self.log_button = self._icon_button(self.show_log)
        self.log_button.setIcon(themed_icon('fa5s.history', 'muted'))
        self.log_button.setToolTip(str(tr('兔白做过什么（能逐项撤销）')))
        bar.addWidget(self.log_button)
        self.copy_reply_button = self._icon_button(self._copy_full_reply)
        self.copy_reply_button.setIcon(themed_icon('fa5s.copy', 'muted'))
        self.copy_reply_button.setToolTip(str(tr('复制完整回复')))
        bar.addWidget(self.copy_reply_button)
        yield from budget.checkpoint()
        self.maximize_button = self._icon_button(self._toggle_chat_size)
        self.maximize_button.setIcon(themed_icon('fa5s.expand', 'muted'))
        self.maximize_button.setToolTip(str(tr('放大：换成靠边的大聊天')))
        bar.addWidget(self.maximize_button)
        yield from budget.checkpoint()
        self.cancel_button = self._icon_button(self._stop_question)
        self.cancel_button.setIcon(themed_icon('fa5s.stop', 'muted'))
        self.cancel_button.setToolTip(str(tr('取消本轮任务')))
        self.cancel_button.hide()
        bar.addWidget(self.cancel_button)
        self.close_button = self._icon_button(self.close_chat)
        self.close_button.setIcon(themed_icon('fa5s.times', 'muted'))
        self.close_button.setToolTip(str(tr('关掉对话，兔白回到角落')))
        # 2026-11-26 (user): fold the dialog box away without sending 兔白 off too; a click on her opens it again.
        self.fold_button = self._icon_button(lambda: self.collapse('user'))
        self.fold_button.setIcon(themed_icon('fa5s.chevron-down', 'muted'))
        self.fold_button.setToolTip(str(tr('收起对话框（Esc），兔白留在这里；点她一下再打开')))
        self.fold_button.setAccessibleName(str(tr('收起对话框')))
        bar.addStretch(1)
        bar.addWidget(self.fold_button)
        bar.addWidget(self.close_button)
        bar.addWidget(self.send_button)          # the paper plane at the far right, under the end of the text
        yield from budget.checkpoint()
        self.go_button = ChatButton('', host, role='cell', size=15)
        self.go_button.setObjectName('bunnyChatGo')
        self.go_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go_button.clicked.connect(self._take_me_there)
        self.go_button.hide()
        self.do_button = ChatButton('', host, role='accent', size=15)
        self.do_button.setObjectName('bunnyChatGo')
        self.do_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.do_button.clicked.connect(self._do_it)
        self.do_button.hide()
        self.undo_button = ChatButton(str(tr('撤销兔白刚才做的')), host, icon='fa5s.undo-alt', size=15)
        self.undo_button.setObjectName('bunnyChatGo')
        self.undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_button.clicked.connect(self._undo_her)
        self.undo_button.hide()
        yield from budget.checkpoint()
        self.steps_label = QLabel(host)
        self.steps_label.setObjectName('bunnySteps')
        self.steps_label.setTextFormat(Qt.TextFormat.RichText)
        self.steps_label.setWordWrap(True)
        self.steps_label.hide()
        self.shot_label = QLabel(self.box)    # the picture she sent, in the dialog box
        self.shot_label.setObjectName('bunnyShot')
        self.shot_label.setToolTip(str(tr('兔白看了这张画面；只发给你设置的 AI，没有存到电脑上')))
        self.shot_label.hide()
        self.suggest_row = QWidget(host)
        self.suggest_row.setObjectName('bunnySuggestRow')
        suggest = QVBoxLayout(self.suggest_row)        # 2026-11-17 (user): stacked choices, like a galgame
        suggest.setContentsMargins(0, 0, 0, 0)
        suggest.setSpacing(6)
        self.suggest_row.hide()
        self._connect_side()
        # The main window's own sheet styles every QPushButton / QLineEdit; a widget's own sheet
        # always wins over an inherited one, so each of these gets the chat's rules directly.
        for widget in (self.box.label, self.box.count, self.mode_button, self.send_button, self.voice_button,
                       self.reasoning_button, self.close_button, self.fold_button, self.log_button, self.new_button):
            widget.setStyleSheet(self.sheet)
            yield from budget.checkpoint()
        self.voice.settings_changed.connect(self._sync_voice_button)
        self._sync_voice_button()
        self._sync_reasoning_button()
        self._sync_hint()
        self.mascot = None
        try:
            from ..design.bunny_mascot import BunnyMascot
            mascot = BunnyMascot(self, height=ui_zoom.px(self.MASCOT_HEIGHT), motion='swing')
        except Exception:  # noqa: BLE001 - no pictures: the box alone
            mascot = None
        if mascot is not None and mascot.available:
            mascot.setObjectName('bunnyChatMascot')
            mascot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            mascot.setCursor(Qt.CursorShape.PointingHandCursor)
            mascot.idle_frame_ms = 33      # resting breath; anything lively is drawn on every beat
            mascot.host_busy = self._studio_transport_busy
            mascot.installEventFilter(self)
            # 2026-11-26 (user picked draft B, softened toward C): parts that swing, gaze, touches.
            mascot.enable_physics()
            mascot.setMouseTracking(True)     # rubs and tickles need the pointer without a button
            mascot.sfx = self.sfx             # her moves start with their sound (bunny_sfx)
            self.mascot = mascot
            yield from budget.checkpoint()
            from .bunny_puck import BunnyPuck
            from .bunny_touch import BunnyTouch
            self.puck = BunnyPuck(self)       # held, thrown, landing, drifting to places
            yield from budget.checkpoint()
            self.touch = BunnyTouch(self)
            # The rig may notice the pointer during a paint. Deliver the
            # reaction after the paint, where it can update layout and sound.
            mascot.life.on_startle = lambda: QTimer.singleShot(0, self, self.touch.startle)
            from .bunny_errands import BunnyErrands
            self.errands = BunnyErrands(self)  # folded away, she gets busy with the page's parts
        elif mascot is not None:
            mascot.deleteLater()
        if self._defer_panel:
            self._initial_mode_steps = self._apply_mode_steps()
        else:
            self._apply_mode()

    def _icon_button(self, slot):
        button = QPushButton(self.bar)
        button.setObjectName('bunnyChatIcon')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setIconSize(QSize(15, 15))
        button.clicked.connect(slot)
        return button

    def _sync_voice_button(self):
        from ..design.themed_icons import themed_icon
        on = self.voice.enabled
        self.voice_button.setIcon(themed_icon('fa5s.volume-up' if on else 'fa5s.volume-mute', 'accent' if on else 'muted'))
        self.voice_button.setToolTip(str(tr('兔白的声音：开（点一下关掉）' if on else '兔白的声音：关（点一下打开）')))

    def _sync_hint(self):
        if self.ready:
            text = tr('用你设置的 AI 回答：{service}').format(service=self.service)
        else:
            text = tr('还没设置文字 AI：兔白只能帮你找功能在哪里')
        self.thread.hint.setText(self._side_title())
        self.thread.hint.setToolTip(str(text))
        for button in (self.send_button, self.side_send):
            button.setToolTip(str(tr('发送（Enter）')) + '\n' + str(text))

    def _sync_reasoning_button(self):
        level = self.reasoning
        self.reasoning_button.setText(str(tr(REASONING_CHIPS[level])))
        self.reasoning_button.setToolTip(str(tr('兔白的思考深度：{now}（点一下选）')).format(now=tr(REASONING_LABELS[level])))
        self.reasoning_button.setAccessibleName(str(tr(REASONING_LABELS[level])))
        self.deep_button.setChecked(level in ('high', 'max'))

    def _reasoning_menu(self):
        from PySide6.QtGui import QAction, QActionGroup
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self)           # the look of every menu (2026-12-23): it had one of its own
        group = QActionGroup(menu)
        for level in REASONING_LEVELS:
            action = QAction(str(tr(REASONING_LABELS[level])), menu, checkable=True)
            action.setChecked(level == self.reasoning)
            action.triggered.connect(lambda _checked=False, value=level: self.set_reasoning(value))
            group.addAction(action)
            menu.addAction(action)
        self._reasoning_menu_open = menu
        menu.ensurePolished()
        above = QPoint(0, -menu.sizeHint().height() - 4)          # it opens above the chip, inside the window
        menu.popup(self.reasoning_button.mapToGlobal(above))

    def cycle_reasoning(self):
        """按菜单顺序切换思考强度。"""
        self.set_reasoning(REASONING_LEVELS[(REASONING_LEVELS.index(self.reasoning) + 1) % len(REASONING_LEVELS)])

    def set_reasoning(self, level: str):
        if level not in REASONING_LEVELS:
            return
        self.reasoning = level
        from .onboarding import load_state, save_state
        save_state(dict(load_state(), **{REASONING_KEY: level}))
        self._sync_reasoning_button()

    def _toggle_voice(self):
        self.voice.set_enabled(not self.voice.enabled)

    # ------------------------------------------------------------ the two views
    def toggle_mode(self):
        self.set_mode('thread' if self.mode == 'dialog' else 'dialog')

    def set_mode(self, mode: str, *, persist=True):
        if mode not in CHAT_MODES or mode == self.mode:
            return
        self.reveal_all()
        self._clear_thinking()
        self.mode = mode
        if persist:
            from .onboarding import load_state, save_state
            save_state(dict(load_state(), **{MODE_KEY: mode}))
        self._apply_mode()
        if mode == 'thread':
            self.nest.opened()
        else:
            self.nest.left()
            if self.puck is not None and self.puck.mode == 'rest':
                self.puck.go_home()                       # the small box has her beside it
        if self.busy:
            self._show_thinking()
        self.input.setFocus()

    def _place_choices(self, host):
        """The choices on their own rows right under the buttons row of the box / the thread (2026-11-17)."""
        layout = host.layout()
        index = layout.indexOf(host.go_row)
        layout.insertWidget(index + 1 if index >= 0 else layout.count(), self.suggest_row)

    def _apply_mode(self):
        for _ in self._apply_mode_steps():
            pass

    def _advance_initial_mode(self):
        steps = self._initial_mode_steps
        if steps is None:
            return
        if next(steps, None) is not None:
            QTimer.singleShot(0, self, self._advance_initial_mode)
            return
        self._initial_mode_steps = None
        dock, self._expand_after_layout = self._expand_after_layout, None
        if dock is not None:
            self.expand(dock=dock)

    def _apply_mode_steps(self):
        from . import ui_zoom
        from .tour_mascot import marked_html
        from ..design.themed_icons import themed_icon
        dialog = self.mode == 'dialog'
        self.mode_button.setIcon(themed_icon('fa5s.comments' if dialog else 'fa5s.comment-dots', 'accent'))
        self.mode_button.setToolTip(str(tr('换成聊天串（能往回看）' if dialog else '换成对话框（一句一句说）')))
        if self.bar.property('framed') != dialog:
            self.bar.setProperty('framed', dialog)
            self.bar.style().unpolish(self.bar)
            self.bar.style().polish(self.bar)
        self.box.setVisible(dialog)
        self.thread.setVisible(not dialog)
        yield True
        self._drop_detail()
        self._dress_side()
        self._said_now = []
        self._reserve_h = 0
        if dialog:
            self.thread.bar = None
            if self.bar.parentWidget() is not self:
                self.bar.setParent(self)
            self.bar.setMinimumWidth(0)
            self.bar.setMaximumWidth(16777215)
            self.bar.show()
            if self.mascot is not None and self.mascot_docked and self.mascot.parentWidget() is not self:
                self.mascot.set_mascot_height(ui_zoom.px(self.MASCOT_HEIGHT))
                self.mascot.setParent(self)
                self.mascot.show()
        else:
            self.thread.hold_bar(self.bar)
        yield True
        host = self.box if dialog else self.thread
        for button in (self.undo_button, self.do_button, self.go_button):
            host.go_row.insertWidget(0, button)
            yield True
        if dialog:
            self._place_choices(host)
            host.layout().insertWidget(0, self.steps_label)
        else:
            self.thread.hold_choices(self.suggest_row)
            self.thread.hold_steps(self.steps_label)
        yield True
        if dialog:
            host.layout().insertWidget(0, self.shot_label)
            said = [text for who, text in self.transcript if who == 'bunny']
            self._dialog_line(marked_html(said[-1], self._colors, keep_words=True) if said else '')
            self.box.set_count(0, 0)
            self.box.set_more(False)
        else:
            self.shot_label.hide()
            self.relayout()
            self._refill_side()
            if getattr(self, '_huazi', None):
                from . import bunny_huazi
                bunny_huazi.restore_cards(self)
        # Moving to the other view reparents these, and Qt hides a reparented widget: show them again.
        self.steps_label.setVisible(bool(self.steps))
        for button in (self.undo_button, self.do_button, self.go_button):
            button.setVisible(bool((self._show_undo and self._last_undo) if button is self.undo_button else
                                   (self._do or self._show_pending and self._pending_edits) if button is self.do_button
                                   else self._offer_key))
        yield True
        self.refresh_suggestions()
        self.relayout()

    def _dialog_line(self, rich_text: str, *, reserve=False):
        from .tour_mascot import balanced_width
        from . import ui_zoom
        label = self.box.label
        label.ensurePolished()
        width = self.box.text_width(ui_zoom.px(self.DIALOG_WIDTH))
        # Reserve just the first line's measurement for the following display.
        # A font, zoom or content change must still reflow the label.
        key = rich_text, label.font(), width
        prior = self.__dict__.pop('_reserved_dialog_width', None)
        if prior is not None and prior[0] == key:
            measured = prior[1]
        else:
            measured = balanced_width(*key) if rich_text else width
        if reserve:
            self._reserved_dialog_width = key, measured
        label.setFixedWidth(measured)
        label.setText(rich_text)

    @staticmethod
    def _user_html(text: str) -> str:
        import html
        return html.escape(text).replace('\n', '<br>')      # a pasted log keeps its lines

    def _copy_full_reply(self):
        from PySide6.QtWidgets import QApplication
        from .bunny_draw_data import picture_words
        self.reveal_all()
        pieces = []
        for who, text in reversed(self.transcript):
            if who == 'user':
                break
            if who == 'draw':
                continue
            pieces.append(picture_words(text) if who == 'card' else text)
        QApplication.clipboard().setText('\n'.join(reversed(pieces)))

    def _toggle_chat_size(self):
        self._chat_maximized = self.mode != 'dialog' and not self._chat_maximized
        if self.mode == 'dialog':
            self.toggle_mode()
        self.relayout()

    def _stop_question(self):
        from .bunny_progress import status
        self._cancel_reply()
        status(self,'好，停下了。')

    def _cancel_reply(self):
        self._generation += 1
        if self._worker is not None:
            from shiboken6 import isValid
            if isValid(self._worker):
                self._worker.requestInterruption()
        task = getattr(self, '_following_subtitle_task', None)
        if task is not None and task.ended is None and callable(task.cancel_action):
            task.cancel_action()
        self._following_subtitle_task = None
        if getattr(self, '_sub', None) is not None or getattr(self, '_sub_queue', None):
            # 2026-11-22: cancelling stops the running subtask and the ones waiting; the question ends here.
            done = getattr(self, '_sub', None)
            self.action_log.append(f'- run_subtask(goal={done.goal if done else "…"})：已取消（小兔纸按了取消）')
        self._sub, self._sub_queue, self._sub_parent, self._sub_status = None, [], None, ''
        self._set_busy(False)
        self._clear_thinking()

    # ------------------------------------------------------------ geometry
    def relayout(self):
        """Lay the card out. Asked for again from inside (the input finds its height once it has its
        width), it runs once more when the pass under way is done instead of inside it."""
        if self._laying_out:
            self._layout_again = True
            return
        self._laying_out = True
        try:
            for _ in range(3):
                self._layout_again = False
                self._relayout()
                if not self._layout_again:
                    break
        finally:
            self._laying_out = False

    def _relayout(self):
        from . import ui_zoom
        if self.mode == 'thread':
            self._relayout_side()
            return
        bunny = self.mascot.docked_size() if self.mascot is not None else QSize(0, 0)   # not her roomy box
        pad = self.mascot.pad_x if self.mascot is not None else 0
        available_width = max(160, self.window_.width() - max(0, bunny.width() - pad) - ui_zoom.px(12))
        width = min(ui_zoom.px(self.DIALOG_WIDTH), available_width)
        box_h = max(ui_zoom.px(112), self._box_height(), self._reserve_h)
        # 2026-12-08 (user: a long question kept re-wrapping and the box kept moving). ``adjustSize``
        # stood here since the input was one line: it made the bar, and the input in it, as narrow as
        # their size hint before the real width was set below. The text wrapped at that width, the
        # input changed height and asked for this layout again, and the two did not always settle.
        # The bar takes its real width first; the input then knows its lines and the bar its height.
        if self.bar.width() != width - self.box.TAIL_W:
            self.bar.resize(width - self.box.TAIL_W, self.bar.height())
        bar_h = self.bar.sizeHint().height()
        gap = ui_zoom.px(10)
        content_h = box_h + gap + bar_h
        total = QSize(width + max(0, bunny.width() - pad), max(content_h, bunny.height()))
        left = max(0, bunny.width() - pad) if self.flipped else 0
        tail = self.box.TAIL_W
        self.box.setGeometry(left, total.height() - content_h, width, box_h)
        self.bar.setGeometry(left + (tail if self.flipped else 0), total.height() - bar_h, width - tail, bar_h)
        self.mascot_slot = QPoint(0 if self.flipped else total.width() - bunny.width(), total.height() - bunny.height())
        if self.mascot is not None and self.mascot_docked:
            self.mascot.move(self.mascot_slot)
            self.mascot.raise_()
        # 2026-11-19 (user: she twitched as the box grew): the new size and the place that keeps its
        # bottom (and 兔白) where it was go in one step. Resized first, the card grew downward from its
        # old top and 兔白 dropped for a frame before it was moved back up.
        self.place(size=total)

    def _box_height(self) -> int:
        """What the dialog box's contents need at its width now."""
        from . import ui_zoom
        width = ui_zoom.px(self.DIALOG_WIDTH)
        layout = self.box.layout()
        layout.activate()
        return layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else layout.totalSizeHint().height()

    def _home_rect(self, size: QSize | None = None) -> QRect:
        """Where the card goes in window coordinates: its corner place, moved by the user's drag."""
        window = self.window_
        size = QSize(size) if size is not None else self.size()
        if self.mode == 'thread':
            return self._side_home(size)
        corner = self._corner(size)
        x = corner.x() + self._offset.x()
        y = corner.y() + self._offset.y()
        x = max(0, min(x, window.width() - size.width()))
        y = max(0, min(y, window.height() - size.height()))
        return QRect(QPoint(x, y), size)

    def place(self, *, raise_carrier=True, size: QSize | None = None):
        rect = self._home_rect(size)
        if self.floating:
            from . import floating_anchor
            floating_anchor.place(self, self.window_, rect.topLeft(), size=rect.size())   # physical pixels (2026-11-19)
        else:
            if self.geometry() != rect:
                self.setGeometry(rect)
            self.raise_()
        if (raise_carrier or not self.floating) and self.puck is not None and not self.puck.docked:
            self.puck.carrier.raise_()                     # out on her own, she stays in front of the card

    def _follow_window(self):
        """The card (and 兔白 out on her own) after the window moved or the card was dragged."""
        if self._owner_suspended:
            return
        if self.mode == 'thread' and not self.collapsed:
            self.relayout()                            # as tall as the window
        else:
            self.place()
        window_moved, self._window_moved = self._window_moved, False
        if window_moved and self.puck is not None and not self.puck.docked:
            self.puck._place(self.puck._clamp(self.puck.pos))

    def follow_bunny(self, at):
        """While 兔白 is carried, her card follows. ``at`` is where her
        place beside the card should be (window coordinates); the card stays inside the window,
        and its new spot is kept as the user's own (like dragging the card itself)."""
        if self.mode == 'thread':
            return                                     # the column stays at the side of the window
        # Near the left edge there is no room for the box on her left: she stands left of it instead.
        unflipped_x = self.width() - (self.mascot.docked_size().width() if self.mascot is not None else 0)
        # (Round 2: as soon as the box would be stopped by the edge, so it never falls behind her.)
        if not self.flipped and at.x() < unflipped_x and at.x() + self.width() <= self.window_.width():
            self.set_flipped(True)
        elif self.flipped and (at.x() >= unflipped_x + 60 or at.x() + self.width() > self.window_.width() + 24):
            self.set_flipped(False)
        slot = QPoint(round(at.x()), round(at.y())) - self.mascot_slot
        self._offset = slot - self._corner()
        self._offset = self._home_rect().topLeft() - self._corner()
        self.place(raise_carrier=False)

    def set_flipped(self, flipped: bool):
        if bool(flipped) == self.flipped:
            return
        self.flipped = bool(flipped)
        self.box.set_flipped(self.flipped)
        self.relayout()

    # ------------------------------------------------------------ folded away while she is played with
    def collapse(self, reason: str = 'carry'):
        """2026-11-26 (user): picked up, her card folds away by default so the user can play with her
        and throw her about; a click on her (or the bubble over her head, when it shows) brings it back.
        The chat itself stays open: what she says meanwhile waits in the card.

        Later the same day (user): the card's own fold button (or Esc) folds it too, and the software
        opens folded ('start'); she stays where she is, out on the page, instead of leaving with it."""
        if self.collapsed or self.puck is None:
            return
        puck, in_nest = self.puck, self.puck.docked
        if in_nest:
            from . import bunny_events
            self._resident_suppressed = not bunny_events.auto_visible(self.window_)
            if self._resident_suppressed:
                from .bunny_visibility_motion import depart
                depart(self.window_, self.mascot)
            try:
                puck.undock()
            finally:
                self._resident_suppressed = False
            puck.mode = 'rest'
            puck.carrier.rest()
        column = self.mode == 'thread'
        self._head_up = False
        self.collapsed = True
        self.fold_reason = reason
        self._press = None
        self.spotlight.hide()
        self.hide()
        puck.show_bubble(reason == 'carry')
        if self.mascot is not None:
            self.mascot.setToolTip(str(tr('点一下打开对话框；也可以拖着她、摸摸头，或看她自己玩')))
        if self.errands is not None and reason != 'carry':
            self.errands.postpone(random_first_errand())
        if column and reason != 'start':
            self.flipped = self._chat_maximized = False
            self.thread.past.hide()
            if in_nest:
                self._resize_bunny(self.nest.page_height())
                puck.glide_to(self.rest_point())   # from behind the page back to her own corner
        self._sync_owner_visibility()

    def expand(self, dock: bool = True):
        """The card back, beside her where she is now; she floats onto it once she is not flying.
        The column takes its side of the window instead and leaves her out on the page (bunny_nest)."""
        if not self.collapsed:
            return
        if self._initial_mode_steps is not None:
            self._expand_after_layout = dock
            return
        self.collapsed = False
        self._sync_owner_visibility()
        self.fold_reason = ''
        if self.errands is not None:
            self.errands.interrupt()
        if self.mascot is not None:
            self.mascot.setToolTip('')
        puck = self.puck
        if puck is not None:
            puck.show_bubble(False)
        if puck is not None and not puck.docked:
            self.follow_bunny(puck.pos)         # the card's bunny place where she is (kept as the user's spot)
        self._head_up = self.mode == 'thread'
        self.relayout()
        self.show()
        if self.floating:
            self.place()
        self.raise_()
        if self.floating:
            self.activateWindow()
        self.input.setFocus()
        if not self._greeted:
            self._greet()                      # opened folded: her hello now that the card shows
        if puck is not None and not puck.docked:
            puck.carrier.raise_()
            if dock and puck.mode in ('rest', 'docked', 'glide'):       # (opened again while she still floats to her corner)
                puck.go_home()
        self.nest.opened()

    def start_folded(self) -> bool:
        from ..design.gui_slices import finish
        return finish(self._folded_start_steps())

    def _resident_start_steps(self):
        yield from self._build_steps()
        self._start_chat_events()
        yield
        return (yield from self._folded_start_steps())

    def _folded_start_steps(self):
        """2026-11-26 (user): the software opens with only the big 兔白 — no dialog box until she is
        clicked. She appears where she would stand beside the card, waves, and the card stays folded."""
        if self.puck is None or self.mascot is None:
            return False
        QTimer.singleShot(0, self, self.voice.warm_up)
        self.relayout()                        # the card's size and place, so hers beside it is known
        yield
        # 2026-11-27 (user: she popped in two or three seconds after the window): she fades in
        # rising a little into place, then waves; calm, no hop (motion_tokens, 「A 沉穩」).
        from .bunny_visibility_motion import arrive
        mascot = self.mascot
        mascot._resident_requested_at = getattr(self, '_resident_requested_at', None)
        still = self._resident_still
        start = None
        from shiboken6 import isValid
        if still is not None and isValid(still) and still.isVisible():
            from PySide6.QtCore import QPointF
            start = QPointF(self.window_.mapFromGlobal(still.mapToGlobal(QPoint())))
        if still is not None:
            mascot._on_resident_frame = self._remove_resident_still
        arrive(self.window_, mascot, greet=True, still=still if start is not None else None)
        if start is None and self.mode == 'thread':
            start = self.rest_point()
        yield from self.puck.undock_steps(start)
        self.puck.mode = 'rest'
        self.puck.carrier.rest()
        self.collapse('start')
        self.puck.carrier.raise_()
        return True

    def _remove_resident_still(self):
        picture, self._resident_still = self._resident_still, None
        if picture is not None:
            from shiboken6 import isValid
            if isValid(picture):
                picture.hide()
                picture.deleteLater()

    def open_now(self) -> bool:
        """Open, whether the card shows or is folded away while she is played with."""
        return self.isVisible() or self.collapsed

    def _keep_bunny_on_top(self):
        if self.puck is not None and not self.puck.docked:
            self.puck.carrier.raise_()

    def event(self, event):  # noqa: N802 - Qt override
        handled = super().event(event)
        if event.type() == QEvent.Type.WindowActivate:
            self._keep_bunny_on_top()       # a click on the card must not bury her under it
        elif event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and hasattr(self, '_dressed'):
            QTimer.singleShot(0, self, self._redress_side)
        return handled

    def _corner(self, size: QSize | None = None) -> QPoint:
        """The lower right corner; on the home page just above 「开始生成字幕」, which lives down there."""
        from . import ui_zoom
        window = self.window_
        size = QSize(size) if size is not None else self.size()
        margin = ui_zoom.px(self.MARGIN)
        bottom = window.height() - margin
        start = _visible(getattr(window, 'start_button', None))
        if start is not None and start.window() is window:
            top = start.mapTo(window, QPoint(0, 0)).y()
            if size.height() + margin <= top < window.height():
                bottom = min(bottom, top - margin)
        return QPoint(window.width() - size.width() - margin, bottom - size.height())

    # ------------------------------------------------------------ events
    def _sync_owner_visibility(self):
        """The chat and its separate native carrier follow the main window."""
        owner = self.window_
        from . import bunny_events
        suspended = (not owner.isVisible() or owner.isMinimized()
                     or (self.collapsed and not bunny_events.auto_visible(owner)))
        from . import bunny_visibility_motion as motion
        if not owner.isVisible() or owner.isMinimized() or not motion.enabled():
            motion.cancel(owner)
            if self.mascot is not None:
                self.mascot.cancel_entrance()
        if suspended == self._owner_suspended:
            return
        self._owner_suspended = suspended
        if self.errands is not None:
            self.errands._sync_activity()
        if suspended:
            self._card_visible_before_suspend = not self.isHidden()
            if self.errands is not None:
                self.errands.interrupt()
            if self.puck is not None:
                motion.depart(owner, self.mascot)
                self.puck.suspend()
            self.spotlight.hide()
            self.hide()
            return
        if self._card_visible_before_suspend and not self.collapsed:
            self.place()
            self.show()
        if self.puck is not None:
            motion.arrive(owner, self.mascot)
            self.puck.resume()

    def _mascot_input(self):
        # A resting mascot gets alternate beats. Mouse tracking changes gaze and
        # touch state even before a sticker, a hop or a drag starts.
        now = time.perf_counter()
        if now < self.__dict__.get('_mascot_input_next', 0) or self._owner_suspended:
            return
        window = self.window_
        pages = getattr(window, 'pages', None)
        home = getattr(window, 'settings_scroll', None)
        if home is None or pages is None or pages.currentWidget() is not home:
            return
        self._mascot_input_next = now + .08
        # A rub can return to the same point between two idle cursor samples.
        # Use Home's existing activity gate, without delaying explicit navigation.
        window._interaction_busy_until = max(window.__dict__.get('_interaction_busy_until', 0), now + .25)
        if not self.mascot.reduced_motion and not self.mascot.held_still:
            self.mascot.keep_lively(.25)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if watched is getattr(self, 'input', None):       # the input exists before the bunny does
            if self._input_event(kind, event):
                return True
            return super().eventFilter(watched, event)
        if watched is self.window_:
            if kind in (QEvent.Type.Move, QEvent.Type.Resize):
                if kind == QEvent.Type.Move and self.mascot is not None:
                    moved = self.window_.pos() - self._window_at
                    self.mascot.nudge(moved.x())
                self._window_at = self.window_.pos()
                self._window_moved = True
                self._follower.request()           # 2026-11-19: not a native move per event
                if kind == QEvent.Type.Resize and self.errands is not None:
                    self.errands.interrupt()       # the parts she was busy with moved
            elif kind in (QEvent.Type.WindowStateChange, QEvent.Type.Show, QEvent.Type.Hide):
                QTimer.singleShot(0, self, self._sync_owner_visibility)
            elif kind == QEvent.Type.WindowActivate:
                self._keep_bunny_on_top()
            elif kind == QEvent.Type.Close:
                self.close_chat()
        elif watched is getattr(self, 'mascot', None) and self.puck is not None and kind in (
                QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseButtonDblClick):
            self._mascot_input()
            if self.puck.mouse(event):
                return True
            if kind == QEvent.Type.MouseMove and self.touch is not None:
                self.touch.hover(event)
        elif watched is getattr(self, 'mascot', None) and kind == QEvent.Type.Leave and self.touch is not None:
            self.touch.leave()
        elif watched is getattr(self, 'mascot', None) and kind == QEvent.Type.MouseButtonRelease:
            self.poke()
        return super().eventFilter(watched, event)

    def _input_event(self, kind, event) -> bool:
        """2026-11-17 (user): paste (Ctrl+V) or drop pictures and text files into the chat; they wait as
        attachments and go to her together with the next question. Long pasted text: ChatInput."""
        from PySide6.QtGui import QKeySequence
        from .bunny_vision import image_from_mime
        if kind == QEvent.Type.KeyPress and event.matches(QKeySequence.StandardKey.Paste):
            from PySide6.QtWidgets import QApplication
            image = image_from_mime(QApplication.clipboard().mimeData())
            if image is not None:
                self.attach_picture(image)
                return True
        elif kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove) and _droppable(event.mimeData()):
            event.acceptProposedAction()
            return True
        elif kind == QEvent.Type.Drop and _droppable(event.mimeData()):
            event.acceptProposedAction()
            self.attach_mime(event.mimeData())
            return True
        return False

    # ------------------------------------------------------------ attachments from the user (2026-11-17)
    def attach_mime(self, mime) -> int:
        """Every picture and text file of a drop (or paste); returns how many were added."""
        from . import bunny_attachments
        from .bunny_vision import IMAGE_SUFFIXES, image_from_mime
        added = 0
        paths = [url.toLocalFile() for url in mime.urls()] if mime is not None and mime.hasUrls() else []
        paths = [path for path in paths if path]
        if paths:
            from PySide6.QtGui import QImage
            for path in paths:
                if path.casefold().endswith(IMAGE_SUFFIXES):
                    image = QImage(path)
                    added += bool(not image.isNull() and self.attach_picture(image))
                elif bunny_attachments.is_text_file(path) or path.casefold().endswith('.2byteproj'):
                    from ..recognition.report_stream import INLINE_BYTES
                    from . import bunny_files
                    # 2026-12-01: a dropped file is remembered with its path, so she can check it and
                    # write a repaired copy beside it (check_json / repair_json) without a folder in 「兔白权限」.
                    bunny_files.hand(path)
                    try:
                        large_json = path.casefold().endswith('.json') and Path(path).stat().st_size > INLINE_BYTES
                    except OSError:
                        continue
                    if large_json:
                        added += self._start_report_attachment(path)
                        continue
                    analysed = self._recognition_json(path)
                    if analysed:
                        added += bool(self.attach_text(analysed, '识别记录分析.txt'))
                        continue
                    checked = self._json_attachment(path)
                    if checked:
                        added += bool(self.attach_text(checked, Path(path).name + ' · 检查.txt'))
                        continue
                    try:
                        text = bunny_attachments.read_text_file(path)
                    except OSError:
                        continue
                    added += bool(self.attach_text(text, Path(path).name))
            return added
        image = image_from_mime(mime)
        if image is not None:
            return int(self.attach_picture(image))
        if mime is not None and mime.hasText():
            return int(self.attach_text(mime.text()))
        return 0

    def _start_report_attachment(self, path):
        if self.busy or self.stand_in is not None or self._report_attachment is not None:
            return 0
        self._sync_chat_context()
        cancel = threading.Event()
        self._report_attachment = cancel
        signal, ready = self._report_attachment_loaded, self.ready
        self.say(bunny_persona.BunnyReply(lines=['正在读取识别记录…'], mood='thinking'))

        def work():
            from . import bunny_attachments, bunny_report
            from ..recognition.report_stream import WrongReportSchema
            text = ""
            error = ""
            name = '识别记录分析.txt'
            try:
                payload = bunny_report.load(path, cancel=cancel)
                if not bunny_report.looks_like_task(payload):
                    raise WrongReportSchema("不是识别任务报告")
                text = bunny_report.summarize(payload, ai_ready=ready)
            except WrongReportSchema:
                text = json_attachment_text(path)       # 2026-12-01: a subtitle / project JSON, checked
                name = Path(path).name + ' · 检查.txt'
                if not text:
                    try:
                        text = bunny_attachments.read_text_file(path)
                        name = Path(path).name
                    except OSError as exc:
                        error = str(exc)
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                # 2026-12-01: a broken JSON is not 「无法读取识别记录」: the program says what is wrong.
                text = json_attachment_text(path)
                name = Path(path).name + ' · 检查.txt'
                if not text:
                    error = str(exc)
            if not cancel.is_set():
                try:
                    signal.emit(cancel, name, text, error)
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="bunny-report-reader").start()
        return 1

    def _finish_report_attachment(self, cancel, name, text, error):
        self._sync_chat_context()
        if cancel is not self._report_attachment or cancel.is_set():
            return
        self._report_attachment = None
        if text:
            self.attach_text(text, name)
        else:
            self.say(bunny_persona.BunnyReply(lines=[f'无法读取识别记录：{error}'], mood='concerned'))

    def _json_attachment(self, path) -> str:
        """A dropped JSON that is not a recognition record: the program's check, with its path (2026-12-01).
        '' for files that are not JSON, or a plain valid JSON with nothing to say (then it goes as text)."""
        return json_attachment_text(path, only_problems=True)

    def _recognition_json(self, path) -> str:
        """A dropped recognition JSON (2026-11-18): the whole file is read and analysed here, step by step;
        what goes to her is the analysis (a raw journal is megabytes and would be cut). '' for any other file."""
        if not str(path).casefold().endswith('.json'):
            return ''
        from . import bunny_report
        try:
            payload = bunny_report.load(path)
        except (OSError, ValueError):
            return ''
        if not bunny_report.looks_like_task(payload):
            return ''
        found = bunny_report.summarize(payload, ai_ready=self.ready)
        return ('（这是小兔纸拖进来的识别原始 JSON，程序已经读完整个文件并按步骤分析好了，下面是分析结果；'
                '照它回答，不用再叫他找文件）\n' + found)

    def _offer_ocr(self):
        from .bunny_vision import OCR_HINT
        self.say(bunny_persona.BunnyReply(lines=OCR_HINT.split('。')[:2], mood='idle', offer_open='video_ocr'))

    def attach_picture(self, image, *, capture=None) -> bool:
        """A pasted or dropped picture waits as an attachment and goes with the next question.

        Only when her AI can see images; otherwise she says which models can, and nothing is kept.
        The picture is sent once, to the AI the user set up, and never written to disk."""
        from . import bunny_attachments, bunny_vision
        if self.busy or self.stand_in is not None:
            return False
        self._sync_chat_context()
        able, advice = bunny_vision.support(self.settings) if self.ready else (False, '')
        if not able:
            if advice:
                self._offer_ocr()
                return False
            lines = ['先在「AI 设置」设好文字 AI，兔白才看得了图～']
            self.say(bunny_persona.BunnyReply(lines=lines, mood='sorry',
                                              offer_open='text_ai' if 'text_ai' in self.keys else ''))
            return False
        images = [item for item in self._attachments if item.kind == 'image']
        if len(images) >= bunny_attachments.MAX_IMAGES:
            self.say(bunny_persona.BunnyReply(lines=[f'一次最多 {bunny_attachments.MAX_IMAGES} 张图哦，先发这些吧～'], mood='shy'))
            return False
        try:
            capture = capture or bunny_vision.pasted(image)
        except (ValueError, AttributeError):
            return False
        number = 1 + max([0, *[int(item.name.removeprefix('图') or 0) for item in images if item.name[1:].isdigit()]])
        self._attachments.append(bunny_attachments.Attachment('image', f'图{number}', capture=capture))
        self._refresh_attachments()
        return True

    def attach_text(self, text: str, name: str = '') -> bool:
        """A long paste or a dropped text file as an attachment (.json when it is JSON, else .txt)."""
        from . import bunny_attachments
        if self.busy or self.stand_in is not None or not str(text or '').strip():
            return False
        self._sync_chat_context()
        files = [item for item in self._attachments if item.kind == 'text']
        if len(files) >= bunny_attachments.MAX_FILES:
            self.say(bunny_persona.BunnyReply(lines=[f'一次最多 {bunny_attachments.MAX_FILES} 个文件哦～'], mood='shy'))
            return False
        item = bunny_attachments.text_attachment(text, name, taken=[other.name for other in files])
        self._attachments.append(item)
        self._refresh_attachments()
        if item.cut:
            self.say(bunny_persona.BunnyReply(lines=[f'「{item.name}」太长了，兔白只收前 {bunny_attachments.TEXT_LIMIT} 个字～'],
                                              mood='shy'))
        return True

    def remove_attachment(self, item) -> None:
        if item in self._attachments:
            self._attachments.remove(item)
            self._refresh_attachments()

    def _refresh_attachments(self):
        """The chips above the input, one per attachment (a click takes it away)."""
        from PySide6.QtGui import QIcon, QPixmap
        from PySide6.QtWidgets import QSizePolicy
        from . import ui_zoom
        layout = self.attach_row.layout()
        while layout.count():
            entry = layout.takeAt(0)
            if entry.widget() is not None:
                entry.widget().hide()
                entry.widget().deleteLater()
        for index, item in enumerate(self._attachments):
            label = item.label if item.kind == 'text' else item.name
            chip = QPushButton()
            chip.setObjectName('bunnyAttach')
            # Two equal grid columns own the width. The language pass must not
            # pin Cocoa's wider text hint and push this chip over its neighbour.
            chip.setProperty('flexibleWidth', True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.setStyleSheet(self.sheet)
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            chip.setMinimumWidth(0)
            chip.setText(chip.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, ui_zoom.px(130)))
            chip.setToolTip(label + '\n' + str(tr('点一下拿掉；随下一句话发给你设置的 AI。文字摘要可随聊天保存在本机，图片不保存。')))
            if item.kind == 'image' and item.capture is not None and item.capture.thumbnail is not None:
                chip.setIcon(QIcon(QPixmap.fromImage(item.capture.thumbnail)))
                chip.setIconSize(QSize(22, 22))
            else:
                from ..design.themed_icons import themed_icon
                chip.setIcon(themed_icon('fa5s.file-alt' if not item.name.endswith('.json') else 'fa5s.file-code', 'muted'))
            chip.clicked.connect(lambda _checked=False, which=item: self.remove_attachment(which))
            layout.addWidget(chip, index // 2, index % 2)
            chip.show()
        self.attach_row.setVisible(bool(self._attachments))
        self._hint_input()
        self.input.setFocus()
        if getattr(self, 'mascot', 0) != 0:
            self.relayout()

    def _drop_attached(self):
        if self._report_attachment is not None:
            self._report_attachment.set()
            self._report_attachment = None
        self._attachments = []
        if hasattr(self, 'attach_row'):
            self._refresh_attachments()

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            if self.puck is not None:
                self.collapse('user')          # 2026-11-26 (user): folded away, 兔白 stays
            else:
                self.close_chat()
            return
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.input.hasFocus():
            self.advance()
            return
        super().keyPressEvent(event)

    def _grab_area(self, point: QPoint) -> bool:
        areas = (self.box, self.bar) if self.mode == 'dialog' else ()        # the column is not carried about
        return any(widget.isVisible() and widget.geometry().contains(point) for widget in areas)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._grab_area(event.position().toPoint()):
            from . import floating_anchor
            pointer = floating_anchor.Pointer(self.window_, self, event)
            self._press = (pointer.at(event), QPoint(self._offset), event.position().toPoint(), pointer)
            self._dragging = False
            event.accept()
            return
        if self.mode == 'thread' and self.thread.frame.contains(event.position().toPoint()):
            event.accept()                            # the frame is solid: nothing behind it is pressed
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        if self._press is not None:
            start, offset, _at, pointer = self._press
            moved = (pointer.at(event) - start).toPoint()
            if self._dragging or moved.manhattanLength() > self.DRAG_SLOP:
                self._dragging = True
                self._offset = offset + moved
                self._follower.request()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if self._press is not None:
            _start, _offset, at, _pointer = self._press
            self._press = None
            if self._dragging:
                self._follower.flush()
                self._offset = self._home_rect().topLeft() - self._corner()    # keep what clamping allowed
            elif self.mode == 'dialog' and self.box.geometry().contains(at):
                self.advance()                                                # a click on the box: go on
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # ------------------------------------------------------------ talking
    def open(self):
        self._head_up = True
        self.relayout()
        self.show()
        if self.floating:
            self.place()                # again now that the native window exists: in physical pixels
        self.raise_()
        if self.floating:
            self.activateWindow()
        self.input.setFocus()
        self.nest.opened()
        self._greet()

    def _greet(self):
        """Her hello (and this project's saved chat), once, when the card is first shown."""
        self._greeted = True
        restored = self._restore_chat(self._project_key())
        self.say(self._greeting(restored), persist=not restored)
        if self._first_notice:
            # The disclosure must be readable before Send. Do not hide it behind a later greeting.
            self.typer.finish() if self._click_lines else self.reveal_all()

    def _greeting(self, restored: bool = False) -> bunny_persona.BunnyReply:
        from .onboarding import load_state, save_state
        self._first_notice = False
        if not self.ready:
            return bunny_persona.BunnyReply(
                lines=['嗨～小兔纸，我是兔白。', '还没设置文字 AI，兔白现在只能帮你 ==找功能在哪里==。'],
                offer_open='text_ai' if 'text_ai' in self.keys else '', mood='happy')
        state = load_state()
        from . import bunny_bond
        lines = list(bunny_bond.greeting())          # 2026-11-28: always varied by style & bond; never spam "上次聊的"
        if self.mode == 'thread' and not restored and self._open_project() is not None:
            lines = lines[:1] + self._hello_lines()  # 2026-12-21: what the open project holds, and where to begin
        act = 'hello'
        night = self._late_night()
        if night and state.get(LATE_NIGHT_KEY) != night:
            lines[1] = '这么晚了还在忙呀……__哈啊__，记得早点休息哦。'
            act = 'sleepy'
            state = dict(state, **{LATE_NIGHT_KEY: night})
            save_state(state)
        if not state.get(NOTICE_KEY):
            self._first_notice = True
            lines.insert(len(lines) if self.mode == 'thread' else 0, f'{NOTICE_START}或识别摘要会发给你设置的 **{self.service}**，会用掉 ==一点点额度==。'
                         '查问题时也可读取并发送一小段字幕原文、译文和诊断。'
                         '长期习惯、知识库和配方会存到本机，并随聊天发给文字 AI。各工程聊天默认保存在本机，最近几轮会随新问题发送；可在兔白权限里清空或关闭。'
                         '可在「设置 → 兔白权限」分别关闭字幕与诊断读取；关闭后，新问题不带之前的聊天记录。'
                         '电脑配置与识别摘要不带个人路径或密钥。')
            save_state(dict(state, **{NOTICE_KEY: True}))
        return bunny_persona.BunnyReply(lines=lines, mood='happy', act=act)

    @staticmethod
    def _late_night() -> str:
        """Today's date between midnight and 5 am (C10: she yawns once such a night), else ''."""
        from datetime import datetime
        now = datetime.now()
        return now.strftime('%Y-%m-%d') if now.hour < 5 else ''

    def say(self, reply: bunny_persona.BunnyReply, *, persist: bool = True):
        """Queue her lines: the dialog box shows one at a time (▼, a click goes on); the thread adds them as bubbles."""
        self.reveal_all()
        self._persist_current = persist
        self._sketch_after = (reply.card, reply.draw, self.__dict__.pop('_fragment_next', ''))
        if self.mode == 'dialog' and (any(self._sketch_after) or sum(map(len, reply.lines)) > 1000
                                      or any(len(line) > 400 or '\n' in line for line in reply.lines)):
            self.set_mode('thread', persist=False)
        self._clear_thinking()
        if reply.suggest:                # 2026-11-17 (user): her own two next steps for what is going on now
            self._ai_suggest = tuple(reply.suggest)
        self._offer_after = reply.offer_open
        self._do_after = tuple(reply.do or ())
        self._set_do(())
        self._set_offer('')
        self._click_lines = click_lines()
        self._drop_detail()
        self._said_now = list(self.__dict__.pop('_keep_prefix',()))
        if self.mode == 'thread':
            self.thread.acts.hide()
            if self.thread.starting():
                self.thread.clear()                  # a new hello takes the old one's place
            self.thread.new_answer('more' if self._said_now else 'answer' if self._asked else 'hello' if self.thread.starting() else '')
        self._detail_after = tuple(reply.detail or ())
        self._pending = [line for line in reply.lines if line]
        self._line_total = len(self._pending)
        self._answering = self._asked
        from .tour_mascot import plain
        self._reply_chars = sum(len(plain(text)) for text in (*self._pending, *self._detail_after))
        if reply.steps is not None:
            self.set_steps(reply.steps, reply.step_now)
        self.suggest_row.hide()
        self._reserve_h = self._reply_box_height(self._pending) if self.mode == 'dialog' else 0
        self._lines_over = False
        if self._writes_memo() and self._detail_after and self._pending:
            rows, self._detail_after = tuple(self._detail_after), ()
            card = self._new_card(rows)
            card.hide()
            self._memo_waiting = (card, rows)
            # The box takes the memo's height now too, so it does not grow again when the memo comes.
            self._reserve_h = max(self._reserve_h, self._reserve_h + card.height() + self.box.layout().spacing())
        from .tour_mascot import VOICE_MOODS
        self._voice_mood = reply.mood if reply.mood in VOICE_MOODS else ''
        self.typer.pace = VOICE_MOODS[self._voice_mood][1]   # long syllables, slower words: they stay together
        if self.mascot is not None:
            self.mascot.set_mood(MOOD_FACE.get(reply.mood, 'idle'))
            self.mascot.expression = dict(MOOD_EXPRESSION.get(reply.mood, {}))
            self._stop_waiting_moves()
            act = reply.act or MOOD_ACT.get(reply.mood, '')
            if not (act and self.mascot.act(act)) and reply.mood in HOPS:
                self.mascot.hop()
        self._awake()
        missed = self._apply_point(reply)
        if missed:
            self._pending=[line for line in self._pending if not re.search(r'框住|框出|指好|指给你|圈出|看这里',line)]
            self._pending.append(missed)
            self._line_total += 1
        if self.collapsed and self.puck is not None:
            self.puck.note_bubble(self._pending + list(self._detail_after), self._answering)
        try:
            self._next_line()
        finally:
            self.__dict__.pop('_reserved_dialog_width', None)

    # ------------------------------------------------------------ pointing at any control (2026-11-22)
    def spotlight_for(self, widget):
        """The outline for ``widget``'s window: the main window's own, or one made for a dialog."""
        top = widget.window()
        if top is self.window_:
            return self.spotlight
        from shiboken6 import isValid
        spots = self.__dict__.setdefault('_spots', {})
        spot = spots.get(id(top))
        if spot is None or not isValid(spot) or spot.window_ is not top:
            spot = Spotlight(top)
            spots[id(top)] = spot
        return spot

    def point_target(self, target) -> bool:
        """Outline a bunny_pointing.Target, then check the outline really sits on it (else take it back)."""
        from . import bunny_pointing
        spot = self.spotlight_for(target.widget)
        shown = spot.show_on(target.widget, bunny_pointing.sub_rect(target))
        ok, detail = bunny_pointing.covered(spot.global_target() if shown else None, target)
        if shown and not ok:
            spot.hide()
        self.last_point = {'label': target.label, 'kind': target.kind, 'where': target.where, 'ok': ok,
                           'detail': detail, 'widget': target.widget, 'index': target.index}
        if ok and target.widget.window() is self.window_:
            self._drift_to(target.widget)
        return ok

    def _point_missed(self, problems) -> str:
        self.last_point = {'label': '', 'ok': False, 'detail': '；'.join(problems)}
        why = (problems[0] if problems else '').split('。')[0]
        return f'（兔白没有指：{why[:60]}）' if why else '（兔白没找到要指的地方，就不乱指了）'

    def _apply_point(self, reply) -> str:
        """Draw the point that goes with this answer; a line saying why when it cannot be drawn ('' when fine).

        Three sources: a point_at tool call this turn (checked again now), a ``point_to`` naming a control
        by its words or snapshot ref, or a feature key. Nothing is outlined unless the check passes."""
        from . import bunny_pointing
        asked = bunny_pointing.take(self.window_)
        if asked is not None:
            target, problems, _notes = bunny_pointing.resolve_request(self.window_, asked)
            if target is not None:
                return '' if self.point_target(target) else self._point_missed([self.last_point['detail']])
            if asked.get('deadline', 0) > time.monotonic():
                self._wait_point(asked)              # the place she opened is still coming up
                return ''
            return self._point_missed(problems)
        text = getattr(reply, 'point_text', '')
        if text:
            if re.fullmatch(r'e\d+', text):
                try:
                    found = bunny_pointing.locate(self.window_, {'ref': text})
                    problems, _notes = bunny_pointing.verify(found.target)
                    target = None if problems else found.target
                except bunny_pointing.PointError as exc:
                    target, problems = None, [str(exc)]
            else:
                target, problems, _notes = bunny_pointing.resolve_text(self.window_, text)
            if target is not None:
                return '' if self.point_target(target) else self._point_missed([self.last_point['detail']])
            return self._point_missed(problems)
        if not reply.point_to:
            # When a user asks where a control is, the verified live widget
            # remains useful even if the model provides only directions.
            question=getattr(self.window_,'_bunny_question','')
            if self.busy or not getattr(self,'_answering',False) or not bunny_pointing.HINT_INTENT.search(question):
                return ''
            for name,_quoted in reversed(bunny_pointing.hint_names(question)):
                target,_,_=bunny_pointing.resolve_text(self.window_,name)
                if target and self.point_target(target):
                    break
            return ''
        entry = next((item for item in self.feature_entries if item.key == reply.point_to), None)
        if entry is not None:            # the place itself on screen by its own name (a settings section, a tab)
            name = entry.title.split('（')[0].strip()
            target, _problems, _notes = bunny_pointing.resolve_text(self.window_, name)
            if target is not None and bunny_pointing._norm(target.label) == bunny_pointing._norm(name):
                if self.point_target(target):
                    return ''
        widget = target_widget(self.window_, reply.point_to)
        if (widget is not None and bunny_pointing.matches_intent(self.window_,widget)
                and self.spotlight_for(widget).show_on(widget)):
            spot = self.spotlight_for(widget)
            ok, detail = bunny_pointing.covered(spot.global_target(), bunny_pointing.Target(widget, 'button', ''))
            self.last_point = {'label': reply.point_to, 'kind': 'feature', 'where': '', 'ok': ok, 'detail': detail,
                               'widget': widget, 'index': -1}
            if widget.window() is self.window_:
                self._drift_to(widget)
            return ''
        entry = next((item for item in self.feature_entries if item.key == reply.point_to), None)
        self.last_point = {'label': reply.point_to, 'ok': False, 'detail': '不在画面上'}
        if entry is None:
            return ''
        if not self._offer_after:
            self._offer_after = entry.key
        return '（那个位置现在不在画面上，兔白指不到；按「带我去」就过去～）'

    def _wait_point(self, asked: dict):
        """Point once the place she opened is up (a settings window), or say she could not."""
        from . import bunny_pointing
        generation = self._generation

        def again():
            if generation != self._generation:
                return
            target, problems, _notes = bunny_pointing.resolve_request(self.window_, asked)
            if target is not None:
                if not self.point_target(target):
                    self._late_line(self._point_missed([self.last_point['detail']]))
                return
            if time.monotonic() < asked.get('deadline', 0):
                QTimer.singleShot(150, self, again)
                return
            self._late_line(self._point_missed(problems))
        QTimer.singleShot(150, self, again)

    def _late_line(self, line: str):
        if self._pending or self.typer.running:
            self._pending.append(line)
            self._line_total += 1
        else:
            self.say(bunny_persona.BunnyReply(lines=[line], mood='sorry'))

    def _next_line(self):
        if not self._pending:
            return
        from ..design.ui_motion import reduced_motion
        from .tour_mascot import marked_html
        line = self._pending.pop(0)
        self.transcript.append(('bunny', line))
        if not getattr(self, '_persist_current', True):
            self.__dict__.setdefault('_transient_rows', set()).add(len(self.transcript) - 1)
        rich = marked_html(line, self._colors, keep_words=True)
        before = ''
        if self.mode == 'dialog':
            self.box.set_more(False)
            if self._click_lines:
                self._dialog_line(rich)
                self.box.set_count(self._line_total - len(self._pending), self._line_total)
            else:
                before = self._dialog_before(line)
                self.box.set_count(0, 0)
            label = self.box.label
            self.relayout()
        else:
            label, _row = (self.thread.add_note(rich) if line.startswith(NOTICE_START) else self.thread.add_bubble('bunny', rich))
        if reduced_motion():
            label.setText(before + rich)
            self._line_done()
        else:
            self.typer.prepare([(label, line)], self._colors, before=before)
            self.typer.start()

    def _dialog_before(self, line: str) -> str:
        """The box keeps this answer's earlier sentences above the one being typed (2026-11-18); returns
        their HTML. When they no longer fit ``DIALOG_LINES_HEIGHT`` the oldest leave (the thread keeps all)."""
        self._said_now, before = self._together(self._said_now, line)
        return before

    def _together(self, said: list, line: str) -> tuple[list, str]:
        """``said`` kept above ``line`` and their HTML, as ``_dialog_before`` shows them; the label is
        left holding all of it (the oldest leave while it is taller than ``DIALOG_LINES_HEIGHT``)."""
        from . import ui_zoom
        from .tour_mascot import marked_html
        label = self.box.label
        rich = marked_html(line, self._colors, keep_words=True)
        width = self.box.text_width(ui_zoom.px(self.DIALOG_WIDTH))
        # The compact dialog keeps recent sentences in view. The scrollable
        # thread, clipboard and transcript all retain the complete answer.
        kept = list(said[-3:])
        before = ''
        while kept:
            before = ''.join(f'<p style="margin:0 0 6px 0;">{marked_html(text, self._colors, keep_words=True)}</p>'
                             for text in kept)
            label.ensurePolished()
            label.setFixedWidth(width)
            label.setText(before + rich)
            if label.heightForWidth(width) <= ui_zoom.px(DIALOG_LINES_HEIGHT):
                break
            kept.pop(0)
            before = ''
        if not kept:
            self._dialog_line(rich)
        return kept + [line], before

    def _reply_box_height(self, lines) -> int:
        """The dialog box height a reply needs at its fullest (2026-11-19). Each of its sentences is
        laid in the box the way it will be shown and measured; the label shows the first sentence
        after (``_next_line`` types it there next)."""
        self.__dict__.pop('_reserved_dialog_width', None)
        if not lines:
            return 0
        from .tour_mascot import marked_html
        if len(lines) == 1:
            self._dialog_line(marked_html(lines[0], self._colors, keep_words=True), reserve=True)
            return self._box_height()
        tallest = 0
        said: list = []
        for line in lines:
            if self._click_lines:
                self._dialog_line(marked_html(line, self._colors, keep_words=True))
            else:
                said, _before = self._together(said, line)
            tallest = max(tallest, self._box_height())
        self._dialog_line(marked_html(lines[0], self._colors, keep_words=True), reserve=True)
        return tallest

    def _new_card(self, rows) -> 'DetailCard':
        from . import ui_zoom
        rows = [row for row in rows if row]
        if self.mode == 'dialog':
            card = MemoCard(rows, self._colors, self.box.text_width(ui_zoom.px(self.DIALOG_WIDTH)), self.sheet)
            card.accent = self.theme.accent
            return card
        return Detail(rows, self._colors)

    def _show_detail(self, rows):
        """The card of steps and causes, once she has said her sentences: at once, not voiced."""
        self.transcript.append(('detail', '\n'.join(rows)))
        card = self._new_card(rows)
        if self.mode == 'dialog':
            layout = self.box.layout()
            layout.insertWidget(layout.indexOf(self.box.label) + 1, card)
            self._detail_card = card
        else:
            self.thread.add_card(card)
        card.show()

    def _writes_memo(self) -> bool:
        """Draft D: in the dialog box whose sentences go on by themselves, notes are written as she speaks."""
        return self.mode == 'dialog' and not self._click_lines

    def _start_memo(self):
        """After her first sentence: the memo appears in the box and she starts writing its rows."""
        from .tour_mascot import marked_html  # noqa: F401 - (kept beside detail_html for readers)
        card, rows = self._memo_waiting
        self._memo_waiting = None
        self._memo_said = tuple(rows)       # (the transcript gets it after her sentences, as the thread shows it)
        layout = self.box.layout()
        layout.insertWidget(layout.indexOf(self.box.label) + 1, card)
        self._detail_card = card
        self._memo_rows = [row for row in rows if row]
        self._memo_done_rows = []
        card.label.setText('')
        card.show()
        self.relayout()
        self._write_memo_row()

    def _write_memo_row(self):
        card = self._detail_card
        if card is None or not self._memo_rows:
            return
        from ..design.ui_motion import reduced_motion
        before = detail_html(self._memo_done_rows, self._colors)
        row = self._memo_rows[0]
        if reduced_motion():
            card.label.setText(detail_html(self._memo_done_rows + [row], self._colors))
            self._memo_row_done()
            return
        self.memo_typer.prepare([(card.label, row)], self._colors, before=before)
        self.memo_typer.start()

    def _memo_row_done(self):
        if not self._memo_rows:
            return
        self._memo_done_rows.append(self._memo_rows.pop(0))
        card = self._detail_card
        if card is not None:
            card.label.setText(detail_html(self._memo_done_rows, self._colors))
            bar = card.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
        if self._memo_rows:
            QTimer.singleShot(MEMO_ROW_PAUSE_MS, self, self._write_memo_row)
        elif self._lines_over:
            self._reply_done()

    def _memo_writing(self) -> bool:
        return self._memo_waiting is not None or bool(self._memo_rows)

    def _finish_memo(self):
        """Everything on the memo at once (a click on the box, a view switch)."""
        if self._memo_waiting is not None:
            self._start_memo()
        if not self._memo_rows:
            return
        self.memo_typer.stop()
        self._memo_done_rows += self._memo_rows
        self._memo_rows = []
        card = self._detail_card
        if card is not None:
            card.label.setText(detail_html(self._memo_done_rows, self._colors))
        if self._lines_over:
            self._reply_done()

    def _drop_detail(self):
        if self.memo_typer is not None:
            self.memo_typer.stop()
        waiting, self._memo_waiting = self._memo_waiting, None
        if waiting is not None:
            waiting[0].deleteLater()
        self._memo_rows = []
        if self._memo_said:                 # cut short: what she wrote still belongs to the chat
            self.transcript.append(('detail', '\n'.join(self._memo_said)))
            self._memo_said = ()
        card, self._detail_card = self._detail_card, None
        if card is not None:
            try:
                card.hide()
                self.box.layout().removeWidget(card)
                card.deleteLater()
            except RuntimeError:
                pass

    def _line_done(self):
        if self._memo_waiting is not None:
            self._start_memo()                    # her first sentence is out: the memo comes and she writes
        if self._pending:
            if self.mode == 'dialog' and self._click_lines:
                self.box.set_more(True)
            else:
                QTimer.singleShot(LINE_PAUSE_MS, self, self._next_if_waiting)
            return
        self._lines_over = True
        if self._memo_writing():
            return                                # the answer is complete once the memo is written
        self._reply_done()

    def _reply_done(self):
        """Her sentences are said and her memo is written: the buttons, the choices, the reading time."""
        self._lines_over = False
        if self._memo_said:
            self.transcript.append(('detail', '\n'.join(self._memo_said)))
            self._memo_said = ()
        if self._detail_after:
            rows, self._detail_after = self._detail_after, ()
            self._show_detail(rows)
        if self.mode == 'thread':
            self._show_sketch()
        self._set_offer(self._offer_after)
        self._set_do(self._do_after)
        self._apply_agent_buttons()
        self.refresh_suggestions()
        self._save_chat()
        self.relayout()
        if self.mode == 'thread':
            self._sync_tail()
        if self._answering:                  # her answer is all there: its reading time starts now
            self._answer_shown_at = time.monotonic()
            self._answer_chars = self._reply_chars
        if self.mascot is not None and self.mascot.mood == 'happy':
            QTimer.singleShot(1600, self.mascot, lambda: self.mascot.set_mood('idle'))   # dies with the card

    def _next_if_waiting(self):
        if self._pending and not self.typer.running and not (self.mode == 'dialog' and self._click_lines):
            self._next_line()

    def advance(self):
        """A click on the box, or Enter with nothing typed: everything she is saying at once
        (click-for-each: finish this sentence, or go to the next one)."""
        if not (self.mode == 'dialog' and self._click_lines):
            self.reveal_all()
        elif self.typer.running:
            self.typer.finish()
        elif self._pending:
            self._next_line()

    def reveal_all(self):
        """Everything still queued at once (a new question, a view switch, tests)."""
        for _attempt in range(4 * len(self._pending) + 4):
            if self.typer.running:
                self.typer.finish()
            elif self._pending:
                self._next_line()
            else:
                break
        self._finish_memo()

    def last_reply_html(self) -> list:
        """Her lines since the user last spoke, as the bubble shows them (marks included)."""
        from .tour_mascot import marked_html
        lines = []
        for who, text in reversed(self.transcript):
            if who == 'user':
                break
            if who != 'bunny':
                continue
            lines.insert(0, marked_html(text, self._colors))
        return lines

    def _show_thinking(self):
        self._think_step = 0
        self._reserve_h = 0
        if self.mode == 'dialog':
            self.box.set_count(0, 0)
            self.box.set_more(False)
            self._drop_detail()
            self._said_now = []
            self._dialog_line('· · ·')
            self.relayout()
        else:
            self.thread.acts.hide()
            self._dots_label, self._dots_row = self.thread.add_note('·')
        self._think.start()
        if self.mascot is not None:                  # C4: hugging her key ring while she thinks
            self.mascot.play('think')
            self.mascot.stick('dots')

    def _think_tick(self):
        self._think_step = (getattr(self, '_think_step', 0) + 1) % 3
        dots = ' '.join('·' * (self._think_step + 1))
        status = getattr(self, '_sub_status', '') or getattr(self, '_work_status', '')
        started = getattr(self, '_asked_at', None)
        waited = int(time.monotonic() - started) if started is not None else 0
        if getattr(self, '_work_status', ''):
            waited = int(time.monotonic() - getattr(self, '_tool_started', started or time.monotonic()))
        if waited >= 15 or (waited >= 1 and getattr(self, '_work_status', '')):                             # 2026-11-22: a long wait says how long, not just dots
            status = f'{status}（{waited} 秒）' if status else f'还在想（{waited} 秒）'
        if status:                                   # 2026-11-22: which subtask, which round
            dots = f'{status}  {dots}'
        if self.mode == 'dialog':
            self.box.label.setText(dots)
        elif self._dots_row is not None and self._dots_row.count():
            from html import escape
            self._dots_label.setText(escape(dots))

    def _clear_thinking(self):
        self._think.stop()
        if self._dots_row is not None:
            self.thread.remove_row(self._dots_row)
            self._dots_row = None

    def _drift_to(self, widget, then=None, stay_ms: int = 4500):
        """She floats over beside ``widget`` (hops when there), stays a moment, then floats back."""
        self._make_room(widget)
        if self.puck is None:
            if then is not None:
                then()
            return

        def arrived():
            if self.mascot is not None:
                self.mascot.hop()
                self._ears_toward(widget, 3.0)
            if then is not None:
                then()
            if self.puck is not None and not self.puck.docked:
                self.puck.home_timer.start(stay_ms)
        if not self.puck.drift_to(widget, then=arrived) and then is not None:
            then()

    # ------------------------------------------------------------ living a little (C)
    def _stop_waiting_moves(self):
        if self.mascot is None:
            return
        for name in ('think', 'search', 'doze'):
            self.mascot.stop_move(name)
        for name in ('dots', 'magnifier', 'zzz'):
            self.mascot.unstick(name)

    def _awake(self):
        """Something happened: idle time starts over, and she wakes if she dozed off (A16)."""
        self._active_at = time.monotonic()
        self.nest.wake(startled=True)
        if self._dozing and self.mascot is not None:
            self._dozing = False
            self.mascot.stop_move('doze')
            self.mascot.unstick('zzz')
            self.mascot.play('wake')
            self.mascot.stick('exclaim')

    def _stir(self):
        """The pointer is near her or the user types: a doze ends, her sleep in the nest does not."""
        if self.nest.asleep:
            self._active_at = time.monotonic()
        else:
            self._awake()

    def _typing(self, _text=''):
        """C6: she leans toward the input while the user types, and eases back after."""
        self._stir()
        if self.nest.asleep:
            return
        if self.mascot is not None:
            self.mascot.lean_target = -12.0
            self._typed_at = time.monotonic()

    def _ears_toward(self, widget, seconds: float):
        """C3: both ears lean toward ``widget`` for a while."""
        if self.mascot is None or widget is None:
            return
        from PySide6.QtCore import QPoint as _QPoint
        target = widget.mapToGlobal(_QPoint(widget.width() // 2, widget.height() // 2))
        mine = self.mascot.mapToGlobal(_QPoint(self.mascot.width() // 2, self.mascot.height() // 3))
        self.mascot.ear_bias = 28.0 if target.x() > mine.x() else -28.0
        self._ear_hold_until = time.monotonic() + seconds

    def _studio_transport_busy(self):
        stack = getattr(self.window_, 'pages', None)
        page = stack.currentWidget() if stack is not None else None
        if page is None or page.objectName() != 'subtitleStudio':
            return False
        return (getattr(page, '_canvas_editor', None) is not None
                or not getattr(getattr(page, 'video', None), '_paused', True))

    def _heartbeat(self):
        """Every 120 ms: the pointer nearby turns her ears and wakes her (C9), the lean eases back (C6),
        and after a long quiet she dozes off (A16)."""
        if self._owner_suspended:
            return
        self._ticks += 1
        if self._ticks % 8 == 0 and self.open_now():
            self.watch_tick()
        mascot = self.mascot
        if mascot is None or not self.open_now():
            return
        now = time.monotonic()
        if self._ticks % 8 == 4:
            self.nest.watch(now)
        from PySide6.QtCore import QPoint as _QPoint
        from PySide6.QtGui import QCursor
        centre = mascot.mapToGlobal(_QPoint(mascot.width() // 2, mascot.height() // 3))
        pointer = QCursor.pos()
        dx, dy = pointer.x() - centre.x(), pointer.y() - centre.y()
        near = dx * dx + dy * dy < 200 * 200
        if now >= self._ear_hold_until:
            wanted = max(-26.0, min(26.0, dx / 200 * 26)) if near else 0.0
            mascot.ear_bias += (wanted - mascot.ear_bias) * 0.35
            if abs(mascot.ear_bias) < 0.2 and not near:
                mascot.ear_bias = 0.0
        if near:
            self._stir()
        if now - getattr(self, '_typed_at', 0.0) > 1.2:
            mascot.lean_target = 0.0
        if abs(mascot.lean - mascot.lean_target) > 0.05:
            mascot.lean += (mascot.lean_target - mascot.lean) * 0.3
            mascot.update()
        quiet = not self.busy and not self.typer.running and not self._pending
        if self.errands is not None and self.errands.busy():
            # busy with a part of the page: no tip, no dozing. 2026-12-01 (user: in Subtitle Studio she
            # nearly always slept): her own errands count as being awake, so the doze only comes when
            # she really has nothing to do (and bunny_errands wakes her again after a while).
            self._active_at = now
            return
        if quiet and not mascot.current_move and not self.nest.asleep and self._idle_tip_due(now):
            import random
            self._last_idle_tip = now
            self._idle_tip_after = random.uniform(*IDLE_TIP_AFTER_S)
            self._idle_tip_gap = random.uniform(*IDLE_TIP_GAP_S)
            self._say_tip()                          # wakes her if she dozed off
            return
        if quiet and not self._dozing and now - self._active_at > IDLE_DOZE_S and not mascot.current_move:
            if self.nest.go_to_bed():
                return
            self._dozing = True
            mascot.play('doze')
            mascot.stick('zzz')

    def task_finished(self, successes: int):
        """C11: a recognition finished while she is open: she pops out and cheers."""
        if self._owner_suspended or successes <= 0 or self.busy:
            return
        self._asked = False
        self._awake()
        self.reveal_all()
        self.say(bunny_persona.BunnyReply(lines=['^^识别做完啦^^！', '要不要打开 **字幕工作台** 看看？'], mood='excited',
                                          act='cheer'))

    def _set_do(self, do):
        """「帮我做：…」 for an action she offered (bunny_actions); nothing runs until it is pressed."""
        from . import bunny_actions
        self._do = tuple(do or ())
        if not self._do or self._do[0] not in bunny_actions.ACTIONS:
            self._do = ()
            self.do_button.hide()
            return
        self.do_button.setText(str(tr('帮我做：{what}')).format(what=bunny_actions.button_text(*self._do)))
        self.do_button.show()

    def _do_it(self):
        """The user pressed 「帮我做」: she floats to the control, outlines it, then does it."""
        from . import bunny_actions
        if self._pending_edits:
            self._run_pending()
            return
        if not self._do:
            return
        key, value = self._do
        action = bunny_actions.ACTIONS[key]
        self._set_do(())

        def run():
            if self.mascot is not None:              # C2: she gives the control a little push
                self.mascot.play('push')
                self.mascot.stick('wrench')
            try:
                done = action.run(self.window_, value)
            except Exception as exc:  # noqa: BLE001 - said, not raised
                self.say(bunny_persona.BunnyReply(lines=['呜哇，没改成……', str(exc)[:60]], mood='sorry'))
                return
            target = action.target(self.window_, value) if action.target else None
            if target is not None:
                self.spotlight.show_on(_visible(target))
            self.say(bunny_persona.BunnyReply(lines=[done], mood='happy'))
        target = _visible(action.target(self.window_, value)) if action.target else None
        if target is not None:
            self.spotlight.show_on(target)
            self._drift_to(target, then=run)
        else:
            run()

    def _set_offer(self, key: str):
        if key == 'video_ocr':
            self._offer_key = key
            self.go_button.setText(str(tr('打开画面文字识别（OCR）')))
            self.go_button.setToolTip(str(tr('打开当前视频的画面文字工具，选择区域试跑')))
            self.go_button.show()
            return
        entry = next((item for item in self.feature_entries if item.key == key), None) if key else None
        self._offer_key = entry.key if entry is not None else ''
        if entry is None:
            self.go_button.hide()
            return
        title = entry.title.split('（')[0].strip() or entry.title
        title = title if len(title) <= 14 else title[:13] + '…'
        self.go_button.setText(str(tr('带我去：{title}')).format(title=title))
        self.go_button.setToolTip(str(entry.where))
        self.go_button.show()

    def _take_me_there(self):
        if self._offer_key == 'video_ocr':
            from ..studio.onscreen_text_ui import open_onscreen_text
            page = getattr(self.window_, 'built_page', lambda _: None)('studio')
            if getattr(page, 'project', None) is None:
                self.say(bunny_persona.BunnyReply(lines=['先在工作台打开视频工程，再来识别画面文字。']))
            else:
                self._ocr_dialog = open_onscreen_text(page)
            return
        entry = next((item for item in self.feature_entries if item.key == self._offer_key), None)
        if entry is None:
            return
        target = target_widget(self.window_, entry.key)
        if target is not None:
            self.spotlight.show_on(target)
        try:
            entry.run()
        except Exception as exc:  # noqa: BLE001 - a place that cannot open now is said, not raised
            self.say(bunny_persona.BunnyReply(lines=['呜哇，那里现在打不开……', str(exc)[:60]], mood='sorry'))

    def _spoke(self, char: str, mood: str = ''):
        if not self._owner_suspended and self.voice.say(char, mood) and self.mascot is not None:
            self.mascot.open_mouth(0.075)

    def _spoke_marked(self, char: str, style: str):
        """Her voice follows her mood, and the marked words: louder bold, a whispered small, a trembling shake."""
        from .tour_mascot import STYLE_VOICE
        self._spoke(char, STYLE_VOICE.get(style) or self._voice_mood)

    def poke(self):
        """A click on 兔白: she hops and says something short of her own (not a single blip).
        2026-11-16 (user): mostly a little tip about the software for the page on screen."""
        import random
        if self.mascot is not None:
            self.mascot.hop()
        if self.busy or self.typer.running or self._pending:
            self._spoke('喵', 'surprised')
            return
        self._asked = False                  # her own words now, not an answer
        now = time.monotonic()
        self._pokes = [at for at in self._pokes if now - at < POKE_WINDOW_S] + [now]
        if len(self._pokes) >= POKES_FOR_HMPH:       # C8: enough is enough
            self._pokes = []
            if self.nest.out:
                self.mascot.act('hmph')
                self.mutter('哼，不理你了……', 'teasing')
                return
            self.say(bunny_persona.BunnyReply(lines=['哼，不理你了……', '__……好啦，就理你一下下__'], mood='teasing',
                                              act='hmph'))
            return
        uneasy = getattr(self, '_uneasy', 0) > 0
        if not uneasy and random.random() < POKE_TIP_SHARE:
            self._say_tip()
            return
        from . import bunny_permissions
        style_pool = SOFT_POKE_LINES if bunny_permissions.current_style() == 'soft' else LIVELY_POKE_LINES
        pool = UNEASY_POKE_LINES if uneasy else (POKE_LINES if POKE_LINES is not _ORIG_POKE_LINES else style_pool)
        choices = [item for item in pool if item[0] != getattr(self, '_last_poke', '')] or list(pool)
        line, mood = random.choice(choices)
        self._last_poke = line
        if self.nest.out:
            self.mutter(line, mood)
            return
        self.say(bunny_persona.BunnyReply(lines=[line], mood=mood))

    def mutter(self, text: str, mood: str = 'happy'):
        """Out on the page with the column open, a few words go over her head: the column is for talking."""
        from ..i18n import ui_literal
        from .tour_mascot import plain
        self._awake()
        self.mascot.set_mood(MOOD_FACE.get(mood, 'idle'))
        self.mascot.expression = dict(MOOD_EXPRESSION.get(mood, {}))
        self._spoke(text[:1], mood)
        self.puck.bubble_line(plain(ui_literal(text)))

    def hint(self, line: str, buttons=(), mood: str = 'happy', act: str = '') -> bool:
        """A hint of the corner 兔白's (``bunny_events``) while this card stands folded (2026-11-26): her
        line waits in the card (the bubble over her head shows it, or a dot), its buttons become her
        choices there. False while she is in the middle of saying or answering something."""
        if self.busy or self.typer.running or self._pending:
            return False
        self._asked = False
        questions = tuple(question for _label, question in (buttons or ()) if question)
        self.say(bunny_persona.BunnyReply(lines=[str(line)], mood=mood or 'happy', act=act or '', suggest=questions))
        return True

    def _say_tip(self):
        from . import bunny_tips
        self._asked = False
        self.say(bunny_persona.BunnyReply(lines=bunny_tips.tip_lines(current_page(self.window_)), mood='happy'))

    def _idle_tip_due(self, now: float) -> bool:
        """2026-11-16 (user): now and then a little tip on her own — never over a pending 「帮我做」, an
        offer, an answer still being read, or what the user is typing; at most one per IDLE_TIP_GAP_S."""
        if now - self._active_at < self._idle_tip_after or now - self._last_idle_tip < self._idle_tip_gap:
            return False
        if (self._pending_edits or self._do or self.input.text() or self.do_button.isVisible()
                or self.go_button.isVisible() or self.undo_button.isVisible()):
            return False
        if not answer_may_give_way(now, self._answer_shown_at, self._answer_chars, self._active_at):
            return False                     # 2026-11-19 (user): her answer is still being read
        from . import bunny_tips
        return bunny_tips.idle_allowed()

    @property
    def busy(self) -> bool:
        return self._worker is not None or getattr(self,'_waiting_tools',False)

    def send(self):
        self._awake()
        if self.busy:
            from .bunny_progress import steer
            steer(self,self.input.text().strip())
            return
        # A project may have changed before the once-a-second watcher runs.
        # Restore its context before taking a reference to a waiting picture.
        self._sync_chat_context()
        # 2026-11-17 (user): line breaks and indentation stay (a pasted JSON or log is read as it is).
        question = '\n'.join(line.rstrip() for line in self.input.text().strip().splitlines())
        if question or self._quote:
            question = self._with_quote(question)
        attachments = list(getattr(self, '_attachments', []))
        pictures = tuple(item.capture for item in attachments if item.kind == 'image')
        files = tuple(item for item in attachments if item.kind == 'text')
        if pictures:
            from . import bunny_vision
            able, advice = bunny_vision.support(self.settings)
            if not able:
                self._drop_attached()
                self.shot_label.hide()
                self._offer_ocr()
                return
        if self.ready and any(word in question for word in ('看看画面', '看画面', '看看截图', '看一下画面', '看看这张图', '看一下截图', '看图识字')):
            from . import bunny_vision
            if not bunny_vision.support(self.settings)[0]:
                self._offer_ocr()
                return
        if not question and attachments:
            question = str(tr('你看看这些附件') if files or len(pictures) > 1 else tr('你看看这张图'))
        if not question:
            self.advance()               # Enter with nothing typed goes on, like a click on the box
            return
        if self.busy:
            return
        self.input.clear()
        self.reveal_all()
        self._sync_chat_context()
        if attachments:
            self._drop_attached()
        marks = ' '.join(f'[{item.label}]' if item.kind == 'text' else PICTURE_MARK for item in attachments)
        shown = f'{question} {marks}' if marks else question
        self.transcript.append(('user', shown))
        self._asked = True                   # what she says next answers this (kept from idle tips)
        if self.mode == 'thread':
            self._user_line(shown)
        if self.stand_in is not None:
            reply = self.stand_in(question)
            QTimer.singleShot(450, self, lambda r=reply: self.say(r))
            return
        from .newbie_tasks import mark
        mark('ask_bunny')
        if not attachments:
            from .bunny_actions import open_recognition, recognition_intent
            intent = recognition_intent(question)
            if intent:
                self.say(bunny_persona.BunnyReply(lines=[open_recognition(self.window_, intent)], mood='happy'))
                return
        if not self.ready:
            reply = bunny_persona.offline_reply(question, self.feature_entries, self.settings)
            if not reply.offer_open and 'text_ai' in self.keys:
                reply.offer_open = 'text_ai'
            self.say(reply)
            return
        if attachments:
            self._ask(question, pictures=pictures, files=files)
        else:
            self._ask(question)

    def messages_for(self, question: str) -> list[dict]:
        from . import bunny_permissions
        self._sync_chat_context()
        permissions = bunny_permissions.load()
        history = self._history[-2 * HISTORY_TURNS:] if (
            permissions['read_subtitles'] and permissions['read_diagnostics'] and permissions['remember']) else []
        state = app_state(self.window_, self.ready)
        sees = vision_state(self.settings)[0]
        if getattr(self, '_native_session', None) is not None:
            self._native_session.sees = sees
            if getattr(self, '_native_puppets', None) is None:
                from .bunny_tools import _built
                project = getattr(_built(self.window_, 'studio'), 'project', None)
                self._native_puppets = any((getattr(clip,'effects',{}) or {}).get('puppet')
                    for track in getattr(project,'video_tracks',()) for clip in track.clips)
            self._native_session.puppets = self._native_puppets
            self._native_session.traces = self.__dict__.setdefault('_native_traces', {})
            self._last_tool_state = state
        self.note_moment()
        return bunny_persona.build_messages(
            question, features=self.features, core=bunny_lore.CORE,
            entries=self._knowledge_for(question), state={**state, **self._here},
            history=history, hidden_tools=() if sees else ('look_screen',), inner=self.inner_state(question))

    def note_moment(self):
        """Where the user is as they say something, for 「这里」 and 「这个」; it stays when the film plays on."""
        from .bunny_tools import moment
        try:
            self._here = moment(self.window_)
        except Exception:  # noqa: BLE001 - seeing less is never a failure
            self._here = {}

    def inner_state(self, question: str = '') -> dict:
        """How 兔白 is for this question (2026-11-28): style, uneasy, meme, plan, bond."""
        import random
        from . import bunny_permissions
        style = bunny_permissions.current_style()
        uneasy = getattr(self, '_uneasy', 0)
        calm = uneasy <= 0
        gap = bunny_persona.SOFT_MEME_GAP if style == 'soft' else bunny_persona.MEME_GAP
        chance = bunny_persona.SOFT_MEME_CHANCE if style == 'soft' else bunny_persona.MEME_CHANCE
        if style == 'lively':
            try:
                from . import bunny_bond
                if bunny_bond.level() >= 2:
                    chance = 0.8
            except Exception:  # noqa: BLE001
                pass
        return {'style': style,
                'uneasy': uneasy,
                'meme_ok': calm and getattr(self, '_since_meme', 0) >= gap and random.random() < chance,
                'plot_ok': calm and random.random() < bunny_persona.PLOT_CHANCE,
                'tricked': getattr(self, '_tricked', False) and bunny_persona.roleplay_asked(question),
                'bond': self._bond_line()}

    @staticmethod
    def _bond_line() -> str:
        try:
            from . import bunny_bond
            return bunny_bond.inner_line()
        except Exception:  # noqa: BLE001 - how familiar they are is a nicety
            return ''

    def _note_mood(self, reply):
        """After an answer: frightened words start a while of unease, an apology ends it; a meme waits."""
        if reply.spooked:
            self._uneasy = bunny_persona.UNEASY_TURNS
        elif reply.made_up:
            self._uneasy = 0
        if bunny_persona.used_meme(reply.lines, reply.meme):
            self._since_meme = 0
        if bunny_persona.roleplay_asked(getattr(self, '_question', '')):
            self._tricked = True

    def _ask(self, question: str, pictures=(), files=()):
        self._generation += 1
        self._question = question
        from .bunny_progress import Progress, relative_target
        previous = getattr(self, '_progress', None) if self._history else None
        self._progress = Progress(relative=relative_target(question, previous))
        self._waiting_tools = False
        self.set_steps((),0)
        from . import bunny_audit
        self.window_._bunny_question = question
        bunny_audit.current_question = question      # her action log says what each call answered
        if getattr(self, 'stand_in', None) is None:  # (the tutorial's demo talk is not theirs)
            from . import bunny_bond
            bunny_bond.note('chat')                  # 2026-11-18: they know each other a little better
        self._uneasy = max(0, getattr(self, '_uneasy', 0) - 1)      # one question further from the fright
        self._ai_suggest = ()            # last answer's next steps are spent; the new answer brings its own
        self._since_meme = getattr(self, '_since_meme', 0) + 1
        self.suggest_row.hide()
        from .bunny_native import Session
        self._native_session = Session(question)
        self._turn_messages = self.messages_for(question)
        self._question_at = len(self._turn_messages) - 1     # the user's words: never folded away (2026-11-22)
        try:                                                 # "where is X": the live widget tree was searched first
            from .bunny_pointing import hint_for
            hint = hint_for(self.window_, question)
        except Exception:  # noqa: BLE001 - a hint is a nicety
            hint = ''
        if hint and isinstance(self._turn_messages[-1].get('content'), str):
            last = self._turn_messages[-1]
            self._turn_messages[-1] = {**last, 'content': f"{last['content']}\n\n{hint}"}
        self.last_summary = 0            # rounds folded into a progress note for this question
        self._sub = None                 # the subtask running now (bunny_subtasks.Subtask)
        self._sub_queue = []             # subtasks asked for in this round, still to run
        self._sub_parent = None          # the main question's place while its subtasks run
        self._sub_results = []
        self._sub_count = 0
        self._sub_status = ''
        self._asked_at = time.monotonic()  # 2026-11-22: a question has a time budget (QUESTION_SECONDS)
        self._work_status = ''           # what her tools are doing now, shown beside the thinking dots
        self._looked = False             # one lookup per question at most
        self._tool_rounds = 0            # rounds of tools she ran for this question
        self._later = []                 # windows her tools open once she has answered
        if getattr(self.window_, '_bunny_late', None):      # refused after the last question was cancelled: not of this one
            self.window_._bunny_late = [run for run in self.window_._bunny_late if not run.over]
        self._thin_nudged = False  # legacy text-only providers
        self._format_retried = False     # one more chance for a reply that was not the JSON object
        self._escalated = False          # think_harder used for this question
        self._rounds_closed = False      # the out-of-rounds last request was made
        self._pending_edits = []
        self._hands_pending = None
        self._approved_background = None
        self._pending_context = None
        self._undo_batch = []
        self._show_pending = self._show_undo = False
        self.undo_button.hide()
        self._shots = 0                  # look_screen pictures for this question (at most MAX_SHOTS)
        self._task_mode = False          # start_task: more rounds for this question (2026-11-16)
        self._ui_mode = False            # universal control used: more rounds for this question (2026-11-17)
        self._promise_nudged = False     # "I'll do it" with no tool was pointed out once (2026-11-17)
        self._names_nudged = False       # a made-up 「name」 was pointed out once (2026-11-18)
        self._claim_nudged = False       # 「写好了」 with nothing written was pointed out once (2026-11-20)
        self._log_mark = len(self.action_log)    # this question's receipts start here
        self._web_calls = 0              # web_search / read_page for this question
        if self.shot_label.isVisible():
            self.shot_label.hide()
            self.relayout()
        said = bunny_persona.own_words(question)
        if pictures or files:
            # 2026-11-17: the user's pictures and files ride with every round of this question; the history
            # keeps a word for each picture and a shortened copy of each file (bunny_attachments).
            from .bunny_attachments import history_part, message_part
            from .bunny_vision import with_images
            last = self._turn_messages[-1]
            content = f"{last['content']}\n{message_part(files, len(pictures))}"
            self._turn_messages[-1] = with_images({**last, 'content': content}, pictures) if pictures else {**last, 'content': content}
            said = f'{said}\n{history_part(files, len(pictures))}'
            for index, picture in enumerate(pictures):
                if self.mode == 'thread' or index == len(pictures) - 1:
                    self._show_picture(picture, str(tr('小兔纸附的图')))
        self._turn_start = len(self._history)
        self._history.append({'role': 'user', 'content': said})
        self._set_busy(True)
        self._set_offer('')
        self._show_thinking()
        lookup = self._auto_lookup(question)
        if lookup and self.mascot is not None:       # she is already off looking it up, magnifier in hand
            self.mascot.unstick('dots')
            self.mascot.play('search')
            self.mascot.stick('magnifier')
        self._start_worker(self._turn_messages, lookup=lookup)

    def _auto_lookup(self, question: str) -> str:
        """The lookup to run beside the first request (phase 5), '' when none or she may not read it."""
        from . import bunny_permissions
        name = bunny_persona.auto_lookup(question)
        if not name or not self.ready:
            return ''
        from .bunny_tools import TOOLS
        if name not in TOOLS or bunny_permissions.refusal(TOOLS[name], bunny_permissions.load()):
            return ''
        return bunny_persona.AUTO_PREFIX + name

    def _knowledge_for(self, question: str) -> list:
        """The world-book entries for this question: its words, the page on screen and an open dialog's title."""
        from .bunny_tools import _modal_title
        return bunny_lore.select_extra(question, self.lore, page=current_page(self.window_),
                                       seen=_modal_title(self.window_))

    def _start_worker(self, messages, lookup: str = '', **extra):
        generation = self._generation
        from .bunny_tools import edit_context
        from . import bunny_context,bunny_progress
        tracker=getattr(self,'_progress',None)
        if tracker and (tracker.calls>=bunny_progress.LIMIT or tracker.left()<=0):
            bunny_progress.status(self,'这题我想太久了，先停在这。')
            return
        self._request_context = edit_context(self.window_)
        # 2026-11-22: a long task's older rounds fold into a progress note; the request stays bounded.
        start = getattr(self, '_question_at', -1)
        if 0 <= start < len(messages):
            messages, folded = bunny_context.prepare(messages, start)
            self.last_summary = max(getattr(self, 'last_summary', 0), folded)
        messages = compact_messages(messages)
        sub = getattr(self, '_sub', None)
        if sub is not None:                          # a subtask: count its cost, stop at its bounds
            why = sub.over()
            if why:
                sub.stopped = sub.stopped or why
                QTimer.singleShot(0, self, lambda g=generation: g == self._generation and self._finish_subtask())
                return
            sub.requests += 1
            sub.sent_chars += bunny_context.talk_size(messages)
            self._sub_status = sub.status()
        extra.setdefault('effort', 'max' if getattr(self, '_escalated', False) else route_effort(self.reasoning, self._question))
        from .bunny_report import project_job_id
        if sub is None:
            extra['session'] = getattr(self, '_native_session', None)
            if extra['session'] and len(messages) >= 2 and messages[-2].get('role') == 'assistant' and (
                    len(messages) > start + 2 and messages[-1].get('role') == 'user'):
                extra['session'].remember(messages[-2].get('content'))
        worker = BunnyChatWorker(self.settings, messages, lookup=lookup, ai_ready=self.ready,
                                 recognition_job_id=project_job_id(self.window_), **extra)
        worker.auto_quick = self.reasoning=='auto' and extra['effort']=='low'
        self._worker = worker
        self._spoken_prefix = []
        self._stream_held = False
        if sub is None:
            worker.sentence.connect(lambda line,g=generation,w=worker:self._stream_sentence(g,w,line))
        worker._clock = getattr(self,'_progress',None)
        worker.stalled.connect(lambda g=generation:g==self._generation and
                               bunny_progress.stalled(self))
        worker.progress.connect(lambda text,g=generation: self._set_work_status(g,text))
        background = extra.get('background')
        approved = getattr(self, '_approved_background', None)
        worker._hands_confirmed = bool(background and approved == (generation, background))
        if worker._hands_confirmed:
            self._approved_background = None
        from .bunny_mcp import GuiCalls
        worker._gui = GuiCalls(self, worker)
        _LIVE_WORKERS.add(worker)
        worker.answered.connect(lambda text, g=generation: self._answered(g, text))
        worker.failed.connect(lambda message, g=generation: self._failed(g, message))
        worker.looked_up.connect(lambda turn, g=generation: g == self._generation and (
            getattr(self, '_sub', None) is None and self._history.append(turn), self._turn_messages.append(turn)))
        worker.finished.connect(lambda w=worker: (_LIVE_WORKERS.discard(w), w.deleteLater()))
        worker.start()

    @staticmethod
    def _reply_turn(reply) -> dict:
        data = {'lines': reply.lines, 'point_to': reply.point_to, 'offer_open': reply.offer_open, 'mood': reply.mood}
        if reply.detail:
            data['detail'] = _short_detail(reply.detail)
        if reply.card:
            data['card'] = {key: reply.card[key] for key in ('kind', 'title') if reply.card.get(key)}
        if reply.draw:
            data['draw'] = reply.draw
        if reply.check:
            data['check'] = reply.check
        if reply.tools:
            data['tools'] = [{'name': name, 'args': args} for name, args in reply.tools]
        if reply.steps is not None:
            data['steps'], data['step_now'] = list(reply.steps), reply.step_now
        return {'role': 'assistant', 'content': json.dumps(data, ensure_ascii=False)}

    def _set_busy(self, busy: bool):
        self._worker = self._worker if busy else None
        self._waiting_tools = busy
        if busy and self.nest.open and self.errands is not None:
            self.errands.interrupt()                    # she listens, wherever she is
        self.send_button.setEnabled(True)
        self.cancel_button.setVisible(busy)
        self._sync_side_buttons()
        if not busy:
            self.input.setFocus()

    def _set_work_status(self,generation,text):
        if self._generation==generation and self.busy:
            self._work_status=text

    def _stream_sentence(self,generation,worker,line):
        from . import bunny_lines
        if (generation != self._generation or worker is not self._worker or self._stream_held
                or self._progress.queued or len(self._spoken_prefix)+self._progress.bubbles>=2):
            return
        if line in self._spoken_prefix:              # the second try of one answer starts with the same words
            return
        if line in self._progress.tool_lines or not bunny_lines.safe(self,line):
            self._stream_held=True
            return
        if not self._spoken_prefix:
            self.say(bunny_persona.BunnyReply(lines=[line]))
        else:
            self._pending.append(line)
            self._line_total += 1
            if not self.typer.running and not self._click_lines:
                self._next_line()
        self._spoken_prefix.append(line)

    def _answered(self, generation: int, text: str):
        if generation != self._generation:
            return
        from . import bunny_progress
        if bunny_progress.redirect(self):
            return
        reply = bunny_persona.parse_reply(text, self.keys, pending_edits=bool(self._pending_edits))
        if getattr(self, '_sub', None) is not None:
            self._sub_answered(reply, text)
            return
        from . import bunny_lines
        prefix = getattr(self,'_spoken_prefix',[])
        if self._progress.bubbles:
            reply.lines=[s for s in reply.lines if s not in self._progress.tool_lines]
        if not reply.tools and any(bunny_lines.guide_promise(line) for line in reply.lines):
            from . import bunny_permissions,bunny_tools
            reply=bunny_persona.BunnyReply(lines=[bunny_permissions.refusal(
                bunny_tools.TOOLS['open_page'],bunny_permissions.load())])
        if not prefix and not reply.structured and not getattr(self, '_format_retried', False):
            # Plain text instead of the JSON object: whatever she meant to do never ran. Ask once more.
            self._format_retried = True
            self._turn_messages = [*self._turn_messages, *bunny_persona.format_retry_messages(text)]
            self._start_worker(self._turn_messages)
            return
        if (not prefix and not getattr(self, '_promise_nudged', False)
                and bunny_lines.promise(getattr(self, '_question', ''),reply)):
            # 2026-11-17 eval: she said "我先去打开…" and asked for no tool; once per question, ask again.
            self._promise_nudged = True
            self._turn_messages = [*self._turn_messages, *bunny_persona.promise_retry_messages(text)]
            self._start_worker(self._turn_messages)
            return
        if (not prefix and getattr(self._native_session,'disabled',False) and not self._thin_nudged
                and bunny_persona.thin_how_to(self._question,reply)):
            self._thin_nudged=True
            self._turn_messages=[*self._turn_messages,*bunny_persona.thin_retry_messages(text)]
            self._start_worker(self._turn_messages)
            return
        if not prefix and not getattr(self, '_names_nudged', False) and not reply.tools and reply.structured:
            # 2026-11-18: a 「name」 that is nowhere in what she was given is made up; once, ask again.
            given = '\n'.join(str(message.get('content') or '') if isinstance(message.get('content'), str)
                              else json.dumps(message.get('content'), ensure_ascii=False)
                              for message in self._turn_messages if message.get('role') != 'assistant')
            made_up = bunny_persona.unknown_names(reply, given)
            if made_up:
                self._names_nudged = True
                self._turn_messages = [*self._turn_messages, *bunny_persona.names_retry_messages(text, made_up)]
                self._start_worker(self._turn_messages)
                return
        if not reply.tools and bunny_lines.unsupported(self,reply):
            # 2026-11-20 (live run): 「脚本写好了，已经存进我的改动」 without any writing tool: once, ask again.
            if not prefix and not getattr(self, '_claim_nudged', False):
                self._claim_nudged = True
                self._turn_messages = [*self._turn_messages, *bunny_persona.claim_retry_messages(text)]
                self._start_worker(self._turn_messages)
                return
            reply = bunny_persona.BunnyReply(lines=[*prefix, '核对过的在下面，别的我还没确认。' if self._progress.completed
                                                   else '这一步我还没核对完，先别当它做好了。'],
                                            detail=tuple(self._progress.completed), mood='sorry')
        if (not prefix and reply.think_harder and self.reasoning == 'auto' and not getattr(self, '_escalated', False)
                and self._time_left() > self._time_budget() / 2):
            # She judged this one hard: the same question again with the deepest thinking (once).
            self._escalated = True
            if self.mascot is not None:
                self.mascot.play('think')
            self._start_worker(self._turn_messages)
            return
        if not reply.tools and self._progress.steps:
            reply.steps = None
            if self._progress.completed and not self._progress.failed:
                reply.lines = reply.lines[:2]
        turn = self._reply_turn(reply)
        if getattr(self, '_native_session', None):
            self._native_session.remember(turn['content'])
        self._history.append(turn)
        self._note_mood(reply)
        from .bunny_tools import TOOLS, edit_context, moved
        current_context = edit_context(self.window_) if reply.tools else self._request_context
        # A playback-driven selection change does not retarget a numbered request.
        explicit = all(n in ('edit_cue','replace_text','shift_timing','apply_style','select_cue')
                       and type(a.get('number')) is int for n,a in reply.tools)
        changed = moved(self._request_context, current_context, reply.tools)
        if changed and explicit:
            changed = (self._request_context[:2]!=current_context[:2] or self._request_context[3:]!=current_context[3:])
        if changed and any(TOOLS[name].acts or TOOLS[name].edit or name=='local_mcp' for name, _ in reply.tools):
            self._set_busy(False)
            self.say(bunny_persona.BunnyReply(lines=['等待回答时工程、选中字幕、设置或术语库变了，请重新告诉兔白要操作什么。'], mood='sorry'))
            return
        if reply.tools:
            if prefix:
                self._progress.tool_lines.update(prefix)
                self._progress.bubbles+=len(prefix)
            elif (reply.lines and self._progress.bubbles<2 and self._native_session.turns and
                  bunny_lines.safe(self,reply.lines[0],tool=True)):
                self.say(bunny_persona.BunnyReply(lines=[reply.lines[0][:90]]))
                self._progress.tool_lines.add(reply.lines[0][:90])
                self._progress.bubbles+=1
            if prefix or self._progress.bubbles:
                self.reveal_all()
                self._show_thinking()
        for name, args in reply.tools:
            if name == 'huazi':
                from . import bunny_huazi
                bunny_huazi.start(self, args.get('action', 'plan'))
                return
        if self._progress.draft and not reply.tools:
            from .bunny_hands import review
            review(self,reply,turn)
            return
        if reply.tools and getattr(self, '_tool_rounds', 0) < self._round_limit() and self._time_left() > 0:
            unique=[]
            seen=set(self._progress.done_keys)
            saved=bunny_progress.saved_already(self._progress,self.window_,reply.tools)
            for n,a in reply.tools:
                if (n,a) in saved:
                    continue
                ident=bunny_progress.key(n,a)
                if ident in seen and (TOOLS[n].edit or TOOLS[n].paid or n in ('local_mcp','external_call','run_command')):
                    continue
                seen.add(ident)
                unique.append((n,a))
            if not unique:
                self._tool_rounds += 1
                self._continue_tool_turn(turn,['- '+n+'：这一步已有回执，不重复执行' for n,_ in reply.tools],[],[])
                return
            reply.tools=tuple(sorted(unique,key=lambda item:item[0]=='save_project'))
            self._run_tools(reply, turn)
            return
        if reply.tools and not getattr(self, '_rounds_closed', False):
            # Out of rounds while still asking for tools: one last request to answer from what she has.
            self._rounds_closed = True
            self._turn_messages = [*self._turn_messages, *bunny_persona.rounds_done_messages(text)]
            self._start_worker(self._turn_messages)
            return
        if reply.check and not self._looked:
            # 兔白 wants to look first: she says so, the lookup runs with the next request.
            self._looked = True
            self.say(reply)
            if self.mascot is not None:              # C1: off to look it up, magnifier in hand
                self.mascot.play('search')
                self.mascot.stick('magnifier')
            self._turn_messages = [*self._turn_messages, turn]
            self._start_worker(self._turn_messages, lookup=reply.check)
            return
        self._set_busy(False)
        self._show_pending = bool(self._pending_edits)
        bunny_persona.ensure_confirm_line(reply, self._pending_edits)
        if self._undo_batch:
            self._last_undo, self._undo_batch = list(self._undo_batch), []
            self._show_undo = True
        if prefix and reply.lines[:len(prefix)]==prefix:
            self.reveal_all()
            reply.lines=reply.lines[len(prefix):]
            self._keep_prefix=prefix
        self.say(reply)
        if not reply.lines and not self._pending:
            self._reply_done()
        self._open_later()
        if not reply.suggest:
            self._fetch_suggestions(text)

    # ------------------------------------------------------------ the two choices after every answer (2026-11-17)
    def _fetch_suggestions(self, answer: str):
        """User (2026-11-17): after every answer, two choices for what to say next (like a galgame).
        When her answer brought none, one quick request (no thinking, a few tokens) asks for them, in the
        background while her words are typed out; pictures are not sent again."""
        if not self.ready or getattr(self, 'stand_in', None) is not None:
            return
        from .bunny_vision import text_only
        generation = self._generation
        messages = [text_only(message) for message in getattr(self, '_turn_messages', [])]
        messages += [{'role': 'assistant', 'content': str(answer or '')[:1500]},
                     {'role': 'user', 'content': bunny_persona.SUGGEST_ONLY}]
        worker = ChoicesWorker(self.settings, compact_messages(messages))
        _LIVE_WORKERS.add(worker)
        worker.answered.connect(lambda text, g=generation: self._suggested(g, text))
        worker.finished.connect(lambda w=worker: (_LIVE_WORKERS.discard(w), w.deleteLater()))
        worker.start()

    def _suggested(self, generation: int, text: str):
        if generation != self._generation or self.busy or getattr(self, '_ai_suggest', ()):
            return                                   # a newer question, or she gave her own meanwhile
        choices = bunny_persona.suggestions_from(text)
        if choices:
            self._ai_suggest = choices
            if not self._pending:
                self.refresh_suggestions()

    # ------------------------------------------------------------ step 3: 「帮我做」 and 「撤销兔白刚才做的」
    def _apply_agent_buttons(self):
        if self._show_pending and self._pending_edits:
            from .bunny_tools import pending_summary, pending_details
            review = getattr(self, '_hands_pending', None)
            label = str(tr('帮我做：{what}')).format(what=review[3] if review else pending_summary(self._pending_edits, self.window_))
            shown = str(tr('帮我做')) if review and len(self._pending_edits)>1 else label
            self.do_button.setText(self.do_button.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideRight,
                                                                         max(160, self.width()-180)))
            self.do_button.setAccessibleName(label)
            self.do_button.setToolTip(review[3] if review else pending_details(self._pending_edits, self.window_))
            self.do_button.show()
        self.undo_button.setVisible(bool(self._show_undo and self._last_undo))

    @staticmethod
    def _receipt_words(receipts) -> list[str]:
        lines = []
        for line in receipts:
            _call, _sep, said = line.partition('：')
            said = said.replace('成功。', '', 1).replace('没做成。', '没做成：', 1).strip()
            if said:
                lines.append(said if len(said) <= 60 else said[:59] + '…')
        return lines[:3]

    def _hands_record(self, record, receipt):
        if record is not None:
            self._undo_batch.append(record)
        self.action_log.append(receipt)
        self._log([receipt], [record] if record is not None else [])

    def _run_pending(self):
        """The user pressed 「帮我做」 on edits she proposed: they run now, one undo batch."""
        from . import bunny_permissions
        from .bunny_tools import edit_context, moved, run_turn
        pending, self._pending_edits = list(self._pending_edits), []
        self._show_pending = False
        self.do_button.hide()
        review = getattr(self, '_hands_pending', None)
        self._hands_pending = None
        if moved(self._pending_context, edit_context(self.window_), pending) or (review and (
                review[2] != bunny_permissions.load() or review[4] != self._generation or
                tuple(pending) != review[0].tools)):
            self.say(bunny_persona.BunnyReply(lines=['工程、选中字幕、设置或术语库已经变了，请重新告诉兔白要改什么。'], mood='sorry'))
            return
        if self.mascot is not None:
            self.mascot.play('push')
            self.mascot.stick('wrench')
        if review:
            self._set_busy(True)
            self._show_thinking()
            self._run_tools(review[0], review[1], confirmed=True)
            return
        result = run_turn(self.window_, pending, bunny_permissions.load(), confirmed=True)
        self.action_log.extend(result.receipts)
        self._log(result.receipts, result.undo, pressed=True)
        self._later = [*getattr(self, '_later', []), *result.later]
        self._history.append({'role': 'user', 'content': bunny_persona.tool_results_message(
            result.receipts, '（小兔纸按了「帮我做」）')['content']})
        if result.undo:
            self._last_undo = list(result.undo)
            self._show_undo = True
        ok = all('成功' in line for line in result.receipts)
        self.say(bunny_persona.BunnyReply(lines=self._receipt_words(result.receipts) or ['好啦～'],
                                          mood='happy' if ok else 'sorry'))
        self._open_later()

    def _undo_her(self):
        from .bunny_tools import undo_records
        records, self._last_undo = list(self._last_undo), []
        self._show_undo = False
        self.undo_button.hide()
        try:
            undone, why = undo_records(records)
        except RuntimeError:
            undone, why = 0, '原来的工程已经关闭，请在当前工程用 Ctrl+Z 检查修改。'
        if why:
            self.say(bunny_persona.BunnyReply(lines=[f'撤回了 {undone} 步，后面的兔白不敢动～', why], mood='sorry'))
        elif any(getattr(record,'after_undo',None) for record in records):
            self.say(bunny_persona.BunnyReply(lines=['工作台已撤销，磁盘上仍是上次保存的版本。']))
        else:
            self.say(bunny_persona.BunnyReply(lines=['都撤回去啦，跟兔白动手之前一样～'], mood='happy'))
        self._history.append({'role': 'user', 'content': f'（小兔纸按了「撤销兔白刚才做的」：撤回了 {undone} 步）'})

    # ------------------------------------------------------------ subtasks (2026-11-22)
    def _start_next_subtask(self):
        """The next queued subtask starts with a clean context: system prompt, the user's words, its goal."""
        sub = self._sub_queue.pop(0)
        self._sub = sub
        sees = vision_state(self.settings)[0]
        from . import bunny_subtasks
        from .bunny_lore import CORE
        question = bunny_subtasks.question_text(sub, getattr(self, '_question', ''))
        self._turn_messages = bunny_persona.build_messages(
            question, features=self.features, core=CORE, entries=self._knowledge_for(sub.goal),
            state={**app_state(self.window_, self.ready), **self._here}, history=[], hidden_tools=() if sees else ('look_screen',),
            inner=self.inner_state(''))
        self._question_at = len(self._turn_messages) - 1
        self._tool_rounds = 0
        self._format_retried = False
        self._rounds_closed = False
        self._sub_progress(f'开始{sub.status().split("」")[0]}」')
        self._start_worker(self._turn_messages)

    def _queue_subtasks(self, calls) -> list[str]:
        """Queue this round's run_subtask calls (they start once the round's other tools are done);
        the receipts of the ones refused."""
        from . import bunny_subtasks
        from .bunny_tools import ToolError, call_text
        refused = []
        if not calls:
            return refused
        if getattr(self, '_sub', None) is not None:
            return [f'- {call_text(name, args)}：没做成。子任务里不能再分子任务，直接做这一步' for name, args in calls]
        room = bunny_subtasks.MAX_PER_QUESTION - getattr(self, '_sub_count', 0)
        for position, (name, args) in enumerate(calls):
            if position >= room:
                refused.append(f'- {call_text(name, args)}：没做成。一题最多 {bunny_subtasks.MAX_PER_QUESTION} 个子任务')
                continue
            try:
                sub = bunny_subtasks.from_call(args, getattr(self, '_sub_count', 0) + 1, 0)
            except ToolError as exc:
                refused.append(f'- {call_text(name, args)}：没做成。{exc}')
                continue
            self._sub_count = getattr(self, '_sub_count', 0) + 1
            self._sub_queue = [*getattr(self, '_sub_queue', []), sub]
        for sub in getattr(self, '_sub_queue', []):
            sub.total = self._sub_count
        return refused

    def _sub_answered(self, reply, text: str):
        sub = self._sub
        if not reply.structured and not sub.format_retried:
            sub.format_retried = True
            self._turn_messages = [*self._turn_messages, *bunny_persona.format_retry_messages(text)]
            self._start_worker(self._turn_messages)
            return
        calls = tuple(call for call in reply.tools if call[0] != 'run_subtask')
        if calls and sub.rounds < sub.max_rounds and not sub.over():
            sub.rounds += 1
            self._run_tools(reply, self._reply_turn(reply))    # a run_subtask inside is refused there
            return
        if calls:
            sub.stopped = sub.over() or f'轮数上限（{sub.max_rounds} 轮）'
        sub.final = ' '.join(str(line) for line in reply.lines)[:400]
        self._turn_messages = [*self._turn_messages, self._reply_turn(reply)]
        self._finish_subtask()

    def _finish_subtask(self):
        from . import bunny_context, bunny_subtasks
        sub, self._sub = self._sub, None
        if sub is None:
            return
        start = getattr(self, '_question_at', 0)
        rounds = bunny_context.split_rounds(self._turn_messages[start + 1:])
        line = bunny_subtasks.result_line(sub, rounds)
        self._sub_results.append(line)
        self.action_log.append(line)
        self._sub_progress(('✓ ' if not sub.stopped else '… ') + line[2:].split('。用了')[0]
                           .replace('run_subtask(goal=', '子任务「').replace(')：', '」：'))
        if self._sub_queue:
            self._start_next_subtask()
            return
        parent, self._sub_parent = self._sub_parent, None
        results, self._sub_results = list(self._sub_results), []
        self._sub_status = ''
        self._turn_messages = parent['messages']
        self._question_at = parent['question_at']
        self._tool_rounds = parent['tool_rounds']
        self._format_retried = parent['format_retried']
        self._rounds_closed = parent['rounds_closed']
        self._continue_tool_turn(parent['turn'], [*parent['receipts'], *results], parent['background'],
                                 parent['images'])

    def _sub_progress(self, text: str):
        """A subtask's progress in the chat: a quiet line in the thread, the status beside the thinking dots."""
        self._sub_status = getattr(self, '_sub', None).status() if getattr(self, '_sub', None) is not None else ''
        import html
        if self.mode == 'thread' and getattr(self, 'thread', None) is not None:
            muted = self.theme.text_muted
            self.thread.add_bubble('bunny', f'<span style="color:{muted}">{html.escape(text)}</span>')
            self.thread.scroll_to_end()
        self._think_tick()

    def _time_budget(self) -> float:
        """Seconds one question may take before she answers from what she has (2026-11-22).

        User report: she "kept thinking" on a question she could not crack; rounds were bounded but a
        round at deep thinking takes minutes, so the user waited with nothing but dots.
        """
        from .bunny_progress import SECONDS
        return SECONDS

    def _time_left(self) -> float:
        progress=getattr(self,'_progress',None)
        return progress.left() if progress else self._time_budget()

    def _round_limit(self) -> int:
        from .bunny_progress import LIMIT
        return LIMIT

    def _web_budget(self, calls):
        """2026-11-16: at most WEB_PER_QUESTION web_search / read_page per question; (kept calls, receipts)."""
        from .bunny_harness_tools import WEB_PER_QUESTION
        kept, refused = [], []
        for name, args in calls:
            if name in ('web_search', 'read_page'):
                if getattr(self, '_web_calls', 0) >= WEB_PER_QUESTION:
                    refused.append(f'- {name}()：没查。这一题上网已经 {WEB_PER_QUESTION} 次了，照已经查到的回答')
                    continue
                self._web_calls = getattr(self, '_web_calls', 0) + 1
            kept.append((name, args))
        return kept, refused

    def _run_tools(self, reply, turn, *, confirmed=False, prior_receipts=(), prior_images=()):
        """Agent step 1 (2026-11-15): her 🟢 tools run now; the receipts and the new moment go back to her."""
        from . import bunny_permissions
        from .bunny_tools import edit_context, run_turn, split_calls
        from . import bunny_hands,bunny_progress
        if not prior_receipts and not confirmed:
            self._progress.executing = None
            bunny_progress.plan_steps(self,reply.tools)
        if not prior_receipts and not confirmed and getattr(self, '_sub', None) is None and bunny_hands.review(self,reply,turn):
            return
        if not prior_receipts:
            self._progress.executing = reply.tools
            self._tool_rounds = getattr(self, '_tool_rounds', 0) + 1
        self._tool_started = time.monotonic()
        words = list(dict.fromkeys(TOOL_WORDS.get(name, str(args.get('name') or name)[:30]) for name, args in reply.tools))
        planned = bunny_progress.labels(self.window_,reply.tools)
        if planned:
            words = [v[2] for v in planned]
        elif any(n=='local_mcp' for n,_ in reply.tools):
            words = ['读取工作台']
        self._work_status = '正在' + '、'.join(words[:3])[:48] if words else ''
        if any(name == 'start_task' for name, _args in reply.tools):
            self._task_mode = True                   # 2026-11-16: a bigger job, more rounds for this question
        if any(name in UI_TOOLS for name, _args in reply.tools):
            self._ui_mode = True                     # 2026-11-17: working the screen step by step
        permissions = bunny_permissions.load()
        calls, web_refused = self._web_budget(reply.tools)
        web_refused += self._queue_subtasks([call for call in calls if call[0] == 'run_subtask'])
        calls = [call for call in calls if call[0] != 'run_subtask']
        # A later disk save must observe any earlier MCP edit, not race ahead of the worker.
        rest = []
        background_seen = False
        for i,call in enumerate(calls):
            if split_calls([call], None if confirmed else permissions)[1]:
                background_seen = True
            elif background_seen:
                rest, calls = calls[i:], calls[:i]
                break
        now, background = split_calls(calls, None if confirmed else permissions)
        if confirmed and background:
            from copy import deepcopy
            self._approved_background = self._generation, deepcopy(background)
        # 2026-11-16: at most MAX_SHOTS pictures per question (each one is sent to her AI).
        over, kept = 0, []
        for call in now:
            if call[0] == 'look_screen':
                if getattr(self, '_shots', 0) >= MAX_SHOTS or any(c[0] == 'look_screen' for c in kept):
                    over += 1                        # one per round, MAX_SHOTS per question
                    continue
                self._shots = getattr(self, '_shots', 0) + 1
            kept.append(call)
        now = kept
        if self.mascot is not None:                  # C2 / C1: a push for doing, the magnifier for looking up
            self.mascot.play('push' if now else 'search')
            if background:
                self.mascot.stick('magnifier')
        studio = self.window_.built_page('studio') if hasattr(self.window_, 'built_page') else None
        prior = getattr(studio, '_refine_task', None)
        prior_save = getattr(studio, '_bunny_formal_save', None)
        result = run_turn(self.window_, now, permissions, confirmed=confirmed)
        from .bunny_ui_control import take_press
        press = take_press(self.window_)
        result.receipts += [f'- look_screen()：没截。一轮只截一张、一题最多 {MAX_SHOTS} 张，照已经看到的回答'] * over
        result.receipts += web_refused
        images = result.images
        if images:
            self._show_shot(images[-1])
        receipts, later = result.receipts, result.later
        if result.pending and not self._pending_edits:
            self._pending_context = edit_context(self.window_)
        for call in result.pending:                     # the same edit asked again in a later round waits once
            if call not in self._pending_edits:
                self._pending_edits = [old for old in self._pending_edits if not covered_by(old, call)]
                self._pending_edits.append(call)
        self._undo_batch = [*self._undo_batch, *result.undo]
        # 2026-11-17 (universal control): a window she opens appears now, while her next request is on
        # its way, so the next round can see and work inside it (before, it waited for her last words and
        # a multi-step task such as "open settings, change X, save" could never get past the first step).
        soon = [call for call in later if call[0] in OPEN_MID_TURN]
        self._later = [*getattr(self, '_later', []), *[call for call in later if call not in soon]]
        if soon:
            self._open_later(soon)
        self.action_log.extend(line for line in receipts)
        self._log([line for line in receipts if '还没做' not in line], result.undo)
        receipts = [*prior_receipts, *receipts]
        images = [*prior_images, *images]
        from .bunny_mcp import late_waiting
        generation = self._generation

        def go_on():
            # A press the locks refuse takes back every step since it: nothing else of hers may be written meanwhile, and
            # whether the rest runs is decided by how the press ended (2026-12-23).
            if generation != self._generation:
                return
            if late_waiting(self.window_):
                QTimer.singleShot(30, self, go_on)
                return
            self._after_gui_tools(reply, turn, now, background, rest, self._late_told(receipts), images, confirmed,
                                  studio, prior, prior_save, press)
        go_on()

    def _late_told(self, receipts):
        """What a lock took back is not done, whatever was said before."""
        from .bunny_mcp import late_refused
        told = late_refused(self.window_, receipts)
        self.action_log.extend(line for line in told if line not in receipts)
        for before, now in zip(receipts, told):         # 「兔白做过什么」 had it as done
            entry = next((entry for entry in reversed(self.log_entries) if before in entry['receipts']), None)
            if now != before and entry is not None:
                entry['receipts'][entry['receipts'].index(before)] = now
        return told

    def _after_gui_tools(self, reply, turn, now, background, rest, receipts, images, confirmed, studio, prior, prior_save,
                         press):
        from . import bunny_progress
        if any('：没做成。' in line for line in receipts):
            skipped = [item[0] if isinstance(item, tuple) else item for item in background] + [name for name, _ in rest]
            receipts.extend(f'- {name}：前一步失败，未执行' for name in skipped)
            background, rest = [], []
        if rest:
            from .bunny_hands import continue_mixed
            return continue_mixed(self,reply,turn,background,rest,receipts,images,confirmed)
        task = getattr(studio, '_refine_task', None)
        save = getattr(studio, '_bunny_formal_save', None)
        if save is not None and save is not prior_save and any(name == 'save_project' for name, _ in now):
            generation = self._generation
            deadline = time.monotonic() + 45

            def after_save():
                if generation != self._generation:
                    return
                if save['project'] is not studio.project:
                    self._cancel_reply()
                    return
                if save['state'] == 'pending' and time.monotonic() < deadline:
                    QTimer.singleShot(250, self, after_save)
                    return
                verified = save['state'] == 'saved' and bunny_progress.saved_matches(studio)
                if verified:
                    from .bunny_readback import bind_save_undo
                    bind_save_undo(studio,save,self._undo_batch)
                report = ('- save_project：正式保存完成。' if verified else
                          '- save_project：没有确认保存成功。' + (save['error'] or '等待超时。'))
                self.action_log.append(report)
                self._continue_tool_turn(turn, [*receipts, report], background, images)

            QTimer.singleShot(0, self, after_save)
            return
        if any(name == 'ai_refine' for name, _ in now) and task is not None and task is not prior:
            self._following_subtitle_task = task
            generation = self._generation

            def after_refine():
                if generation != self._generation:
                    return
                if task.ended is None:
                    QTimer.singleShot(400, self, after_refine)
                    return
                if task.cancelled or task.project is not studio.project:
                    self._cancel_reply()
                    self.say(bunny_persona.BunnyReply(lines=[
                        '断句任务已取消。' if task.cancelled else '当前工程已切换，本次任务已结束。']))
                    return
                self._following_subtitle_task = None
                def resume():
                    counts = task.counts()
                    end = '已取消' if task.cancelled else '已结束'
                    report = (f'- ai_refine：{end}，任务 ID {task.task_id}。'
                              f'已校验 {counts.get("validated", 0)}，无需修改 {counts["unchanged"]}，'
                              f'实际应用 {counts["applied"]}，已保存核验 {counts.get("saved_verified", 0)}，'
                              f'待修复 {counts["failed"]+counts["review"]}，取消 {counts["cancelled"]}。')
                    self.action_log.append(report)
                    self._continue_tool_turn(turn, [*receipts, report], background, images)

                # A paid inference grant never grants a file write.
                resume()

            QTimer.singleShot(0, self, after_refine)
            return
        if press is not None:                        # 2026-12-15: she re-opened the settings and saved twice
            generation = self._generation

            def after_press():
                if generation != self._generation:
                    return
                if press.waiting():
                    QTimer.singleShot(30, self, after_press)
                    return
                if press.accepted:
                    if press.saves:
                        self._progress.saved.add(press.place)
                    last = max((i for i, line in enumerate(receipts) if line.startswith('- ui_press(')), default=-1)
                    receipts[last] += press.outcome()
                self._continue_tool_turn(turn, receipts, background, images)

            QTimer.singleShot(0, self, after_press)
            return
        self._continue_tool_turn(turn, receipts, background, images)

    def _continue_tool_turn(self, turn, receipts, background, images):
        receipts = self._late_told(receipts)
        if getattr(self, '_sub_queue', None) and getattr(self, '_sub', None) is None:
            # 2026-11-22: her subtasks run now, each in a clean context; this round goes on with their results.
            self._sub_parent = {'turn': turn, 'receipts': list(receipts), 'background': background, 'images': images,
                                'messages': self._turn_messages, 'question_at': getattr(self, '_question_at', -1),
                                'tool_rounds': getattr(self, '_tool_rounds', 0),
                                'format_retried': getattr(self, '_format_retried', False),
                                'rounds_closed': getattr(self, '_rounds_closed', False)}
            self._start_next_subtask()
            return
        from .bunny_native import state_delta
        state_text = ''
        if not any(isinstance(item, tuple) and item[0] == 'local_mcp' for item in background):
            current = app_state(self.window_, self.ready)
            state_text = state_delta(getattr(self, '_last_tool_state', {}), current)
            self._last_tool_state = current
        told = getattr(getattr(self, '_progress', None), 'tool_lines', ())
        if told and getattr(self, '_sub', None) is None:
            state_text += '\n你这一题已经说过、对方也看到了：' + ' / '.join(sorted(told)) + '。接着往下说，不要换个说法再讲一遍。'
        if background and getattr(self,'_sub',None) is None and any(
                isinstance(item,tuple) and item[0] in ('local_mcp','external_call') or
                bool(receipts) and self._undo_batch for item in background):
            from .bunny_hands import continue_mixed
            approved = getattr(self,'_approved_background',None)==(self._generation,background)
            return continue_mixed(self,None,turn,background,[],receipts,images,approved)
        if background:
            # The slow reads run on the worker beside the next request; it hands back one result turn.
            self._turn_messages = [*self._turn_messages, turn]
            self._start_worker(self._turn_messages, receipts=receipts, background=background, state_text=state_text,
                               images=images)
            return
        if getattr(self, '_native_session', None) is not None:
            self._native_session.receipts = list(receipts)
        from .bunny_progress import FAIL
        if any(FAIL.search(r) for r in receipts):
            state_text += '\n有步骤失败。核对已做的部分，只对失败步骤换一种合法做法，不能绕过权限。'
        result = bunny_persona.tool_results_message(receipts, state_text)
        if getattr(self, '_sub', None) is None:      # a subtask's rounds stay out of the saved chat
            self._history.append(result)
        self._turn_messages = [*self._turn_messages, turn, result]
        from . import bunny_progress
        if getattr(self,'_progress',None) and not getattr(self,'_sub',None):
            import json
            payload = json.loads(turn['content'])
            calls = getattr(self._progress,'executing',None) or [
                (item['name'],item.get('args',{})) for item in payload.get('tools',[])]
            self._progress.executing = None
            bunny_progress.confirm_steps(self,calls,receipts)
            if bunny_progress.redirect(self):
                return
            if not self._progress.observe(receipts,repr(current)):
                bunny_progress.stalled(self)
                return
        from .bunny_vision import with_images
        # The picture goes with this one request; later rounds and the saved chat keep only the words.
        self._start_worker([*self._turn_messages[:-1], with_images(result, images)] if images else self._turn_messages)

    def _show_shot(self, shot):
        """The picture she just took, small, so the user sees what was sent (2026-11-16)."""
        self._show_picture(shot, str(tr('兔白看了这张画面；只发给你设置的 AI，没有存到电脑上')))

    def _show_picture(self, shot, caption: str):
        """A picture sent to her AI, small: her screenshot, or one the user pasted (2026-11-17)."""
        from PySide6.QtGui import QPixmap
        pixmap = QPixmap.fromImage(shot.thumbnail) if shot.thumbnail is not None else QPixmap()
        if pixmap.isNull():
            return
        if self.mode == 'thread':
            self.thread.add_picture(pixmap, caption)
            return
        self.shot_label.setToolTip(caption)
        self.shot_label.setPixmap(pixmap)
        self.shot_label.setFixedSize(pixmap.deviceIndependentSize().toSize())
        self.shot_label.show()
        self.relayout()

    def _open_later(self, calls=None):
        """Windows her tools opened wait until her answer is on screen (their modal loops); ``calls``:
        the ones that open now, mid-turn (``OPEN_MID_TURN``, 2026-11-17)."""
        if calls is None:
            later, self._later = list(getattr(self, '_later', [])), []
        else:
            later = list(calls)
        if not later:
            return
        from .bunny_tools import TOOLS, run_later
        from . import bunny_permissions
        generation = self._generation

        def open_all():
            for name, args in later:
                if generation != self._generation or bunny_permissions.refusal(TOOLS[name], bunny_permissions.load()):
                    return
                try:
                    run_later(self.window_, name, args)
                except Exception as exc:  # noqa: BLE001 - said, not raised
                    self.say(bunny_persona.BunnyReply(lines=['呜哇，窗口没打开……', str(exc)[:60]], mood='sorry'))
        QTimer.singleShot(400, open_all)

    def _failed(self, generation: int, message: str):
        if generation != self._generation:
            return
        if getattr(self, '_sub', None) is not None:  # a subtask's request failed: it ends, the main question goes on
            self._sub.stopped = 'AI 请求失败：' + ' '.join(str(message).split())[:60]
            self._finish_subtask()
            return
        progress = getattr(self, '_progress', None)
        from .bunny_native import BAD_CALL_SAID
        if progress and progress.completed:
            from . import bunny_progress
            bunny_progress.status(self, '后面那步我没弄对，先停在这。' if message == BAD_CALL_SAID else
                                  '后面的请求没接通，我没再往下做。')
            return
        self._set_busy(False)
        if self._undo_batch:
            self._last_undo, self._undo_batch = list(self._undo_batch), []
            self._show_undo = True
        del self._history[getattr(self, '_turn_start', len(self._history)):]   # the whole unanswered question
        if message == BAD_CALL_SAID:                 # her AI answered; only the step was wrong
            self.say(bunny_persona.BunnyReply(lines=[message], mood='sorry'))
            return
        short = message if len(message) <= 60 else message[:59] + '…'
        self.say(bunny_persona.BunnyReply(lines=['呜哇，兔白没连上 AI 脑袋……', short or '等一下再问问看？'],
                                          offer_open='text_ai' if 'text_ai' in self.keys else '', mood='sorry'))
        if self.mascot is not None:                  # C5: her glasses fog up
            self.mascot.play('fog')
            self.mascot.stick('sweat')

    # ------------------------------------------------------------ round 4 (2026-11-16)
    def set_steps(self, steps, now: int = 0):
        """The goal she walks the user through, as a small checklist above her words."""
        import html
        self.steps = tuple(steps or ())
        self.step_now = max(0, min(int(now or 0), len(self.steps)))
        if not self.steps:
            self.steps_label.hide()
            self.relayout()
            return
        accent = self._colors['accent']
        parts = []
        for index, step in enumerate(self.steps):
            name = html.escape(step)
            if index < self.step_now:
                parts.append(f'<span style="color:{self.theme.text_muted}">✓ {name}</span>')
            elif index == self.step_now:
                parts.append(f'<b style="color:{accent}">▶ {index + 1}. {name}</b>')
            else:
                parts.append(f'{index + 1}. {name}')
        self.steps_label.setText('　'.join(parts))
        self.steps_label.setToolTip(str(tr('兔白带你一步步做：做完这一步，她会接着讲下一步')))
        self.steps_label.show()
        self.relayout()

    def refresh_suggestions(self):
        """Two or three things worth asking right here, as buttons above the input."""
        layout = self.suggest_row.layout()
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()               # gone now: deleteLater alone left the old words under the new
                item.widget().deleteLater()
        # 2026-11-17 (user): after every answer, like a galgame's choices — they stay beside 「帮我做」 /
        # 「带我去」 too; typing her anything else in the input works as always.
        shown = [] if (self.busy or self._pending or self._pending_edits or not self.ready) else (
            list(getattr(self, '_ai_suggest', ())) or suggestions(self.window_))
        for number, words in enumerate(shown):
            value = str(tr(words))
            if self.mode == 'thread':
                button = ChatButton(value, role='cell' if number else 'rose', height=38, size=15, pad=16)
            else:
                button = QPushButton(f'{CHOICE_MARK}{value}')
                button.setStyleSheet(self.sheet)
            button.setObjectName('bunnySuggest')
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus if self.mode == 'thread' else Qt.FocusPolicy.NoFocus)
            button.setToolTip(str(tr('点一下就等于对兔白说这句；也可以自己在下面打字')))
            button.clicked.connect(lambda _checked=False, said=value: self.ask_now(said))
            layout.addWidget(button)
        self.suggest_row.setVisible(bool(shown))
        if self.mode == 'thread':
            self._sync_tail()
        elif getattr(self, 'mascot', 0) != 0:
            self.relayout()

    def ask_now(self, question: str):
        self.input.setText(question)
        self.send()

    def _log(self, receipts, undo, pressed: bool = False):
        if not receipts:
            return
        self.log_entries.append(dict(at=time.strftime('%H:%M'), question=self._question, receipts=list(receipts),
                                     undo=[record for record in undo if record is not None], undone=False,
                                     pressed=pressed))

    def show_log(self):
        """「兔白做过什么」: every action of hers this time, each with its own undo where she can."""
        from PySide6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QVBoxLayout
        dialog = QDialog(self.window_)
        dialog.setObjectName('bunnyLog')
        dialog.setWindowTitle(str(tr('兔白做过什么')))
        dialog.resize(520, 420)
        th, fam = self.theme, f'font-family: "{self.family}";' if self.family else ''
        dialog.setStyleSheet(
            f"QDialog#bunnyLog {{ background: {th.surface_elevated}; }}"
            f"QDialog#bunnyLog QLabel {{ {fam} color: {th.text_muted}; font-size: 13px; }}"
            f"QListWidget#bunnyLogList {{ {fam} background: {th.surface}; color: {th.text}; border: 1px solid {th.border};"
            f" border-radius: 12px; padding: 6px; font-size: 14px; }}"
            f"QListWidget#bunnyLogList::item {{ padding: 8px; border-radius: 8px; }}"
            f"QListWidget#bunnyLogList::item:selected {{ background: {_rgba(th.accent, 0.18)}; color: {th.text}; }}"
            f"QDialog#bunnyLog QPushButton {{ {fam} background: {_rgba(th.accent, 0.16)}; color: {th.accent}; border: 0;"
            f" border-radius: 13px; padding: 0 16px; min-height: 28px; font-size: 14px; }}"
            f"QDialog#bunnyLog QPushButton:disabled {{ color: {th.text_muted}; background: {th.surface}; }}")
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        listing.setObjectName('bunnyLogList')
        listing.setWordWrap(True)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        listing.setTextElideMode(Qt.TextElideMode.ElideNone)
        listing.setResizeMode(QListWidget.ResizeMode.Adjust)
        layout.addWidget(listing, 1)
        note = QLabel()
        note.setWordWrap(True)
        layout.addWidget(note)
        row = QHBoxLayout()
        undo = QPushButton(str(tr('撤销这一项')))
        undo.setObjectName('bunnyLogUndo')
        close = QPushButton(str(tr('关闭')))
        row.addStretch(1)
        row.addWidget(undo)
        row.addWidget(close)
        layout.addLayout(row)

        def fill():
            listing.clear()
            for index, entry in reversed(list(enumerate(self.log_entries))):
                head = f'{entry["at"]}  ' + (str(tr('（按了「帮我做」）')) if entry['pressed'] else (entry['question'][:30] or ''))
                said = '\n'.join('· ' + plain_receipt(line)[:90] for line in entry['receipts'])
                tail = str(tr('（已撤销）')) if entry['undone'] else ''
                item = QListWidgetItem(f'{head}{tail}\n{said}')
                item.setData(Qt.ItemDataRole.UserRole, index)
                listing.addItem(item)
            if not self.log_entries:
                note.setText(str(tr('这次还没有动手做过什么。')))
            elif listing.currentRow() < 0:
                listing.setCurrentRow(0)
            pick()

        def pick():
            item = listing.currentItem()
            entry = self.log_entries[item.data(Qt.ItemDataRole.UserRole)] if item is not None else None
            undo.setEnabled(bool(entry and entry['undo'] and not entry['undone']))

        def take_back():
            from .bunny_tools import undo_records
            item = listing.currentItem()
            if item is None:
                return
            entry = self.log_entries[item.data(Qt.ItemDataRole.UserRole)]
            try:
                undone, why = undo_records(entry['undo'])
            except RuntimeError:
                undone, why = 0, str(tr('原来的工程已经关闭了'))
            if not why:
                entry['undone'] = True
                if self._last_undo == entry['undo']:
                    self._last_undo = []
                    self.undo_button.hide()
            note.setText(why or str(tr('撤回了 {count} 步。')).format(count=undone))
            self._history.append({'role': 'user', 'content': f'（小兔纸在「兔白做过什么」里撤销了一项：撤回 {undone} 步）'})
            fill()
        listing.currentItemChanged.connect(lambda *_args: pick())
        undo.clicked.connect(take_back)
        close.clicked.connect(dialog.accept)
        fill()
        self._log_dialog = dialog
        dialog.show()
        return dialog

    def watch_tick(self):
        """Once a second: tell how her AI 断句 went, and follow the user to another project's chat."""
        page = _built_studio(self.window_)
        if page is not None and getattr(page, '_bunny_refine_watch', None) and not self.busy:
            from .bunny_subtitle_tools import refine_report
            lines = refine_report(page)
            if lines:
                reply = bunny_persona.BunnyReply(lines=lines, mood='happy')
                from . import bunny_permissions
                if bunny_permissions.load()['read_subtitles']:
                    self._history.append(self._reply_turn(reply))
                self.say(reply)
        if page is not None and getattr(page, '_bunny_puppet_watch', None) and not self.busy:
            from .bunny_puppet_tools import report as puppet_report
            lines = puppet_report(page)
            if lines:
                reply = bunny_persona.BunnyReply(lines=lines, mood='happy')
                self._history.append(self._reply_turn(reply))
                self.say(reply)
        if not self.busy and not self._pending and not self.typer.running:
            self._sync_chat_context()
            self._watch_side()

    def _sync_chat_context(self):
        from . import bunny_memory, bunny_permissions
        values = bunny_permissions.load()
        token = (values['keep_chat'], values['remember'], bunny_memory.CHAT_EPOCH)
        key = self._project_key()
        if key != self._chat_key or token != getattr(self, '_chat_token', None):
            self._save_chat()
            self._restore_chat(key)

    def _project_key(self) -> str:
        page = _built_studio(self.window_)
        project = getattr(page, 'project', None)
        if project is None:
            return 'home'
        session = getattr(page, 'session', None)
        return str(getattr(session, 'project_path', '') or getattr(project, 'project_id', '') or 'project')

    def _restore_chat(self, key: str) -> bool:
        """This project's chat from last time (when kept); True when there was one."""
        from . import bunny_memory, bunny_permissions
        self._chat_key = key
        values = bunny_permissions.load()
        self._chat_token = (values['keep_chat'], values['remember'], bunny_memory.CHAT_EPOCH)
        items = bunny_memory.load_chat(key) if values['keep_chat'] and values['remember'] else []
        self._pending_edits = []
        self._last_undo = []
        self._set_do(())
        self.undo_button.hide()
        if hasattr(self, 'typer'):
            self.typer.stop()
        self._pending = []
        self._said_now = []
        self._detail_after = ()
        self._memo_rows = []
        self.transcript = list(items)
        self._transient_rows = set()
        self._persist_current = True
        self._history = history_from(items)
        if getattr(self, '_progress', None):
            self._progress.cue_anchor = None
        self._hands_pending = None
        self._native_traces = {}
        self._native_puppets = None
        self._huazi = None
        self._tricked = False                        # a new chat: the cat-girl act works once more
        self._uneasy = 0
        self._since_meme = bunny_persona.MEME_GAP
        self._ai_suggest = ()
        if getattr(self, '_attachments', None):
            self._drop_attached()                    # attachments waiting for the old chat are not sent to this one
            self.shot_label.hide()
        self.set_steps((), 0)
        if self.mode == 'thread':
            self._apply_mode()
        return bool(items)

    def _save_chat(self):
        if getattr(self, 'stand_in', None) is not None:
            return                                   # the tutorial's demo conversation is not kept
        from . import bunny_memory, bunny_permissions
        values = bunny_permissions.load()
        token = (values['keep_chat'], values['remember'], bunny_memory.CHAT_EPOCH)
        if self._chat_key is None or not all(token[:2]) or token != getattr(self, '_chat_token', None):
            return
        transient = getattr(self, '_transient_rows', set())
        persisted = [item for idx, item in enumerate(self.transcript) if idx not in transient]
        if not any(who == 'user' for who, _text in persisted):
            return                                   # only her greeting: nothing worth keeping
        try:
            page = self.window_.built_page('studio') if hasattr(self.window_, 'built_page') else None
            task = getattr(page, '_refine_task', None)
            verified = ((task.task_id,) if task is not None and task.project is getattr(page, 'project', None)
                        else ())
            bunny_memory.save_chat(self._chat_key, persisted, verified_ids=verified)
        except OSError:
            pass

    def new_conversation(self):
        """「新对话」 (2026-11-16, user): this project's chat is gone — on screen and in what is sent with the next
        question. 2026-12-21: it is put away under 「以前的」 instead of being deleted (「兔白权限」 clears them all).
        A question still on its way is dropped; edits waiting for 「帮我做」 are dropped too. What she remembers,
        the knowledge base, recipes and 「兔白做过什么」 stay."""
        from . import bunny_memory
        self._awake()
        self._asked = False
        self._answer_shown_at = None                 # no answer on screen to keep any more
        self._generation += 1                        # an answer still on its way is ignored
        if self.busy:
            self._cancel_reply()
        self.typer.stop()
        self._clear_thinking()
        self._save_chat()
        key = self._project_key()
        try:
            put_away = bunny_memory.put_chat_away(key)
        except OSError:
            put_away = False
        self._restore_chat(key)                      # nothing saved now: an empty chat
        self._show_pending = self._show_undo = False
        self.do_button.hide()
        self._set_offer('')
        self.suggest_row.hide()
        self.shot_label.hide()
        self.input.clear()
        self.flipped = False
        self.set_quote('')
        self.say(bunny_persona.BunnyReply(lines=[str(tr('好～重新开始！')), *(
            [str(tr('刚才那段收在「以前的」里，记住的习惯和知识库还在。'))] if put_away else [])], mood='happy'))

    def ask_about(self, number: int, text: str):
        """「问兔白这条」 from a subtitle's right-click menu: the question starts with that line."""
        self.input.setText(str(tr('第 {number} 条「{text}」：')).format(number=number, text=text[:30]))
        self.input.setFocus()
        self.input.end(False)

    def close_chat(self):
        if self.isVisible():
            from . import bunny_events, bunny_visibility_motion as motion
            if not bunny_events.auto_visible(self.window_):
                motion.depart(self.window_, self.mascot)
        self._remove_resident_still()
        if self._report_attachment is not None:
            self._report_attachment.set()
            self._report_attachment = None
        self._save_chat()
        self._generation += 1
        if self.busy:
            self._cancel_reply()
        self.typer.stop()
        self.thread.clear()                         # drawings let their pages go
        self._think.stop()
        self._beat.stop()
        self.voice.close()
        self.spotlight.hide()
        from shiboken6 import isValid
        for spot in self.__dict__.pop('_spots', {}).values():     # outlines made for dialogs (2026-11-22)
            if isValid(spot):
                spot.hide()
                spot.deleteLater()
        if self.errands is not None:
            self.errands.close()
        if self.puck is not None:
            self.puck.close()
        try:
            self.window_.removeEventFilter(self)
        except RuntimeError:
            pass
        if getattr(self.window_, '_bunny_chat', None) is self:
            self.window_._bunny_chat = None
        if self.window_.__dict__.get('_bunny_chat_pending') is self:
            del self.window_._bunny_chat_pending
        self.hide()
        self.closed.emit()
        self.spotlight.deleteLater()
        self.deleteLater()


def plain_receipt(line: str) -> str:
    """A tool receipt in her words: what happened, without the call itself."""
    _call, _sep, said = str(line).partition('：')
    said = said.replace('成功。', '', 1).replace('没做成。', '没做成：', 1).strip()
    return said or str(line).lstrip('- ')


def suggestions(window) -> list:
    """What is worth asking right here, before she has said her own next steps (2026-11-16).

    2026-11-17 (user): two things to do next, not a generic "how does this page work"; once she has
    answered, her ``suggest`` replaces these (``refresh_suggestions``)."""
    page = current_page(window)
    from .bunny_tools import _built, refine_failed_ids
    studio = _built(window, 'studio')
    project = getattr(studio, 'project', None) if page == '字幕工作台' else None
    if project is not None:
        picks = []
        if refine_failed_ids(project):
            picks.append('把失败的断句补齐')
        picks.append('帮我检查字幕')
        from .bunny_subtitle_tools import learned_summary
        try:
            learned = learned_summary(studio)
        except Exception:  # noqa: BLE001
            learned = ''
        picks.append('把我常改的字全片改掉' if learned else '帮我导出成视频')
        return picks[:2]
    if page == '字幕工作台':               # the project library: no project open yet
        return ['帮我打开最近的工程', '打开最近一次识别结果']
    if page == '识别完成的结果页':
        return ['这次结果有问题吗？', '帮我打开字幕工作台']
    if page == '识别记录':
        return ['打开最近一次识别结果', '上次识别为什么失败？']
    if page == '首页':
        return ['我该怎么开始？', '打开最近一次识别结果']
    if page == '模型工坊':
        return ['我该下载哪个模型？', '我的电脑能用本机识别吗？']
    if page == '术语库':
        return ['帮我检查词库', '帮我补一些新词']
    return ['我现在该做什么？', '打开最近一次识别结果']


def _short_detail(rows) -> list:
    kept, left = [], DETAIL_HISTORY_CHARS
    for row in rows:
        if left <= 0:
            break
        kept.append(row[:left])
        left -= len(row)
    return kept


def history_from(items) -> list:
    """A saved chat back into what the AI sees: the user's words, her lines as one answer each time."""
    history, lines, detail, pictures = [], [], [], {}

    def answer():
        data = {'lines': lines}
        if detail:
            data['detail'] = _short_detail(detail)
        return {'role': 'assistant', 'content': json.dumps({**data, **pictures}, ensure_ascii=False)}

    for who, text in items:
        if who == 'user':
            if lines:
                history.append(answer())
            lines, detail, pictures = [], [], {}
            history.append({'role': 'user', 'content': bunny_persona.own_words(text)})
        elif who == 'detail':
            detail += text.split('\n')
        elif who in ('card', 'draw'):
            from .bunny_draw_data import picture_note
            pictures[who] = picture_note(who, text)
        else:
            lines.append(text)
    if lines:
        history.append(answer())
    return history


def ask_about_cue(window, cue_id: str) -> BunnyChat | None:
    """The workbench's 「问兔白这条」: open her chat with that subtitle in the question."""
    from .bunny_tools import _built, _cues
    page = _built(window, 'studio')
    project = getattr(page, 'project', None)
    if project is None:
        return None
    cues = _cues(project)
    number = next((index for index, cue in enumerate(cues, 1) if cue.id == cue_id), 0)
    if not number:
        return None
    chat = open_bunny_chat(window)
    chat.ask_about(number, cues[number - 1].text)
    return chat


def random_first_errand() -> float:
    import random
    from .bunny_errands import FIRST_S
    return random.uniform(*FIRST_S)


ENTRANCE_HOLD_S = 3.0


def _publish_resident(window, chat, started, on_ready=None):
    if window.__dict__.get('_bunny_chat_pending') is chat:
        del window._bunny_chat_pending
    chat._startup_steps = None
    if started:
        window._bunny_chat = chat
        chat._resident_suppressed = False
        chat._sync_owner_visibility()
        # The project may have opened and closed between the two undock yields.
        if (chat.collapsed and not chat._owner_suspended and chat.puck is not None
                and not chat.puck.docked and not chat.puck.carrier.isVisible()):
            chat.puck.resume()
        if chat._initial_mode_steps is not None:
            QTimer.singleShot(0, chat, chat._advance_initial_mode)
        from ..design import frame_clock
        frame_clock.hold_motion(ENTRANCE_HOLD_S)
    else:
        chat.close_chat()
    if on_ready is not None:
        QTimer.singleShot(0, window, on_ready)
    return chat if started else None


def _advance_resident(window, chat, on_ready):
    if window.__dict__.get('_bunny_chat_pending') is not chat:
        return
    if not window.isVisible() or window.isMinimized():
        QTimer.singleShot(250, chat, lambda: _advance_resident(window, chat, on_ready))
        return
    began = time.perf_counter()
    try:
        next(chat._startup_steps)
        if getattr(chat, '_resident_suppressed', False) and chat.puck is not None:
            chat.puck.carrier.hide()
    except StopIteration as ready:
        _publish_resident(window, chat, ready.value, on_ready)
        return
    except Exception as error:
        from ..diagnostics.editor_diagnostics import record
        record('bunny.resident.prepare', result='failed', exception_type=type(error).__name__)
        _publish_resident(window, chat, False, on_ready)
        return
    elapsed_ms = (time.perf_counter() - began) * 1000
    if elapsed_ms >= 50:
        from ..diagnostics.editor_diagnostics import record
        step = chat._startup_steps
        while (getattr(step, 'gi_yieldfrom', None) is not None
               and getattr(getattr(step.gi_yieldfrom, 'gi_code', None), 'co_name', None) != 'checkpoint'):
            step = step.gi_yieldfrom
        frame = getattr(step, 'gi_frame', None)
        record('bunny.resident.prepare_slice', duration_ms=round(elapsed_ms, 3),
               phase=frame.f_code.co_name if frame is not None else '',
               line=frame.f_lineno if frame is not None else None)
    QTimer.singleShot(0, chat, lambda: _advance_resident(window, chat, on_ready))


def show_bunny(window, *, defer_panel=False, on_ready=None) -> BunnyChat | None:
    """2026-11-26 (user): at start, only the big 兔白 with her dialog box folded away; a click on her
    opens it. None when she cannot be shown (no pictures): the small one in the corner stays."""
    chat = getattr(window, '_bunny_chat', None)
    if chat is not None:
        if on_ready is not None:
            QTimer.singleShot(0, window, on_ready)
        return chat
    pending = window.__dict__.get('_bunny_chat_pending')
    if pending is not None:
        if defer_panel:
            return pending
        from ..design.gui_slices import finish
        del window._bunny_chat_pending
        return _publish_resident(window, pending, finish(pending._startup_steps),
                                 pending._resident_ready_callback)
    requested = time.perf_counter()
    chat = BunnyChat(window, defer_panel=defer_panel)
    chat._resident_requested_at = requested
    from . import bunny_events
    chat._resident_suppressed = not bunny_events.auto_visible(window)
    if defer_panel:
        page = window.pages.currentWidget() if hasattr(window, 'pages') else None
        if not chat._resident_suppressed and page is not None and page.isVisible():
            from . import ui_zoom
            from ..design.bunny_mascot import ResidentStill
            from .launch_picture import take_still
            picture = chat._resident_still = take_still(window, page) or ResidentStill(
                window, page, ui_zoom.px(chat.MASCOT_HEIGHT), ui_zoom.px(chat.MARGIN), requested)
            if not picture.art.isNull():
                from .bunny_visibility_motion import enabled
                if enabled() and not picture.standing:
                    picture.start_entrance(ui_zoom.px(18))
                picture.show()
                picture.raise_()
        chat._resident_ready_callback = on_ready
        window._bunny_chat_pending = chat
        QTimer.singleShot(0, chat, lambda: _advance_resident(window, chat, on_ready))
        return chat
    return _publish_resident(window, chat, chat.start_folded(), on_ready)


def open_bunny_chat(window) -> BunnyChat:
    """Bring 兔白's chat up over ``window`` (the one already open, if any)."""
    from . import bunny_visibility_motion as motion
    motion.cancel(window)
    chat = getattr(window, '_bunny_chat', None)
    if chat is None and window.__dict__.get('_bunny_chat_pending') is not None:
        chat = show_bunny(window)
    if chat is not None:
        try:
            if chat.collapsed:          # folded away while she was played with: back beside her
                chat.expand()
                if chat.collapsed:
                    return chat
                return chat
            chat.show()
            chat.raise_()
            chat.input.setFocus()
            if chat.mascot is not None and chat.mascot_docked and not chat.nest.asleep:
                chat.mascot.play('peek')
            return chat
        except RuntimeError:     # deleted under us
            pass
    chat = BunnyChat(window)
    window._bunny_chat = chat
    motion.arrive(window, chat.mascot)
    chat.open()
    resident = getattr(window, '_bunny_resident', None)
    if resident is not None:
        resident.sync()
    return chat


__all__ = ['BunnyChat', 'BunnyChatWorker', 'CHAT_MODES', 'DialogBox', 'Spotlight', 'ThreadView', 'app_state',
           'ask_about_cue', 'history_from', 'open_bunny_chat', 'show_bunny', 'suggestions', 'target_widget']
