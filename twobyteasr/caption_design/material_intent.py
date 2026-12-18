"""Treat explicit materials as optional references. A subject name is not an effect."""
from __future__ import annotations

from collections import Counter
import re

_MATERIALS = {
    'ice': r'冰晶|冰封|冰霜|冰块|冰塊|寒冰|冰雕|冰雪|冰|霜|\b(?:ice|frost(?:ed)?|glacial)\b',
    'fire': r'火焰|烈火|燃烧|火|\b(?:fire|flames?)\b',
    'metal': r'金属|金屬|拉丝钢|黄铜|镀铬|鎏金|铸铁|\b(?:metallic|metal|chrome|copper|brass)\b',
    'glass': r'磨砂玻璃|玻璃|琉璃|水晶|\b(?:glass|crystal)\b',
    'wood': r'木刻|木纹|木紋|木质|木雕|\b(?:wood|woodcut|wooden)\b',
    'foil': r'烫金|燙金|金箔|银箔|\bfoil\b',
    'screen': r'显像管|顯像管|磷光屏|\bcrt\b',
    'neon': r'霓虹|\bneon\b',
}
_NEGATIVE = re.compile(r'不要|不需要|不想|不用|避免|拒绝|拒絕|不带|不含|不做|不加|不套|无|無|没有|沒有|去掉|禁用|禁止|别|別|排除|取消|远离|非|\b(?:no|not|without|avoid|never|remove|exclude)\b', re.I)
_OBJECT = r'(?:材质|材質|质感|質感|纹理|紋理|效果|特效|外壳|浮雕|字面|字体|字體|字效|字幕|字[样樣]?|描边|底板|边框|发光|texture|material|surface|effect|lettering|type|text|finish|letters|font)'


def affirmed(text):
    """Only affirmative clauses may create a required effect in a legacy graph."""
    return ' '.join(part for part in re.split(r'[,，。；;！!？?\n]|但是|改为|而是|\bbut\b', text)
                    if not _NEGATIVE.search(part))


def requested(prompt):
    found = set()
    denied = set()
    for part in re.split(r'[,，。；;！!？?\n]|但是|改为|而是|\bbut\b', str(prompt or '').casefold()):
        part = part.strip()
        if not part:
            continue
        for kind, pattern in _MATERIALS.items():
            for match in re.finditer(pattern, part):
                left, right = part[:match.start()], part[match.end():]
                if _NEGATIVE.search(left) or re.match(r'\s*(?:不要|不用|不需要|除外|禁用)',right):
                    denied.add(kind)
                    continue
                if re.match(r'(?:箱|淇淋|之|影|车|山|柴|乐|樂|时代|時代|色|蓝|白|红|灰|风格|風格)',right):
                    continue
                # Only a nearby rendering noun, a direct construction verb or
                # an unambiguous standalone material qualifies.
                explicit = (re.match(r'\s*(?:的|般的|感的)?\s*' + _OBJECT, right)
                            or (kind == 'metal' and right.startswith('感'))
                            or re.search(r'(?:做成|制成|雕成|材质为|材質為|字面用|像|采用|made of|carved from)\s*(?:半透明|通透|磨砂|拉丝|哑光|透明)?$',left)
                            or (not left and not right and len(match.group()) > 1)
                            or re.fullmatch('(?:' + '|'.join(_MATERIALS.values()) + '){2,4}', part))
                if explicit:
                    found.add(kind)
    return found - denied


def runaway_markup(text):
    """Never ask a model to continue a pathological list of numbered nodes."""
    names = re.findall(r'''(?:class|id)\s*=\s*["']([\w-]{2,80}?)[-_]?\d+["']''',
                       str(text or '')[:262144], re.I)
    return any(n >= 64 for n in Counter(names).values())
