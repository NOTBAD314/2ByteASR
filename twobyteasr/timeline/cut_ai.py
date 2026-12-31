"""工作台「AI 剪辑」交给文字 AI 的话，和从回答里取出剪辑稿（2026-12-13）。

用的是设置里选好的文字 AI（Claude Code / Gemini / CodeBuddy 命令行，或 API）。AI 看的是三张文字表：
字幕（带编号和时间）、素材索引（镜头切点和画面文字）、现在的剪辑稿（时间轴读回来的，带人改过的地方），
再加上用户自己加的片段、用户贴的脚本或要求；它回一份完整的剪辑稿 JSON。这里不碰 Qt，也不发请求。
"""
from __future__ import annotations

import json
from pathlib import Path

from . import cut_sheet as cs

OPERATION = 'ai_cut'
MAX_TOKENS = 32000
FOOTAGE_SUFFIX = '.footage'
MOST_FOOTAGE_CHARS = 24000      # all the footage pages together; screen text past this is left out

GUIDE = """你是视频剪辑师，按配音给画面。只回一份剪辑稿 JSON（格式 2byteasr-cut/1），不要别的字。

剪辑稿的写法：
{
 "format": "2byteasr-cut/1", "title": "片名", "fps": 60, "size": [1920, 1080],
 "note": "一两句话告诉用户这次改了什么（给人看，不进时间轴）",
 "media": {"pv1": {"path": "素材的完整路径", "note": "说明"}},      // 键名自己起，后面用键名引用
 "narration": {"drop": [                                           // 配音里不要的段：重录、口误、导演口令、长停顿；从稿里拿掉也不会放回来，只有 Ctrl+Z 能退回
   {"cues": ["13", "14"], "why": "重录"},                          // 按字幕编号删（含首尾两句）
   {"vo_from": 163.3, "vo_to": 175.8, "why": "停顿压短"}           // 按配音文件里的秒数删，不是时间轴上的
 ]},
 "shots": [                                                        // 按时间顺序；一镜放到下一镜开始
  {"id": "s01", "reason": "为什么这样剪", "quote": "这一镜对应的旁白原话",
   "at": {"cue": "8"},                                             // 从哪句字幕开始；第一镜可省略 = 0 秒
   "picture": [                                                    // 首尾相接，最后一段自动拉到镜头结束
     {"id": "p1", "media": "pv1", "in": "01:22.0", "out": "01:34.0", "audio": "duck"},   // 可加 "reason"
     {"media": "pv1", "in": "03:17.0", "speed": 0.5, "opacity": 0.35, "audio": "off"},
     {"placeholder": "缺的素材写清楚", "dur": 3}
   ],
   "layers": [                                                     // 叠在画面上
     {"id": "l1", "kind": "title", "text": "字卡文字\\n可换行", "at": 0.3, "dur": "shot", "pos": [0.5, 0.46], "size": 84,
      "style": "variety", "anim": "rise"},                         // 外观和入场可省略
     {"kind": "image", "media": "pv1", "in": "01:03.0", "at": 0, "dur": "shot", "pos": [0.25, 0.5], "scale": 0.49},
     {"kind": "box", "rect": [0.36, 0.22, 0.28, 0.42], "at": 1.0, "dur": 2.5, "color": "#ff3b30"},
     {"kind": "placeholder", "text": "待替换：表情包名字", "at": {"quote": "原话里的几个字"}, "dur": "shot", "pos": [0.8, 0.74]}
   ],
   "sounds": [{"id": "s1", "media": "sfx", "note": "缺的音效写清楚", "at": 2.0}]
  }
 ],
 "end": {"cue": "256", "edge": "end", "offset": 3.0}               // 片尾：最后一句后留几秒
}

规则：
- 时间写 "分:秒.毫秒" 或秒数；"in"/"out" 是素材里的时间，"at"/"dur" 是镜头里的秒数（或 "shot" = 到镜头结束）。
- 锚点："at" 可以是 {"cue": "编号"}、{"quote": "旁白里的原话"}，可加 "offset" 秒和 "edge": "end"（从那句结尾算）。
- audio："off" 关原声，"duck" 压低垫在旁白下，"full" 原声全开（旁白停下来、要听原片声音的地方）。
- 只用 media 里有的素材和索引里看得到的时间段；脚本写了素材时间码就照写。
- 没有的素材（表情包、音效、配乐、logo）用 placeholder 写清楚是什么，不要编路径。
- pos 是画面中心的比例（0–1），scale 是相对画布的比例，rect 是 [左, 上, 宽, 高] 的比例。
- 字卡 style（外观）：plain 干净、outline 黑描边、variety 综艺、shadow 柔影、neon 霓虹、gold 金字、plate 底框、hollow 镂空；
  anim（入场）：type 打字、fade 逐字淡入、rise 逐字上浮、pop 逐字弹出、words 逐词出现、lines 逐行滑入、spread 字距收拢、shake 抖动。
  逐字的入场要约 0.3 秒才看得清：要跟嘴里的词同时亮相，"at" 就比那个词开口早 0.2 秒，音效放在开口那一刻。
  不写就是白字黑边、直接出现；color 会盖过外观的字色。
- 已有剪辑稿时在它的基础上改：只改用户要求的部分，回完整的一份；没要求改的镜头和条目原样抄回。
  note 里只写改了哪几镜、怎么改的。
- 每个画面、图层、音效、配乐都有 id，改它的时候原样带回，软件靠它找到时间轴上的同一个片段，片段上的效果才留得住；
  新加的条目不写 id。没有 id 的会当成新的。
- 用户改过的地方软件会保留，用户自己加的片段不在剪辑稿里（另外列给你看），不要抄进来，安排画面时避开。
- 剪辑稿只管结构：运镜、效果、转场不在这里写，写了也不会生效。
"""

# What the window keeps beside the sheet for people; not sent back to the AI as part of the sheet.
NOT_FOR_AI = ('compiled', 'conversation', 'brief', 'note')


def footage_dir(project_path) -> Path:
    """Where a project's footage indexes are kept: next to it, ``<工程名>.footage/<素材名>/``."""
    path = Path(project_path)
    return path.with_name(path.stem + FOOTAGE_SUFFIX)


def footage_pages(folders) -> str:
    """The ``index.md`` pages of indexed footage, trimmed to fit."""
    pages = []
    for folder in folders:
        page = Path(folder) / 'index.md'
        if page.is_file():
            pages.append(page.read_text(encoding='utf-8'))
    text = '\n'.join(pages)
    if len(text) > MOST_FOOTAGE_CHARS:
        text = text[:MOST_FOOTAGE_CHARS] + '\n…（素材索引太长，后面的画面文字省略了）\n'
    return text


def build_messages(*, transcript, footage, media, brief, current=None, history='', added=()) -> list:
    """The request: the guide, then what the AI works from. ``media`` is the sheet's media table;
    ``history`` the earlier rounds of the window's conversation (already in ``current``); ``added`` what the
    person put on the timeline themselves (``cut_compile.user_clips``)."""
    parts = ['## 素材（剪辑稿的 media 就用这些键名和路径）',
             json.dumps(media, ensure_ascii=False, indent=1),
             '## 素材索引', footage or '（没有索引）',
             '## 配音字幕', transcript]
    if current:
        shown = {key: value for key, value in current.items() if key not in NOT_FOR_AI}
        parts += ['## 现在的剪辑稿（从时间轴读回，人改过的地方已经在里面）',
                  json.dumps(shown, ensure_ascii=False, separators=(',', ':'))]
    if added:
        parts += ['## 用户自己加的片段（只给你看，不要写进剪辑稿）', json.dumps(list(added), ensure_ascii=False)]
    if history:
        parts += ['## 之前几轮说过的话（结果已经在现在的剪辑稿里）', history]
    parts += ['## 用户的脚本和要求', brief.strip() or '（没写；按配音内容和素材自己安排）',
              '只回剪辑稿 JSON（紧凑写法，不要缩进）。']
    return [{'role': 'system', 'content': GUIDE}, {'role': 'user', 'content': '\n\n'.join(parts)}]


def repair_message(reply, problems) -> list:
    """The turn that sends the sheet's problems back for one more try."""
    listed = '\n'.join(f'- {problem}' for problem in problems[:40])
    return [{'role': 'assistant', 'content': reply},
            {'role': 'user', 'content': f'这份剪辑稿有这些问题：\n{listed}\n改好后回完整的一份 JSON，不要别的字。'}]


def parse_reply(text) -> dict:
    """The sheet in an AI's answer: the outermost JSON object, fences and chatter around it ignored."""
    text = str(text or '')
    start = text.find('{')
    if start < 0:
        raise cs.CutSheetError(['回答里没有 JSON'])
    depth, inside, escaped = 0, False, False
    for index in range(start, len(text)):
        char = text[index]
        if inside:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                inside = False
        elif char == '"':
            inside = True
        elif char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                try:
                    sheet = json.loads(text[start:index + 1])
                except json.JSONDecodeError as error:
                    raise cs.CutSheetError([f'JSON 读不了：{error}']) from None
                if not isinstance(sheet, dict):
                    raise cs.CutSheetError(['回答不是一个 JSON 对象'])
                return sheet
    raise cs.CutSheetError(['JSON 没有写完（回答可能被截断）'])


def ask(provider, messages, *, base_dir=None, cancel_check=None, progress=None):
    """Send the request, check the sheet, and give the AI one more try with its problems listed.
    Returns ``(sheet, reply text)``; raises ``CutSheetError`` when the second answer still fails."""
    reply = ''
    for attempt in range(2):
        if progress:
            progress('正在等 AI 写剪辑稿…' if attempt == 0 else '剪辑稿有问题，正在让 AI 改…')
        reply = provider.complete(messages, max_tokens=MAX_TOKENS, temperature=0.2, timeout=(30, 900),
                                  cancel_check=cancel_check, stage='polish', operation_kind=OPERATION,
                                  enable_thinking=False)
        try:
            sheet = parse_reply(reply)
            cs.clean(sheet, base_dir=base_dir)
            return sheet, reply
        except cs.CutSheetError as error:
            if attempt:
                raise
            messages = [*messages, *repair_message(reply, error.problems)]
    raise AssertionError('unreachable')
