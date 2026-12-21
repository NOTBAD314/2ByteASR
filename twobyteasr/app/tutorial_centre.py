"""The demonstrations of 新手教学 by the question a newcomer asks: their words, icons and search.

2026-11-27 (user, draft B 「我想…」): chapters are questions, not homework - no numbers, counters or badges.
2026-12-21: the window with the cards is gone. 新手教学 is a page that starts from the film in the user's hands
(``film_page``); its field at the top lists and finds these.
"""
from __future__ import annotations

from ..i18n import tr
from . import tutorial_chapters

# The chapter as the newcomer would ask for it. Source text (zh), translated like any UI string.
QUESTIONS = {
    'first': '我想做出第一份字幕',
    'how': '字幕是怎么做出来的？',
    'timeline': '时间轴上的颜色、轨道看不懂',
    'fix': '字幕有错字、人名写错',
    'studio': '想一条条改字、调时间',
    'select': '想一次改好多条字幕',
    'ai': '想让 AI 帮我补字幕、修字幕',
    'editor': '想改得更快（快捷键）',
    'terms': '游戏名词老是被听错',
    'bunny': '找不到按钮，想问人',
    'render': '想导出带字幕的视频',
    'speakers': '说话人的名字、颜色要改',
    'style': '想让字幕更好看',
    'cut': '想剪掉不要的片段',
    'audio': '声音太小或太吵',
}
# Everyday words that should find a chapter (matched as typed, Simplified or Traditional).
KEYWORDS = {
    'first': '开始 生成 第一次 视频 影片 拖进 识别 開始 第一次 視頻 識別',
    'how': '原理 准 模型 準',
    'timeline': '时间轴 红线 红色 灰色 黄色 折叠 展开 往下滑 上下滑 轨道 颜色 时间線 時間軸 紅線 紅色 灰色 黃色 摺疊 折疊 展開 軌道 顏色 播放头 播放頭',
    'fix': '错字 人名 校对 改字 錯字 校對',
    'studio': '改字 时间 审核 剃刀 合并 時間 審核 合併 稽核',
    'select': '多选 全选 范围 套用 应用到 多選 全選 範圍 應用到',
    'ai': 'AI 补 修 重新识别 断句 翻译 优化 補 重新識別 斷句 翻譯 優化',
    'editor': '快捷键 快 快捷鍵',
    'terms': '术语 词库 名词 術語 詞庫 名詞',
    'bunny': '问 兔白 找不到 按钮 問 按鈕',
    'render': '导出 压制 画质 码率 編碼 匯出 導出 壓制 畫質 碼率',
    'speakers': '说话人 名字 颜色 合并 說話人 顏色 合併',
    'style': '样式 字体 颜色 好看 动效 位置 樣式 字體 顏色 動效',
    'cut': '剪 开头 结尾 删掉 切开 转场 剪辑 開頭 結尾 刪掉 切開 轉場 剪輯',
    'audio': '声音 音量 响度 太小 太吵 聲音 響度',
}
ICONS = {'first': 'fa5s.closed-captioning', 'how': 'fa5s.lightbulb', 'timeline': 'fa5s.stream',
         'fix': 'fa5s.spell-check', 'studio': 'fa5s.pen', 'select': 'fa5s.object-group', 'ai': 'fa5s.magic',
         'editor': 'fa5s.keyboard', 'terms': 'fa5s.book', 'bunny': 'fa5s.comment-dots', 'render': 'fa5s.film',
         'speakers': 'fa5s.user-friends', 'style': 'fa5s.palette', 'cut': 'fa5s.cut', 'audio': 'fa5s.volume-up'}


def question(chapter_id: str) -> str:
    chapter = tutorial_chapters.BY_ID.get(chapter_id)
    return QUESTIONS.get(chapter_id) or (chapter.title if chapter is not None else '')


def matches(chapter_id: str, typed: str) -> bool:
    """Search: the typed words against the question, title, points (as shown) and KEYWORDS."""
    words = [word.casefold() for word in str(typed or '').split() if word]
    if not words:
        return True
    chapter = tutorial_chapters.BY_ID.get(chapter_id)
    if chapter is None:
        return False
    shown = [question(chapter_id), chapter.title, *chapter.learn]
    haystack = ' '.join([*(str(tr(text)) for text in shown), *shown, KEYWORDS.get(chapter_id, '')]).casefold()
    return all(word in haystack for word in words)


__all__ = ['ICONS', 'KEYWORDS', 'QUESTIONS', 'matches', 'question']
