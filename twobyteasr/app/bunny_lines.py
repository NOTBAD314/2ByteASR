"""Decode only complete top-level public lines; never inspect model reasoning."""
from __future__ import annotations

import json
import re
from . import bunny_persona as persona


class Reader:
    def __init__(self,emit):
        self.emit=emit
        self.text=''
        self.count=0
        self.closed=False

    def event(self,kind,value):
        if self.closed or kind!='delta' or not isinstance(value,str):
            return
        self.text+=value
        if len(self.text)>16000:
            self.closed=True
            return
        decoder=json.JSONDecoder()
        value=self.text.lstrip()
        if not value.startswith('{'):
            return
        value=value[1:].lstrip()
        try:
            while value:
                key,i=decoder.raw_decode(value)
                if not isinstance(key,str):
                    return
                value=value[i:].lstrip()
                if not value.startswith(':'):
                    return
                value=value[1:].lstrip()
                if key in ('lines','body') and value.startswith('['):
                    self._array(decoder,value[1:].lstrip())
                    return
                _,i=decoder.raw_decode(value)
                value=value[i:].lstrip()
                if not value.startswith(','):
                    return
                value=value[1:].lstrip()
        except ValueError:
            return  # incomplete string or escape


    def _array(self,decoder,value):
        index=0
        while value:
            if value.startswith(']'):
                self.closed=True
                return
            line,i=decoder.raw_decode(value)
            if not isinstance(line,str):
                self.closed=True
                return
            value=value[i:].lstrip()
            if not value or value[0] not in ',]':
                return
            if index>=self.count:
                if line.strip():
                    self.emit(line.strip())
                self.count+=1
            if value.startswith(']'):
                self.closed=True
                return
            value=value[1:].lstrip()
            index+=1


def tool_words(content):
    text=str(content or '').strip()
    if text.startswith('{'):
        try:
            data=json.loads(text)
            words=data.get('lines',[]) if isinstance(data,dict) else []
            text=words[0] if isinstance(words,list) and words and isinstance(words[0],str) else ''
        except ValueError:
            return []
    if not text or text.startswith(('[','<','```')) or '<tool_call>' in text:
        return []
    line=text.strip().splitlines()[0]
    # Longer than one bubble: an answer given too early, not "let me look". It comes again after the lookup.
    return [line] if len(line)<=persona.LINE_LIMIT else []


def recalls(question):
    """A question about what was already done (「刚才剪的是哪段？」), not a request to do something now."""
    from .bunny_lore import to_hans
    asked=to_hans(str(question or ''))
    return bool(re.search(r'刚[才纔刚]|之前|上一步|上一次|上次',asked) and re.search(r'哪|几|什么|多少|吗|[?？]',asked)
                and not re.search(r'帮|请|再|能不能|可不可以|(?:可以|行|好)吗|跟刚|像刚|照刚',asked))


RIPPLES=('cut_out','trim_clip','delete_clip','set_clip_speed','apply_pause_cuts','apply_cut_sheet')


def unsupported(chat,reply):
    """Require a matching operation, not just any successful tool in this question."""
    from .bunny_lore import to_hans
    said=to_hans(' '.join(reply.lines)).replace('**','').replace('==','')
    # A reminder about unsaved work is not an assertion that a save succeeded.
    said=re.sub(r'(?:还没|没|尚未|并未|没有|未|不曾|需要|请先)(?:有|做|进行)?(?:正式|手动)?(?:保存|存档|导出)', '', said)
    receipts=chat.action_log[getattr(chat,'_log_mark',0):]
    keys={k for k,_ in chat._progress.done_keys}
    if any(k=='local_mcp' and any(f'"{tool}"' in args for tool in RIPPLES) for k,args in chat._progress.done_keys):
        keys.add('cut_range')                       # called by itself or in a plan: the captions after it moved along
    earlier=set()
    if recalls(getattr(chat,'_question','')):
        receipts=chat.action_log
        earlier={m[1] for r in receipts if '：成功。' in r for m in [re.match(r'- ([a-z_]+)\(',r)] if m}
        keys|=earlier
    # A navigation receipt can't substantiate changing a cue or an in/out point.
    for sentence in re.split(r'[。！？!\n]',said):
        if re.search(r'没|未|不能|如果|可以|请先|的话|手动|失败|不了|还要|建议|该怎么',sentence):
            continue
        if re.search(r'入点|出点|入出点',sentence) and re.search(
                r'挪到|移到|推后|设好|放好|改到|调到|延后|设为|改成|提前了',sentence):
            if not keys.intersection({'set_in_out','clear_in_out','run_command'}):
                return True
        if re.search(r'剪掉了|剪好了|剪完了|剪掉啦|剪好啦',sentence):
            if not keys.intersection({'cut_range','local_mcp','run_command'}):
                return True
        if re.search(r'第.{1,5}(?:句|条)|字幕|说话人|原文|译文',sentence):
            for pattern, required in (
                (r'挪到|移到了|推后了|提前了|延后了|往[前后]推了', {'shift_timing','cut_range'}),
                (r'改名了|改名为|说话人.{0,8}(?:改成|换成)', {'rename_speaker','edit_cue'}),
                (r'合并了|合并好', {'merge_cues'}),
                (r'(?:原文|译文|文字|错字).{0,10}(?:改成|换成|替换为)', {'edit_cue','replace_text'}),
                (r'改成了|换成了|调到了|改好啦|(?:改成|换成|替换为).{1,50}了',
                 {'shift_timing','rename_speaker','edit_cue','replace_text','apply_style','merge_cues'}),
            ):
                if re.search(pattern,sentence) and not keys.intersection(required):
                    return True
    if re.search(r'(?:已经?|成功|完成了?)(?:将.{0,15})?(?:保存|存档)|(?:保存|存档)(?:好了|成功|完成|好啦)',said):
        if not any('正式保存完成' in r or 'save_project' in r and '任务已完成' in r for r in receipts):
            return True
    if re.search(r'(?:已经?|成功)(?:导出|压制)|导出(?:好了|成功|完成)',said):
        if not any(('export' in r and ('：成功。' in r or '任务已完成' in r)) for r in receipts):
            return True
    if re.search(r'(?:已经?|成功)(?:修改|改名|调整|推后|提前|替换|合并|删除|剪掉|写入)|(?:改好|改完|调好|删掉|弄好)(?:了|啦)',said):
        from .bunny_tools import TOOLS
        changed=any(k in persona.WRITING_TOOLS or k in TOOLS and TOOLS[k].edit for k in earlier)
        if not chat._undo_batch and not changed and not any('：成功。' in r and ('file(' in r or 'change_terms(' in r)
                                           for r in receipts):
            return True
    return not keys and persona.unbacked_claim(reply,receipts,chat._pending_edits)


def promise(question,reply):
    if persona.promised_without_doing(question,reply):
        return True
    return (not reply.tools and not reply.do and not reply.check and
            bool(re.search(r'带我去|帶我去|打开|打開|帮我|幫我',question)) and
            bool(re.search(r'这就|這就|马上|馬上|带你去|帶你去',' '.join(reply.lines))))


def guide_promise(line):
    from .bunny_lore import to_hans
    from .bunny_permissions import load
    if re.search(r'^(?:好[的嘞呀啊]?|行)[，,！! ]*.{0,16}(?:句|条|字幕|说话人).{0,8}(?:改成|换成|推后|提前)',to_hans(line)):
        return load()['level']=='guide'
    return bool(re.search(r'(?:我|兔白)(?:这就|现在就|帮你|马上|先帮|来帮).{0,24}(?:改|推|删|写|存|移|调|导出|打开|执行|换)',to_hans(line))
                and load()['level']=='guide')


def safe(chat,line,*,tool=False):
    if guide_promise(line):
        return False
    if re.search(r'框住|框出|指好|指给你|圈出|看这里',line):
        return False
    if not line or chat._progress.queued or any(x in line for x in ('帮我做','带我去','<tool_call>','```')):
        return False
    reply=persona.BunnyReply(lines=[line])
    if unsupported(chat,reply) or (not tool and promise(chat._question,reply)):
        return False
    if '「' in line:
        given='\n'.join(str(row.get('content','')) for row in chat._turn_messages if row['role']!='assistant')
        if persona.unknown_names(reply,given):
            return False
    return True

