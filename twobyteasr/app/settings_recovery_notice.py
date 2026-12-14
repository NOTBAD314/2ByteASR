"""Say it in the window, without a dialog, when one of the user's own files was damaged and replaced.

The replacing itself is ``storage/kept_copy.py``; a background process may have done it, so the
news comes as a small file beside the damaged one.
"""
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QTimer
from ..i18n import tr
from ..storage import kept_copy


def own_files():
    """{file: what it is called in the window}. Series files are added by folder in ``consume``."""
    from ..exports.export_presets import _user_preset_path
    from ..projects.studio_project import studio_data_root, studio_settings_path
    from ..providers.llm_config import secrets_path
    from ..recognition.recognition_profiles import project_profiles_path
    from ..runtime_paths import _config_path
    from ..storage.settings import project_settings_path
    from ..subtitle_rules.translation_styles import styles_path
    from .bunny_memory import store_path
    return {
        Path(studio_settings_path()): '工作台设置',
        Path(project_settings_path()): '识别设置',
        Path(secrets_path()): 'API 密钥',
        Path(_config_path()): '模型位置登记',
        Path(studio_data_root()) / 'style-presets.json': '字幕样式预设',
        Path(studio_data_root()) / 'motion-presets.json': '动画预设',
        Path(_user_preset_path()): '导出预设',
        Path(project_profiles_path()): '识别方案',
        Path(styles_path()): '译文语气',
        Path(store_path()): '兔白的记忆',
    }


def recovery_message(name, damaged, restored):
    if restored:
        return tr('{what}的文件坏了，已换回上一次能用的内容。坏掉的那份留在旁边：\n{name}',
                  what=tr(name), name=damaged.name)
    if name == 'API 密钥':
        return tr('API 密钥的文件坏了，也没有可用的备份，之前保存的密钥需要重新填写。坏掉的那份留在旁边：\n{name}',
                  name=damaged.name)
    return tr('{what}的文件坏了，也没有可用的备份，已重新建立。坏掉的那份留在旁边：\n{name}',
              what=tr(name), name=damaged.name)


def watch_settings_recovery(owner, path=None):
    """``path``: only this file (the workspace settings); every file of ``own_files`` without it."""
    files = {Path(path): '工作台设置'} if path is not None else own_files()
    for folder in {file.parent for file in files}:
        folder.mkdir(parents=True, exist_ok=True)
    watcher = QFileSystemWatcher([str(folder) for folder in {file.parent for file in files}], owner)
    timer = QTimer(watcher)
    timer.setSingleShot(True)
    if path is None:
        # Most readers of these files answer with defaults when one is damaged: repair first.
        _repair(files)

    def consume():
        found = [(name, notice) for file, name in files.items() if (notice := kept_copy.take_notice(file))]
        if path is None:
            from ..projects.series_store import series_root
            for notice_file in series_root().glob('**/*.recovery-notice'):
                notice = kept_copy.take_notice(notice_file.with_name(notice_file.name[:-len('.recovery-notice')]))
                if notice:
                    found.append(('系列资料', notice))
        if found:
            owner._show_startup_notice('\n'.join(recovery_message(name, *notice) for name, notice in found))
    timer.timeout.connect(consume)
    watcher.directoryChanged.connect(lambda *_: timer.start(80) if not timer.isActive() else None)
    timer.start(250)
    return watcher


def _repair(files):
    from ..providers.llm_config import _read_secrets, secrets_path
    for file in files:
        try:
            if file == Path(secrets_path()):
                _read_secrets()
            elif file.name == 'export-presets.json':
                from ..exports.export_presets import load_user_presets
                load_user_presets()
            else:
                kept_copy.load(file)
        except (OSError, ValueError):
            pass        # no spare copy: kept as it is until something is saved over it
