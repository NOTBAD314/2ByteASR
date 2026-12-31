"""搜索功能与设置: type a word, jump to the place that changes it (2026-10-13).

Each entry names the place in plain words, lists the words people type for
it (Chinese, English and common product names) and opens it directly — a
settings page, a provider's setup guide, the shortcut editor, the MCP page,
the home controls or the workbench punctuation menu. Nothing here changes a
setting by itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Entry:
    title: str
    keywords: tuple
    where: str
    run: Callable
    # 2026-11-14 「问问兔白」: a stable name the chat AI may answer with to point at or open this
    # place; the AI can only name keys listed here, never invent a button.
    key: str = ''


def _settings(window, section):
    return lambda: window._open_application_settings(initial_section=section)


def _api(window, provider='', kind='asr'):
    return lambda: window._open_api_setup_guide(provider, kind)


def _focus_home(window, attribute):
    def run():
        window._switch_page(0)
        widget = getattr(window, attribute, None)
        if widget is not None:
            widget.setFocus()
            show = getattr(widget, 'showPopup', None)
            if callable(show):
                show()
    return run


def _studio_clip_retime(window):
    def run():
        studio = window.built_page('studio')
        if studio is not None and getattr(studio, 'project', None) is not None:
            from ..studio.palette_places import open_clip_retime
            window._open_subtitle_studio()
            open_clip_retime(studio)
            return
        from PySide6.QtWidgets import QMessageBox
        from ..i18n import tr
        QMessageBox.information(window, tr('片段变速与音高'),
                                tr('请先在字幕工作台打开工程，选择视频或音频片段，再打开视频面板中的「片段变速与音高」。时间轴上的预览倍速只影响播放。'))
    return run


def _studio_punctuation(window):
    def run():
        studio = window.built_page('studio')
        if studio is not None and getattr(studio, 'project', None) is not None:
            from ..studio.studio_punctuation import open_style_dialog
            window._open_subtitle_studio()
            open_style_dialog(studio)
            return
        from PySide6.QtWidgets import QMessageBox
        from ..i18n import tr
        QMessageBox.information(window, tr('字幕标点'), tr('当前工程的标点在字幕工作台工具栏“标点”里切换；'
                                                          '新任务的默认值在首页“字幕语言与输出”最右边。'))
        _focus_home(window, 'subtitle_punctuation')()
    return run


def _subtitle_export(window):
    """Offer options only for the project the user is looking at. Never write a file here."""
    def run():
        studio = window.built_page('studio')
        if studio is not None and studio.isVisible() and getattr(studio, 'project', None) is not None:
            studio.export_subtitles()
            return
        result = getattr(window, 'export_result_button', None)
        if result is not None and result.isVisible() and result.isEnabled():
            result.click()
            return
        from PySide6.QtWidgets import QMessageBox
        from ..i18n import tr
        QMessageBox.information(window, tr('导出字幕'),
                                tr('先打开有字幕的工程，在字幕工作台点「导出字幕」（Ctrl+E），选择 SRT、ASS 等格式。'
                                   '刚识别完时也可以在完成页点「导出字幕」。'))
    return run


def _studio_math(window):
    """2026-10-16 (ADR 0124): the switch is a checkable entry in the workbench 「标点」menu."""
    def run():
        studio = window.built_page('studio')
        if studio is not None and getattr(studio, 'project', None) is not None:
            window._open_subtitle_studio()
            button = getattr(studio, 'punctuation_button', None)
            if button is not None and button.isVisible():
                button.showMenu()
            return
        from PySide6.QtWidgets import QMessageBox
        from ..i18n import tr
        QMessageBox.information(window, tr('数学公式'),
                                tr('打开工程后，在字幕工作台工具栏“标点”菜单里勾选“数学公式”；字幕里用 $…$ 写公式。'))
    return run


def entries(window) -> list[Entry]:
    open_workshop = getattr(window, '_open_model_workshop', lambda: None)
    return [
        Entry('字幕标点（新任务默认）', ('标点', '逗号', '句号', 'punctuation', '不加标点', '添加标点', '符号'),
              '首页 → 字幕语言与输出', _focus_home(window, 'subtitle_punctuation'), key='punctuation_new_task'),
        Entry('字幕标点（当前工程）', ('标点', 'punctuation', '导出标点', '预览标点'),
              '字幕工作台 → 工具栏“标点”', _studio_punctuation(window), key='punctuation_project'),
        Entry('导出字幕文件', ('导出字幕', '字幕导出', '字幕怎么导出', '保存字幕', 'export subtitles',
                              '导出 SRT', '导出SRT', '导出 ASS', '导出ASS', '导出 WebVTT', '导出WebVTT'),
              '识别完成页 → 导出字幕，或字幕工作台 → 导出字幕（Ctrl+E）', _subtitle_export(window), key='subtitle_export'),
        Entry('数学公式（$…$ 显示为 x²、∫ 等符号）', ('公式', '数学', 'math', 'latex', 'katex', '上标', '下标', '积分',
                                                     '分数', '根号'),
              '字幕工作台 → 工具栏“标点” → 数学公式', _studio_math(window), key='math_formula'),
        Entry('Qwen 官方 API（千问AI平台 / Qwen Cloud）', ('qwen', 'qwen cloud', '通义', '千问', '千问ai平台', 'qianwen',
                                                         '中国站', '国际站', 'qwen-audio', '3.1', 'api key', '官网'),
              '申请与设置 API → Qwen 官方 API', _api(window, 'qwen_cloud_filetrans'), key='api_qwen_cloud'),
        Entry('Qwen Audio 4（Qwen-Audio-4-ASR）', ('qwen', 'qwen-audio', '4.0', 'qwen4', '通义', '千问', '热词', '上下文', '说话人'),
              '申请与设置 API → Qwen Audio 4', _api(window, 'qwen_audio_4'), key='api_qwen_audio_4'),
        Entry('阿里云百炼 · 录音文件识别', ('百炼', 'bailian', 'dashscope', 'qwen', '阿里云', 'oss', 'workspace'),
              '申请与设置 API → 阿里云百炼', _api(window, 'qwen31_filetrans'), key='api_bailian'),
        Entry('MOSS Pro 云端（MOSI）', ('moss', 'mosi', '云端', '说话人'), '申请与设置 API → MOSI',
              _api(window, 'mosi_moss_pro'), key='api_mosi'),
        Entry('申请与设置 API（所有服务商）', ('api', 'key', '密钥', '云端', '在线', '服务商', '测试连接'),
              '申请与设置 API', _api(window), key='api_setup'),
        Entry('文字 AI（断句、校对、翻译）', ('ai', 'deepseek', 'openai', 'gemini', 'grok', 'claude', 'anthropic', '断句', '校对', '翻译', '文字ai'),
              'AI 智能断句设置', lambda: window._open_ai_settings_dialog(), key='text_ai'),
        Entry('识别方式（本机 / 云端 / 轻量）', ('方式', '方案', '识别', '模型', '显卡', 'cuda', 'nvidia', 'mac', 'cpu', '本机'),
              '说明 → 选择识别方式', lambda: window._next_step_action('choose_plan'), key='recognition_mode'),
        Entry('模型工坊（下载与管理模型）', ('模型', '下载', 'moss', 'firered', 'qwen', 'sensevoice', 'workshop'),
              '顶栏 → 模型工坊', open_workshop, key='model_workshop'),
        Entry('片段变速与音高', ('片段变速', '片段變速', '片段速度', '速度曲线', '速度曲線', '曲线变速', '分段变速', '变速', '變速', '倍速', '调速', '速度', '持续时间', '目标时长',
                            '影片變速', '视频变速', '音频变速', '音訊變速', '音频变调', '音訊變調', '調速', '变速不变调',
                            '半音', '音分', '变调', '變調', '保调', '恢复原速', 'retime', 'clip speed', 'pitch', 'duration'),
              '字幕工作台 → 视频 → 片段变速与音高', _studio_clip_retime(window), key='clip_retime'),
        Entry('快捷键', ('快捷键', '按键', 'shortcut', 'hotkey', '键盘', 'q/w', 'q', 'w', '改键'),
              '应用设置 → 快捷键', _settings(window, '快捷键'), key='shortcuts'),
        Entry('外部 AI 连接（MCP）', ('mcp', 'claude', 'ai 助手', '外部 ai', 'chatgpt', 'cursor', '连接'),
              '应用设置 → 外部 AI（MCP）', _settings(window, '外部 AI（MCP）'), key='mcp'),
        Entry('字幕语言与翻译 / 双语', ('语言', '日语', '韩语', '西班牙语', '德语', '法语', '葡萄牙语', '意大利语', '俄语',
                                  '翻译', '双语', '繁体', '繁體', '简体', 'bilingual', 'translation', 'japanese',
                                  'korean', 'spanish', 'german', 'french', 'portuguese', 'italian', 'russian',
                                  'traditional'),
              '首页 → 字幕语言与输出', _focus_home(window, 'recognition_language'), key='subtitle_language'),
        Entry('范例工程', ('范例', '示例', 'sample', 'demo', '试用', '体验'), '说明 → 打开范例工程',
              lambda: window._open_sample_project(), key='sample_project'),
        Entry('新手教学', ('引导', '教程', '教学', '新手', '示范', '怎么做', '怎麼做', 'guide', 'tutorial', '帮助', '开始'), '说明 → 新手教学',
              lambda: window._open_tutorial_menu(), key='tutorial'),
        Entry('界面主题与动画', ('主题', '外观', '深色', '浅色', 'theme', 'dark', '动画'), '应用设置 → 外观',
              _settings(window, '外观'), key='theme'),
        Entry('工程位置与自动保存', ('工程', '保存', '自动保存', '位置', '目录', 'project', 'autosave'), '应用设置 → 工程与保存',
              _settings(window, '工程与保存'), key='project_save'),
        Entry('存储与缓存、模型目录', ('存储', '缓存', '清理', '磁盘', '空间', 'cache', '模型目录'), '应用设置 → 存储与缓存',
              _settings(window, '存储与缓存'), key='storage_cache'),
        Entry('复制诊断信息（问题回报）', ('诊断', '问题', '回报', '日志', 'bug', 'report', '反馈'), '说明 → 复制诊断信息',
              lambda: window._open_diagnostics_dialog(), key='diagnostics'),
        Entry('检查更新', ('更新', '版本', 'update', 'version'), '顶栏 → 检查更新', lambda: window._check_updates(), key='check_update'),
        Entry('词库与术语', ('词库', '术语', '专有名词', 'glossary', '规范词'), '首页 → 内容与术语',
              lambda: window._manage_terms(), key='glossary'),
        Entry('提 Issue 给作者（GitHub / GitCode）', ('issue', 'issues', 'github', 'gitcode', '提问题', '提建议', '建议',
                                                   '联系作者', '作者', '反馈', '改进', '新功能', '许愿'),
              '浏览器打开 2ByteASR 的 Issues 页面', open_issues_page, key='issues'),
    ]


# 2026-11-14 (user): what 兔白 cannot solve goes to the author as an Issue. Mainland China
# reaches GitCode faster, so Chinese interfaces open GitCode and the others GitHub.
ISSUE_PAGES = {'gitcode': 'https://gitcode.com/Notbad314/2ByteASR/issues',
               'github': 'https://github.com/NOTBAD314/2ByteASR/issues'}


def issues_page_url(language: str | None = None) -> str:
    if language is None:
        from ..i18n import current_language
        language = current_language()
    return ISSUE_PAGES['gitcode' if str(language or '').lower().startswith('zh') else 'github']


def open_issues_page() -> bool:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    return bool(QDesktopServices.openUrl(QUrl(issues_page_url())))


def search(items: list[Entry], query: str) -> list[Entry]:
    from ..i18n import tr
    text = str(query or '').strip().casefold()
    if not text:
        return list(items)
    scored = []
    for index, entry in enumerate(items):
        haystack = ' '.join((entry.title, str(tr(entry.title)), entry.where, *entry.keywords)).casefold()
        if text in haystack:
            exact = any(text == keyword.casefold() for keyword in entry.keywords) or text in entry.title.casefold()
            scored.append((0 if exact else 1, index, entry))
    return [entry for _rank, _index, entry in sorted(scored)]


def open_feature_search(window) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout
    from ..i18n import bind_text, tr
    items = entries(window)
    dialog = QDialog(window)
    dialog.setObjectName('featureSearch')
    bind_text(dialog, '搜索功能与设置', property='windowTitle')
    dialog.resize(560, 420)
    layout = QVBoxLayout(dialog)
    field = QLineEdit(dialog)
    field.setObjectName('featureSearchField')
    bind_text(field, '输入想找的功能，例如：标点、Qwen、快捷键、MCP、显卡', property='placeholderText')
    layout.addWidget(field)
    results = QListWidget(dialog)
    results.setObjectName('featureSearchResults')
    layout.addWidget(results, 1)
    hint = QLabel(tr('按 Enter 打开第一项；只会打开对应位置，不会自动改设置。'))
    hint.setObjectName('muted')
    layout.addWidget(hint)

    def refresh():
        results.clear()
        for entry in search(items, field.text()):
            row = QListWidgetItem(f"{tr(entry.title)}　·　{tr(entry.where)}")
            row.setData(Qt.ItemDataRole.UserRole, entry.title)
            results.addItem(row)
        if results.count():
            results.setCurrentRow(0)

    def activate(row=None):
        row = row or results.currentItem()
        if row is None:
            return
        title = row.data(Qt.ItemDataRole.UserRole)
        entry = next((item for item in items if item.title == title), None)
        dialog.accept()
        if entry is not None:
            entry.run()

    field.textChanged.connect(lambda _text: refresh())
    field.returnPressed.connect(activate)
    results.itemActivated.connect(activate)
    refresh()
    dialog._entries = items  # for automated checks
    dialog.exec()
