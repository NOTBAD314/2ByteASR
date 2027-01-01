"""Exact display spellings. Event comparisons always use unscaled values."""
import re

from .number_names import NAMED_EXPRESSIONS

# Suffixes are part of the event, including across English word spaces.
SCALES = {"万": 4, "萬": 4, "亿": 8, "億": 8, "thousand": 3, "million": 6, "billion": 9, "trillion": 12}
SCALED = re.compile(r"(\d+(?:\.\d+)?)\s*(万|萬|亿|億|thousand|million|billion|trillion)")
_CODE = re.compile(
    r"(?:编号|号码|电话|拨打|打给我|致电|热线|座机|手机号?|账号|帐号|账户|身份证|证件|订单|序列号|房间号|邮编|验证码|"
    r"代码|版本|型号|序号|群号|QQ号?|UID|ID|phone|version|account|code|逐位|逐个读)"
    r"\s*(?:为|是|[:：#])?\s*(?:[A-Za-z]+[- ]*)?(?:\d+[ -]+)*$", re.I)
_OPERATOR = re.compile(r"[=+*/×÷^<>≥≤≈±]")
_DATE = re.compile(r"(?:19|20)\d\d(?:0[1-9]|1[012])(?:0[1-9]|[12]\d|3[01])")
_UNIT = re.compile(r"(?:fps|hz|kbps|mbps|帧|赫兹|年|月|日|时|時|点钟|點鐘|分辨率)", re.I)
# These keep a large figure whole (20000 fps, 2026年), but an amount spoken as one is still an amount.
_COUNTED = re.compile(r"(?:fps|hz|kbps|mbps|帧|赫兹|年)", re.I)
# AD一百二十, LV三十: letters that name a value, not a model or a code (RTX, V, P).
STAT_LETTERS = r"AD|AP|HP|MP|LV|LVL|ATK|DEF|EXP|DPS|FPS|CD|SP"
_STAT = re.compile(rf"(?<![A-Za-z])(?:{STAT_LETTERS})$", re.I)
_SPOKEN = re.compile(r"[零〇一二两兩三四五六七八九十百千]*[十百千][零〇一二三四五六七八九十百千]*")


def _arabic_integer_to_chinese(value):
    """Convert a non-negative integer to ordinary simplified Chinese numerals."""
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        return str(value)
    if number == 0:
        return "零"
    if number < 0 or number >= 10**12:
        return str(value)

    digits = "零一二三四五六七八九"
    small_units = ("", "十", "百", "千")
    large_units = ("", "万", "亿")

    def section_text(section):
        result = ""
        pending_zero = False
        for position in range(3, -1, -1):
            divisor = 10**position
            digit, section = divmod(section, divisor)
            if digit:
                if pending_zero and result:
                    result += "零"
                result += digits[digit] + small_units[position]
                pending_zero = False
            elif result and section:
                pending_zero = True
        return result

    sections = []
    while number:
        sections.append(number % 10000)
        number //= 10000
    result = ""
    need_zero = False
    for index in range(len(sections) - 1, -1, -1):
        section = sections[index]
        if not section:
            if result:
                need_zero = True
            continue
        if result and (need_zero or section < 1000):
            result += "零"
        result += section_text(section) + large_units[index]
        need_zero = False
    if result.startswith("一十"):
        result = result[1:]
    return result


def unscale(match):
    """Move the decimal point in text without rounding or integer size limits."""
    number, unit = match.groups()
    whole, _, fraction = number.partition(".")
    places = SCALES[unit]
    digits = (whole + fraction[:places].ljust(places, "0")).lstrip("0") or "0"
    tail = fraction[places:].rstrip("0")
    return digits + ("." + tail if tail else "")


def _scaled(digits, places, suffix):
    tail = digits[-places:].rstrip("0")
    return digits[:-places] + ("." + tail if tail else "") + suffix


def display_quantity(event, text, language):
    raw, value = event.source, event.value
    left, right = text[:event.start], text[event.end:]
    if language not in ("zh", "ja", "en", "", "auto"):
        return raw
    # Old recognition receipts can still contain an amount inside a name.
    if language in ("zh", "", "auto") and NAMED_EXPRESSIONS.match(text, event.start):
        return raw
    spoken = len(raw) > 1 and bool(_SPOKEN.fullmatch(raw)) and bool(_COUNTED.match(right.lstrip()))
    if (_CODE.search(left) or _UNIT.match(right.lstrip()) and not spoken
            or re.search(r"[A-Za-z_#]$", left) and not (language in ("zh", "", "auto") and len(raw) > 1 and not raw.isascii() and _STAT.search(left))
            or re.match(r"[A-Za-z_@]", right)
            or _OPERATOR.search(left.rstrip()[-1:] + right.lstrip()[:1])
            or re.search(r"\d\s*-\s*$", left) or re.match(r"\s*-\s*\d", right)
            or re.search(r"\d[,，]$", left) and re.match(r"\d{3}$", raw)
            or re.match(r",\d{3}", right)):
        return raw
    if event.kind != "integer":
        if language in ("ja", "en") or SCALED.fullmatch(raw.removeprefix("百分之").rstrip("%％")):
            return raw
        return value
    if (not value.isascii() or not value.isdigit() or raw.startswith("0") or len(value) > 16
            or _DATE.fullmatch(raw) or re.fullmatch(r"1[3-9]\d{9}", raw)):
        return raw
    if len(value) < 5:
        # Avoid changing the article 一个, spoken 两 and game ordinals.
        if language in ("ja", "en") or len(value) == 1 and (
                raw in ("两", "兩") or left.endswith("第") or raw == "一" and re.match(r"[个個张張次位种種件条條段块塊点點层層只隻枚份颗顆把局台臺套杯瓶刀抽轮輪发發届屆成]", right)):
            return raw
        return value
    if language == "en":
        if not raw.isascii():
            return raw
        places = min(12, (len(value) - 1) // 3 * 3)
        return _scaled(value, places, " " + {3:"thousand", 6:"million", 9:"billion", 12:"trillion"}[places])
    if raw.endswith(("thousand", "million", "billion", "trillion")):
        return raw
    places = 8 if len(value) > 8 else 4
    if language == "ja":
        return _scaled(value, places, "億" if places == 8 else "万")
    if len(value) > 12 and not raw.isascii():
        return raw
    # 2026-12-23 (user): 十亿 is written 10亿, 一百万 is 100万. The unit keeps its own script.
    traditional = "萬" in raw or "億" in raw
    return _scaled(value, places, ("億" if traditional else "亿") if places == 8 else "萬" if traditional else "万")
