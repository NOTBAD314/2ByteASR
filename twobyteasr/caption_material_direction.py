"""Art guidance shared with every fresh authored request, not a layout template."""

MATERIAL_DIRECTION = {
    'priority': '当前原始要求优先。从本句真实正文的语义、字形与阅读重心开始，同时设计主题图形和动作；不要先画容器再填字，不继承无关题材。',
    'composition': '先说明观众第一眼读到什么、哪个字组或形体形成记忆点。文字轮廓和图形共同构图；角色推动、支撑或揭示文字，局部支撑随字宽变化。完整框体只在题材确有需要时使用，不默认头像加长条底板。',
    'typography': '按语义选择重点字组；无自然重点可整句统一，禁止助词或逐字等量放大。主题材质进入笔画、字面或字底关系，字号/字重/字距/倾斜/分组共同形成主次；改字体名和加光不等于排字设计。',
    'color': '配色明度、材质与细节尺度跟随当前主题，不把像素风或深色金属套给所有作品。',
    'motion': '每稿一次清楚的重点动作，让文字与角色/材质发生因果；相关元素独立错峰，然后落成有特色的稳定阅读画面。保持段不反复扫光，不全句持续抖动，出场承接同一视觉逻辑。',
    'timing': '先以真实文字试渲入场/重点/阅读关键帧，再制作6秒完整动画。build=min(buildMs,cueMs*0.20)，resolve=min(resolveMs,cueMs*0.15)，start/end为各相位内比例。',
    'restraint': '重复有界、任意seek确定；局部动作不等于全体同步闪烁，环境层与正文层清晰分工。',
    'review': '全幅游戏合成看第一眼、正文与主体比例；等尺度细节看字形材质；完整动画看重点落定与安静阅读。指出具体形体、空白、字组和时间点；不以关键词、节点数或自评分证明美观。无字图仅排查图层，不能代替含正文作品。',
}

DESIGN_SPEC_FIELDS = {
    'theme_identifiers': '当前主题如何体现在可见字形、配色关系、材质或图文关系中；不靠额外口号说明题材。',
    'shape': '真实正文与图形构成的整体轮廓；第一眼焦点、装饰相对哪个字组的位置和用途；不同于其他稿。',
    'material': '材质具体位于哪些笔画、边缘或局部支撑；哪些高光和纹理服务阅读，哪些装饰可以删除。',
    'typography': '引用本句中确有语义的重点字组（或明确整句统一），写出已打包字体/真实字重、相对字号/间距/布局与字面材质；不能改词。',
    'text_region': '本句真实文字的行宽/分组和图文比例；长短句如何换行及收紧空白，正文在复杂背景上的清晰办法。',
    'composition': '按project_context.effect_scope说明字幕簇在画面中的位置与宽高比例、角色和字组的实际接触处及共同局部坐标；写清一次重点动作如何传递、落定后的阅读画面和出场。不把画布两角的孤立元素称为推动或承托，不以持续闪烁代替设计。',
}

TEXT_EMPHASIS_DELIVERY = '''语义字组可选能力：在{{text}}的直接父容器写data-emphasis="重点字组|另一字组"（最多4组，每组24字）。宿主只给实际正文中匹配的文字包裹.wt-focus，不插入、删除或改写文字；没有匹配则整句原样。用作者容器 .copy .wt-focus 设置相对字号、材质和字距，长句自然换行。不要用固定nth-child假设每句第几个字都重要，不要把全文/助词逐字设为重点。不同样例没有相同关键词时允许统一排字。不要对可能不存在的.wt-focus添加MotionSpec轨道；动作可给始终存在的作者文字容器。'''

MOTION_DELIVERY = '''1920×1080透明外画布、局部实体字幕簇；{{text}}、var(--wt-font)、var(--wt-size)；静态CSS，无animation/transition/keyframes，图层在cueHtml。不使用脚本、网络URL、回调、墙钟或随机数。
MotionSpec version=1/runtime=gsap/buildMs(0..800)/resolveMs(0..500)/tracks(1..32)；每条track限定内部class selector、phase build/breathe/resolve、start/end 0..1、ease、from/to相同属性。
selector只支持单class（如.subject）、class后代链（.subject .detail）、class子级链（.subject > .detail），或末尾:first-child/:last-child/:nth-child(1..99)/:nth-last-child(1..99)。不支持复合class .a.b（例如.subject.main）、逗号、ID、标签或属性选择器；需要更精确目标时在自己cueHtml的目标元素上设计独立class。不可选择.wt-cue/.wt-stage/.wt-scope/.subtitle-placement/.theme-motion或含这些前缀的class，宿主位置由用户所有。
可用opacity/x/y/xPercent/yPercent/rotation/rotationX/rotationY/scaleX/scaleY/clipPath(inset或polygon)/backgroundPositionX/backgroundPositionY；坐标数字以1080高参考像素计，scale为倍率。ease可用none、power1/2/3.in/out/inOut、sine.in/out/inOut、expo.in/out、固定back.out(1.7)用于短促装配回弹及steps(2)..steps(32)。
数值范围：opacity 0..1；x/backgroundPositionX -1920..1920；y/backgroundPositionY -1080..1080；xPercent/yPercent -100..100；rotation -180..180；rotationX/rotationY -80..80（不能用180度翻面）；scaleX/scaleY 0..3；strokeDashoffset -10000..10000。全部为JSON数字；clipPath只用数字组成的inset()/polygon()，transformOrigin形如50% 50%。start必须小于end，实际同一节点同一属性的时间区间不可重叠，顺序相位合法；不同selector可能匹配同一节点。创作时在这些有限范围内设计动作，不假定适配器会重写超界值。
breathe最多8条，允许repeat整数0..24和yoyo布尔值；start/end包含全部重复的总窗口，并非单次长度。分层组织环境、装置或材质动作；稳定阅读时不持续移动整句，不给宿主动作；结束硬清场，至少65%稳定阅读段。字面纹理可在text-clipped背景移动，扫描副本文案必须aria-hidden并与正文共用字体尺寸。'''
