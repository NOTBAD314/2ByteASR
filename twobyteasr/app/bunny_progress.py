"""Question lifetime, model-only clock, verified actions and redirect handling."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
import time

LIMIT=24
SECONDS=480
STOP=re.compile(r'^(?:停|停下|停一下|停止|等等|取消|不要了|先停|别做了|stop|cancel|やめて)[。.!！\s]*$',re.I)
FAIL=re.compile(r'：(?:没做成|没有读取|未确认成功|本批未执行|没查到|前一步|没有确认保存成功|未核实)|"status":\s*"(?:failed|cancelled|rejected)"')


@dataclass
class Progress:
    calls:int=0
    spent:float=0
    started:float=0
    no_change:int=0
    seen:set=field(default_factory=set)
    completed:list=field(default_factory=list)
    queued:list=field(default_factory=list)
    steps:list=field(default_factory=list)
    failed:list=field(default_factory=list)
    state:object=None
    done_keys:set=field(default_factory=set)
    saved:set=field(default_factory=set)
    bubbles:int=0
    tool_lines:set=field(default_factory=set)
    draft:dict | None=None
    executing:tuple | None=None
    cue_anchor:tuple | None=None
    relative:tuple | None=None

    def left(self):
        return max(0.,SECONDS-self.spent-(time.monotonic()-self.started if self.started else 0.))

    def begin(self):
        if self.calls>=LIMIT or self.left()<=0:
            raise TimeoutError('本题达到模型请求或思考上限')
        self.calls+=1
        self.started=time.monotonic()

    def end(self):
        if self.started:
            self.spent+=time.monotonic()-self.started
            self.started=0

    def observe(self,receipts,state):
        # A new observation counts only once. Echoed parameters, elapsed seconds and
        # repeated errors must not buy more model rounds.
        changed=state!=self.state and self.state is not None
        self.state=state
        for line in receipts:
            result=line.partition('：')[2].strip()
            if FAIL.search(line):
                self.failed.append(result[:90])
                continue
            result=re.sub(r'(?m)^e[0-9]+ ', '',result)
            if result and result not in self.seen:
                self.seen.add(result)
                changed=True
        self.no_change=0 if changed else self.no_change+1
        return self.no_change<2


def status(chat,text):
    from .bunny_persona import BunnyReply
    chat._set_busy(False)
    chat._clear_thinking()
    if chat._undo_batch:
        chat._last_undo,chat._undo_batch=list(chat._undo_batch),[]
        chat._show_undo=True
    progress=getattr(chat,'_progress',None)
    if progress and progress.completed:
        text+=' 前面做好的：'+'、'.join(progress.completed)+'。'
    elif progress and progress.failed:
        # Her own receipts name tools and parameters; only a plain reason is worth reading aloud.
        reason=progress.failed[-1].strip().rstrip('。')
        text+=' 有一步没做成。' if re.search(r'[A-Za-z_]{4,}|本步|本批',reason) else ' '+reason+'。'
    reply=BunnyReply(lines=[text])
    chat._history.append(chat._reply_turn(reply))
    chat.say(reply)


def stalled(chat):
    """Two rounds brought nothing new: with every step done that is the end of the job, not a failure."""
    progress=getattr(chat,'_progress',None)
    done=bool(progress and progress.completed and not progress.failed)
    status(chat,'先做到这。' if done else '试了两次都没进展，我先停在这。')


def steer(chat,question):
    progress=getattr(chat,'_progress',None)
    if not question or not progress:
        return
    chat.input.clear()
    chat.transcript.append(('user',question))
    if chat.mode=='thread':
        chat.thread.add_bubble('user',chat._user_html(question))
    if STOP.fullmatch(question):
        chat._cancel_reply()
        status(chat,'好，停下了。')
        return
    progress.queued.append(question)
    chat.note_moment()
    chat._work_status='听到了，接着就处理'


def redirect(chat):
    progress=getattr(chat,'_progress',None)
    if not progress or not progress.queued:
        return False
    if getattr(chat,'_sub',None):
        chat._turn_messages=chat._sub_parent['messages']
        chat._question_at=chat._sub_parent['question_at']
        chat._sub,chat._sub_queue,chat._sub_parent=None,[],None
    from .bunny_persona import format_state
    extra='\n'.join(progress.queued)
    progress.queued.clear()
    progress.draft=None
    progress.relative=relative_target(extra,progress)
    progress.no_change=0
    chat._question+='\n'+extra
    from . import bunny_audit
    chat.window_._bunny_question=extra
    bunny_audit.current_question=chat._question
    chat._history.append(dict(role='user',content=extra))
    chat._turn_messages=[*chat._turn_messages,dict(role='user',content='【用户补充或更正，以最新要求为准。保留已核实的步骤，不重复执行】\n'+extra
                                               +'\n\n【说这句的那一刻】\n'+format_state(chat._here))]
    chat._start_worker(chat._turn_messages)
    return True


NUMBERED = frozenset({'edit_cue','replace_text','apply_style','shift_timing','select_cue'})


def relative_target(question, previous):
    """Bind a follow-up to the last verified cue, never to a model's last search result."""
    anchor = getattr(previous, 'cue_anchor', None)
    if not anchor:
        return None
    from .bunny_lore import to_hans
    text = re.split(r'[「『“"]', to_hans(question), 1)[0]
    steps = re.findall(r'([上下])(?:面那|一|个)?(?:条|句)|\b(next|previous) (?:cue|subtitle|line)\b', text, re.I)
    if len(steps) != 1 or re.search(r'第\s*[\d一二三四五六七八九十]', text):
        return None
    direction, english = steps[0]
    delta = 1 if direction == '下' or english.lower() == 'next' else -1
    return anchor[0], anchor[1] + delta


def validate_relative(chat, name, args):
    relative = getattr(chat._progress, 'relative', None)
    if not relative or name not in NUMBERED:
        return
    from .bunny_tools import ToolError, edit_context
    context, number = relative
    if context != edit_context(chat.window_) or number < 1:
        raise ToolError('上次的字幕位置已变化或超出范围，未操作。请重新确认编号。')
    if str(args.get('number')) != str(number):
        raise ToolError(f'相对上次已核实的字幕，应该指定第 {number} 条。本次未执行，请按此编号重试。')


def key(name,args):
    # A regenerated implementation is not consent for a second plugin.
    if name=='propose_change' and args.get('kind')=='script':
        return name,'script'
    if name=='run_command':
        from .bunny_ui_control import _action
        from .bunny_tools import ToolError
        try:
            return name,_action(args).id
        except (RuntimeError,ValueError,TypeError,KeyError,ToolError):
            pass
    return name,json.dumps(args,sort_keys=True,ensure_ascii=False)


def saved_already(progress,window,calls):
    """Presses of a 「保存」 that went through in this question, with nothing changed since."""
    if not progress.saved:
        return []
    from .bunny_tools import TOOLS
    from .bunny_ui_control import place
    again=[]
    for name,args in calls:
        if name=='ui_press' and place(window,args) in progress.saved:
            again.append((name,args))
        elif name in ('ui_press','ui_set','run_command','local_mcp') or TOOLS[name].edit:
            progress.saved.clear()
            return []
    return again


def labels(window,calls):
    from .bunny_hands import describe,risk
    from .bunny_tools import TOOLS
    result=[]
    for n,a in calls:
        if n=='local_mcp' and risk(a.get('name',''),a.get('arguments') or {})=='read':
            continue
        if n!='local_mcp' and not (TOOLS[n].edit or TOOLS[n].acts or TOOLS[n].paid):
            continue
        title=describe(window,n,a).strip().replace('。',' ')
        if title:
            result.append((n,a,title[:45]))
    return result


def plan_steps(chat,calls):
    progress=chat._progress
    for _,_,title in labels(chat.window_,calls):
        if title not in progress.steps:
            progress.steps.append(title)
    if len(progress.steps)>1:
        chat.set_steps(progress.steps,len(progress.completed))


def confirm_steps(chat,calls,receipts):
    progress=chat._progress
    unused=list(receipts)
    for n,args in calls:
        line=next((r for r in unused if r.startswith(('- '+n+'(', '- '+n+'：'))),None)
        if n=='save_project':
            line=next((r for r in unused if r.startswith('- save_project：正式保存完成')),None)
        if not line:
            continue
        unused.remove(line)
        shown=labels(chat.window_,[(n,args)])
        if not shown:
            continue
        title=shown[0][2]
        if FAIL.search(line) or '尚未执行' in line or '还没做' in line or '已派发' in line:
            continue
        if n=='local_mcp':
            try:
                data=json.loads(line.partition('：')[2])
            except ValueError:
                continue
            if not isinstance(data,dict) or not (data.get('applied') is True or
                       data.get('status') in ('applied','completed','undone') or data.get('path')):
                continue
        elif '：成功。' not in line and n!='save_project':
            continue
        if title not in progress.completed:
            progress.completed.append(title)
        progress.done_keys.add(key(n,args))
        if n in NUMBERED and type(args.get('number')) is int:
            from .bunny_tools import edit_context
            progress.cue_anchor = (edit_context(chat.window_), args['number'])
    if len(progress.steps)>1:
        chat.set_steps(progress.completed+[s for s in progress.steps if s not in progress.completed],len(progress.completed))


def saved_matches(studio):
    from ..projects.studio_project import load_project
    from ..projects.project_range import range_points
    from ..caption_style.speaker_names import enabled
    from ..playback.chapter_progress_bar import of_project
    def fields(project):
        return ([(c.id,c.start_ms,c.end_ms,c.text,c.speaker_id,c.style_id,c.effect_id,
                  c.appearance_override,c.transform) for c in project.cues],
                [(s.id,s.name,s.style_id) for s in project.speakers],project.style_recipes,
                enabled(project.studio_state),range_points(project),of_project(project),
                project.generation_metadata.get('translations',{}))
    try:
        ticket=studio._bunny_formal_save
        if (ticket['project'] is not studio.project or ticket.get('index')!=studio.undo_stack.index()
                or not studio.undo_stack.isClean() or not ticket.get('version')
                or ticket['version']!=getattr(studio.project,'_studio_disk_version',None)):
            return False
        return fields(studio.project)==fields(load_project(studio.session.project_path,apply_annotations=False))
    except (OSError,ValueError,RuntimeError,TypeError):
        return False

