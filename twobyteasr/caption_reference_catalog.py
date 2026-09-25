"""Author-read public projects and explicit adaptations, never imported code."""
import re


def is_ice(prompt):
    return bool(re.search(r'冰|霜|冰河世纪|ice\s*age|glaci(?:er|al)|frost|frozen',str(prompt),re.I))


def component_style(prompt):
    from .caption_style_reference import is_balatro
    return 'ice' if is_ice(prompt) else 'balatro' if is_balatro(prompt) else None


PROJECTS = [
    dict(title='Remotion Captioneer / Karaoke',url='https://github.com/neutral-Stage/remotion-captioneer/blob/main/src/components/Karaoke.tsx',
         observation='逐帧时间驱动字内渐变填充；转译为正文稳定、局部冰光/冻结显现，与真实cue时间绑定，不伪造字级音频对齐。'),
    dict(title='Codrops KineticTypePageTransition',url='https://github.com/codrops/KineticTypePageTransition/blob/main/src/js/typeTransition.js',
         observation='暂停GSAP时间线、独立层次及逆向错峰；转译成冰壳/霜层/文字分层凝结和逆序退散，不照搬全屏旋转与大幅字位移。'),
    dict(title='Textillate',url='https://github.com/jschr/textillate/blob/master/jquery.textillate.js',
         observation='入场/出场分开、分组与延迟参数独立；转译为有界组错峰，短cue压缩阶段，不引入随机顺序或第二时钟。'),
    dict(title='Codrops Kinetic Typography with Three.js',url='https://github.com/marioecg/codrops-kinetic-typo',
         observation='研究作者README的字面材质/着色器方向；在本项目用静态SVG切面和局部混合模拟体积，不导入Three.js或声称物理折射。'),
]

TRANSLATION = [
    '先列材料的结构、透光/反光与形成/消散过程，再选配色：冰是厚边/内部切面/局部裂纹/霜，火是热源/余烬/热扰动，金属是倒角/固定拉丝/移动反光，木刻是纤维/凹槽/压印，CRT是磷光和持续扫描。',
    '底板承托、字面填充和强调层分开；正文用完整实心笔画和低噪声阅读区，材质集中在厚边与局部字面，不用空心双描边代替冰刻。',
    '主体进退表达主题事件：结晶锁定→霜层透字→稳定阅读→裂缝展开→冰片退散；局部冷光以真实毫秒周期持续，整句不抖动。',
    '字幕本体中性底、统一包络动画先审查，再看视频叠加；保留全幅坐标与透明输出，短cue/长句/无重点词不丢框。',
]
