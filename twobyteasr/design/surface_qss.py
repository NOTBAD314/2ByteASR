"""Token-authored application surfaces. No warm-literal substitution."""
from .tokens import RADIUS_SCALE, TYPE_SCALE, WEIGHT_SCALE
from .typography import TITLE_FONT_STACK, UI_FONT_STACK
from .typography import emphasized


@emphasized
def build_surface_qss(t):
    from .semantic_qss import build_semantic_qss
    from .home_qss import build_home_qss
    return _build_surface_qss(t) + build_semantic_qss(t) + build_home_qss(t)


def _build_surface_qss(t):
    from .soft_dialog_qss import build_script_match_qss, build_settings_qss
    r=RADIUS_SCALE
    return f"""
QLabel[typography="title"] {{ font-family: {TITLE_FONT_STACK}; font-size: {TYPE_SCALE['heading1']}px; font-weight: {WEIGHT_SCALE['heavy']}; color: {t.text}; }}
QLabel[typography="section"] {{ font-family: {UI_FONT_STACK}; font-size: {TYPE_SCALE['section']}px; font-weight: {WEIGHT_SCALE['semibold']}; color: {t.text}; }}
QLabel[typography="meta"] {{ font-family: {UI_FONT_STACK}; font-size: {TYPE_SCALE['small']}px; font-weight: {WEIGHT_SCALE['regular']}; color: {t.text_muted}; }}
{build_settings_qss(t)}
{build_script_match_qss(t)}
QLabel#buildIdentityLabel {{ background: {t.panel}; color: {t.text_secondary}; padding: 16px;
    border: 1px solid {t.border}; border-radius: {r['control']}px; font-size: 12px; font-weight: 400; }}
QFrame#dialogSurface {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['modal']}px; }}
QFrame#dialogSurface[chrome="bare"] {{ border-radius: 28px; }}
QFrame#dialogSurfaceHeader {{ background: transparent; border: 0; border-bottom: 1px solid {t.border}; }}
QLabel#dialogSurfaceTitle {{ color: {t.text}; font-family: {UI_FONT_STACK}; font-size: 16px; font-weight: {WEIGHT_SCALE['semibold']}; background: transparent; }}
QWidget#dialogSurfaceBody, QFrame#dialogSurfaceFooter {{ background: transparent; color: {t.text}; border: 0; }}
QFrame#dialogSurfaceFooter {{ border-top: 1px solid {t.border}; }}
QFrame#studioToolbar {{ background: {t.shell}; border: 0; border-bottom: 1px solid {t.shell_border}; }}
QFrame#contextPanel, QFrame#cueListPanel {{ background: {t.panel}; border: 0; border-left: 1px solid {t.border}; }}
QFrame#contextCard, QFrame#styleSection {{ background: {t.panel}; border: 0; border-top: 1px solid {t.border}; border-radius: 0; }}
QFrame#contextPanel QGroupBox {{ background: transparent; border: 0; border-top: 1px solid {t.border};
    border-radius: 0; margin-top: 20px; padding: 16px 0 8px; font-weight: 600; color: {t.text}; }}
QFrame#contextPanel QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left;
    left: 0; padding: 0; color: {t.text}; }}
/* 2026-10-23: the 视频 panel (design C) is styled in design/soft_qss.py. */
QFrame#timelineHost {{ background: {t.timeline}; border: 0; border-top: 1px solid {t.border}; }}
QLabel#projectLibraryBrand {{ font-family: {TITLE_FONT_STACK}; font-size: {TYPE_SCALE['display']}px; font-weight: {WEIGHT_SCALE['heavy']}; }}
QLabel#projectLibraryTitle {{ font-family: {TITLE_FONT_STACK}; font-size: {TYPE_SCALE['heading1']}px; font-weight: {WEIGHT_SCALE['heavy']}; }}
QLabel#resumeProjectTitle {{ font-family: {TITLE_FONT_STACK}; font-size: {TYPE_SCALE['display']}px; font-weight: {WEIGHT_SCALE['heavy']}; }}
QLabel#projectCardTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#projectCardMeta, QLabel#resumeProjectMeta {{ font-size: 12px; font-weight: 400; color: {t.text_secondary}; }}
QToolButton#recentProjectCard, QFrame#resumeProjectCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['surface']}px; }}
QToolButton#recentProjectCard:hover {{ background: {t.control_background}; border-color: {t.border_strong}; }}
QToolButton#recentProjectCard:focus {{ border: 2px solid {t.focus}; }}
QToolButton#recentProjectCard:checked {{ background: {t.accent_soft}; border: 2px solid {t.accent}; }}
QToolButton#recentProjectCard:checked:hover {{ background: {t.accent_soft}; border: 2px solid {t.accent}; }}
QToolButton#projectListRow:checked {{ background: {t.accent_soft}; border: 1px solid {t.accent}; }}
QFrame#libraryManageBar {{ background: {t.surface}; border: 1px solid {t.accent}; border-radius: {r['surface']}px; }}
QLabel#libraryManageCount {{ font-size: 13px; font-weight: 700; color: {t.text}; }}
QPushButton#libraryManageAction {{ min-height: 34px; padding: 0 16px; border-radius: {r['control']}px;
    background: {t.panel}; color: {t.text}; border: 1px solid {t.border_strong}; font-weight: 600; }}
QPushButton#libraryManageAction:hover {{ background: {t.selected}; border-color: {t.text_muted}; color: {t.text}; }}
QPushButton#libraryManageDanger {{ min-height: 34px; padding: 0 16px; border-radius: {r['control']}px;
    background: {t.danger_soft}; color: {t.danger}; border: 1px solid {t.danger}; font-weight: 700; }}
QPushButton#libraryManageDanger:hover {{ background: {t.danger}; color: {t.surface}; }}
QPushButton#libraryManageDanger:disabled {{ color: {t.disabled}; border-color: {t.border}; background: {t.panel}; }}
QTabWidget#contextDrawer QTabBar::tab {{ min-width: 36px; min-height: 32px; padding: 2px 4px; font-size: 12px; }}
QTabWidget#contextDrawer[tabMode="icon"] QTabBar::tab {{ min-width: 36px; max-width: 44px; min-height: 32px; padding: 2px 4px; }}
QFrame#settingsSurface {{ background: transparent; border: 0; border-radius: 0; }}
QFrame#workshopContent {{ background: transparent; border: 0; }}
QFrame#workshopSidebar, QFrame#workshopDetail {{ background: {t.panel}; border: 0; border-radius: {r['surface']}px; }}
QFrame#workshopComboCard, QFrame#workshopHealthCard {{ background: transparent; border: 0; border-top: 1px solid {t.border}; border-radius: 0; }}
QFrame#workshopModelCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['surface']}px; }}
QFrame#workshopModelCard[selected="true"] {{ background: {t.surface}; border-color: {t.accent}; }}
QLabel#workshopStateBadge[tone="ready"] {{ background: {t.success_soft}; color: {t.success}; border: 0; }}
QLabel#workshopStateBadge[tone="missing"], QLabel#workshopStateBadge[tone="muted"] {{
    background: {t.control_background}; color: {t.text_secondary}; border: 0; }}
QLabel#workshopRecommendationBadge, QLabel#recTag {{ background: {t.info_soft}; color: {t.info}; border: 0; }}
QLabel#workshopBadge {{ background: {t.control_background}; color: {t.text_secondary}; border: 0; }}
QDialog#shortcutSettings QTableWidget {{ background: {t.surface}; border: 0; }}
QDialog#shortcutSettings QHeaderView::section {{ background: {t.panel}; color: {t.text_secondary}; border: 0; border-bottom: 1px solid {t.border}; padding: 8px; }}
QDialog#shortcutSettings QKeySequenceEdit {{ background: {t.input_surface}; border: 1px solid {t.border}; border-radius: {r['small']}px; min-height: 24px; padding: 0 6px; }}
QPushButton#workshopCardUninstall {{ color: {t.text_secondary}; background: transparent; border: 1px solid {t.border}; border-radius: {r['control']}px; }}
QPushButton#workshopCardUninstall:hover {{ color: {t.text}; background: {t.selected}; border-color: {t.accent}; }}
QPushButton#workshopCardUninstall:disabled {{ color: {t.disabled}; border-color: {t.border}; }}
"""
