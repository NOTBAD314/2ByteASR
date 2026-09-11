"""Art guidance shared with every fresh authored request, not a layout template."""

MATERIAL_DIRECTION = {
    'priority': '当前原始要求高于历史偏好与这些默认建议；不能机械套色板、字形、构图或装饰。',
    'surface_before_type': '先设计无字幕的HTML物件：轮廓、实体面、厚度、留白和主题材质。随后把正文纳入物件，不用普通文字盖住装饰条。',
    'opacity': '透明画布只指字幕簇之外；实体牌面/机壳/CRT玻璃后屏常态不透明，字芯不得透底。只在用户明确指定玻璃/水晶或局部转场时使用语义透光。',
    'color': '按物件和主题分配3–5个颜色角色。Balatro蓝筹码/红倍率是局部符号，不意味着整句蓝字或整块红蓝计分框。禁止没有内容依据的巨大120×4=480。',
    'build_resolve': '入退场演出主题因果：翻发纸牌并带出印字、金币压印反光揭字、16bit错位切片校准、CRT点火展开与水平线熄屏。禁止三稿都是整块平移加淡入。',
    'living_type': '保持阶段有可持续的局部材质，并与字面真实交互：把扫描带/磷光/细杂色/foil限制在同文案字形内部。单独横扫背景而字面完全不变不算。正文坐标和实色字芯稳定。',
    'restraint': '重复次数有限、任意seek一致；微纹理不能破坏中文笔画或形成全幅闪屏；短cue降低纹理循环密度，优先留足阅读。不要逐字蹦跳。',
    'review': '分别看无字装置、带字英雄、入场中段、持续材质两个时刻、退场中段、浅深与游戏背景；按实际像素拒收，不能用平均分掩盖透明/字体/语义失败。',
}

MOTION_DELIVERY = '''1920×1080透明外画布、局部实体字幕簇；{{text}}、var(--wt-font)、var(--wt-size)；静态CSS，无animation/transition/keyframes，图层在cueHtml。不使用脚本、网络URL、回调、墙钟或随机数。
MotionSpec version=1/runtime=gsap/buildMs(0..800)/resolveMs(0..500)/tracks(1..32)；每条track限定内部class selector、phase build/breathe/resolve、start/end 0..1、ease、from/to相同属性。
可用opacity/x/y/xPercent/yPercent/rotation/rotationX/rotationY/scaleX/scaleY/clipPath(inset或polygon)/backgroundPositionX/backgroundPositionY；坐标数字以1080高参考像素计，scale为倍率。ease可用none、power1/2/3.in/out/inOut、sine.in/out/inOut、expo.in/out及steps(2)..steps(32)。
breathe最多8条，允许repeat整数0..24和yoyo布尔值；start/end包含全部重复的总窗口，并非单次长度。只对低幅局部材质重复，不动正文坐标、不给宿主动作；结束硬清场，至少65%稳定阅读段。字面纹理可在text-clipped背景移动，扫描副本文案必须aria-hidden并与正文共用字体尺寸。'''
