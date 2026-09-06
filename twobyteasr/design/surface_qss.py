"""Token-authored application surfaces. No warm-literal substitution."""
from .tokens import RADIUS_SCALE, TYPE_SCALE


def build_surface_qss(t):
    r=RADIUS_SCALE
    return f"""
QLabel[typography="title"] {{ font-size: {TYPE_SCALE['heading1']}px; font-weight: 650; color: {t.text}; }}
QLabel[typography="section"] {{ font-size: {TYPE_SCALE['section']}px; font-weight: 650; color: {t.text}; }}
QLabel[typography="meta"] {{ font-size: {TYPE_SCALE['small']}px; font-weight: 400; color: {t.text_muted}; }}
QDialog#applicationSettings {{ background: {t.app_background}; color: {t.text}; }}
QFrame#settingsHeader, QFrame#settingsFooter {{ background: {t.app_background}; border: 0; }}
QFrame#settingsHeader {{ border-bottom: 1px solid {t.border}; }}
QFrame#settingsFooter {{ border-top: 1px solid {t.border}; }}
QListWidget#settingsNavigation {{ background: {t.app_background}; border: 0; padding: 8px; }}
QListWidget#settingsNavigation::item {{ height: 36px; padding: 0 12px; border-radius: {r['control']}px; color: {t.text_secondary}; }}
QListWidget#settingsNavigation::item:selected {{ background: {t.accent_soft}; color: {t.text}; border: 0; }}
QWidget#settingsPage, QScrollArea#settingsScroll, QWidget#settingsViewport {{ background: {t.surface}; }}
QFrame#settingsSection {{ background: transparent; border: 0; border-top: 1px solid {t.border}; border-radius: 0; }}
QLabel#settingsDescription {{ color: {t.text_secondary}; font-size: 12px; font-weight: 400; }}
QLabel#settingsRowTitle {{ color: {t.text}; font-size: 13px; font-weight: 500; }}
QLabel#buildIdentityLabel {{ background: {t.panel}; color: {t.text_secondary}; padding: 16px;
    border: 1px solid {t.border}; border-radius: {r['control']}px; font-size: 12px; font-weight: 400; }}
QFrame#dialogSurface {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['modal']}px; }}
QFrame#dialogSurfaceHeader {{ background: {t.surface}; border: 0; border-bottom: 1px solid {t.border}; }}
QLabel#dialogSurfaceTitle {{ color: {t.text}; font-size: 16px; font-weight: 650; background: transparent; }}
QWidget#dialogSurfaceBody, QFrame#dialogSurfaceFooter {{ background: {t.surface}; color: {t.text}; border: 0; }}
QFrame#dialogSurfaceFooter {{ border-top: 1px solid {t.border}; }}
QFrame#studioToolbar {{ background: {t.shell}; border: 0; border-bottom: 1px solid {t.shell_border}; }}
QFrame#contextPanel, QFrame#cueListPanel {{ background: {t.panel}; border: 0; border-left: 1px solid {t.border}; }}
QFrame#contextCard, QFrame#styleSection {{ background: {t.panel}; border: 0; border-top: 1px solid {t.border}; border-radius: 0; }}
QFrame#contextPanel QGroupBox {{ background: transparent; border: 0; border-top: 1px solid {t.border};
    border-radius: 0; margin-top: 20px; padding: 16px 0 8px; font-weight: 600; color: {t.text}; }}
QFrame#contextPanel QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left;
    left: 0; padding: 0; color: {t.text}; }}
QFrame#timelineHost {{ background: {t.timeline}; border: 0; border-top: 1px solid {t.border}; }}
QLabel#projectLibraryBrand {{ font-size: 28px; font-weight: 650; }}
QLabel#projectLibraryTitle {{ font-size: 22px; font-weight: 600; }}
QLabel#resumeProjectTitle {{ font-size: 28px; font-weight: 600; }}
QLabel#projectCardTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#projectCardMeta, QLabel#resumeProjectMeta {{ font-size: 12px; font-weight: 400; color: {t.text_secondary}; }}
QToolButton#recentProjectCard, QFrame#resumeProjectCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['surface']}px; }}
QToolButton#recentProjectCard:hover {{ background: {t.surface}; border-color: {t.accent}; }}
QToolButton#recentProjectCard:focus {{ border: 2px solid {t.accent}; }}
QTabWidget#contextDrawer QTabBar::tab {{ min-width: 36px; max-width: 88px; min-height: 32px; padding: 2px 4px; font-size: 12px; }}
QTabWidget#contextDrawer[tabMode="icon"] QTabBar::tab {{ min-width: 36px; max-width: 44px; min-height: 32px; padding: 2px 4px; }}
QFrame#settingsSurface {{ background: transparent; border: 0; border-radius: 0; }}
QFrame#homeContentProfile {{ background: {t.panel}; border: 0; border-radius: {r['surface']}px; }}
QFrame#recognitionRoleCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['surface']}px; }}
QFrame#recognitionRoleCard:hover, QFrame#recognitionRoleCard:focus {{ border-color: {t.accent}; }}
QFrame#recognitionRoleCard[density] QLabel#recognitionRoleIcon {{
    min-width: 32px; max-width: 36px; min-height: 32px; max-height: 36px; border-radius: {r['control']}px;
}}
QFrame#recognitionRoleCard[density] QLabel#recognitionRoleLabel {{ font-size: 14px; font-weight: 600; }}
QFrame#recognitionRoleCard[density] QLabel#recognitionModelName {{ font-size: 22px; font-weight: 650; }}
QFrame#recognitionRoleCard[density="compact"] QLabel#recognitionModelName {{ font-size: 20px; }}
QFrame#recognitionRoleCard[density] QLabel#recognitionModelDescription {{ font-size: 12px; font-weight: 400; color: {t.text_secondary}; }}
QFrame#accordion {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: {r['control']}px; }}
QPushButton#accordionButton {{ background: transparent; border: 0; min-height: 32px; padding: 4px 8px; font-size: 14px; font-weight: 600; }}
QLabel#accordionSummary {{ color: {t.text_secondary}; font-size: 12px; font-weight: 400; }}
QFrame#workshopContent {{ background: transparent; border: 0; }}
QFrame#workshopSidebar, QFrame#workshopDetail {{ background: {t.panel}; border: 0; border-radius: {r['surface']}px; }}
QFrame#workshopComboCard, QFrame#workshopHealthCard {{ background: transparent; border: 0; border-top: 1px solid {t.border}; border-radius: 0; }}
QFrame#workshopModelCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r['surface']}px; }}
QFrame#workshopModelCard[selected="true"] {{ background: {t.surface}; border-color: {t.accent}; }}
"""
