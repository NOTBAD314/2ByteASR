"""Scope optional techniques to evidence, independently of IP and palette."""
import re


def language(context):
    brief=context.get('visual_brief') or {}
    visual=brief.get('reference') or {}
    evidence=' '.join([context.get('subject',''),*(visual.get('must_keep') or [])]).casefold()
    evidence=re.sub(r'(?:不要|去掉|禁止|不用|排除|无|避免)[^，。；、\n]{1,24}','',evidence)
    digital=re.search(r'特摄|特撮|[假仮]面[骑騎]|仮面ライダー|kamen[ -]?rider|tokusatsu|复眼|点阵|仪表|机械|数码|电子|像素|芯片|电路|机甲|朋克|科幻|装甲|天线|robot|pixel|cyber|mecha|hud',evidence)
    organic=re.search(r'冠饰|花丝|宫廷|神圣|古典|古风|水墨|花卉|雪晶|神话|魔神|奇幻|幻想|书法|baroque|fantasy|calligraph',evidence)
    if digital and organic:return 'mixed'
    return 'digital' if digital else 'ornamental' if organic else 'open'


def guidance(context):
    mode=language(context)
    if mode=='digital':
        return ('只围绕最有辨识度的局部器官画轮廓。以折线和有负形的色块构图，避免同心旋涡和一连串渐小的曲线。'
                '若是发光屏或复眼，文字点阵是主体，不能只画外框。分别清晰勾出字形拐角、暗色沟槽和斜向反光。'
                '自绘 matrix 点阵字，用非对称的 01 笔画而非随机圆点。成对结构在局部 x 方向各留半宽。'
                '尖形用细长 ray、blade 斜向展开；多色分区用 accent 与 energy 区分，优先可见的明亮渐变。'
                '保留关键弧形读数或时间刻度，但不要让表盘盖住主体。一次只选有依据的结构。')
    if mode=='ornamental':
        return ('遵循典雅器物、自然纹样或书画的轻重关系。避免用科技部件解释神性或传统艺术。'
                '可用有指向的细线和断开的曲线骨架，适合冰雪的题材可用 branch 枝杈、ray 细长折光，'
                '适合装饰艺术的题材仅沿重要拐点用 filigree 细丝，穿插透光留白。不要直接临摹画面中的人物、衣料、器官。')
    return '只采用有视觉依据的图元；图元库不代表题材必须包含某一类装饰。'


def curate(context,rows,score):
    """A coherent non-technical brief may veto an unrelated cluster of machine ornaments.
    Mixed media, requested industrial motifs and isolated accents remain available.
    """
    mode=language(context)
    if mode not in ('ornamental','digital') or not isinstance(rows,list) or not isinstance(score,dict):
        return rows,score,[]
    if any(not isinstance(r,dict) for r in rows):
        raise ValueError('图层需要完整对象')
    excluded=({'ticks','dial','gem','compound','matrix','fin'} if mode=='ornamental'
              else {'filigree','branch'})
    kinds={r.get('kind') for r in rows if isinstance(r,dict)}
    if len(kinds & excluded)<2 or not kinds.intersection({'filigree','ray','branch','path'}):
        return rows,score,[]
    keep=[i for i,r in enumerate(rows) if r.get('kind') not in excluded]
    parts=score.get('parts') or []
    if not keep or not parts:return rows,score,[]
    if all(isinstance(p,dict) and type(p.get('i'))==int for p in parts):
        adjusted=[dict(p,i=keep.index(p['i'])) for p in parts if p['i'] in keep]
    elif all(r.get('action') for r in rows):
        adjusted=[dict(i=j,**{k:rows[i][k] for k in ('action','at','span','turn','pulse') if k in rows[i]})
                  for j,i in enumerate(keep)]
    else:
        return rows,score,[]
    if not adjusted:return rows,score,[]
    return [rows[i] for i in keep],dict(score,parts=adjusted),sorted(kinds & excluded)
