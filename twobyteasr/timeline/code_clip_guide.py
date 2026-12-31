"""How an AI writes a code clip (2026-12-23): the answer of ``get_editing_guide(about="code_clip")``.

One text for whoever edits, like ``editing_guide.STEPS``. It is long because it is read only when a page is about to be
written; the tools' own descriptions stay short.
"""
from __future__ import annotations

GUIDE = """# 写代码片段

代码片段是一张小网页，软件把它一帧一帧画成透明的视频，放在画面上面。它能做原生效果做不到的东西：带数字的图卡、图表、会动的说明、特别的转场图形。

## 先想清楚
- 原生工具做得到的不要写代码：推近用 `camera_move`，震动、闪光、模糊用 `add_effect`，换场用 `add_transition`，单纯放一张图用 `add_overlay_clip`。
- 一部片用同一种样子。先看这部片已经有的：`inspect_timeline_layers` 里轨道「代码片段」上的，用 `read_code_clip` 读出来照着改，不要每张换一个风格。
- 先用 `look_at_timeline` 看要放的那几秒，字和卡片避开脸、血条、按钮和字幕。

## 先用现成的
软件自带一套图卡，样子叫「游戏工牌」：深色吊牌、警戒线、金色数字，从画面上边垂下来。**游戏实况的图卡默认用它**，偏好里写了别的样子就照偏好。
- 有哪几张、各填什么，在这份回答的 cards 里。`draw_code_clip(card="sum", params={…})`：只写要改的值，不用写源代码，用户之后照样能在面板里改。
- 对准时间：add_at、answer_at 是这张卡自己的第几秒。先从字幕表找到说出那句话的时刻，减去 start_s 就是。
- 卡片从上面垂下来，会盖住画面上半部。算式、说明牌出现时画面没有看点，可以用 `add_effect` 把底下的画面虚化；画面有看点时只用收集进度和框出一处。
- 现成的不够用才自己写。先 `read_code_clip(card="note")` 看它怎么写，沿用同一套外框、颜色、字体和进退场，整部片看起来才是一套。

## 自己写
- 一整张 HTML，自带 CSS 和脚本。大小就是影片的画面（`draw_code_clip` 会回 width、height），整页透明，`body` 不要背景色。
- 必须有 `function frame(t)`：`t` 是这个片段里的第几秒。每一帧都会叫一次，画面只能由 `t` 算出来。
  不要用 setTimeout、setInterval、requestAnimationFrame，它们不会响。CSS 动画和 SVG 动画可以用，会跟着 `t` 走。CSS transition 不能用。
- 别人可能改的字、数字、颜色全部放进 `<script type="application/json" id="params">{…}</script>`，画的时候从那里读，不要写死在别处。
  再用 fields 说明每一个是什么，用户就能在面板里自己改。文字可能变长，留出换行或缩小的余地。
  params 里写一个 `seconds`，软件会填成这个片段真正的长度，退场就对着它算。
- 不能联网，读不到电脑里的文件。图片用 images 传进来，网页里写 `{{image:名字}}` 当 src。
  字体写 `@font-face{font-family:X;src:url(https://tubai.invalid/文件名)}`，能用的文件名在 fonts 里。
- 开头和结尾要有进出场，各 0.2–0.4 秒：第一帧和最后一帧应该是空的，或已经在画面外面。中间至少停到能读完，每秒大约 5 个字。
- 尺寸用 vmin、vw、vh 写，不写死 px，换一种画面大小也不会出界。
- 画面里最多两种字体、一种强调色。字不小于画面高度的 4%。不要到处加发光和渐变。
- 声音不能写在里面，要声音用 `add_sounds`。

## 最小的例子
```html
<!doctype html><meta charset="utf-8">
<style>
@font-face{font-family:T;src:url(https://tubai.invalid/SmileySans-Oblique.woff2)}
body{margin:0;overflow:hidden}
#card{position:absolute;left:6%;top:10%;padding:2.6vmin 4vmin;border-radius:1.7vmin;background:#16181df0;color:#fff;font:6.7vmin T}
#card b{color:var(--ink)}
</style>
<div id="card"><span id="say"></span> <b id="n"></b></div>
<script type="application/json" id="params">{"say":"平均","each":36,"ink":"#ffcf4a","seconds":4}</script>
<script>
const p=JSON.parse(document.getElementById('params').textContent),card=document.getElementById('card'),END=p.seconds;
document.getElementById('say').textContent=p.say;card.style.setProperty('--ink',p.ink);
const out=x=>1-Math.pow(1-Math.min(1,Math.max(0,x)),3);
function frame(t){
  const shown=out(t/.35)*(1-out((t-(END-.3))/.3));
  card.style.opacity=shown;card.style.transform=`translateY(${(1-shown)*4}vmin)`;
  document.getElementById('n').textContent=Math.round(p.each*out((t-.2)/.8))+' 抽';
}
</script>
```
fields：`[{"key":"say","label":"前面的字","type":"text","max":8},{"key":"each","label":"平均几抽","type":"number","min":1,"max":999},{"key":"ink","label":"强调色","type":"colour"}]`

## 画完以后
1. 看 `draw_code_clip` 给的几张小图：字有没有出界、叠在一起、太小。warnings 里说的逐条处理。不好就改源代码再画，用 clip_id 或上一次的 code_id 接着改，不用整张重写。
2. `place_code_clip` 放上去，再用 `look_at_timeline` 看它和影片叠在一起的样子。
3. 用户改过的字以用户的为准。要改样子时先 `read_code_clip`，从它现在的值接着做。
"""


def guide() -> dict:
    from ..exports.code_render import MAX_SECONDS, font_names
    from .code_cards import told
    return dict(steps=GUIDE, cards=told(), fonts=font_names(), most_seconds=MAX_SECONDS)
