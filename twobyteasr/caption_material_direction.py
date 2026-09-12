"""Art guidance shared with every fresh authored request, not a layout template."""

MATERIAL_DIRECTION = {
    'priority': '当前原始要求高于历史偏好与这些默认建议；不能机械套色板、字形、构图或装饰。',
    'surface_before_type': '先设计无字幕的HTML物件：轮廓、实体面、厚度、留白和主题材质。随后把正文纳入物件，不用普通文字盖住装饰条。',
    'opacity': '透明画布只指字幕簇之外；实体牌面/机壳/CRT玻璃后屏常态不透明，字芯不得透底。只在用户明确指定玻璃/水晶或局部转场时使用语义透光。',
    'color': '按物件和主题分配3–5个颜色角色。Balatro蓝筹码/红倍率是局部符号，不意味着整句蓝字或整块红蓝计分框。禁止没有内容依据的巨大120×4=480。',
    'build_resolve': '入退场演出主题因果：翻发纸牌并带出印字、金币压印反光揭字、16bit错位切片校准、CRT点火展开与水平线熄屏。禁止三稿都是整块平移加淡入。',
    'living_type': '保持阶段按材质选择低幅动作并进入字面：纸为油墨浓淡/纸纤维；金属为浮雕亮边/慢反射；CRT才用扫描/磷光/信号噪声。不要把这份举例列表全部套给每稿；字芯和阅读位置稳定。',
    'object_grammar': 'A抽牌翻面后油墨落版与套印归位，翻回收牌，拒绝横向擦字/纸面金属扫光。B金币接触后冲压建立字面深度，慢速分层非等距反光、松模弹出，拒绝CRT纹。C亮线开机、局部不对称切片锁定、玻璃内低幅扫描干扰、关机收点。物件层次必须在隐藏正文时成立。',
    'timing': '先换算实际毫秒：build=min(buildMs,cueMs*0.20)，resolve=min(resolveMs,cueMs*0.15)。3秒A用600ms窗口，可将印字放在0.15–1.0共510ms，不以提高buildMs误称更长；禁止bounce与三稿同一擦除模板。',
    'metal_reflection': '用预定的不等间隔、不同角度/宽度/亮度的有限轨道。币缘、浮雕符号与压印字有不同反射响应；不周期复制同一光带。符号先按真实字面包围框检查视觉中心，装饰标签独立留位。',
    'restraint': '重复次数有限、任意seek一致；微纹理不能破坏中文笔画或形成全幅闪屏；短cue降低纹理循环密度，优先留足阅读。不要逐字蹦跳。',
    'review': '分别看无字装置、带字英雄、入场中段、持续材质两个时刻、退场中段、浅深与游戏背景；按实际像素拒收，不能用平均分掩盖透明/字体/语义失败。',
}

MOTION_DELIVERY = '''1920×1080透明外画布、局部实体字幕簇；{{text}}、var(--wt-font)、var(--wt-size)；静态CSS，无animation/transition/keyframes，图层在cueHtml。不使用脚本、网络URL、回调、墙钟或随机数。
MotionSpec version=1/runtime=gsap/buildMs(0..800)/resolveMs(0..500)/tracks(1..32)；每条track限定内部class selector、phase build/breathe/resolve、start/end 0..1、ease、from/to相同属性。
selector只支持单class（如.paper-text）、class后代链（.paper-text .ink）、class子级链（.paper-text > .ink），或末尾:first-child/:last-child/:nth-child(1..99)/:nth-last-child(1..99)。不支持复合class .a.b（例如.paper-text.main）、逗号、ID、标签或属性选择器；需要更精确目标时在自己cueHtml的目标元素上设计独立class。不可选择.wt-cue/.wt-stage/.wt-scope/.subtitle-placement/.theme-motion或含这些前缀的class，宿主位置由用户所有。
可用opacity/x/y/xPercent/yPercent/rotation/rotationX/rotationY/scaleX/scaleY/clipPath(inset或polygon)/backgroundPositionX/backgroundPositionY；坐标数字以1080高参考像素计，scale为倍率。ease可用none、power1/2/3.in/out/inOut、sine.in/out/inOut、expo.in/out及steps(2)..steps(32)。
数值范围：opacity 0..1；x/backgroundPositionX -1920..1920；y/backgroundPositionY -1080..1080；xPercent/yPercent -100..100；rotation -180..180；rotationX/rotationY -80..80（不能用180度翻面）；scaleX/scaleY 0..3；strokeDashoffset -10000..10000。全部为JSON数字；clipPath只用数字组成的inset()/polygon()，transformOrigin形如50% 50%。start必须小于end，同一selector/phase/property的时间区间不可重叠。创作时在这些有限范围内设计动作，不假定适配器会重写超界值。
breathe最多8条，允许repeat整数0..24和yoyo布尔值；start/end包含全部重复的总窗口，并非单次长度。只对低幅局部材质重复，不动正文坐标、不给宿主动作；结束硬清场，至少65%稳定阅读段。字面纹理可在text-clipped背景移动，扫描副本文案必须aria-hidden并与正文共用字体尺寸。'''
