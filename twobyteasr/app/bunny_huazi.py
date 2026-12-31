"""One preview job per chat. No polling the model, MCP bridge or project writes."""
from __future__ import annotations

import re
import time
from .bunny_jobs import Job

from . import bunny_permissions, bunny_persona, bunny_tools


def permitted():
    values = bunny_permissions.load()
    why = bunny_permissions.refusal(bunny_tools.TOOLS['huazi'], values)
    if why:
        raise PermissionError(why)
    return values


def named_ids(request, source):
    explicit = {int(n) for n in re.findall(r'第\s*(\d+)\s*[句条條]', request)}
    quoted = set()
    for left, right in (('「','」'), ('『','』'), ('“','”'), ('‘','’'), ('"', '"'), ("'", "'")):
        quoted.update(re.findall(re.escape(left) + '([^' + re.escape(right) + ']+)' + re.escape(right), request))
    for row in source:
        if row['text'] in quoted:
            explicit.add(row['id'])
    return sorted(explicit)


def _selection(request):
    return re.search('选中|選中|已選|selected', request, re.I)


def _valid_context(before, after):
    # Playback may move the active cue, but the reviewed list already has fixed targets.
    return before[:2] == after[:2] and before[3:] == after[3:]


def _charge_card(chat, page, action, context, values):
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton
    from ..caption_design.huazi_styles import rows

    generation = chat._generation
    question = chat._question
    snapshot = rows(page.project)
    previous = getattr(chat, '_huazi', None)
    ids = [item['id'] for item in previous['plan']['items']] if previous else []
    request = previous['request'] if action == 'again' else question
    if action == 'revise':
        scope = f'把预览中的 {len(ids)} 句原文和花字方案交给 AI 修改'
    else:
        scope = f'把全片 {len(snapshot)} 句字幕原文、时间和说话人交给 AI 挑选'
        if _selection(request):
            scope += '，只给选中的字幕做花字'
    if values['see_screen']:
        scope += '。模型支持看图时，也会发送预览画面'
    chat.set_mode('thread', persist=False)
    reply = bunny_persona.BunnyReply(lines=[scope + '。会按你的 AI 服务计费，预览不会改工程。'])
    chat._history.append(chat._reply_turn(reply))
    chat.say(reply)
    chat.reveal_all()
    card = QFrame()
    card.setStyleSheet(chat.thread.sheet)
    bar = QHBoxLayout(card)
    bar.setContentsMargins(0, 0, 0, 0)

    def decide(yes):
        if not card.isEnabled():
            return
        card.setEnabled(False)
        chat.thread.remove_row(row)
        if not yes or chat.busy or generation != chat._generation:
            return
        try:
            current = permitted()
            if (chat._question != question or context != bunny_tools.edit_context(chat.window_)
                    or current['see_screen'] != values['see_screen']
                    or previous is not getattr(chat, '_huazi', None)
                    or (previous and ids != [item['id'] for item in previous['plan']['items']])
                    or snapshot != rows(bunny_tools._studio(chat.window_).project)):
                raise ValueError('字幕、方案或权限已变化，请重新提出要求。')
        except (ValueError, PermissionError, bunny_tools.ToolError) as error:
            chat.say(bunny_persona.BunnyReply(lines=[str(error)]))
            return
        chat._show_thinking()
        start(chat, action, confirmed=True)

    for name, label in (('confirm','确认计费并预览'), ('decline','取消')):
        button = QPushButton(label)
        button.setObjectName('bunnyChatGo' if name == 'confirm' else 'bunnyChatChip')
        button.setProperty('huaziAction', name)
        button.clicked.connect(lambda checked=False, name=name: decide(name == 'confirm'))
        bar.addWidget(button)
    card.setFixedHeight(bar.sizeHint().height())
    row = chat.thread.add_card(card)


def start(chat, action, *, confirmed=False):
    from .bunny_chat import _LIVE_WORKERS
    if action == 'again' and not confirmed:
        if chat.busy:
            return
        chat._generation += 1
        chat._show_thinking()
    generation = chat._generation
    started = time.monotonic()
    context = bunny_tools.edit_context(chat.window_)

    request = chat._huazi['request'] if action in ('again', 'revise') and getattr(chat, '_huazi', None) else chat._question

    def finish(message):
        if generation != chat._generation:
            return
        chat._asked_at += time.monotonic() - started
        chat._work_status = ''
        chat._set_busy(False)
        chat._clear_thinking()
        if message:
            reply = bunny_persona.BunnyReply(lines=[message])
            chat._history.append(chat._reply_turn(reply))
            chat.say(reply)

    def progress(text):
        if generation == chat._generation:
            chat._work_status = text

    def ready(result):
        if generation != chat._generation:
            return
        try:
            permitted()
            if not _valid_context(context, bunny_tools.edit_context(chat.window_)):
                raise ValueError('工程或选择已变化，请重新挑选。')
            finish('')
            show(chat, result, context, request=request)
        except (ValueError, PermissionError) as exc:
            finish(str(exc))

    try:
        values = permitted()
        page = bunny_tools._studio(chat.window_)
        if not page.project.cues:
            raise ValueError('当前工作台没有字幕。')
        if action in ('revise', 'again'):
            from ..caption_design.huazi_styles import rows
            previous = getattr(chat, '_huazi', None)
            if (not previous or not _valid_context(previous['context'], context)
                    or previous['source'] != rows(page.project) or previous['plan'].get('remove')):
                raise ValueError('没有当前工程的有效预览，请先挑选。')
        if action != 'remove' and not confirmed and not (values['level'] == 'auto' and values['allow_paid']):
            finish('')
            _charge_card(chat, page, action, context, values)
            return
        work = prepare(chat, page, action, values)
    except (bunny_tools.ToolError, ValueError, PermissionError) as exc:
        finish(str(exc))
        return
    chat._tool_started = started
    progress('读字幕')
    worker = chat._worker = Job(work, permitted, label='花字预览')
    chat._set_busy(True)
    _LIVE_WORKERS.add(worker)
    worker.progress.connect(progress)
    worker.failed.connect(finish)
    worker.delivered.connect(ready)
    worker.finished.connect(lambda: (_LIVE_WORKERS.discard(worker), worker.deleteLater()))
    worker.start()


def prepare(chat, page, action, values):
    from copy import deepcopy
    from ..caption_design import huazi, huazi_styles
    from ..providers.ai_providers import provider_for_stage
    previous = getattr(chat, '_huazi', None)
    from .bunny_chat import vision_state
    request = chat._question
    project = deepcopy(page.project)
    source = huazi_styles.rows(project)
    settings = chat.settings
    if not source:
        raise ValueError('当前工作台没有字幕。')
    if action == 'remove':
        ids = [n for n,c in enumerate(huazi_styles.ordered(project), 1) if c.style_id.startswith('bunny-huazi-')]
        if not ids:
            raise ValueError('没有兔白套用的花字。')
        return lambda progress, cancel: (dict(remove=ids, items=[]), {})
    if action in ('revise', 'again') and (not previous or not _valid_context(previous['context'], bunny_tools.edit_context(chat.window_))):
        raise ValueError('没有当前工程的有效预览，请先挑选。')
    if action == 'again':
        request = previous['request']
    named = named_ids(request, source)
    scope = None
    if _selection(request):
        selected = set(page.selected_cue_ids())
        scope = [n for n,c in enumerate(huazi_styles.ordered(project),1) if c.id in selected]
        if not scope:
            raise ValueError('请先在时间轴选中字幕。')

    allow_vision = bool(values['see_screen'] and vision_state(settings)[0])

    def work(progress, cancel):
        client = provider_for_stage(settings, 'polish')
        progress('挑句子')
        reuse = None
        if action == 'revise':
            result = huazi.revise(client, source, previous['plan'], request, cancel=cancel)
            reuse = previous['plan'], previous['pictures']
        else:
            excluded = [i['id'] for i in previous['plan']['items']] if action == 'again' else []
            result = huazi.plan(client, source, request, scope=scope, named=named, exclude=excluded, cancel=cancel)
        if not result['items']:
            return result, {}
        return preview(project, result, client, progress, cancel, reuse, allow_vision)
    return work


def preview(project, result, client, progress, cancel, reuse, allow_vision):
    from ..caption_design.huazi_preview import render
    vision = bool(allow_vision and permitted()['see_screen'])

    def stopped():
        return cancel() or (vision and not bunny_permissions.load()['see_screen'])

    return render(project, result, client, progress, stopped, reuse, vision=vision)


def apply_reviewed(chat, proposal):
    from ..timeline.ai_review_commands import held
    from ..timeline.huazi_commands import command, remove_command
    permitted()
    if chat.busy or proposal is not chat._huazi or not _valid_context(proposal['context'], bunny_tools.edit_context(chat.window_)):
        raise ValueError('工程或方案已变化，请重新预览。')
    page = bunny_tools._studio(chat.window_)
    plan = proposal['plan']
    from ..caption_design.huazi_styles import rows
    if proposal['source'] != rows(page.project):
        raise ValueError('字幕已变化，请重新预览。')
    before = page.undo_stack.index()
    changed = getattr(page, '_changed', None)
    if plan.get('remove'):
        operation = remove_command(page.project, changed=changed)
        summary = f"移除了 {len(plan['remove'])} 句花字"
    else:
        if not plan['items'] or not all(proposal['pictures'].get(i['id']) for i in plan['items']):
            raise ValueError('请先完成每一句预览。')
        operation = command(page.project, plan, changed=changed)
        summary = f"套好了，{len(plan['items'])} 句"
    with held(page.project, page.undo_stack):       # hers: a note answered with these captions was not left alone
        page.undo_stack.push(operation)
    chat._last_undo = [bunny_tools._pushed(page, before, summary)]
    receipt = '- huazi：' + summary
    chat.action_log.append(receipt)
    chat._log([receipt], chat._last_undo, pressed=True)
    chat._show_undo = True
    reply = bunny_persona.BunnyReply(lines=[summary+'。不喜欢可以按「撤销兔白刚才做的」。'])
    chat._history.append(chat._reply_turn(reply))
    chat.say(reply)


_LOOKS = dict(variety='综艺', comic='漫画', neon='霓虹', editorial='杂志', pixel='像素', hud='科幻',
              sticker='手帐', chrome='镀铬', ink='水墨', cinema='电影', glass='玻璃',
              **{'hud-lock':'锁定', 'vhs-signal':'录像带'})
_SIZES = dict(small='小', medium='中', large='大', xl='特大')
_POSITIONS = dict(top='上方', bottom='底部', left='左上', right='右上', center='中央')


def _clear_cards(chat):
    from shiboken6 import isValid
    for row in getattr(chat, '_huazi_rows', []):
        if isValid(row) and chat.thread.rows.indexOf(row) >= 0:
            chat.thread.remove_row(row)
    chat._huazi_rows = []


def show(chat, result, context, *, request=None):
    from ..caption_design.huazi_styles import rows
    from PySide6.QtGui import QPixmap
    plan, pictures = result
    source = rows(bunny_tools._studio(chat.window_).project)
    items = plan['items']
    for item in items:
        if not QPixmap().loadFromData(pictures.get(item['id'], b''), 'PNG'):
            raise ValueError('预览图片不完整，请重新挑选。')
    _clear_cards(chat)
    chat._huazi = None
    chat.set_mode('thread', persist=False)
    chat._huazi = dict(plan=plan, pictures=pictures, context=context, request=request or chat._question, source=source)
    if plan.get('remove'):
        summary = f"要移除 {len(plan['remove'])} 句兔白花字，恢复说话人的样式吗？"
    elif not items:
        summary = f'读完 {len(source)} 句，这次没有选出适合的花字。工程未修改。'
    else:
        names = '＋'.join(_LOOKS.get(name, name) for name in dict.fromkeys(i['look'] for i in items))
        check = '已看过画面。' if plan.get('vision_checked') else '只做了程序检查，AI 没有看过画面。'
        summary = f'读完 {len(source)} 句，挑了 {len(items)} 句，走「{names}」。{check}还未套用。'
    reply = bunny_persona.BunnyReply(lines=[summary])
    chat._history.append(chat._reply_turn(reply))
    chat.say(reply)
    chat.reveal_all()
    restore_cards(chat)


def restore_cards(chat):
    """Review images live in the current chat only. Never put pixels in the transcript."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QLabel
    proposal = chat._huazi
    plan = proposal['plan']
    thread = chat.thread
    _clear_cards(chat)
    try:
        permitted()
    except PermissionError:
        return

    def guarded(action):
        def clicked():
            try:
                permitted()
                if chat.busy:
                    return
                if chat._huazi is not proposal or not _valid_context(proposal['context'], bunny_tools.edit_context(chat.window_)):
                    raise ValueError('工程或方案已变化，请先撤销或重新预览。')
                action()
            except (ValueError, PermissionError, bunny_tools.ToolError) as exc:
                chat.say(bunny_persona.BunnyReply(lines=[str(exc)[:110]]))
        return clicked

    def button(text, name, callback):
        control = QPushButton(text)
        control.setObjectName('bunnyChatGo' if name == 'apply' else 'bunnyChatChip')
        control.setProperty('huaziAction', name)
        control.setCursor(Qt.CursorShape.PointingHandCursor)
        control.clicked.connect(guarded(callback))
        return control

    def drop(n):
        plan['items'] = [i for i in plan['items'] if i['id'] != n]
        proposal['pictures'].pop(n, None)
        chat._history.append(dict(role='user', content=f'（已去掉字幕编号 {n} 的花字预览）'))
        restore_cards(chat)

    width = max(220, min(thread.bubble_width()-24, 360))
    for number, item in enumerate(plan['items'], 1):
        n = item['id']
        cue = proposal['source'][n-1]
        minutes, seconds = divmod(int(cue['start']), 60)
        text = cue['text'].replace(item['word'], '【'+item['word']+'】', 1)
        caption = f'{number}   {minutes:02d}:{seconds:02d}   {text}'
        thumb = QPixmap()
        if not thumb.loadFromData(proposal['pictures'][n], 'PNG'):
            return
        thumb = thumb.scaled(width, 260, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        footer = QFrame()
        footer.setFixedWidth(width)
        bar = QHBoxLayout(footer)
        bar.setContentsMargins(0, 0, 0, 0)
        detail = QLabel()
        detail.setTextFormat(Qt.TextFormat.PlainText)
        detail.setWordWrap(True)
        detail.setObjectName('bunnyThreadHint')
        detail.setText(f"{_LOOKS[item['look']]} · {_SIZES[item['size']]} · {_POSITIONS[item['position']]}\n{item['reason']}")
        bar.addWidget(detail, 1)
        remove = button('去掉', 'drop', lambda n=n: drop(n))
        remove.setAccessibleName(f'去掉第 {number} 句花字')
        bar.addWidget(remove)
        footer.setFixedHeight(max(bar.heightForWidth(width), remove.sizeHint().height()))
        chat._huazi_rows.append(thread.add_picture(thumb, caption, footer=footer))

    actions = QFrame()
    actions.setStyleSheet(thread.sheet)
    bar = QHBoxLayout(actions)
    bar.setContentsMargins(0, 0, 0, 0)
    if plan.get('remove') or plan['items']:
        title = f"移除这 {len(plan['remove'])} 句" if plan.get('remove') else f"套用这 {len(plan['items'])} 句"
        bar.addWidget(button(title, 'apply', lambda: apply_reviewed(chat, proposal)))
    if not plan.get('remove'):
        bar.addWidget(button('换一批', 'again', lambda: start(chat, 'again')))
    actions.setFixedHeight(bar.sizeHint().height())
    chat._huazi_rows.append(thread.add_card(actions))
