"""Art guidance shared with every fresh authored request, not a layout template."""

MATERIAL_DIRECTION = {
    'priority': '当前原始要求优先；先主题形体和动作，再融入中文，最后适配。不要继承无关题材。',
    'surface_before_type': '先明确主体轮廓、前后层次、厚度与局部纹理；隐藏正文后仍看得出所要求的世界。',
    'color': '按主题实体分配主色、背景实体面、字芯、暗部和局部强调色，像素尺度统一。',
    'motion': '主动作与细节错峰、有可见因果，安排建立、持续、离开；不是三稿同一种平移淡入。允许正文参与装配/揭示。',
    'timing': '6秒作品先看完整连续动画。build=min(buildMs,cueMs*0.20)，resolve=min(resolveMs,cueMs*0.15)，start/end为各相位内比例。',
    'restraint': '重复有界、任意seek确定；局部动作不等于全体同步闪烁，环境层与正文层清晰分工。',
    'review': '检查连续入场/保持/出场、无字主体、含中文和游戏合成；描述必须能在实际画面中找到。',
}

MOTION_DELIVERY = '''1920×1080透明外画布、局部实体字幕簇；{{text}}、var(--wt-font)、var(--wt-size)；静态CSS，无animation/transition/keyframes，图层在cueHtml。不使用脚本、网络URL、回调、墙钟或随机数。
MotionSpec version=1/runtime=gsap/buildMs(0..800)/resolveMs(0..500)/tracks(1..32)；每条track限定内部class selector、phase build/breathe/resolve、start/end 0..1、ease、from/to相同属性。
selector只支持单class（如.subject）、class后代链（.subject .detail）、class子级链（.subject > .detail），或末尾:first-child/:last-child/:nth-child(1..99)/:nth-last-child(1..99)。不支持复合class .a.b（例如.subject.main）、逗号、ID、标签或属性选择器；需要更精确目标时在自己cueHtml的目标元素上设计独立class。不可选择.wt-cue/.wt-stage/.wt-scope/.subtitle-placement/.theme-motion或含这些前缀的class，宿主位置由用户所有。
可用opacity/x/y/xPercent/yPercent/rotation/rotationX/rotationY/scaleX/scaleY/clipPath(inset或polygon)/backgroundPositionX/backgroundPositionY；坐标数字以1080高参考像素计，scale为倍率。ease可用none、power1/2/3.in/out/inOut、sine.in/out/inOut、expo.in/out、固定back.out(1.7)用于短促装配回弹及steps(2)..steps(32)。
数值范围：opacity 0..1；x/backgroundPositionX -1920..1920；y/backgroundPositionY -1080..1080；xPercent/yPercent -100..100；rotation -180..180；rotationX/rotationY -80..80（不能用180度翻面）；scaleX/scaleY 0..3；strokeDashoffset -10000..10000。全部为JSON数字；clipPath只用数字组成的inset()/polygon()，transformOrigin形如50% 50%。start必须小于end，实际同一节点同一属性的时间区间不可重叠，顺序相位合法；不同selector可能匹配同一节点。创作时在这些有限范围内设计动作，不假定适配器会重写超界值。
breathe最多8条，允许repeat整数0..24和yoyo布尔值；start/end包含全部重复的总窗口，并非单次长度。分层组织环境、装置或材质动作；稳定阅读时不持续移动整句，不给宿主动作；结束硬清场，至少65%稳定阅读段。字面纹理可在text-clipped背景移动，扫描副本文案必须aria-hidden并与正文共用字体尺寸。'''
