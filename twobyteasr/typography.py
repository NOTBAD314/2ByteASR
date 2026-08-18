"""统一 UI 字体层级。

正文优先 Microsoft YaHei UI（中文）+ Segoe UI Variable / Segoe UI
（Latin / 数字）；页面与弹窗标题优先项目打包的思源黑体 CN Heavy。
后者只用于少量标题，避免把 Heavy 当作正文造成发虚、拥挤的问题。
"""

from __future__ import annotations

# 与 PySide6 无关的纯字符串/数值，可在任意模块安全导入。
# Unified Chinese typography: prioritize bundled 思源黑体 CN / Source Han Sans CN.
# Latin / UI fallbacks are kept for symbols and numbers.
UI_FONT_FAMILIES = (
    "Source Han Sans SC",
    "思源黑体",
    "Microsoft YaHei UI",
    "Segoe UI Variable",
    "Segoe UI",
    "Noto Sans CJK SC",
    "PingFang SC",
)
UI_FONT_STACK = (
    '"Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", '
    '"Segoe UI Variable", "Segoe UI", "Noto Sans CJK SC", "PingFang SC", sans-serif'
)

# Titles use the same CN-first stack; weight is controlled by QSS (Semibold/Bold).
TITLE_FONT_STACK = (
    '"Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", '
    '"Segoe UI Variable", "Segoe UI", sans-serif'
)

# 字重语义：不再使用 750/800/850 级 Heavy/Black 做正文与标题。
REGULAR = 400
MEDIUM = 500
SEMIBOLD = 600
BOLD = 700

# 字号语义（px）：
#   PAGE_TITLE  页面大标题 21px semibold
#   SECTION     分区标题   14px semibold
#   BODY        正文       13px regular
#   VALUE       重要数值   13px semibold
#   SECONDARY   次级信息   11-12px
PAGE_TITLE = 21
SECTION = 14
BODY = 13
VALUE = 13
SECONDARY = 11


def density_tokens(comfortable: bool) -> dict[str, int]:
    """两档字号 token。

    Compact（≤1440 宽，含 1366）：页面标题 18、角色卡模型名 22；
    Comfortable（≥1600，1920 主力）：页面标题 21、角色卡模型名 26、
    模型名 16、详情标题 20。禁止同比放大按钮；只调字号与少量行高。
    """
    if comfortable:
        return {
            "PAGE_TITLE": 21,
            "SECTION": 15,
            "BODY": 13,
            "VALUE": 13,
            "SECONDARY": 11,
            "ROLE_MODEL": 26,
            "ROLE_MODEL_COMPACT": 22,
            "MODEL_TITLE": 16,
            "DESCRIPTION": 13,
            "METADATA": 12,
            "DETAIL_TITLE": 20,
        }
    return {
        "PAGE_TITLE": 18,
        "SECTION": 13,
        "BODY": 12,
        "VALUE": 12,
        "SECONDARY": 10,
        "ROLE_MODEL": 22,
        "ROLE_MODEL_COMPACT": 20,
        "MODEL_TITLE": 15,
        "DESCRIPTION": 12,
        "METADATA": 11,
        "DETAIL_TITLE": 18,
    }


def application_font():
    """QApplication 主字体：Windows 优先 Microsoft YaHei UI，常规字重。

    不要用 Black/Heavy 作全局默认——正文与标题的字重由 QSS 按语义控制。
    """
    from PySide6.QtGui import QFont

    font = QFont(UI_FONT_FAMILIES[0], 9)
    font.setFamilies(list(UI_FONT_FAMILIES))
    font.setWeight(QFont.Weight.Normal)
    return font
