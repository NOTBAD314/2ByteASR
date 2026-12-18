"""Single owner for frequently edited Studio component styles.

Colors derive from ThemeDefinition; dimensions and typography live in one
dataclass. Legacy retheme mappings never see these generated declarations.
"""
from dataclasses import dataclass
from .tokens import TYPE_SCALE, RADIUS_SCALE
from .typography import MONO_FONT_STACK, UI_FONT_STACK
from .ui_theme import blend_hex
from .typography import emphasized


@dataclass(frozen=True)
class StudioComponentTokens:
    control_radius: int = RADIUS_SCALE["control"]
    field_height: int = 34
    timecode_size: int = 15
    label_size: int = TYPE_SCALE["small"]
    caption_size: int = TYPE_SCALE["caption"]
    toggle_width: int = 31
    toggle_height: int = 36
    input_padding: int = 8


def _cute_font_stack() -> str:
    try:
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is not None:
            from .loading_font import loading_font
            family = loading_font().family()
            if family:
                return f'"{family}", {UI_FONT_STACK}'
    except Exception:
        pass
    return UI_FONT_STACK


@emphasized
def build_studio_component_qss(theme, tokens: StudioComponentTokens | None = None) -> str:
    t = tokens or StudioComponentTokens()
    from .ui_theme import blend_hex, contrast_ratio
    track = blend_hex(theme.panel, theme.text, 0.09)
    # Fields inside the style cards: near white on light themes, a lifted
    # tone on dark ones; always with a fine edge (2026-11-12, user).
    field_white = blend_hex(theme.surface_elevated, "#ffffff", 0.65) if theme.is_light else blend_hex(theme.panel, theme.text, 0.10)
    field_edge = blend_hex(theme.surface_elevated, theme.text, 0.16)
    bulk_edge = blend_hex(theme.warning_soft, theme.warning, 0.4)
    bulk_ink = max((theme.surface, theme.text, "#ffffff", "#1d1b18"), key=lambda ink: contrast_ratio(ink, theme.warning))
    bulk_hover = blend_hex(theme.warning, theme.text, 0.14)
    ok_soft = blend_hex(theme.surface, theme.success, 0.16)
    # The review strip's chrome uses the bundled rounded face (as 问问兔白
    # does); captions keep the interface face so they read like subtitles.
    cute = _cute_font_stack()
    key_on_accent = blend_hex(theme.accent, theme.text_on_accent, 0.2)
    key_on_accent_edge = blend_hex(theme.accent, theme.text_on_accent, 0.34)
    return f"""
/* Timeline geometry belongs to this bar, independently of dialog controls. */
QWidget#studioTimelineCommandBar QToolButton#studioTool {{
    min-width: 32px; min-height: 34px; max-height: 34px;
    padding: 0; font-family: {UI_FONT_STACK}; font-size: {t.label_size}px;
}}
QWidget#studioTimelineCommandBar QPushButton#studioButton {{
    min-height: 34px; max-height: 34px; padding: 0 10px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 600;
}}
QWidget#studioTimelineCommandBar QCheckBox {{
    min-height: 34px; padding: 0; spacing: 8px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px;
}}
QWidget#studioTimelineCommandBar QComboBox {{
    min-height: 32px; max-height: 32px; padding: 0 8px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px;
}}
QLabel#projectRowStatus {{
    background: transparent; border: 0; color: {theme.text_muted};
    font-family: {UI_FONT_STACK}; font-size: {t.caption_size}px; font-weight: 500;
    padding: 0 8px; min-width: 74px;
}}
QLabel#projectRowStatus[status="offline"] {{ color: {theme.warning}; }}
QLabel#projectRowStatus[status="missing"] {{ color: {theme.danger}; }}
QPushButton#projectRowOpen {{
    background: {theme.accent_soft}; color: {theme.text}; border: 1px solid {theme.border_strong};
    border-radius: {t.control_radius}px; min-height: 34px; padding: 0 14px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 500;
}}
QPushButton#projectRowOpen:hover, QPushButton#projectRowOpen:focus {{ background: {theme.selected}; border-color: {theme.focus}; }}
QPushButton#projectRowOpen:pressed {{ background: {theme.accent_pressed}; color: {theme.text_on_accent}; }}
QFrame#reviewSummaryStrip {{
    background: {theme.panel}; border-top: 1px solid {theme.border}; border-bottom: 1px solid {theme.border};
    min-height: 44px; max-height: 360px;
}}
QFrame#reviewSummaryStrip QLabel, QFrame#reviewSummaryStrip QPushButton {{
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 500;
}}
/* 2026-11-16 design A 糖果条 (user: match the draft): rounded face for the chrome,
   big heavy caption text on top of each card, small source chips under it. */
QFrame#reviewStatusPill {{ border-radius: 15px; background: {theme.warning_soft}; }}
QFrame#reviewStatusPill[tone="ok"] {{ background: {ok_soft}; }}
QLabel#reviewStatusDot {{ border-radius: 10px; background: {theme.warning}; }}
QLabel#reviewStatusDot[tone="ok"] {{ background: {theme.success}; }}
QFrame#reviewSummaryStrip QLabel#reviewIssueSummary {{
    font-family: {cute}; font-size: 15px; font-weight: 700; background: transparent; padding: 0;
    color: {theme.warning};
}}
QFrame#reviewSummaryStrip QLabel#reviewIssueSummary[tone="ok"] {{ color: {theme.success}; }}
QFrame#reviewSummaryStrip QLabel#reviewReason {{ font-family: {cute}; font-size: 14px; color: {theme.text_secondary}; padding: 2px 4px; }}
QFrame#reviewSummaryStrip QLabel#reviewQueueCount {{ font-family: {cute}; color: {theme.text_muted}; padding: 0 1px; font-size: 12px; }}
QProgressBar#reviewProgress {{ background: {theme.selected}; border: 0; border-radius: 3px; min-width: 128px; }}
QProgressBar#reviewProgress::chunk {{ background: {theme.accent}; border-radius: 3px; }}
QFrame#reviewSummaryStrip QPushButton#reviewPill, QFrame#reviewSummaryStrip QPushButton#reviewPillPrimary {{
    font-family: {cute}; font-size: 14px;
    border-radius: 16px; min-height: 32px; max-height: 32px; padding-left: 13px; padding-right: 13px;
    background: {theme.surface}; color: {theme.text}; border: 1px solid {theme.border};
}}
QFrame#reviewSummaryStrip QPushButton#reviewPill:hover {{ background: {theme.surface_elevated}; border-color: {theme.border_strong}; }}
QFrame#reviewSummaryStrip QPushButton#reviewPill:pressed {{ background: {theme.selected}; }}
QFrame#reviewSummaryStrip QPushButton#reviewPillPrimary {{
    background: {theme.accent}; color: {theme.text_on_accent}; border-color: {theme.accent}; font-weight: 700;
}}
QFrame#reviewSummaryStrip QPushButton#reviewPillPrimary:hover {{ background: {theme.accent_hover}; border-color: {theme.accent_hover}; }}
QFrame#reviewSummaryStrip QPushButton#reviewPillPrimary:pressed {{ background: {theme.accent_pressed}; border-color: {theme.accent_pressed}; }}
QFrame#reviewSummaryStrip QLabel#reviewKeycap, QFrame#reviewSummaryStrip QLabel#reviewKeycapOnAccent {{
    font-family: {MONO_FONT_STACK}; font-size: 11px; font-weight: 500; border-radius: 7px;
    padding: 1px 6px; min-width: 10px; min-height: 15px;
}}
QFrame#reviewSummaryStrip QLabel#reviewKeycap {{
    background: {theme.input_surface}; color: {theme.text_secondary};
    border: 1px solid {theme.border}; border-bottom: 2px solid {theme.border};
}}
QFrame#reviewSummaryStrip QLabel#reviewKeycapOnAccent {{
    background: {key_on_accent}; color: {theme.text_on_accent}; border: 1px solid {key_on_accent_edge};
}}
QFrame#reviewSummaryStrip QLabel#reviewLegendText {{ font-family: {cute}; color: {theme.text_muted}; font-size: 12px; }}
QToolButton#reviewLegendMore {{
    font-family: {cute}; background: transparent; border: 0; color: {theme.accent}; font-size: 12px; padding: 1px 4px;
}}
QToolButton#reviewLegendMore:hover {{ text-decoration: underline; }}
QToolButton#reviewCollapseButton {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 16px; }}
QToolButton#reviewCollapseButton:hover {{ background: {theme.surface_elevated}; border-color: {theme.border_strong}; }}
QFrame#reviewOkLine {{ background: {theme.surface}; border: 1.5px dashed {theme.border_strong}; border-radius: 16px; }}
QFrame#reviewOkLine QLabel#reviewOkText {{ color: {theme.text}; font-family: {UI_FONT_STACK}; font-size: 19px; font-weight: 800; }}
QFrame#reviewCard {{ background: {theme.surface}; border: 1.5px solid {theme.border}; border-radius: 16px; }}
QFrame#reviewCard:hover {{ background: {theme.surface_elevated}; border-color: {theme.focus}; }}
QFrame#reviewCard[selected="true"] {{ background: {theme.accent_soft}; border: 1.5px solid {theme.accent}; }}
QFrame#reviewCard QLabel#reviewCandidateText {{ color: {theme.text}; font-family: {UI_FONT_STACK}; font-size: 19px; font-weight: 800; }}
QFrame#reviewCard QLabel#reviewCardNum {{ font-family: {cute}; background: {theme.selected}; color: {theme.text}; border-radius: 10px; font-size: 15px; font-weight: 800; }}
QFrame#reviewCard[selected="true"] QLabel#reviewCardNum {{ background: {theme.accent}; color: {theme.text_on_accent}; }}
QFrame#reviewCard QLabel#reviewSourceBadge {{ font-family: {cute}; background: {theme.input_surface}; color: {theme.text_muted}; border-radius: 9px; padding: 0 8px; min-height: 18px; max-height: 18px; font-size: 11px; }}
QFrame#reviewCard QLabel#reviewSourceBadge[current="true"] {{ background: {theme.accent}; color: {theme.text_on_accent}; }}
QLineEdit#timelineTimecodeInput {{
    background: {theme.input_surface}; color: {theme.text}; border: 1px solid {theme.border_strong};
    border-radius: {t.control_radius}px; min-height: {t.field_height}px;
    /* The workspace owns the 128 px outer width. A CSS content minimum plus
       padding can exceed it after polish and overlap the duration label. */
    padding: 0 {t.input_padding}px;
    font-family: {MONO_FONT_STACK}; font-size: {t.timecode_size}px; font-weight: 700;
    letter-spacing: 0.3px; selection-background-color: {theme.accent}; selection-color: {theme.text_on_accent};
}}
QLineEdit#timelineTimecodeInput:hover {{ border-color: {theme.focus}; background: {theme.surface_elevated}; }}
QLineEdit#timelineTimecodeInput:focus {{ border-color: {theme.accent}; background: {theme.input_surface}; }}
QLabel#timelineDuration {{
    color: {theme.text_muted}; font-family: {MONO_FONT_STACK};
    font-size: {t.caption_size}px; font-weight: 600; padding: 0 2px 0 6px;
}}
QToolButton#styleEmphasis, QToolButton#styleAnchor {{
    background: {theme.input_surface}; color: {theme.text}; border: 1px solid {theme.border};
    border-radius: {t.control_radius // 2}px; min-width: {t.toggle_width}px; max-width: {t.toggle_width}px;
    min-height: {t.toggle_height}px; max-height: {t.toggle_height}px; padding: 0; font-weight: 700;
}}
QToolButton#styleEmphasis:hover, QToolButton#styleAnchor:hover {{ border-color: {theme.accent}; }}
QToolButton#styleEmphasis:checked, QToolButton#styleAnchor:checked {{
    background: {theme.selected}; color: {theme.accent}; border-color: {theme.accent};
}}
QToolButton#motionPreset {{
    background: {theme.input_surface}; color: {theme.text_secondary}; border: 1px solid {theme.border};
    border-radius: {t.control_radius}px; min-height: {t.field_height}px;
    padding: 0 {t.input_padding}px; text-align: left;
}}
QToolButton#motionPreset:hover {{ background: {theme.selected}; border-color: {theme.accent}; color: {theme.text}; }}
QToolButton#motionPreset:checked {{ background: {theme.selected}; border-color: {theme.accent}; color: {theme.accent}; font-weight: 700; }}
QFrame#stylePropertyRow {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: {t.control_radius}px; }}
QFrame#stylePropertyRow:hover {{ border-color: {theme.accent}; }}
QFrame#stylePropertyRow[expanded="true"] {{ background: {theme.surface}; border-color: {theme.accent}; }}
QLabel#stylePropertyRowTitle {{ background: transparent; color: {theme.text}; font-size: {t.label_size}px; font-weight: 700; }}
QLabel#stylePropertyRowSummary, QLabel#stylePropertyRowChevron {{ background: transparent; color: {theme.text_muted}; font-size: {t.caption_size}px; }}
QWidget#stylePropertyRowContent {{ background: transparent; border: 0; }}
QLineEdit#mediaPoolSearch {{
    background: {theme.input_surface}; color: {theme.text}; border: 1px solid {theme.border};
    border-radius: {t.control_radius}px; min-height: {t.field_height}px; padding: 0 {t.input_padding}px;
    selection-background-color: {theme.accent}; selection-color: {theme.text_on_accent};
}}
QLineEdit#mediaPoolSearch:focus {{ border-color: {theme.accent}; }}
QDialog#studioPerformance {{ background: {theme.panel}; color: {theme.text}; }}
QDialog#studioPerformance QLabel {{ color: {theme.text}; background: transparent; }}
QPlainTextEdit#performanceDetails {{
    background: {theme.input_surface}; color: {theme.text}; border: 1px solid {theme.border};
    border-radius: {t.control_radius}px; padding: {t.input_padding}px; font-family: {MONO_FONT_STACK};
    font-size: {t.label_size}px;
}}
/* 2026-10-07 visual system: Studio chrome stays quiet so preview, timeline
   and the user's subtitles carry the colour. Toolbar text commands are ghost
   until hovered; panel toggles show a neutral "on" lift, never a pink wash. */
QFrame#studioToolbar QPushButton[buttonRole="secondary"], QFrame#studioToolbar QPushButton[buttonRole="ghost"],
QFrame#studioToolbar QPushButton[buttonRole="toggle"] {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid transparent;
    border-radius: {t.control_radius}px; min-height: 32px; max-height: 32px; padding: 0 10px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 500;
}}
QFrame#studioToolbar QPushButton[buttonRole="secondary"]:hover, QFrame#studioToolbar QPushButton[buttonRole="ghost"]:hover,
QFrame#studioToolbar QPushButton[buttonRole="toggle"]:hover {{ background: {theme.selected}; color: {theme.text}; border-color: transparent; }}
QFrame#studioToolbar QPushButton[buttonRole="toggle"]:checked {{
    background: {theme.surface_elevated}; color: {theme.text}; border-color: {theme.border_strong}; }}
QFrame#studioToolbar QPushButton[buttonRole="secondary"]:focus, QFrame#studioToolbar QPushButton[buttonRole="ghost"]:focus,
QFrame#studioToolbar QPushButton[buttonRole="toggle"]:focus {{ border-color: {theme.focus}; }}
QFrame#studioToolbar QPushButton[buttonRole="primary"] {{ min-height: 32px; max-height: 32px; padding: 0 14px; font-size: {t.label_size}px; }}
QFrame#studioToolbar QPushButton[emphasis="accent"] {{ color: {theme.accent_text}; font-weight: 600; }}
QFrame#studioToolbar QPushButton[emphasis="accent"]:hover {{ background: {theme.accent_tint}; color: {theme.accent_text}; }}
QFrame#studioToolbar QPushButton[emphasis="warning"] {{ color: {theme.warning}; border-color: {theme.warning}; }}
QFrame#studioToolbar QPushButton[emphasis="warning"]:hover {{ background: {theme.warning_soft}; color: {theme.warning}; border-color: {theme.warning}; }}
QFrame#studioToolbar QPushButton[hasMenu="true"] {{ padding-right: 24px; }}
QFrame#studioToolbar QPushButton[hasMenu="true"]::menu-indicator {{
    subcontrol-origin: padding; subcontrol-position: right center; right: 8px; width: 8px; height: 8px; }}
QFrame#studioToolbar QToolButton[hideMenuIndicator="true"]::menu-indicator,
QToolButton#studioTool[hideMenuIndicator="true"]::menu-indicator {{ image: none; width: 0; height: 0; }}
QFrame#studioToolbar QLabel#studioFilename {{ color: {theme.text}; font-family: {UI_FONT_STACK}; font-size: 15px; font-weight: 600; }}
QFrame#studioToolbar QLabel#studioSaveState {{ color: {theme.text_muted}; font-size: {t.caption_size}px; font-weight: 500; }}
QWidget#studioTimelineCommandBar QPushButton#studioButton {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid {theme.border};
    border-radius: {t.control_radius}px; font-weight: 500;
}}
QWidget#studioTimelineCommandBar QPushButton#studioButton:hover {{ background: {theme.selected}; color: {theme.text}; border-color: {theme.border_strong}; }}
QWidget#studioTimelineCommandBar QPushButton#studioButton:checked {{ background: {theme.accent_tint}; color: {theme.text}; border-color: {theme.accent}; }}
/* 2026-11-11 (user's design A): the three filters are one segmented track;
   全部标记已检查 is a one-line strip; 上一条 / 下一条 are one pill stepper. */
QFrame#cueFilterTrack {{ background: {track}; border: 0; border-radius: 12px; }}
QPushButton#filterChip {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid transparent;
    border-radius: 9px; min-height: 30px; padding: 0 8px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 500;
}}
QPushButton#filterChip:hover {{ background: {theme.selected}; color: {theme.text}; }}
QPushButton#filterChip:checked {{ background: {theme.surface_elevated}; color: {theme.text}; border-color: {theme.border_strong}; font-weight: 700; }}
QPushButton#filterChip:focus {{ border-color: {theme.focus}; }}
QFrame#cueLayerTrack {{ background: {track}; border: 0; border-radius: 10px; }}
QPushButton#cueLayerChip {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid transparent;
    border-radius: 7px; min-height: 24px; max-height: 24px; padding: 0 8px;
    font-family: {UI_FONT_STACK}; font-size: {t.caption_size}px; font-weight: 500;
}}
QPushButton#cueLayerChip:hover {{ background: {theme.selected}; color: {theme.text}; }}
QPushButton#cueLayerChip:checked {{ background: {theme.surface_elevated}; color: {theme.text}; border-color: {theme.border_strong}; font-weight: 700; }}
QPushButton#cueLayerChip:focus {{ border-color: {theme.focus}; }}
QPushButton#reviewEntryButton {{
    background: {theme.accent}; color: {theme.text_on_accent}; border: 1px solid transparent;
    border-radius: 12px; min-height: 32px; padding: 0 14px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 700;
}}
QPushButton#reviewEntryButton:hover {{ background: {theme.accent_hover}; color: {theme.text_on_accent}; }}
QPushButton#reviewEntryButton:pressed {{ background: {theme.accent_pressed}; color: {theme.text_on_accent}; }}
QPushButton#reviewEntryButton:focus {{ border-color: {theme.focus}; }}
QFrame#bulkReviewStrip {{ background: {theme.warning_soft}; border: 1px solid {bulk_edge}; border-radius: 12px; }}
QLabel#bulkReviewDot {{ background: {theme.warning}; border-radius: 4px; }}
QLabel#bulkReviewNote {{ background: transparent; color: {theme.text_secondary}; font-size: {t.caption_size}px; }}
QPushButton#bulkReviewButton {{
    background: {theme.warning}; color: {bulk_ink}; border: 0; border-radius: 8px;
    min-height: 26px; padding: 0 10px; font-size: {t.caption_size}px; font-weight: 700;
}}
QPushButton#bulkReviewButton:hover {{ background: {bulk_hover}; }}
QFrame#cueStepper {{ background: {theme.surface_elevated}; border: 1px solid {theme.border_strong}; border-radius: 19px; }}
QPushButton#cueStepPrevious, QPushButton#cueStepNext {{
    border: 0; border-radius: 15px; min-width: 40px; max-width: 40px; min-height: 30px; max-height: 30px;
    padding: 0 0 3px 0; font-size: 20px; font-weight: 700;
}}
QPushButton#cueStepPrevious {{ background: {theme.accent_tint}; color: {theme.accent_text}; }}
QPushButton#cueStepNext {{ background: {theme.accent}; color: {theme.text_on_accent}; }}
QPushButton#cueStepPrevious:hover {{ background: {theme.selected}; }}
QPushButton#cueStepNext:hover {{ background: {theme.accent_hover}; }}
QPushButton#cueStepPrevious:pressed, QPushButton#cueStepNext:pressed {{ background: {theme.accent_pressed}; color: {theme.text_on_accent}; }}
/* 2026-11-12 (user, design A): a bordered square filter button beside the
   search box. */
QFrame#cueListPanel QToolButton#cueFilterButton {{ background: {theme.surface_elevated}; border: 1px solid {theme.border_strong};
    border-radius: 9px; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; padding: 0; }}
QFrame#cueListPanel QToolButton#cueFilterButton:hover {{ border-color: {theme.accent}; }}
/* 2026-12-03 (合并版 ③): the loudness strip toggle, same square; on = accent tint. */
QFrame#cueListPanel QToolButton#cueMeterButton {{ background: {theme.surface_elevated}; border: 1px solid {theme.border_strong};
    border-radius: 9px; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; padding: 0; }}
QFrame#cueListPanel QToolButton#cueMeterButton:hover {{ border-color: {theme.accent}; }}
QFrame#cueListPanel QToolButton#cueMeterButton:checked {{ background: {theme.accent_soft}; border-color: {theme.accent}; }}
/* 2026-11-12 (user): the rows are cards already; the list has no box of its own. */
QFrame#cueListPanel QTableView#cueTable {{ background: transparent; border: 0; }}
QFrame#cueListPanel QLineEdit#cueSearch {{ background: {theme.surface_elevated}; border: 1px solid {theme.border_strong};
    border-radius: 10px; min-height: 32px; padding: 0 6px 0 2px; }}
QFrame#cueListPanel QLineEdit#cueSearch:focus {{ border-color: {theme.accent}; }}
/* 2026-11-12: the position sits inside the pill, between the arrows; it is
   still a number box (type and press Enter to jump). */
QFrame#cueStepper QSpinBox#cueStepPosition, QFrame#cueStepper QSpinBox#cueStepPosition:hover {{
    background: transparent; color: {theme.text}; border: 1px solid transparent; border-radius: 8px;
    padding: 0 2px; min-height: 26px; max-height: 26px; font-size: {t.label_size}px; font-weight: 700;
}}
QFrame#cueStepper QSpinBox#cueStepPosition:focus {{ background: {theme.input_surface}; border-color: {theme.accent}; }}
QFrame#cueStepper QLabel#cueStepTotal {{ background: transparent; color: {theme.text_muted}; font-size: {t.label_size}px; }}
/* 2026-11-10 (user): 「AI 工具」 and 「任务进度」 were unstyled square tool
   buttons. Both are soft pills in the theme accent family. */
QToolButton#cueAiButton {{
    background: {theme.accent_tint}; color: {theme.accent_text}; border: 1px solid transparent;
    border-radius: 15px; min-height: 30px; max-height: 30px; padding: 0 26px 0 12px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 600;
}}
QToolButton#cueAiButton:hover {{ border-color: {theme.accent_text}; }}
QToolButton#cueAiButton:pressed, QToolButton#cueAiButton:open {{ background: {theme.accent_soft}; border-color: {theme.accent_text}; }}
QToolButton#cueAiButton:focus {{ border-color: {theme.focus}; }}
QToolButton#cueAiButton::menu-indicator {{
    subcontrol-origin: padding; subcontrol-position: right center; right: 10px; width: 8px; height: 8px; }}
QFrame#studioToolbar QToolButton#studioSubtitleTasks {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid {theme.border};
    border-radius: 16px; min-height: 30px; max-height: 30px; min-width: 30px; padding: 0 6px;
    font-family: {UI_FONT_STACK}; font-size: {t.caption_size}px; font-weight: 600;
}}
QFrame#studioToolbar QToolButton#studioSubtitleTasks:hover {{ background: {theme.selected}; color: {theme.text}; border-color: {theme.border_strong}; }}
QFrame#studioToolbar QToolButton#studioSubtitleTasks[taskState="active"] {{
    color: {theme.accent_text}; border-color: transparent; padding: 0 12px 0 10px; }}
QFrame#studioToolbar QToolButton#studioSubtitleTasks[taskState="done"] {{
    color: {theme.accent_text}; border-color: {theme.accent_text}; }}
QFrame#studioToolbar QFrame#studioTaskDot {{ background: {theme.accent}; border-radius: 4px; }}
/* 2026-10-08 timeline command bar: centred transport pill with an accent
   play button, view tools as one icon family, display switches as chips,
   range row as outlined segments with icon actions. */
QWidget#studioTimelineCommandBar QWidget[commandGroup="transport"] {{
    background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
QWidget#studioTimelineCommandBar QToolButton#studioTool[transportRole="play"] {{
    background: {theme.accent}; color: {theme.text_on_accent}; border: 0; border-radius: 16px; padding: 0;
    min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="transport"] QLineEdit#timelineTimecodeInput,
QWidget#studioTimelineCommandBar QWidget[commandGroup="transport"] QComboBox {{
    min-height: 30px; max-height: 30px; }}
QWidget#studioTimelineCommandBar QToolButton#studioTool[transportRole="play"]:hover {{ background: {theme.accent_hover}; }}
QWidget#studioTimelineCommandBar QToolButton#studioTool[transportRole="play"]:pressed {{ background: {theme.accent_pressed}; }}
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip, QWidget#projectRangeBar QCheckBox#timelineToggleChip {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid {theme.border};
    border-radius: 8px; padding: 0 12px; spacing: 0; min-height: 34px; max-height: 34px;
    font-family: {UI_FONT_STACK}; font-size: {t.label_size}px; font-weight: 500; }}
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip::indicator, QWidget#projectRangeBar QCheckBox#timelineToggleChip::indicator {{
    width: 0; height: 0; border: 0; }}
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip:hover, QWidget#projectRangeBar QCheckBox#timelineToggleChip:hover {{
    border-color: {theme.border_strong}; color: {theme.text}; }}
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip:checked, QWidget#projectRangeBar QCheckBox#timelineToggleChip:checked {{
    background: {theme.surface_elevated}; color: {theme.text}; border-color: {theme.border_strong}; font-weight: 600; }}
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip:focus, QWidget#projectRangeBar QCheckBox#timelineToggleChip:focus {{
    border-color: {theme.focus}; }}
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip {{ padding: 0 10px 0 8px; }}
/* 2026-10-21: icon-only display switches; the "+" above the track names. */
QWidget#studioTimelineCommandBar QCheckBox#timelineToggleChip[iconOnly="true"] {{
    padding: 0 8px; min-width: 16px; }}
QToolButton#timelineAddTrackButton {{ background: transparent; border: 1px solid {theme.border};
    border-radius: 6px; padding: 0; }}
QToolButton#timelineAddTrackButton:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; }}
QToolButton#timelineAddTrackButton:pressed {{ background: {theme.surface_elevated}; }}
QToolButton#timelineAddTrackButton::menu-indicator {{ image: none; width: 0; }}
/* 2026-12-10: 轨道高度 beside the "+" (track heights; the right-edge grips are gone). */
QToolButton#timelineTrackHeightButton {{ background: transparent; color: {theme.text_secondary};
    border: 1px solid {theme.border}; border-radius: 6px; padding: 0 8px 0 6px; font-size: {t.label_size}px; }}
QToolButton#timelineTrackHeightButton:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; color: {theme.text}; }}
QToolButton#timelineTrackHeightButton:pressed {{ background: {theme.surface_elevated}; }}
QToolButton#timelineTrackHeightButton::menu-indicator {{ image: none; width: 0; }}
/* 2026-10-09 (M16): save frame / cover / options as icon buttons in the bar. */
QWidget#studioTimelineCommandBar QToolButton#rangeAction {{ background: transparent; color: {theme.text_secondary};
    border: 1px solid {theme.border}; border-radius: 8px; min-height: 34px; max-height: 34px; min-width: 34px;
    padding: 0 6px; font-size: {t.label_size}px; }}
QWidget#studioTimelineCommandBar QToolButton#rangeAction:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; color: {theme.text}; }}
/* 2026-10-30 (user, draft B): editing / zoom / display / output are pills like the
   transport; inside them every control is a flat icon, an "on" switch takes the accent tint. */
QWidget#studioTimelineCommandBar QWidget[commandGroup="editing"],
QWidget#studioTimelineCommandBar QWidget[commandGroup="layers"],
QWidget#studioTimelineCommandBar QWidget[commandGroup="view"],
QWidget#studioTimelineCommandBar QWidget[commandGroup="display"],
QWidget#studioTimelineCommandBar QWidget[commandGroup="output"] {{
    background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="editing"] QLabel {{ background: transparent; border: 0; padding-left: 6px; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="display"] QCheckBox#timelineToggleChip[iconOnly="true"] {{
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    min-width: 18px; min-height: 32px; max-height: 32px; padding: 0 7px; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="display"] QCheckBox#timelineToggleChip[iconOnly="true"]:hover {{
    background: {theme.selected}; border-color: transparent; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="display"] QCheckBox#timelineToggleChip[iconOnly="true"]:checked {{
    background: {theme.accent_tint}; border-color: transparent; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="display"] QCheckBox#timelineToggleChip[iconOnly="true"]:focus {{
    border-color: {theme.focus}; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="output"] QToolButton#rangeAction {{
    background: transparent; border: 1px solid transparent; min-height: 32px; max-height: 32px; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="output"] QToolButton#rangeAction:hover {{
    background: {theme.selected}; border-color: transparent; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="view"] QToolButton#studioTool,
QWidget#studioTimelineCommandBar QWidget[commandGroup="output"] QToolButton#studioTool,
QWidget#studioTimelineCommandBar QWidget[commandGroup="editing"] QToolButton#studioTool,
QWidget#studioTimelineCommandBar QWidget[commandGroup="layers"] QToolButton#studioTool,
QWidget#studioTimelineCommandBar QWidget[commandGroup="cue"] QToolButton#studioTool,
QWidget#studioTimelineCommandBar QWidget[commandGroup="navigation"] QToolButton#studioTool {{
    min-height: 32px; max-height: 32px; }}
/* 2026-11-12 (user, draft B split in two): the 当前字幕 pill (number, ripple
   merges, delete) left of the transport; locate / start / end to its right. */
QWidget#studioTimelineCommandBar QWidget[commandGroup="cue"],
QWidget#studioTimelineCommandBar QWidget[commandGroup="navigation"] {{
    background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
QWidget#studioTimelineCommandBar QWidget[commandGroup="cue"] QToolButton#studioTool[danger="true"]:hover {{
    background: {theme.danger_soft}; }}
QLabel#timelineCueBadge {{
    background: {theme.accent_tint}; color: {theme.accent_text}; border: 0; border-radius: 7px;
    min-width: 34px; max-width: 34px; min-height: 24px; max-height: 24px; padding: 0;
    font-family: {MONO_FONT_STACK}; font-size: {t.caption_size}px; font-weight: 700; }}
QLabel#timelineCueBadge[empty="true"] {{ background: {theme.selected}; color: {theme.text_muted}; }}
QSlider#timelineZoomSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {theme.border_strong}; }}
QSlider#timelineZoomSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {theme.text_muted}; }}
QSlider#timelineZoomSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -5px 0; border-radius: 7px;
    background: {theme.surface_elevated}; border: 1.5px solid {theme.text_secondary}; }}
QSlider#timelineZoomSlider::handle:horizontal:hover {{ border-color: {theme.accent}; }}
QSlider#timelineZoomSlider:disabled::handle:horizontal {{ border-color: {theme.disabled}; }}
/* 2026-10-18 (user): no divider inside 保存当前帧; the cover button beside it has none. */
QWidget#studioTimelineCommandBar QToolButton#rangeAction::menu-button {{ border: 0; width: 16px; }}
QWidget#studioTimelineCommandBar QToolButton#rangeAction[menuOnly="true"] {{ padding-right: 18px; }}
QWidget#studioTimelineCommandBar QToolButton#rangeAction[splitMenu="true"] {{ padding: 0 16px 0 0; }}
QWidget#studioTimelineCommandBar QToolButton#rangeAction::menu-indicator {{
    subcontrol-origin: padding; subcontrol-position: right center; right: 5px; }}
QFrame#rangeSegment {{ background: {theme.input_surface}; border: 1px solid {theme.border}; border-radius: 8px; }}
QFrame#rangeSegment:hover {{ border-color: {theme.border_strong}; }}
QFrame#rangeSegment QPushButton#rangeMark {{ background: {theme.surface_elevated}; color: {theme.text}; border: 0;
    border-right: 1px solid {theme.border}; border-top-left-radius: 7px; border-bottom-left-radius: 7px;
    border-top-right-radius: 0; border-bottom-right-radius: 0;
    min-height: 32px; max-height: 32px; padding: 0 12px; font-size: {t.label_size}px; font-weight: 600; }}
QFrame#rangeSegment QPushButton#rangeMark:hover {{ background: {theme.accent_tint}; color: {theme.accent_text}; }}
QFrame#rangeSegment QLineEdit#rangeField {{ background: transparent; color: {theme.text}; border: 0; border-radius: 0;
    min-height: 32px; max-height: 32px; padding: 0 10px; font-family: {MONO_FONT_STACK}; font-size: {t.label_size}px; }}
QFrame#rangeSegment QPushButton#rangeJump {{ background: transparent; border: 0; border-left: 1px solid {theme.border};
    border-top-right-radius: 7px; border-bottom-right-radius: 7px; border-top-left-radius: 0; border-bottom-left-radius: 0;
    min-height: 32px; max-height: 32px; padding: 0; }}
QFrame#rangeSegment QPushButton#rangeJump:hover {{ background: {theme.selected}; }}
QLabel#rangeStatus {{ color: {theme.text_muted}; font-size: {t.caption_size}px; font-variant-numeric: tabular-nums; background: transparent; }}
QWidget#projectRangeBar QPushButton#rangeClear {{ background: transparent; color: {theme.text_secondary};
    border: 1px solid {theme.border}; border-radius: 8px; min-height: 32px; max-height: 32px; padding: 0 12px; }}
QWidget#projectRangeBar QPushButton#rangeClear:hover {{ background: {theme.selected}; color: {theme.text}; border-color: {theme.border_strong}; }}
QWidget#projectRangeBar QToolButton#rangeAction {{ background: {theme.surface_elevated}; color: {theme.text};
    border: 1px solid {theme.border_strong}; border-radius: 8px; min-height: 32px; max-height: 32px;
    padding: 0 12px; font-size: {t.label_size}px; font-weight: 500; }}
QWidget#projectRangeBar QToolButton#rangeAction:hover {{ background: {theme.selected}; border-color: {theme.text_muted}; }}
QWidget#projectRangeBar QToolButton#rangeAction::menu-button {{ border: 0; border-left: 1px solid {theme.border}; width: 20px; }}
QWidget#projectRangeBar QToolButton#rangeAction[menuOnly="true"] {{ padding-right: 24px; }}
QWidget#projectRangeBar QToolButton#rangeAction::menu-indicator {{
    subcontrol-origin: padding; subcontrol-position: right center; right: 8px; }}
/* 2026-10-08 style inspector: flat sections with clear headers, quiet field
   captions, flat property rows (no card-in-card), brand accent only on the
   row being edited and on checked emphasis toggles. */
QFrame#styleSection {{ background: transparent; border: 0; border-top: 1px solid {theme.hairline}; border-radius: 0; }}
QToolButton#styleSectionHeader {{ background: transparent; border: 0; color: {theme.text};
    font-family: {UI_FONT_STACK}; font-size: 14px; font-weight: 600; padding: 2px 0; text-align: left; }}
QToolButton#styleSectionHeader:hover {{ color: {theme.accent_text}; }}
QLabel#styleFieldLabel {{ color: {theme.text_muted}; font-size: 12px; font-weight: 500; background: transparent; }}
/* 2026-10-09 (M16): compact style panel — scope chips on top, inline
   captions, one-line property rows with small switches. */
QFrame#styleScopeBar, QFrame#styleInlineSection {{ background: transparent; border: 0; }}
QLabel#styleInlineLabel {{ color: {theme.text_muted}; font-size: 12px; font-weight: 600; background: transparent; }}
/* 2026-10-17: every checkbox of the style tab shares one look. */
QCheckBox#styleInlineCheck {{ color: {theme.text_secondary}; font-size: 13px; font-weight: 500;
    spacing: 8px; background: transparent; }}
QFrame#styleScopeBar QRadioButton#scopeOption {{ color: {theme.text_secondary}; background: {theme.surface};
    border: 1px solid {theme.border}; border-radius: 7px; padding: 2px 6px; min-height: 26px; spacing: 0; }}
QFrame#styleScopeBar QRadioButton#scopeOption::indicator {{ width: 0; height: 0; margin: 0; }}
QFrame#styleScopeBar QRadioButton#scopeOption:hover {{ border-color: {theme.border_strong}; color: {theme.text}; }}
QFrame#styleScopeBar QRadioButton#scopeOption:checked {{ background: {theme.accent_tint}; color: {theme.accent_text};
    border-color: {theme.accent}; font-weight: 700; }}
QFrame#styleApplyMode {{ background: transparent; border: 0; }}
QFrame#contextPanel QFrame#styleApplyMode QPushButton#styleApplyOption {{ color: {theme.text_secondary}; background: {theme.surface};
    border: 1px solid {theme.border}; border-radius: 9px; padding: 0 6px; font-size: 12px; font-weight: 500; }}
QFrame#contextPanel QFrame#styleApplyMode QPushButton#styleApplyOption:hover {{ border-color: {theme.border_strong}; color: {theme.text}; }}
QFrame#contextPanel QFrame#styleApplyMode QPushButton#styleApplyOption:checked {{ background: {theme.accent}; color: {theme.text_on_accent};
    border-color: {theme.accent}; font-weight: 700; }}
QFrame#contextPanel QFrame#styleApplyMode QPushButton#styleApplyOption:checked:hover {{ background: {theme.accent_hover}; color: {theme.text_on_accent}; }}
/* 2026-11-13 (user): a round chevron at the end of the row's capsule. */
QLabel#stylePropertyRowChevron[slot="true"] {{ background: {blend_hex(theme.surface, theme.text, 0.07)};
    border: 0; border-radius: 13px; padding: 0; }}
QLabel#stylePropertyRowChevron[slot="true"][open="true"] {{ background: {theme.accent}; }}
QLabel#styleScopeSummary {{ background: transparent; color: {theme.text_muted}; font-size: 12px; padding-left: 8px; }}
/* 2026-11-12 (user, design A): inside the style cards the fields are white
   boxes with a fine border (the soft fill read as grey), and the chosen
   B / I / U is the theme accent. Two ids beat the soft card rules. */
QFrame#contextPanel QFrame#styleSection[softCard="true"] QComboBox, QFrame#contextPanel QFrame#styleScopeBar[softCard="true"] QComboBox,
QFrame#contextPanel QFrame#styleSection[softCard="true"] QLineEdit, QFrame#contextPanel QFrame#styleScopeBar[softCard="true"] QLineEdit,
QFrame#contextPanel QFrame#styleSection[softCard="true"] QAbstractSpinBox {{
    background: {field_white}; border: 1px solid {field_edge}; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QComboBox:hover, QFrame#contextPanel QFrame#styleScopeBar[softCard="true"] QComboBox:hover,
QFrame#contextPanel QFrame#styleSection[softCard="true"] QLineEdit:hover, QFrame#contextPanel QFrame#styleSection[softCard="true"] QAbstractSpinBox:hover {{
    background: {field_white}; border-color: {theme.border_strong}; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QComboBox:focus, QFrame#contextPanel QFrame#styleScopeBar[softCard="true"] QComboBox:focus,
QFrame#contextPanel QFrame#styleSection[softCard="true"] QLineEdit:focus, QFrame#contextPanel QFrame#styleSection[softCard="true"] QAbstractSpinBox:focus {{
    border-color: {theme.accent}; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QComboBox QLineEdit {{ border: 0; background: transparent; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QToolButton#styleEmphasis {{ background: {field_white}; border: 1px solid {field_edge}; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QToolButton#styleEmphasis:hover {{ border-color: {theme.accent}; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QToolButton#styleEmphasis:checked {{
    background: {theme.accent}; color: {theme.text_on_accent}; border-color: {theme.accent}; }}
QFrame#contextPanel QFrame#styleScopeBar[softCard="true"] QRadioButton#scopeOption {{ background: {field_white}; border: 1px solid {field_edge}; }}
QFrame#contextPanel QFrame#styleScopeBar[softCard="true"] QRadioButton#scopeOption:checked {{ background: {theme.accent}; color: {theme.text_on_accent}; border-color: {theme.accent}; }}
QCheckBox#styleSwitch {{ background: transparent; spacing: 0; }}
QCheckBox#styleSwitch::indicator {{ width: 30px; height: 16px; border-radius: 8px; border: 1px solid {theme.border_strong};
    background: {theme.input_surface}; }}
QCheckBox#styleSwitch::indicator:checked {{ background: {theme.accent}; border-color: {theme.accent}; image: none; }}
QToolButton#stylePreviewSample {{ background: rgba(0,0,0,0.28); color: #f4f0ea; border: 1px solid rgba(255,255,255,0.28);
    border-radius: 6px; font-size: 11px; font-weight: 700; padding: 0; }}
QToolButton#stylePreviewSample:checked {{ background: {theme.accent}; border-color: {theme.accent}; color: {theme.text_on_accent}; }}
QToolButton#styleEmphasis:checked, QToolButton#styleAnchor:checked {{
    background: {theme.accent_tint}; color: {theme.accent_text}; border-color: {theme.accent_text}; }}
/* The compact button role's side padding made B/I/U 41 px instead of the
   31 px above, and 字号 / 字距 / B I U no longer fit one row. */
QToolButton#styleEmphasis[controlSize="compact"], QToolButton#styleAnchor[controlSize="compact"] {{ padding: 0; }}
/* 2026-11-13 (user): a row is a capsule and a switch. No rule between rows,
   no accent bar; an open row's editor is a rounded sheet under it, and the
   number in the capsule has no box of its own. */
QFrame#stylePropertyRow, QFrame#stylePropertyRow:hover, QFrame#stylePropertyRow[expanded="true"] {{
    background: transparent; border: 0; border-radius: 0; }}
QWidget#stylePropertyRowContent {{ background: {field_white}; border: 1px solid {theme.hairline}; border-radius: 16px; }}
QFrame#contextPanel QFrame#styleSection[softCard="true"] QFrame#inkCapsule QAbstractSpinBox,
QFrame#contextPanel QFrame#styleSection[softCard="true"] QFrame#inkCapsule QAbstractSpinBox:hover,
QFrame#contextPanel QFrame#styleSection[softCard="true"] QFrame#inkCapsule QAbstractSpinBox:focus {{
    background: transparent; border: 0; padding: 0 2px; min-width: 0; font-family: {MONO_FONT_STACK}; font-size: 12px; font-weight: 600; }}
/* 2026-10-17: one style for every left-column label of the style tab
   (应用到, 预设, 字体, 字号, 填充…发光, 对齐, X, 边距). */
QLabel#stylePropertyRowTitle {{ color: {theme.text_secondary}; font-size: 13px; font-weight: 600; }}
QLabel#stylePropertyRowSummary {{ font-size: 12px; }}
QFrame#resumeProjectCard {{ background: {blend_hex(theme.surface, theme.accent_text, 0.07)};
    border: 1px solid {blend_hex(theme.surface, theme.accent_text, 0.40)}; }}
QLabel#resumeProjectEyebrow {{ color: {theme.accent_text}; font-size: 13px; font-weight: 600; }}
QLabel#resumeProjectStatus {{ color: {theme.text_secondary}; font-size: 14px; font-weight: 500; }}
QLabel#resumeProjectStatusPill, QLabel#projectCardStatus, QLabel#projectRowStatus {{
    background: {theme.surface_elevated}; color: {theme.text_secondary}; border: 0; border-radius: 6px;
    padding: 2px 10px; font-size: 12px; font-weight: 600; }}
QLabel#resumeProjectStatusPill[status="ready"], QLabel#projectRowStatus[status="ready"] {{ background: {theme.success_soft}; color: {theme.success}; }}
QLabel#resumeProjectStatusPill[status="offline"], QLabel#projectRowStatus[status="offline"] {{ background: {theme.warning_soft}; color: {theme.warning}; }}
QLabel#resumeProjectStatusPill[status="missing"], QLabel#projectRowStatus[status="missing"] {{ background: {theme.danger_soft}; color: {theme.danger}; }}
/* Badges over cover art need a solid chip to stay legible on any image. */
QLabel#projectCardStatus[status="ready"] {{ background: {theme.success}; color: {theme.on_vivid}; }}
QLabel#projectCardStatus[status="offline"] {{ background: {theme.warning}; color: {theme.on_vivid}; }}
QLabel#projectCardStatus[status="missing"] {{ background: {theme.danger}; color: {theme.on_vivid}; }}
QToolButton#recentProjectCard:hover {{ border-color: {theme.accent_text}; }}
/* 2026-11-03 source monitor "capsule console": rounded cards, one round play
   action and pill controls, scoped so other Studio panels keep their look. */
QWidget#studioSourceMonitor QScrollArea, QWidget#studioSourceMonitor QWidget#sourceContent {{ background: transparent; border: 0; }}
QWidget#studioSourceMonitor QLabel {{ background: transparent; border: 0; }}
QWidget#studioSourceMonitor QLabel#sourceTitle {{ color: {theme.text}; font-family: {UI_FONT_STACK}; font-size: 14px; font-weight: 700; }}
QWidget#studioSourceMonitor QLabel#sourceChip {{
    background: {theme.accent_soft}; color: {theme.accent_text}; border-radius: 10px;
    padding: 2px 9px; font-size: {t.caption_size}px; font-weight: 600; }}
QWidget#studioSourceMonitor QLabel#sourceStatus {{ color: {theme.text_secondary}; font-size: {t.caption_size}px; padding: 0 4px; }}
QWidget#studioSourceMonitor QFrame#sourceCard {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 16px; }}
QWidget#studioSourceMonitor QLabel#sourceSectionTitle {{ color: {theme.text}; font-size: {t.label_size}px; font-weight: 700; }}
QWidget#studioSourceMonitor QLabel#sourceDuration {{
    color: {theme.accent_text}; font-family: {MONO_FONT_STACK}; font-size: {t.label_size}px; font-weight: 700; }}
QWidget#studioSourceMonitor QLabel#sourceTotal {{ color: {theme.text_muted}; font-family: {MONO_FONT_STACK}; font-size: {t.caption_size}px; padding-left: 4px; }}
QWidget#studioSourceMonitor QLabel#sourcePointLabel {{ color: {theme.text_muted}; font-size: {t.caption_size}px; padding-left: 4px; }}
QWidget#studioSourceMonitor QToolButton#sourceRound {{
    background: {theme.surface_elevated}; border: 1px solid {theme.border}; border-radius: 17px;
    min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px; padding: 0; }}
QWidget#studioSourceMonitor QToolButton#sourceRound:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; }}
QWidget#studioSourceMonitor QToolButton#sourceRound:pressed {{ background: {theme.accent_soft}; }}
QWidget#studioSourceMonitor QToolButton#sourceClose {{
    background: transparent; border: 1px solid {theme.border}; border-radius: 14px;
    min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; padding: 0; }}
QWidget#studioSourceMonitor QToolButton#sourceClose:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; }}
QWidget#studioSourceMonitor QToolButton#sourcePlay {{
    background: {theme.accent}; border: 0; border-radius: 23px;
    min-width: 46px; max-width: 46px; min-height: 46px; max-height: 46px; padding: 0; }}
QWidget#studioSourceMonitor QToolButton#sourcePlay:hover {{ background: {theme.accent_hover}; }}
QWidget#studioSourceMonitor QToolButton#sourcePlay:pressed {{ background: {theme.accent_pressed}; }}
QWidget#studioSourceMonitor QToolButton#sourceRound[compact="true"] {{
    border-radius: 15px; min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; }}
QWidget#studioSourceMonitor QToolButton#sourcePlay[compact="true"] {{
    border-radius: 21px; min-width: 42px; max-width: 42px; min-height: 42px; max-height: 42px; }}
QWidget#studioSourceMonitor QToolButton#sourceGlyph {{
    background: transparent; border: 0; border-radius: 12px; min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; padding: 0; }}
QWidget#studioSourceMonitor QToolButton#sourceGlyph:hover {{ background: {theme.selected}; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint {{ background: {theme.input_surface}; border: 1px solid {theme.border}; border-radius: 14px; padding: 0; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint:hover {{ border-color: {theme.accent}; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint:pressed {{ background: {theme.accent_soft}; }}
QWidget#studioSourceMonitor QFrame#sourceSelectionHandle {{ background: transparent; border: 0; }}
QWidget#studioSourceMonitor QLabel#sourceDragGrip {{ color: {theme.text_muted}; background: transparent; border: 0; }}
QWidget#studioSourceMonitor QToolButton#sourcePointSet {{
    background: {theme.accent_soft}; border: 0; border-radius: 14px;
    min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; padding: 0; }}
QWidget#studioSourceMonitor QToolButton#sourcePointSet:hover {{ background: {theme.selected}; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode {{
    background: transparent; color: {theme.text}; border: 1px solid transparent; border-radius: 8px;
    padding: 1px 3px; min-height: 22px; font-family: {MONO_FONT_STACK}; font-size: 13px; font-weight: 700;
    selection-background-color: {theme.accent}; selection-color: {theme.text_on_accent}; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode[role="position"] {{ font-size: {t.timecode_size}px; font-weight: 800; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode[role="position"][compact="true"] {{ font-size: 13px; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode:hover {{ border-color: {theme.border_strong}; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode:focus {{ border-color: {theme.focus}; background: {theme.input_surface}; }}
QWidget#studioSourceMonitor QPushButton#sourceLink {{
    background: transparent; border: 0; border-radius: 11px; color: {theme.text_muted};
    min-height: 22px; max-height: 22px; padding: 0 7px; font-size: {t.caption_size}px; font-weight: 600; }}
QWidget#studioSourceMonitor QPushButton#sourceLink:hover {{ background: {theme.accent_soft}; color: {theme.accent_text}; }}
QWidget#studioSourceMonitor QFrame#sourceSegment {{ background: {theme.input_surface}; border: 1px solid {theme.border}; border-radius: 19px; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton {{
    background: transparent; border: 1px solid transparent; border-radius: 15px; color: {theme.text_muted};
    min-height: 30px; max-height: 30px; padding: 0 6px; font-size: {t.label_size}px; font-weight: 700; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:hover {{ color: {theme.text}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:checked {{
    background: {theme.surface_elevated}; color: {theme.text}; border: 1px solid {theme.accent}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:disabled {{ color: {theme.disabled}; }}
QWidget#studioSourceMonitor QComboBox#sourceTarget {{ border-radius: 12px; min-height: 32px; max-height: 32px; }}
QWidget#studioSourceMonitor QPushButton#sourcePrimary {{
    background: {theme.accent}; color: {theme.text_on_accent}; border: 0; border-radius: 22px;
    min-height: 44px; max-height: 44px; padding: 0 16px; font-size: 14px; font-weight: 800; }}
QWidget#studioSourceMonitor QPushButton#sourcePrimary:hover {{ background: {theme.accent_hover}; }}
QWidget#studioSourceMonitor QPushButton#sourcePrimary:pressed {{ background: {theme.accent_pressed}; }}
QWidget#studioSourceMonitor QPushButton#sourcePrimary:disabled {{ background: {theme.surface_elevated}; color: {theme.disabled}; }}
QWidget#studioSourceMonitor QSlider#sourceVolume {{ min-height: 18px; background: transparent; }}
QWidget#studioSourceMonitor QSlider#sourceVolume::groove:horizontal {{ height: 6px; border-radius: 3px; background: {theme.border_strong}; }}
QWidget#studioSourceMonitor QSlider#sourceVolume::sub-page:horizontal {{ height: 6px; border-radius: 3px; background: {theme.accent}; }}
QWidget#studioSourceMonitor QSlider#sourceVolume::handle:horizontal {{
    width: 8px; height: 8px; margin: -4px 0; border-radius: 7px; background: {theme.text}; border: 3px solid {theme.accent}; }}
/* 2026-12-04: cards again, a prompt while nothing is open, the three ways of adding as real buttons. */
/* 2026-12-17: the controls are one card under the preview, so the two read as separate things. */
QWidget#studioSourceMonitor QFrame#sourceDesk {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
QWidget#studioSourceMonitor QFrame#sourceCard {{ border-radius: 14px; }}
QWidget#studioSourceMonitor QFrame#sourceEmpty {{
    background: {theme.input_surface}; border: 1px dashed {theme.border_strong}; border-radius: 16px; }}
QWidget#studioSourceMonitor QToolButton#sourceEmptyGlyph {{ background: transparent; border: 0; min-height: 40px; }}
QWidget#studioSourceMonitor QLabel#sourceEmptyTitle {{ color: {theme.text}; font-size: 15px; font-weight: 700; }}
QWidget#studioSourceMonitor QLabel#sourceEmptyHint {{ color: {theme.text_muted}; font-size: {t.label_size}px; }}
QWidget#studioSourceMonitor QPushButton#sourceEmptyAction {{
    background: {theme.accent_soft}; color: {theme.accent_text}; border: 1px solid {theme.accent}; border-radius: 16px;
    min-height: 32px; max-height: 32px; padding: 0 16px; font-weight: 700; margin-top: 6px; }}
QWidget#studioSourceMonitor QPushButton#sourceEmptyAction:hover {{ background: {theme.accent}; color: {theme.text_on_accent}; }}
QWidget#studioSourceMonitor QToolButton#sourceToggle {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid {theme.border}; border-radius: 10px;
    min-height: 22px; max-height: 22px; padding: 0 8px; font-size: {t.caption_size}px; font-weight: 700; }}
QWidget#studioSourceMonitor QToolButton#sourceToggle:checked {{ background: {theme.accent_soft}; color: {theme.accent_text}; border-color: {theme.accent}; }}
QWidget#studioSourceMonitor QToolButton#sourceNudge {{
    background: {theme.surface_elevated}; color: {theme.text_secondary}; border: 1px solid {theme.border}; border-radius: 9px;
    min-height: 22px; max-height: 22px; padding: 0 4px; font-size: {t.caption_size}px; }}
QWidget#studioSourceMonitor QToolButton#sourceNudge:hover {{ border-color: {theme.accent}; color: {theme.text}; }}
QWidget#studioSourceMonitor QToolButton#sourceNudge:pressed {{ background: {theme.accent_soft}; }}
QWidget#studioSourceMonitor QFrame#sourceSegment {{ border-radius: 14px; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton {{
    background: {theme.surface_elevated}; border: 1px solid {theme.border}; border-radius: 10px; color: {theme.text};
    min-width: 0; min-height: 34px; max-height: 34px; padding: 0 4px; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:hover {{ border-color: {theme.accent}; background: {theme.selected}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:pressed {{ background: {theme.accent_soft}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:checked {{ background: {theme.accent_soft}; color: {theme.accent_text}; border: 1px solid {theme.accent}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:disabled {{ background: transparent; color: {theme.disabled}; border-color: {theme.border}; }}
QWidget#studioSourceMonitor QComboBox#sourceTarget {{ min-width: 0; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode {{ min-width: 0; }}
/* 2026-12-10 (user: the I and O were a circle inside a rounded frame): I and O are single round
   buttons beside the play button, in the colour of the I–O band on the scrub bar; their timecodes sit
   outside them as plain text; 音视频 / 仅视频 / 仅音频 are three separate pills, no frame around them. */
QWidget#studioSourceMonitor QPushButton#sourcePoint {{
    background: {theme.accent_soft}; color: {theme.accent_text}; border: 1px solid {theme.accent}; border-radius: 17px;
    min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px; padding: 0;
    font-family: {MONO_FONT_STACK}; font-size: 14px; font-weight: 800; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint:hover {{ background: {theme.accent}; color: {theme.text_on_accent}; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint:pressed {{ background: {theme.accent_pressed}; color: {theme.text_on_accent}; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint:focus {{ border: 2px solid {theme.focus}; }}
QWidget#studioSourceMonitor QPushButton#sourcePoint[compact="true"] {{
    border-radius: 15px; min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; }}
QWidget#studioSourceMonitor QLineEdit#sourceTimecode[role="point"] {{
    color: {theme.accent_text}; padding: 0 1px; min-height: 22px; font-size: 12px; }}
QWidget#studioSourceMonitor QToolButton#sourceNudge {{
    background: transparent; color: {theme.text_secondary}; border: 1px solid transparent; border-radius: 8px;
    min-width: 20px; min-height: 24px; max-height: 24px; padding: 0 2px; font-family: {MONO_FONT_STACK}; }}
QWidget#studioSourceMonitor QToolButton#sourceNudge:hover {{ border-color: {theme.accent}; color: {theme.accent_text}; background: {theme.accent_soft}; }}
QWidget#studioSourceMonitor QFrame#sourceSegment {{ background: transparent; border: 0; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton {{
    background: transparent; border: 1px solid {theme.border}; border-radius: 15px; color: {theme.text};
    min-height: 30px; max-height: 30px; padding: 0 12px; font-size: {t.label_size}px; font-weight: 700; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:hover {{ border-color: {theme.accent}; background: {theme.selected}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:checked {{ background: {theme.accent_soft}; color: {theme.accent_text}; border: 1px solid {theme.accent}; }}
QWidget#studioSourceMonitor QPushButton#sourceModeButton:disabled {{ background: transparent; color: {theme.disabled}; border-color: {theme.border}; }}
QWidget#studioSourceMonitor QComboBox#sourceTarget {{ min-height: 30px; max-height: 30px; }}
"""
