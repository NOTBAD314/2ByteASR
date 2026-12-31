"""Application-wide settings dialog shared by every workspace.

Recognition, Project Library and Studio Editor all open this exact dialog,
so preferences (including the UI theme) are always one click away and are
managed by a single code path.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..projects.studio_project import project_library_root, require_private_output, studio_settings_path
from ..diagnostics.build_identity import about_build_text
from ..design.studio_theme import StudioComboBox, apply_secondary_surface_theme
from ..design.theme_manager import theme_key

from ..i18n import bind_text, tr
from ..diagnostics.navigation_timing import timed as navigation_timed
from .lazy_pages import existing_page
from .settings_lifecycle import owned_settings, retain, trace, normalized_preferences


def completion_export_options():
    from PySide6.QtCore import QSettings
    from ..exports.subtitle_text_options import saved_txt_labels
    value = QSettings('2ByteASR', '2ByteASR').value('subtitle/home_export_format', '')
    return {'home_export_format': value if value in ('srt', 'txt', 'both') else '',
            'label_combined_txt': saved_txt_labels()}


def _preferences_snapshot():
    try:
        payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
        value = payload.get("studio_preferences", {}) if isinstance(payload, dict) else {}
        prefs, repaired = normalized_preferences(value)
        if not isinstance(payload, dict) or not isinstance(value, dict):
            repaired.append('studio_preferences')
        return prefs, repaired
    except (OSError, ValueError, TypeError):
        return {}, ['settings_file'] if studio_settings_path().is_file() else []


def read_studio_preferences() -> dict[str, object]:
    return _preferences_snapshot()[0]


RECOVERY_POLICIES = ("auto", "ask", "official")


def effective_reduce_motion(preferences) -> bool:
    """Read explicit values only. Merged runtime defaults hide missing keys."""
    value = preferences.get("reduce_motion")
    if isinstance(value, bool):
        return value
    from ..storage.settings import project_settings_path
    from ..design.ui_motion import system_reduced_motion
    try:
        payload = json.loads(project_settings_path().read_text(encoding="utf-8-sig"))
        ui = payload.get("ui") if isinstance(payload, dict) else None
        if isinstance(ui, dict) and isinstance(ui.get("reduce_motion"), bool):
            return ui["reduce_motion"]
    except (OSError, ValueError):
        pass
    return system_reduced_motion()


def effective_recovery_policy(preferences) -> str:
    """What happens when a project has a newer autosave than its saved file.

    2026-11-15 (user): asking every time was too much; open the newer autosave by default, and
    「设置 → 工程与保存 → 打开工程时」 can bring the question back. Before, "ask" was the default
    and was written into settings on every save of the settings window, so a stored "ask" only
    counts once the user picked it there again (``recovery_policy_chosen``)."""
    if not isinstance(preferences, dict):
        return "auto"
    value = str(preferences.get("recovery_policy") or "auto")
    if value not in RECOVERY_POLICIES:
        return "auto"
    if value == "ask" and not preferences.get("recovery_policy_chosen"):
        return "auto"
    return value


def save_recovery_policy(policy: str) -> None:
    """The recovery choice alone (「以后直接打开自动恢复」 in the recovery question, 2026-11-15)."""
    value = policy if policy in RECOVERY_POLICIES else "auto"

    def mutate(payload: dict) -> None:
        preferences = payload.get("studio_preferences")
        preferences = dict(preferences) if isinstance(preferences, dict) else {}
        preferences["recovery_policy"] = value
        preferences["recovery_policy_chosen"] = True
        payload["studio_preferences"] = preferences

    _write_settings_json(mutate)


def update_reminder_enabled() -> bool:
    """Check for updates at every start and pop up a newer version (2026-10-24; on by default)."""
    return bool(read_studio_preferences().get("update_reminder", True))


def save_update_reminder(enabled: bool) -> None:
    """The reminder switch alone (the check box in the update dialog)."""
    def mutate(payload: dict) -> None:
        preferences = payload.get("studio_preferences")
        payload["studio_preferences"] = dict(preferences) if isinstance(preferences, dict) else {}
        payload["studio_preferences"]["update_reminder"] = bool(enabled)

    _write_settings_json(mutate)


def series_episode_prompt_enabled() -> bool:
    """Ask 「这像是『X』的新一集，要套用吗？」 when a project of a saved series opens (2026-12-10; on by default)."""
    return bool(read_studio_preferences().get("series_episode_prompt", True))


def save_series_episode_prompt(enabled: bool) -> None:
    """The 「提醒我套用」 switch alone (the scheme card and its 「换」 menu)."""
    def mutate(payload: dict) -> None:
        preferences = payload.get("studio_preferences")
        payload["studio_preferences"] = dict(preferences) if isinstance(preferences, dict) else {}
        payload["studio_preferences"]["series_episode_prompt"] = bool(enabled)

    _write_settings_json(mutate)


def _write_settings_json(mutate) -> None:
    path = studio_settings_path()
    from ..storage.studio_settings import update_settings

    def apply(payload):
        if normalized_preferences(payload.get('studio_preferences', {}))[1]:
            import shutil, uuid
            backup = path.with_name(path.name + '.before-repair-' + uuid.uuid4().hex[:10])
            shutil.copy2(path, backup)
            trace('backup-before-repair', 'application')
        mutate(payload)

    update_settings(path, apply)


def clear_recent_project_metadata() -> None:
    def mutate(payload: dict) -> None:
        payload["recent_projects"] = []
        payload["recent_projects_cleared"] = True

    _write_settings_json(mutate)
    from ..projects.studio_project import forget_outside_index_entries
    forget_outside_index_entries()


def save_hub_preferences(
    root: str,
    auto_save: bool,
    interval: int,
    recent_count: int,
    cover: bool,
    restore_layout: bool,
    recovery_policy: str | None = None,
    reduce_motion: bool | None = None,
    startup_page: str | None = None,
    speaker_main_tracks: int | None = None,
    update_reminder: bool | None = None,
    caption_pause_on_edit: bool | None = None,
    caption_default_layer: str | None = None,
    tray_residency: bool | None = None,
    ui_font_family: str | None = None,
    accent_font_family: str | None = None,
    still_duration_seconds: float | None = None,
) -> None:
    if root:
        require_private_output(Path(root).expanduser())
    def mutate(payload: dict) -> None:
        previous_preferences = payload.get("studio_preferences", {})
        if root:
            payload["project_root"] = str(Path(root).expanduser())
        else:
            payload.pop("project_root", None)
        payload["studio_preferences"] = dict(previous_preferences) if isinstance(previous_preferences, dict) else {}
        payload["studio_preferences"].update({
            "autosave_enabled": bool(auto_save), "autosave_interval_seconds": int(interval),
            "recent_project_count": int(recent_count), "auto_cover": bool(cover),
            "restore_layout": bool(restore_layout),
            "recovery_policy": (effective_recovery_policy(previous_preferences) if recovery_policy is None
                                else recovery_policy if recovery_policy in RECOVERY_POLICIES else "auto"),
        })
        if reduce_motion is not None:
            payload["studio_preferences"]["reduce_motion"] = bool(reduce_motion)
        if recovery_policy is not None:
            payload["studio_preferences"]["recovery_policy_chosen"] = True
        if speaker_main_tracks is not None:
            payload["studio_preferences"]["speaker_main_tracks"] = int(speaker_main_tracks)
        if tray_residency is not None:
            payload["studio_preferences"]["tray_residency"] = bool(tray_residency)
        if startup_page is not None:
            payload["studio_preferences"]["startup_page"] = (
                "project_library" if startup_page == "project_library" else "recognition"
            )
        if update_reminder is not None:
            payload["studio_preferences"]["update_reminder"] = bool(update_reminder)
        if caption_pause_on_edit is not None:
            payload["studio_preferences"]["caption_pause_on_edit"] = bool(caption_pause_on_edit)
        if caption_default_layer is not None:
            payload["studio_preferences"]["caption_default_layer"] = (
                'original' if caption_default_layer == 'original' else 'translation')
        if still_duration_seconds is not None:
            from ..timeline.still_length import SETTING, usable_ms
            payload["studio_preferences"][SETTING] = usable_ms(still_duration_seconds) / 1000
        # Interface faces (design/interface_fonts.py): '' keeps the default face.
        for key, value in (("ui_font_family", ui_font_family), ("accent_font_family", accent_font_family)):
            if value is not None:
                payload["studio_preferences"][key] = str(value).strip()

    _write_settings_json(mutate)


@navigation_timed('settings.read_inputs')
def _dialog_cache_stamp(owner, preferences, repaired_fields, reset_layout):
    """Everything the settings window shows when built; any change rebuilds it."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QComboBox
    from ..i18n import current_language
    from ..local_mcp.mcp_common import read_settings as read_mcp_settings
    from ..runtime_paths import get_runtime_paths
    from ..studio import shortcut_registry
    from .ui_zoom import zoom_percent
    paths = get_runtime_paths()
    storage = []
    for name in ('policy.json', 'last-cleanup.json', 'last-uv-cleanup.json'):
        try:
            stat = (paths.user_data_root / 'storage' / name).stat()
            storage.append((stat.st_size, stat.st_mtime_ns))
        except OSError:
            storage.append(None)
    # 高级设置 copies these recognition-page controls (never builds that page).
    advanced = []
    for key in ('dialogue_coverage', 'expected_speakers', 'overwrite', 'review_track', 'jianying_txt',
                'speaker_tracks', 'refresh_polish', 'refresh_group'):
        control = owner.__dict__.get(key)
        if isinstance(control, QComboBox):
            advanced.append((key, control.currentIndex(), control.count(), control.isEnabled()))
        elif control is not None:
            advanced.append((key, control.isChecked(), control.isEnabled()))
    from ..storage.settings import load_runtime_settings
    runtime=getattr(getattr(owner,'legacy',None),'RUNTIME_SETTINGS',None)
    runtime=runtime if runtime is not None else load_runtime_settings()[0]
    switches,models=runtime.get('switches',{}),runtime.get('models',{})
    # The visual reviewer follows the text service; its list and note show the service chosen there.
    reviewer=json.dumps([models.get(key) for key in ('ai_service','provider_profiles','polish_base_url','polish_model',
        'ai_design_vision_mode','ai_design_vision_service','ai_design_vision_model')],sort_keys=True,default=str)
    from ..media import sam2_preheat        # also chosen on the mask panel
    return (switches.get('firered_full_pass_for_api',False),sam2_preheat.load_policy(),reviewer,json.dumps(preferences, sort_keys=True, default=str), tuple(repaired_fields),
            str(project_library_root()), str(paths.model_root), str(paths.managed_runtime_root),
            str(paths.user_data_root), tuple(storage), theme_key(), current_language(), zoom_percent(),
            str(QSettings('2ByteASR', '2ByteASR').value('frame_export/directory', '')), tuple(advanced),
            tuple(sorted(shortcut_registry.current_values().items())),
            json.dumps(read_mcp_settings(), sort_keys=True, default=str),
            id(existing_page(owner, 'studio')), callable(reset_layout))


def _open_community(dialog):
    from .community_links import open_community_dialog
    return open_community_dialog(dialog)


def _new_dialog(owner, parent, preferences, repaired_fields, *, clear_recent, reset_layout):
    """The settings window for ``owner``, built hidden (shared by opening and idle preparation)."""
    from .application_settings_ui import ApplicationSettingsDialog
    from ..diagnostics.event_log import emit
    from ..diagnostics.support_dialog import open_support_dialog
    advanced_owner = owner if hasattr(owner, 'advanced_disclosure') else None
    # Owned by the window, not the page it was opened from, so it outlives page changes.
    dialog = ApplicationSettingsDialog(
        owner, preferences, project_library_root(), browse=_choose_hub_project_root,
        clear_recent=clear_recent, reset_layout=reset_layout,
        advanced_owner=advanced_owner, repaired_fields=repaired_fields,
    )
    report_button = dialog.add_report_button("回报问题／导出诊断")
    report_button.clicked.connect(lambda: open_support_dialog(
        dialog, getattr(parent, "_studio_page", None), settings_parent=dialog))
    # 2026-12-03 / 12-10 (user): 加入群聊 beside 回报问题, on every settings page.
    community_button = dialog.add_report_button("加入群聊", name="settingsCommunity", position=1)
    community_button.clicked.connect(lambda: _open_community(dialog))
    dialog.finished.connect(lambda code: emit("settings.dialog",result="completed",phase="closed",dialog_code=code))
    dialog.destroyed.connect(lambda: emit("settings.dialog",result="completed",phase="destroyed"))
    return dialog


def prepare_application_settings_steps(owner):
    """Build the settings window while Home is idle, so the first click reuses it.

    2026-11-18: the first opening built about 300 widgets, styled and polished
    them before the first frame (221-277 ms). This leaves exactly the window a
    closed, unchanged visit leaves behind (``_application_settings_cache`` with
    its stamp); opening then takes the reuse path. Any change to what the window
    shows changes the stamp and the click builds a fresh one, as before.
    Each ``yield`` is a point where the caller gives the event loop a turn.
    """
    from shiboken6 import isValid
    from .studio_module_preload import import_module   # primes PySide's import check too
    for name in ('twobyteasr.app.application_settings_ui', 'twobyteasr.app.settings_widgets',
                 'twobyteasr.diagnostics.support_dialog'):
        import_module(name)
        yield
    if (owner.__dict__.get('_application_settings_dialog') is not None
            or owner.__dict__.get('_application_settings_opening', False)):
        return
    cached = owner.__dict__.get('_application_settings_cache')
    if cached is not None and isValid(cached):
        return
    studio = existing_page(owner, 'studio')
    reset_layout = getattr(studio, '_reset_studio_layout_preferences', None)
    preferences, repaired_fields = _preferences_snapshot()
    preferences["reduce_motion"] = effective_reduce_motion(preferences)
    stamp = _dialog_cache_stamp(owner, preferences, repaired_fields, reset_layout)
    yield
    if owner.__dict__.get('_application_settings_dialog') is not None or owner.__dict__.get('_application_settings_cache') is not None:
        return
    dialog = _new_dialog(owner, owner, preferences, repaired_fields,
                         clear_recent=clear_recent_project_metadata, reset_layout=reset_layout)
    owner._application_settings_cache = dialog
    owner._application_settings_cache_stamp = stamp

    def forget(*_):
        for name in ('_application_settings_dialog', '_application_settings_cache'):
            if owner.__dict__.get(name) is dialog:
                setattr(owner, name, None)
    dialog.destroyed.connect(forget)
    yield

    def current():
        return isValid(dialog) and owner.__dict__.get('_application_settings_cache') is dialog
    if not current():
        return
    from ..design.theme_scopes import prepare, apply_scope
    prepare(dialog)
    apply_scope(dialog)
    yield
    from ..design.gui_slices import GuiSlice
    budget = GuiSlice(12)
    for widget in reversed(dialog.findChildren(QWidget)):
        if not current():
            return
        if isValid(widget):
            widget.ensurePolished()
        if budget.due():
            yield
            budget.resume()
    if current():
        dialog.ensurePolished()


@owned_settings('application')
def open_application_settings(
    parent: QWidget,
    *,
    on_saved=None,
    reset_layout=None,
    refresh_library=None,
    initial_section=None,
) -> bool:
    """Open the shared Application Settings dialog.

    Returns True when the user saved. The dialog never navigates pages,
    rescans the project library, or touches any project content: saving only
    persists preferences and re-applies the UI theme.

    2026-10-25: a window closed without changes is kept (one per main window)
    and shown again while everything it shows is unchanged
    (``_dialog_cache_stamp``); rebuilding it took about 2 s.
    """
    from shiboken6 import isValid
    preferences, repaired_fields = _preferences_snapshot()
    preferences["reduce_motion"] = effective_reduce_motion(preferences)
    owner = parent.window()
    advanced_owner = owner if hasattr(owner, 'advanced_disclosure') else None

    def _clear_recent():
        clear_recent_project_metadata()
        if callable(refresh_library):
            refresh_library()

    from ..diagnostics.event_log import emit
    stamp = _dialog_cache_stamp(owner, preferences, repaired_fields, reset_layout)
    dialog = owner.__dict__.get('_application_settings_cache')
    owner._application_settings_cache = None   # a failing visit must not be reused
    if dialog is not None and (not isValid(dialog) or owner.__dict__.get('_application_settings_cache_stamp') != stamp):
        if isValid(dialog):
            dialog.deleteLater()
        dialog = None
    if dialog is None:
        dialog = _new_dialog(owner, parent, preferences, repaired_fields,
                             clear_recent=_clear_recent, reset_layout=reset_layout)
        retain(owner, dialog, 'application')
        emit("settings.dialog", result="completed", phase="created")
    else:
        owner._application_settings_dialog = dialog
        dialog.prepare_reuse(clear_recent=_clear_recent, reset_layout=reset_layout)
        trace('reused', 'application')
        emit("settings.dialog", result="completed", phase="reused")
    if isinstance(initial_section, str):
        dialog.ensure_section(initial_section)
    trace('showing', 'application')
    emit("settings.dialog", result="started", phase="shown")
    if dialog.exec() != QDialog.DialogCode.Accepted:
        owner._application_settings_dialog = None
        if dialog.reusable():
            owner._application_settings_cache = dialog
            owner._application_settings_cache_stamp = stamp
        else:
            # 2026-10-14: each opening used to stay alive (~770 widgets) and every
            # later theme switch restyled all of them; the theme preview made that visible.
            dialog.deleteLater()
        return False

    def chosen(name, key, default):
        """A control's value, or the stored one when its category was never shown."""
        control = dialog.__dict__.get(name)
        if control is None:
            return preferences.get(key, default)
        return control.currentData() if hasattr(control, 'currentData') else control.isChecked()

    root_edit, auto_save, interval = dialog.root_edit, dialog.auto_save, dialog.interval
    recovery_policy = dialog.recovery_policy
    if not _allowed_library_root(owner, root_edit.text().strip()):
        owner._application_settings_dialog = None
        dialog.deleteLater()
        return False

    if dialog.section_built('存储与缓存'):
        dialog.storage_panel.save_policy()
    if dialog.section_built('外部 AI（MCP）'):
        # Local MCP access (additive "mcp" settings key; off by default).
        from ..local_mcp.mcp_common import save_settings as save_mcp_settings
        mcp_values = save_mcp_settings(dialog.mcp_values())
        from ..local_mcp import mcp_bridge
        if mcp_values["enabled"] or mcp_bridge._BRIDGE is not None:
            mcp_bridge.bridge_for(owner).apply_settings(mcp_values)
    workshop = existing_page(owner, 'workshop')
    if workshop is not None:
        workshop.refresh()
    previous_root = str(project_library_root())
    reduce_motion = bool(chosen('reduce_motion_box', 'reduce_motion', False))
    faces = {key: str(chosen(name, key, '') or '') for name, key in
             (('ui_font_choice', 'ui_font_family'), ('accent_font_choice', 'accent_font_family'))}
    still_length = dialog.__dict__.get('still_duration')
    faces_changed = any(value != str(preferences.get(key, '') or '') for key, value in faces.items())
    save_hub_preferences(
        root_edit.text().strip(), bool(auto_save.isChecked()), int(interval.currentData() or 60),
        int(preferences.get("recent_project_count", 9) or 9),
        bool(chosen('cover', 'auto_cover', True)), bool(chosen('restore_layout_box', 'restore_layout', True)),
        str(recovery_policy.currentData() or "auto"),
        reduce_motion,
        str(dialog.startup_page.currentData() or "recognition"),
        tray_residency=bool(chosen('tray_residency_box', 'tray_residency', False)),
        speaker_main_tracks=int(chosen('speaker_tracks', 'speaker_main_tracks', 2) or 2),
        update_reminder=bool(chosen('update_reminder_box', 'update_reminder', True)),
        caption_pause_on_edit=bool(chosen('caption_pause_on_edit', 'caption_pause_on_edit', True)),
        caption_default_layer=str(chosen('caption_default_layer', 'caption_default_layer', 'translation')),
        ui_font_family=faces['ui_font_family'] if faces_changed else None,
        accent_font_family=faces['accent_font_family'] if faces_changed else None,
        still_duration_seconds=None if still_length is None else still_length.value(),
    )
    _apply_speaker_tracks_to_open_project(owner)
    QApplication.instance().setProperty("reduceMotion", reduce_motion)
    if advanced_owner is not None:
        from PySide6.QtWidgets import QComboBox
        from ..storage.settings import save_runtime_settings
        for key, control in dialog.__dict__.get('advanced_controls', {}).items():
            target = getattr(advanced_owner, key)
            if isinstance(control, QComboBox):
                target.setCurrentIndex(control.currentIndex())
            else:
                target.setChecked(control.isChecked())
        runtime = advanced_owner.legacy.RUNTIME_SETTINGS
        switches = runtime.setdefault('switches', {})
        full_pass=dialog.__dict__.get('firered_full_pass_for_api')
        if full_pass is not None:switches['firered_full_pass_for_api']=full_pass.isChecked()
        runtime.setdefault("ui", {})["reduce_motion"] = reduce_motion
        _store_compositor_choice(dialog, runtime)
        _store_vision_choice(dialog, runtime)
        switches['dialogue_coverage_mode'] = str(advanced_owner.dialogue_coverage.currentData() or 'all_dialogue')
        for name, key in (('review_track', 'output_review_track'), ('jianying_txt', 'output_jianying_txt'), ('speaker_tracks', 'output_speaker_tracks')):
            switches[key] = getattr(advanced_owner, name).isChecked()
        for name, key in (('refresh_polish', 'force_refresh_polish'), ('refresh_group', 'force_refresh_group')):
            runtime.setdefault('cache', {})[key] = getattr(advanced_owner, name).isChecked()
        advanced_owner.legacy.RUNTIME_SETTINGS, _, _ = save_runtime_settings(runtime)
        advanced_owner._apply_saved_ai_configuration(source='application_settings')
    elif (dialog.__dict__.get('firered_full_pass_for_api') is not None
          or dialog.__dict__.get('reduce_motion_box') is not None):
        from ..storage.settings import load_runtime_settings, save_runtime_settings
        runtime=load_runtime_settings()[0]
        full_pass = dialog.__dict__.get('firered_full_pass_for_api')
        if full_pass is not None:
            runtime.setdefault('switches', {})['firered_full_pass_for_api'] = full_pass.isChecked()
        runtime.setdefault("ui", {})["reduce_motion"] = reduce_motion
        _store_compositor_choice(dialog, runtime)
        _store_vision_choice(dialog, runtime)
        validated,_,_=save_runtime_settings(runtime)
        if hasattr(owner,'legacy'): owner.legacy.RUNTIME_SETTINGS=validated
    if callable(on_saved):
        on_saved()
    # A moved project root invalidates the visible library; refresh it only
    # for that data change, never for a pure theme save.
    if root_edit.text().strip() and Path(root_edit.text().strip()).expanduser() != Path(previous_root).expanduser():
        if callable(refresh_library):
            refresh_library()
    dialog.deleteLater()
    owner._application_settings_dialog = None
    if faces_changed:
        from PySide6.QtWidgets import QMessageBox
        from ..design.studio_theme import studio_message_box
        studio_message_box(owner, QMessageBox.Icon.Information, '界面字体已保存',
                           '重启兔白字幕后，整个界面会换上新字体。')
    return True


def _store_compositor_choice(dialog, runtime) -> None:
    """高级设置「GPU 画面合成」：随运行设置保存，并立刻对本次运行生效。"""
    control = dialog.__dict__.get('compositor_gpu')
    if control is None:
        return
    choice = 'auto' if control.isChecked() else 'off'
    runtime.setdefault('performance', {})['compositor_backend'] = choice
    from ..playback import gpu_engine
    gpu_engine.configure(choice)
    if dialog.__dict__.get('render_cache') is not None:
        from ..playback.render_cache_settings import configure
        perf = runtime['performance']
        perf.update(render_cache=dialog.render_cache.isChecked(), replay_mib=dialog.replay_mib.value(),
                    render_cache_gib=dialog.render_cache_gib.value(),render_cache_profile=dialog.render_cache_profile.currentData(),
                    render_cache_auto=dialog.render_cache_usage.auto.isChecked())
        configure(perf)


def _store_vision_choice(dialog, runtime) -> None:
    """高级设置「精绘视觉审稿」：三个字段和以前一样，凭据仍归各服务自己管。"""
    editor = dialog.__dict__.get('vision_settings')
    if editor is not None:
        runtime.setdefault('models', {}).update(editor.values())


def _allowed_library_root(owner, value: str) -> bool:
    if value and os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
        try:
            require_private_output(Path(value).expanduser())
        except (OSError, RuntimeError, ValueError) as exc:
            from PySide6.QtWidgets import QMessageBox
            from ..design.studio_theme import studio_message_box
            studio_message_box(owner, QMessageBox.Icon.Warning, tr("无法使用该工程目录"), str(exc))
            return False
    return True


def _choose_hub_project_root(dialog: QDialog, editor: QLineEdit) -> None:
    chosen = QFileDialog.getExistingDirectory(dialog, tr('选择默认工程目录'), editor.text())
    if chosen and _allowed_library_root(dialog, chosen):
        editor.setText(chosen)


def _apply_speaker_tracks_to_open_project(owner) -> None:
    """A new 「默认独立字幕轨」 regroups the open project now (one undo step)
    when its groups are automatic; other projects follow when opened."""
    page = getattr(owner, "_studio_page_instance", None)
    project = getattr(page, "project", None)
    if project is None:
        return
    from ..projects.studio_project import speaker_track_preference
    from ..recognition.speaker_roles import POLICY, state_of
    state = state_of(project)
    cap = speaker_track_preference()
    if (not cap or not state or not state.get("grouped") or state.get("cap_chosen")
            or (state.get("policy") == POLICY and int(state.get("cap") or 0) == cap)):
        return
    from ..studio.studio_speaker_roles import organize
    organize(page)
