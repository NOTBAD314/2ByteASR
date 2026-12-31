"""The candidate window's plain words: why a design is not usable, what is going on now, what a click led to.

The task code speaks in categories and receipts (``render_validation``, 「未重复发送」); those stay in the records and
under 「源码与诊断」. The window shows one everyday sentence made here.
"""
from __future__ import annotations

import math
import re

from ..i18n import tr

_WRONG = (
    # Before the general words below: 「超出」 also appears in these.
    (r'必须在 ?\S+ ?之间|有界数字|参数超出画布|超出范围|参数越界|须为整数|必须是整数|长度或半宽无效',
     'AI 写的图形数值不合规矩，画不出来。点「修好再试」，会先在本机修。'),
    (r'所有剪影未通过|主体轮廓，请|illegible|tangle', 'AI 画的图形太淡或太碎，看不出是什么。点「修好再试」让它重画。'),
    (r'已用完一次远端请求', 'AI 这次的回复还是用不了。再点一次「修好再试」，会重新问它一次。'),
    (r'完整画面均被退回', '几种画法都没通过画面检查。点「换个方向重做」，换一种样子。'),
    (r'停住时有字看不见', '有的字停住以后看不见。'),
    (r'wider|overflow|超出|越界|出界|裁切|切掉|safe.?area|安全区', '字或框比画面还大，会被切掉。'),
    (r'空白|blank|不可见|invisible|看不见', '画出来是空的，画面上看不到字。'),
    (r'request_too_large|local_budget|输入预算', '要给 AI 看的内容太长，没有发出去。'),
    (r'truncated|output_incomplete|截断|missing_sections|reasoning_exhausted|response_without_source|no_body|reasoning_only|正文不完整',
     'AI 写到一半就断了，还差一部分没写完。'),
    (r'两次视觉微调上限|repair_budget_exhausted', '这一稿的小改次数用完了，可以换个方向重做。'),
    (r'使用原Provider', '现在选的 AI 和做这一稿时不是同一个，换回原来的 AI 再改。'),
    (r'authentication|api.?key|\b40[13]\b|密钥|未登录', 'AI 账号没连上，请到设置里检查。'),
    (r'\b429\b|rate.?limit|quota|额度|余额', 'AI 那边暂时不让用了，可能是太频繁或额度用完，过一会儿再试。'),
    (r'timeout|timed out|deadline|超时|inactivity', '等太久没有结果，先停下来了。'),
    (r'browser_startup|render_error|runtime_render|渲染服务', '字写好了，但画预览的程序没跑起来。'),
    (r'保护的结构|改变了构图', '改动碰到了字的位置或动作，没有换上去。'),
    (r'未授权字体|冻结字体', '改动碰到了颜色或字体，没有换上去。'),
    (r'motion|track|transformorigin|动作|selector|动画', '动作写法有问题，动不起来。'),
    (r'preview.?integrity|preview missing|fingerprint|预览', '预览文件不见了或对不上，需要重新画一次。'),
    (r'schema|json|syntax|结构|格式', 'AI 交来的内容格式不对，用不了。'),
    (r'connect|network|连接|网络|socket|\bssl', '和 AI 的连接断了。'),
)


def plain_reason(*technical) -> str:
    """One everyday sentence for a technical error; the technical text itself stays under 「源码与诊断」."""
    text = ' '.join(str(part) for part in technical if part)
    if not text.strip():
        return ''
    return tr(next((words for pattern, words in _WRONG if re.search(pattern, text, re.I)), '这一稿没有通过检查，所以没有放出来给你选。'))


def failure_reason(concept, state=None) -> str:
    """Why this candidate is not usable (or why the last change did not go through)."""
    state = state or {}
    parts = [state.get('category'), state.get('error'), state.get('detail'), state.get('stage')]
    for error in concept.get('technical_errors') or ():
        parts += [error.get('category'), error.get('actual'), error.get('constraint')] if isinstance(error, dict) else [error]
    return plain_reason(*parts, concept.get('preview_integrity_error'))


_SAID = (
    (r'已有生成/恢复任务在运行', '上一件事还没做完，这次没有重复发送。等它做完，或先停下来。'),
    (r'未重复建立任务', '正在忙别的步骤，等它做完再点。'),
    (r'字幕或工程对象已改变', '字幕换了，或工程已经改过。请回编辑页重新选这句字幕。'),
    (r'候选已不存在', '这一稿已经不在了，请关掉窗口重新打开。'),
    (r'建立任务', '收到，正在开始…'),
    (r'已接受恢复任务', '已经开始了，原来那稿先留着。'),
    (r'零模型调用|重新生成当前源码预览', '正在重新画预览，不用 AI。'),
    (r'源码尚未通过检查', '写好的内容还有问题，先点「修好再试」。'),
    (r'没有待修复错误', '这一稿没有要修的地方，可以直接用。'),
    (r'恢复完成', '做好了，看看喜不喜欢。'),
    (r'正在停止|已接受取消', '正在停下来，写好的部分会留着。'),
    (r'当前没有运行中的任务', '这一稿现在没有在做的事。'),
    (r'候选版本已更新', '这一稿刚更新过，看一眼新的再采用。'),
    (r'请求已取消|草稿已关闭', '停下来了，写好的部分都留着。'),
    (r'已开始新的字幕任务', '开始做别的字幕了，这次的改动没有换上来。'),
    (r'不能采用', '这一稿还没检查完，先不能采用。'),
)


def plain_message(message, *, busy=False) -> str:
    """What the task code reported after a click or during the work, for the person who clicked."""
    message = str(message or '')
    if not message:
        return ''
    for pattern, words in _SAID:
        if re.search(pattern, message):
            return tr(words)
    if '恢复未完成' in message:
        return plain_reason(message.split('：', 1)[-1])
    drawn = re.search(r'(\d+)/(\d+) 帧', message)
    if drawn:
        return tr('正在画预览：{percent}%', percent=round(100*int(drawn.group(1))/max(1, int(drawn.group(2)))))
    if busy:
        return tr('正在画预览…') if re.search(r'预览|关键帧|动画', message) else tr('正在做…')
    return plain_reason(message)


# ---------------------------------------------------------------- progress

STEPS = ('想好样子', '写字和框', '检查', '画预览')
PRECISION_PHASES = ('research','direction','geometry','lettering','motion','review','vision_review','repair')
PRECISION_STEPS = ('查找参考','构思方向','绘制图形','设计字效','编排动作','检查画面','视觉审稿','返工')


def step_names(state):
    phase = state.get('stage')
    if phase not in PRECISION_PHASES:
        return STEPS
    activity = state.get('activity') or {}
    with_review = state.get('vision_enabled', activity.get('vision_enabled')) or phase == 'vision_review'
    first = 0 if with_review or phase == 'research' else 1
    names = PRECISION_STEPS[first:7 if with_review else 6]
    return names + (('返工',) if phase == 'repair' else ())

_STEP_OF = {'planning': 0, 'implementation': 1, 'application_queue': 0, 'lettering_review': 1, 'technical_validation': 2, 'render_validation': 2, 'rendering': 3, 'render_pending': 3,
            'render_repair': 3, 'ready': 3}


def step_of(state) -> int:
    """Index into ``STEPS`` of what is going on now."""
    state = state or {}
    activity = state.get('activity') or {}
    if state.get('stage') in PRECISION_PHASES:
        return step_names(state).index(PRECISION_STEPS[PRECISION_PHASES.index(state['stage'])])
    if state.get('stage') in _STEP_OF:
        return _STEP_OF[state['stage']]
    doing = str(activity.get('production_state') or state.get('detail') or '')
    if not re.search(r'尚未|没有|未开始|未进入|等候|等待|排队|还没|准备', doing):
        if re.search(r'正在.*(?:画预览|渲染|绘制)|(?:预览|渲染|绘制)中|\d+/\d+ 帧', doing):
            return 3
        if re.search(r'正在.*(?:检查|校验|验证)|(?:检查|校验|验证)中', doing):
            return 2
    return 1 if activity.get('output_chars') else 0


def spent_seconds(state, now) -> int:
    state = state or {}
    started = state.get('started_monotonic') or (state.get('activity') or {}).get('started_monotonic')
    return math.floor(now-started) if isinstance(started, (int, float)) and started <= now else 0


def spent_text(seconds) -> str:
    return (tr('已用 {minutes} 分 {seconds} 秒', minutes=seconds//60, seconds=seconds % 60) if seconds >= 60
            else tr('已用 {seconds} 秒', seconds=seconds))
