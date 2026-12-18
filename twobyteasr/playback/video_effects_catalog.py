"""Declarative, version-stable FX identifiers shared by the drawer, renderer and Bunny."""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Parameter:
    key: str
    label: str
    default: float | int | str
    control: str = 'slider'
    minimum: float = 0.
    maximum: float = 1.
    step: float = .01

    @property
    def interpolation(self):
        return 'linear' if self.control == 'slider' else 'hold'

    def clean(self, value):
        if self.control == 'text':
            return str(value)[:64]
        if self.control == 'color':
            return str(value) if re.fullmatch(r'#[0-9a-fA-F]{6}', str(value)) else self.default
        try:
            numeric = float(value)
            numeric = min(self.maximum, max(self.minimum, numeric)) if math.isfinite(numeric) else self.default
            return int(round(numeric)) if self.control == 'integer' else numeric
        except (ValueError, TypeError, OverflowError):
            return self.default


MIX = Parameter('mix', '混合量', 1.)
POWER = Parameter('amount', '强度', .72)
SPEED = Parameter('speed', '节奏', 1., minimum=.1, maximum=4., step=.05)
SEED = Parameter('seed', '随机种子', 17, 'integer', 0, 65535, 1)
COUNT = Parameter('count', '粒子数量', 48, 'integer', 1, 192, 1)
GRAVITY = Parameter('gravity', '重力', 1.25, minimum=.1, maximum=3.)
BOUNCE = Parameter('bounce', '反弹系数', .62, maximum=.95)
DEPTH = Parameter('depth', '景深', .65)
TEXT = Parameter('text', '文字', 'GROW', 'text')
TEXT_TO = Parameter('to_text', '目标文字', 'BLOOM', 'text')
COLOR = Parameter('color', '颜色', '#ffbf50', 'color')
END_COLOR = Parameter('end_color', '终点色', '#5542cf', 'color')
ANGLE = Parameter('angle', '角度', 18., minimum=-180, maximum=180, step=1.)
# 2026-12-18: the 运镜 transitions move straight unless told otherwise (18° pushed on a slant).
MOVE_ANGLE = Parameter('angle', '角度', 0., minimum=-180, maximum=180, step=1.)
QUALITY = Parameter('quality', '量化质量', 18, 'integer', 1, 95, 1)
SOFT = Parameter('softness', '羽化', .12, minimum=.005, maximum=.8)


@dataclass(frozen=True)
class Preset:
    id: str
    title: str
    category: str
    kind: str
    family: str
    tags: tuple[str, ...]
    parameters: tuple[Parameter, ...]

    def defaults(self):
        return {field.key: field.default for field in self.parameters}


CATALOG: dict[str, Preset] = {}


def _group(kind, category, family, parameters, rows):
    for row in rows.strip().splitlines():
        key, title, *aliases = row.strip().split('|')
        if title.startswith('Impact '):
            # 2026-12-04 (user): the word 「Impact」 before these names says nothing; the old
            # name stays findable (search, Bunny) and the identifiers are unchanged.
            aliases.append(title)
            title = title[len('Impact '):]
        if key in CATALOG:
            raise ValueError(key)
        CATALOG[key] = Preset(key, title, category, kind, family, tuple(aliases), parameters)


_group('effect', '故障与信号', 'signal', (MIX, POWER, SPEED, SEED), '''
jlitch|Jlitch 扫描撕裂|扫描撕裂|通道错位|横向撕裂|saomiaosilie
datamosh|Datamosh 帧块拖移|帧块拖移|数据蚊|码流拖影
pixel_sort|Pixel Sort 像素排序|像素排序|pixelsort
rgb_split|RGB 色散|色差|色散|通道分离
vhs|VHS 磁带|录像带|磁带噪点|扫描线
crt|CRT 球面屏|球面失真|显像管
digital_glitch|Digital Glitch 数码故障|信号损坏|数码故障
tracking|磁头失锁|tracking error
interlace|隔行梳齿|interlace
''')
_group('effect', '故障与信号', 'jpeg', (MIX, POWER, QUALITY, SEED, SPEED), 'jpeg_glitch|JPEG Glitch 块损坏|JPEG故障|DCT|压缩损坏|量化偏移')
_group('effect', '色彩与影调', 'color', (MIX, POWER), '''
exposure|曝光|exposure
contrast|对比度|contrast
saturation|饱和度|saturation
mono|黑白|monochrome
sepia|褐色旧照|sepia
invert|负片反相|negative
warm|暖色温|warmth
cool|冷色温|cool tone
bleach|漂白旁路|bleach bypass
teal_orange|青橙调色|teal orange
duotone|双色调|duotone
posterize|色阶海报|posterization
solarize|日晒反转|solarize
shadows|提阴影|lift shadows
highlights|压高光|highlights
fade_film|褪色胶片|film fade
hue_rotate|色相旋转|hue rotation
cross_process|交叉冲洗|cross process
''')
_group('effect', '镜头与纹理', 'lens', (MIX, POWER), '''
gaussian_blur|高斯模糊|gaussian blur
box_blur|方框模糊|box blur
sharpen|锐化|unsharp
bloom|辉光|bloom
edge_ink|描边墨线|edge ink
emboss|浮雕|emboss
mosaic|像素马赛克|mosaic
vignette|暗角|vignette
tilt_shift|移轴浅焦|tilt shift
halftone|半调网点|halftone
chromatic_lens|边缘色像差|lens aberration
pencil|铅笔素描|pencil sketch
fish_eye|鱼眼|fisheye
mirror_tiles|万花筒|kaleidoscope
bulge|中心鼓胀|bulge
pinch|中心收缩|pinch
''')
_group('effect', '影像动效', 'motion', (MIX, POWER, SPEED), '''
elastic_bounce|Elastic Bounce 弹性跳动|弹性跳动|弹跳
impact_pop|Impact Pop 弹出|弹出|pop motion
impact_shake|Impact Shake 震动|震动|抖动|earthquake
motion_tween|Motion Tween 运动补间|运动补间|补间
slow_zoom|缓推镜头|ken burns
pendulum|钟摆旋转|pendulum
wave_warp|水波折射|wave warp
heat_haze|热浪扭曲|heat haze
ripple|同心涟漪|ripple
film_jitter|胶片跳门|gate weave
rolling_shutter|滚动快门|rolling shutter
light_leak_fx|Light Leaks 漏光|胶片漏光
rays_fx|Rays 放射光|放射光束
film_grain|动态银盐颗粒|grain
''')
_group('effect', '文字动效', 'text', (MIX, POWER, TEXT, COLOR, SPEED), '''
text_grow|Text Grow 文字生长|文字生长|字形生长|wen zhang sheng zhang
kinetic_growth|Kinetic Growth 逐字生长|逐字生长|动感生长
elastic_pop|Elastic Pop 弹性文字|弹性文字|文字弹出
''')
_group('effect', '文字动效', 'text', (MIX, POWER, TEXT, TEXT_TO, COLOR, SPEED), 'text_morph|Text Morph 文字变形|文字变形|字形变形|文字变形生长')
_group('effect', '粒子与装饰', 'particles', (MIX, POWER, COUNT, GRAVITY, BOUNCE, DEPTH, SPEED, SEED), '''
physics_3d|Physics 3D 重力碰撞|3D物理|物理粒子|重力反弹|粒子撒落
particular|Particular 粒子发射|Red Giant Particular|粒子发射器
furikake|Furikake 动漫撒料|撒料|动漫贴纸|表情包碎片|星星闪光|fulikake
''')
_group('effect', '生成与画布', 'fill', (MIX, COLOR), 'solid_color|纯色色块|solid color|纯色')
_group('effect', '生成与画布', 'fill', (MIX, COLOR, END_COLOR, ANGLE), 'gradient_color|渐变色块|gradient|渐变')
_group('effect', '生成与画布', 'canvas', (MIX, POWER), 'portrait_blur|竖屏虚化转横屏|竖转横|竖屏转横屏|高斯虚化背景|portrait to landscape|shuzhuanheng')

# 2026-12-09 (user): more 画面效果, each drawn by the CPU engine (export) and an HLSL twin (playback).
TURB_SIZE = Parameter('size', '纹理大小', .5, minimum=.1, maximum=1.)
WAVES = Parameter('waves', '波数', 6., minimum=1., maximum=30., step=.5)
WAVE_ANGLE = Parameter('angle', '方向', 0., minimum=-180, maximum=180, step=1.)
DISTORT = Parameter('distortion', '畸变', .45, minimum=-1., maximum=1.)
DECAY = Parameter('decay', '衰减', .55, maximum=.95)
COPIES = Parameter('copies', '重影数', 4, 'integer', 1, 8, 1)
THRESHOLD = Parameter('threshold', '阈值', .62, maximum=.98)
RADIUS = Parameter('radius', '半径', .45)
GLOW_COLOR = Parameter('color', '颜色', '#ffd27a', 'color')
EDGE_COLOR = Parameter('color', '颜色', '#58e1ff', 'color')
_group('effect', '影像动效', 'pro', (MIX, POWER, SPEED, TURB_SIZE),
       'turbulent_displace|Turbulent Displace 湍流置换|湍流置换|湍流|置换|turbulence|tuanliu')
_group('effect', '影像动效', 'pro', (MIX, POWER, SPEED, WAVES, WAVE_ANGLE),
       'wave_warp_pro|Wave Warp Pro 波形变形|波形变形|波浪变形|wave warp pro|boxing')
_group('effect', '影像动效', 'pro', (MIX, POWER, SPEED, DECAY, COPIES, WAVE_ANGLE),
       'echo_trail|Echo 回声拖影|回声|拖影|重影|残影|echo')
_group('effect', '镜头与纹理', 'pro', (MIX, DISTORT),
       'lens_distortion|Optics Compensation 镜头畸变|镜头畸变|光学补偿|桶形畸变|枕形畸变|lens distortion')
_group('effect', '镜头与纹理', 'pro', (MIX, POWER), '''
radial_blur_fx|Radial Blur 径向模糊|径向模糊|旋转模糊|spin blur
zoom_blur_fx|Zoom Blur 变焦模糊|变焦模糊|缩放模糊|zoom blur
''')
_group('effect', '镜头与纹理', 'pro', (MIX, POWER, WAVE_ANGLE),
       'directional_blur_fx|Directional Blur 方向模糊|方向模糊|动态模糊|motion blur')
_group('effect', '镜头与纹理', 'pro', (MIX, POWER, THRESHOLD, RADIUS, GLOW_COLOR),
       'glow_pro|Glow Pro 高光辉光|高光辉光|发光|光晕|glow')
_group('effect', '镜头与纹理', 'pro', (MIX, POWER, RADIUS, EDGE_COLOR),
       'edge_glow|Edge Glow 边缘发光|边缘发光|描边发光|霓虹边|edge glow')
_group('effect', '镜头与纹理', 'pro', (MIX, POWER, SPEED),
       'zoom_mosaic|Zoom Mosaic 缩放马赛克|缩放马赛克|呼吸马赛克|zoom mosaic')
_group('effect', '故障与信号', 'pro', (MIX, POWER, SPEED, SEED), '''
rgb_jitter|RGB Jitter 抖动错位|抖动错位|RGB 抖动|色彩抖动|rgb jitter
old_film|Old Film 老电影|老电影|划痕|胶片闪烁|旧胶片|old film
''')

_group('transition', '运镜转场', 'move', (POWER, MOVE_ANGLE), '''
impact_push|Impact Push 推镜|推移|推镜
impact_whip|Impact Whip 甩镜|甩镜|鞭甩
impact_spin|Impact Spin 旋转|旋转转场|Spin Motion
impact_zoom|Impact Zoom 冲镜|缩放转场|Cross Zoom
spring_motion|Elastic Bounce 弹跳转场|Spring Motion|弹跳转场
pop_motion|Pop 弹出转场|Pop Motion|弹出转场
shake_transition|Shake 地震转场|Earthquake|震动转场
tween_transition|Motion Tween 补间转场|运动补间转场
pull_motion|Pull Motion 拉远|拉远转场
travel_motion|Travel Motion 斜向穿行|穿行
flip_motion|Flip Motion 翻面|翻面
fold_motion|Fold Motion 折叠|折叠
block_motion|Block Motion 翻块|翻块
film_roll|Film Roll 胶片滚动|胶片滚动
stretch_slide|Stretch 拉伸推镜|拉伸转场
split_slide|Split 对开|分裂转场
roll_slide|Roll 旋滚|旋滚
motion_camera|Motion Camera 穿梭|摄像机转场
spin_3d|3D Spin 立体旋转|立体旋转
spinback_3d|3D Spinback 回旋|立体回旋
roll_3d|3D Roll 辊转|立体滚动
''')
_group('transition', '光学与溶解', 'optical', (POWER, SOFT), '''
impact_dissolve|Impact Dissolve 叠化|Impact Dissolve|交叉溶解
blur_dissolve|Blur Dissolve 模糊溶解|模糊叠化
impact_flash|Impact Flash 闪光|白闪|闪光
burn_alpha|Burn Alpha 烧蚀透明|透明烧蚀
burn_white|Burn White 白灼烧|白灼烧
burn_chroma|Burn Chroma 色彩烧蚀|彩色灼烧
light_leaks|Light Leaks 胶片漏光转场|Light Leak|漏光转场
rays|Rays 光束转场|Ray|光束转场
dip_black|Dip to Black 黑场|淡黑
dip_color|Dip to Color 色场|色场
add_dissolve|Additive Dissolve 加法叠化|加法溶解
film_dissolve|Film Dissolve 胶片叠化|胶片溶解
luma_fade|Luma Fade 亮度溶解|亮度溶解
light_sweep|Light Sweep 扫光|扫光
chroma_leaks|Chroma Leaks 彩色漏光|彩色漏光
flare|Flare 耀斑|耀斑
glow_transition|Glow 辉光过渡|辉光转场
phosphor|Phosphor 磷光残影|磷光
directional_blur|Directional Blur 方向模糊|方向模糊
lens_blur|Lens Blur 散焦|散焦
radial_blur|Radial Blur 径向旋焦|径向旋焦
zoom_smear|Zoom Blur 缩放拖影|缩放拖影
solar_transition|Solarize 曝光反转|曝光反转
''')
_group('transition', '故障与扭曲转场', 'break', (POWER, SEED), '''
impact_chaos|Impact Chaos 混沌|混沌转场
impact_glitch|Impact Glitch 故障转场|故障转场
vhs_damage|VHS Damage 失真转场|磁带转场
tv_power|TV Power 关机|电视关机
liquid|Liquid Distortion 液化|液化转场
glass|Glass 玻璃折射|玻璃转场
grunge|Grunge 旧片划痕|划痕转场
flicker|Flicker 频闪|频闪
kaleido_transition|Kaleidoscope 镜花|万花筒转场
pixel_transition|Mosaic 像素过渡|马赛克转场
''')
_group('transition', '遮罩与擦除', 'wipe', (POWER, SOFT), '''
linear_wipe|Linear Wipe 直线擦除|线性擦除
clock_wipe|Clock Wipe 时钟|时钟擦除
radial_wipe|Radial Wipe 圆形|虹膜
star_wipe|Star Wipe 星形|星形擦除
neon_wipe|Neon Wipe 霓虹边|霓虹擦除
soft_wipe|Soft Wipe 雾面|柔光擦除
panel_wipe|Panel Wipe 面板|面板擦除
plateau_wipe|Plateau Wipe 斜面|斜面转场
stretch_wipe|Stretch Wipe 拉伸擦除|拉伸擦除
louver|Louver 百叶窗|百叶窗
slice_wipe|Slice 交错切片|切片擦除
wave_wipe|Wave 波浪擦除|波浪擦除
page_peel|Page Peel 揭页|翻页
frame_wipe|Frame 画框|边框转场
mirror_wipe|Mirror 镜面|镜面转场
shape_dissolve|Shape Dissolve 点阵|形状溶解
shape_flow|Shape Flow 流动图形|形状流动
stripe|Stripe 光带|条纹转场
''')

# 2026-12-09 (user): more 过渡.
_group('transition', '遮罩与擦除', 'wipe', (POWER, SOFT), 'turbulent_dissolve|Turbulent Dissolve 湍流溶解|湍流溶解|噪波溶解')
_group('transition', '光学与溶解', 'optical', (POWER, SOFT), '''
film_burn|Film Burn 胶片灼烧|胶片灼烧|烧胶片|film burn
iris_punch|Iris Punch 光圈冲镜|光圈冲镜|光圈转场|iris
''')
_group('transition', '运镜转场', 'move', (POWER, MOVE_ANGLE), '''
rgb_whip|RGB Whip 错位甩镜|错位甩镜|色散甩镜
blinds_switch|Blinds 动感百叶|动感百叶|百叶翻转|格栅切换
elastic_zoom_cut|Elastic Zoom 弹性缩放切|弹性缩放切|弹性缩放
''')


def _fold(text):
    return ''.join(char for char in unicodedata.normalize('NFKC', str(text)).casefold() if char.isalnum())


@lru_cache(maxsize=None)
def _index(preset):
    from pypinyin import lazy_pinyin
    chinese = ''.join(char for char in preset.title if '\u3400' <= char <= '\u9fff')
    syllables = lazy_pinyin(chinese)
    aliases = (preset.id, preset.title, chinese, ''.join(syllables), ''.join(part[0] for part in syllables), *preset.tags)
    return tuple(filter(None, map(_fold, aliases)))


def search(query='', kind=None, category=None):
    needle = _fold(query)
    ranked = []
    for preset in CATALOG.values():
        if (kind and preset.kind != kind) or (category and preset.category != category):
            continue
        if not needle:
            ranked.append((0, preset))
            continue
        aliases = _index(preset)
        scores = [10000 if name == needle else 300 + len(name) if len(name) >= 2 and name in needle
                  else 200 if needle in name else 0 for name in aliases]
        family = _fold(preset.category + ('Film Impact' if preset.kind == 'transition' or preset.id in
                        ('motion_tween', 'impact_shake', 'impact_pop', 'elastic_bounce') else ''))
        score = max(max(scores), 30 if needle in family else 0)
        if score:
            ranked.append((score, preset))
    return [preset for _, preset in sorted(ranked, key=lambda hit: -hit[0])]


def resolve(query, kind=None):
    direct = CATALOG.get(str(query).strip().lower())
    if direct and (not kind or direct.kind == kind):
        return direct
    needle = _fold(query)
    hits = search(query, kind)
    if not needle or not hits:
        raise ValueError('没有找到这个效果或过渡')
    exact = [preset for preset in hits if needle in _index(preset)]
    embedded = [(max((len(name) for name in _index(preset) if len(name) >= 2 and name in needle), default=0), preset)
                for preset in hits]
    best = max(length for length, _ in embedded)
    matches = exact or [preset for length, preset in embedded if length == best and best] or hits
    if len(matches) != 1:
        raise ValueError('请指定一个效果：' + '、'.join(preset.title for preset in matches[:5]))
    return matches[0]


def sample_parameters(preset, values=None, keyframes=None, progress=0.):
    result = {}
    for field in preset.parameters:
        value = field.clean((values or {}).get(field.key, field.default))
        points = (keyframes or {}).get(field.key, [])
        valid = sorted((float(point[0]), field.clean(point[1])) for point in points
                       if isinstance(point, (list, tuple)) and len(point) == 2 and
                       isinstance(point[0], (float, int)) and 0 <= point[0] <= 1)
        if valid:
            left = next((item for item in reversed(valid) if item[0] <= progress), valid[0])
            right = next((item for item in valid if item[0] >= progress), valid[-1])
            value = left[1]
            if field.interpolation == 'linear' and right[0] > left[0]:
                value += (right[1] - value) * (progress - left[0]) / (right[0] - left[0])
        result[field.key] = value
    return result
