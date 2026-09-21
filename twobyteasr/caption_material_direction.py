"""Art guidance shared with every fresh authored request, not a layout template."""

MATERIAL_DIRECTION = {
    'priority': '最新用户要求覆盖旧反馈。默认保留主题文字框、可辨识角色与认可动效，在完整作品上增强材质和层次；只有用户明确选择无框才另行设计。不得把“像弹幕框、平、单调”解释为去框。',
    'composition': '框体、文字、角色共同构图。主要阅读阶段保留有实际承托作用、能与游戏背景分离的主题框或底板，不能用细线、近透明空框或入场后消失的框交差。框形可随主题变化，角色保持辨识度和接触、遮挡、锚点关系；按阅读需求优化留白，不以变小或去除主体证明改善。',
    'typography': '文字材质是独立目标，不以字体正确代替完成。CRT字有像素栅格、磷光辉光、微色差和玻璃后显像；木刻/纸牌字有阴刻暗边、浅浮雕/压印高光与纸木纹耦合、局部油墨厚薄；冰雪字有冷反光、霜面与冰晶边缘；日常强调字有厚度、喷印或纸板表面。按题材选有效组合并实际看笔画，不能只给边框加材质。按语义选重点字组，无重点整句统一，禁止助词或逐字等量放大。字号/字重/字距/分组共同形成主次；改字体名和加光不等于设计。',
    'color': '配色明度、材质与细节尺度跟随当前主题，不把像素风或深色金属套给所有作品。',
    'motion': '保留已认可动作的对象、错峰、缓动和出入场呼应。入场有主题动作，阅读段形态完整、文字稳定，角色、框沿和材质保留适量持续细节，例如屏内微扫描、冰面折射、耳朵轻动。不能统一压成完全静止，也不能全体同步抖动或各自乱动。结构修改须适配原动作意图，禁止通用淡入淡出替代。',
    'timing': '先以真实文字试渲第一帧、完整入场、多时点阅读、退出过程及末帧，再看正常速度6秒和1.5秒完整动画。框体本身必须参与进出，不能只有文字动而外壳从第一帧就在场，或把整机消失挤到退场段最后一瞬。CRT可机身落位→通电→显字，熄字→暗屏→整机退场；其他主题遵循自身材质动作。build=min(buildMs,cueMs*0.20)，resolve=min(resolveMs,cueMs*0.15)，start/end为各相位内比例。短句时间已压缩，注意给主体足够的可见进出过程。结束清场是宿主清理，不是设计的出场动作。',
    'restraint': '重复有界、任意seek确定；局部动作不等于全体同步闪烁，环境层与正文层清晰分工。',
    'review': '用同文、同背景、同画幅和同时长比较旧稿、失败稿、修订稿；正常比例游戏合成看完整关系、等尺度细节看新增材质、正常速度6秒及1–2秒完整动画看动作是否损失。指出具体形体和时间段。框体角色保留、材质可辨、协调且丰富清楚才是改善；去框、开放排字、文字占比高、实涂面积低或持续动作少都不是加分项。被用户否定稿只作反例。技术通过、可主动采用、设计达标和用户满意分别记录。',
}

DESIGN_SPEC_FIELDS = {
    'theme_identifiers': '当前主题如何体现在可见字形、配色关系、材质或图文关系中；不靠额外口号说明题材。',
    'shape': '主要阅读段完整主题框体的外轮廓、厚度和内部文字空间；角色辨识、框字比例、接触遮挡关系；说明保留了旧稿哪些结构。无框仅在用户明确选择时适用。',
    'material': '分别说明框体和字面材质如何成立：可见纹理、阴刻暗边/压印高光、油墨厚薄或玻璃显像的具体实现，以及字与底板的明暗接触关系；指出相对当前稿新增哪处可见质感。阅读段局部高光/扫描/反射低频变化，正文稳定。不以堆层或灯光数量计分。',
    'typography': '引用本句真实重点字组（或整句统一），写出打包字体/字重、字号/间距/布局，并独立说明笔画表面加工：CRT栅格磷光微色差、木刻阴刻压印与木纸纹、冰雪霜面反光等。不能只写正确字体和文字颜色，不能改词。',
    'text_region': '本句真实文字的行宽/分组和图文比例；板内有无无意义大面积留白，如何围绕文字/角色收紧并保持框体存在感；长短句换行后字面滤镜与阴影副本保持同尺寸同位置，正文在复杂背景上的清晰办法。',
    'composition': '按project_context.effect_scope说明框、文字、角色和装饰在共同局部坐标内的比例与实际接触；写明保护的结构和认可动作、此次允许修改范围，以及入场错峰、阅读段持续细节、出场衔接。不能删掉底板、缩小角色或清空动作来增强设计感。',
}

TEXT_EMPHASIS_DELIVERY = '''语义字组可选能力：在{{text}}的直接父容器写data-emphasis="重点字组|另一字组"（最多4组，每组24字）。宿主只给实际正文中匹配的文字包裹.wt-focus，不插入、删除或改写文字；没有匹配则整句原样；主题框、角色与基本动作不依赖重点词存在，必须继续显示。用作者容器 .copy .wt-focus 设置相对字号、材质和字距，长句自然换行。不要用固定nth-child假设每句第几个字都重要，不要把全文/助词逐字设为重点。不同样例没有相同关键词时允许统一排字。不要对可能不存在的.wt-focus添加MotionSpec轨道；动作可给始终存在的作者文字容器。'''

MOTION_DELIVERY = '''1920×1080透明外画布、局部实体字幕簇；{{text}}、var(--wt-font)、var(--wt-size)；静态CSS，无animation/transition/keyframes，图层在cueHtml。不使用脚本、网络URL、回调、墙钟或随机数。
MotionSpec version=1/runtime=gsap/buildMs(0..800)/resolveMs(0..500)/tracks(1..32)；每条track限定内部class selector、phase build/breathe/resolve、start/end 0..1、ease、from/to相同属性。
selector只支持单class（如.subject）、class后代链（.subject .detail）、class子级链（.subject > .detail），或末尾:first-child/:last-child/:nth-child(1..99)/:nth-last-child(1..99)。不支持复合class .a.b（例如.subject.main）、逗号、ID、标签或属性选择器；需要更精确目标时在自己cueHtml的目标元素上设计独立class。不可选择.wt-cue/.wt-stage/.wt-scope/.subtitle-placement/.theme-motion或含这些前缀的class，宿主位置由用户所有。
可用opacity/x/y/xPercent/yPercent/rotation/rotationX/rotationY/scaleX/scaleY/clipPath(inset或polygon)/backgroundPositionX/backgroundPositionY；坐标数字以1080高参考像素计，scale为倍率。ease可用none、power1/2/3.in/out/inOut、sine.in/out/inOut、expo.in/out、固定back.out(1.7)用于短促装配回弹及steps(2)..steps(32)。
数值范围：opacity 0..1；x/backgroundPositionX -1920..1920；y/backgroundPositionY -1080..1080；xPercent/yPercent -100..100；rotation -180..180；rotationX/rotationY -80..80（不能用180度翻面）；scaleX/scaleY 0..3；strokeDashoffset -10000..10000。全部为JSON数字；clipPath只用数字组成的inset()/polygon()，transformOrigin形如50% 50%。start必须小于end，实际同一节点同一属性的时间区间不可重叠，顺序相位合法；不同selector可能匹配同一节点。创作时在这些有限范围内设计动作，不假定适配器会重写超界值。
breathe最多8条，允许repeat整数0..24和yoyo布尔值；start/end包含全部重复的总窗口，并非单次长度。分层组织环境、装置或材质动作；稳定阅读时不持续移动整句，不给宿主动作；结束硬清场，至少65%稳定阅读段。字面纹理可在text-clipped背景移动，扫描副本文案必须aria-hidden并与正文共用字体尺寸。'''
