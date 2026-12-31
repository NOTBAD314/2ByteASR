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
    from ..caption_style.motion_card_prefs import FAVOURITES_FILE, PREFS_FILE, prefs
    from ..exports.export_presets import _user_preset_path
    from ..glossary.official_dictionary import _registry_path
    from ..projects.studio_project import studio_data_root, studio_settings_path
    from ..providers.llm_config import secrets_path
    from ..recognition.recognition_profiles import project_profiles_path
    from ..runtime_paths import _config_path
    from ..storage.settings import project_settings_path
    from ..studio.keyframe_tools import _preset_path
    from ..subtitle_rules.translation_styles import styles_path
    from ..system.runtime_registry import registry_path
    from .bunny_memory import store_path
    from .film_notes import _path as film_notes_path
    return {
        Path(studio_settings_path()): '工作台设置',
        Path(project_settings_path()): '识别设置',
        Path(secrets_path()): 'API 密钥',
        Path(_config_path()): '模型位置登记',
        Path(studio_data_root()) / 'style-presets.json': '字幕样式预设',
        Path(studio_data_root()) / 'motion-presets.json': '动画预设',
        Path(_user_preset_path()): '导出预设',
        Path(project_profiles_path()): '我的搭配',
        Path(styles_path()): '译文语气',
        Path(store_path()): '兔白的记忆',
        Path(_preset_path()): '我的缓动曲线',
        prefs().folder() / FAVOURITES_FILE: '动效收藏',
        prefs().folder() / PREFS_FILE: '动效的名字和背景',
        Path(film_notes_path()): '教学进度',
        Path(_registry_path()): '官方词库的登记',
        Path(registry_path()): '模型运行环境的登记',
    }


def recovery_message(name, damaged, restored):
    if damaged is None:
        return tr('{what}的文件不见了，已换回上一次能用的内容。', what=tr(name))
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
    glossary = getattr(getattr(owner, 'legacy', None), 'LEARNED_TERMS_PATH', None) if path is None else None
    if glossary:
        files[Path(glossary)] = '我的词库'
    for folder in {file.parent for file in files}:
        folder.mkdir(parents=True, exist_ok=True)
    watcher = QFileSystemWatcher([str(folder) for folder in {file.parent for file in files}], owner)
    timer = QTimer(watcher)
    timer.setSingleShot(True)
    if path is None:
        # Most readers of these files answer with defaults when one is damaged: repair first.
        _repair(files)
        if glossary:
            _repair_glossary(glossary)
        from ..glossary.adaptive_memory import path_for_memory
        files[path_for_memory()] = '兔白学到的听写习惯'       # its own copies, see memory_copies; here only the news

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


def _repair_glossary(path):
    """Its writers refuse a file they cannot read: without a spare copy it has to make room for a new one."""
    from ..glossary.learning_review import storage_lock
    try:
        with storage_lock(path):
            kept_copy.make_room(path)
    except OSError:
        pass        # in use: left as it is, the next start tries again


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
