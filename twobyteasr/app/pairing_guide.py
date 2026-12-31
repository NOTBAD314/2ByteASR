"""Reversible edits of existing recognition settings. No provider discovery."""
from copy import deepcopy
from dataclasses import dataclass
from difflib import SequenceMatcher
from unicodedata import category

from .pairing_probe import MODELS, SAMPLE
from .pairing_sets import CONFIG_KEYS, NAMES, ROLES

# All four workflows are local, including text processing. Never re-enable a paid service.
WORKFLOWS = {
    "fast": ("快速字幕", "中文单人。用同一种模型出字和时间，省去第二遍复核。", "paraformer", "paraformer", "off"),
    "quality": ("高品质", "中文多人。MOSS 分人，FireRed 给逐字时间，Qwen 独立复核。", "moss", "local", "local"),
    "local": ("完全本机", "中文。SenseVoice 转写，Paraformer 给时间。本机缺模型时请先准备文件。", "sensevoice", "paraformer", "off"),
    "stream": ("录播精华", "多人录播。保留说话人和逐字时间，另存剪映文稿方便挑片段。不会自动剪片。", "moss", "local", "off"),
}
LABELS = {
    "speaker_source": "说话人来源", "primary_asr_backend": "主力转写", "firered_asr_backend": "时间轴", "qwen_asr_backend": "文字复核",
    "enable_ai_polish": "AI 校对", "use_ai_grouping": "AI 断句", "grouping_ai_editor": "AI 断句编辑",
    "output": "字幕显示", "output_jianying_txt": "同目录输出剪映文稿", "recognition_pairing": "推荐搭配标记",
}
BOXES = {"enable_ai_polish": "ai_polish", "use_ai_grouping": "ai_grouping", "output_jianying_txt": "jianying_txt"}


@dataclass(frozen=True)
class Plan:
    key: str
    fields: tuple
    # The single-run search switch belongs to Home, not the saved settings.
    term_search: bool = False

    def lines(self, reverse=False):
        for _, field, before, after in self.fields:
            if before != after:
                if reverse:
                    before, after = after, before
                yield f"{LABELS[field]}　{display(field, before)} → {display(field, after)}"
        if self.term_search:
            yield "上网再查一遍（本次）　" + ("关 → 开" if reverse else "开 → 关")


def display(field, value):
    if isinstance(value, bool):
        return "开" if value else "关"
    for role in ROLES:
        if CONFIG_KEYS[role] == field:
            return "在线 API" if value == "api" else NAMES[role].get(value, value)
    if field == "output":
        return {"original": "原文", "bilingual": "双语", "translation": "只显示翻译"}.get(value, value)
    if field == "speaker_source":
        from ..recognition.speaker_strategy import LABELS
        return "跟随主力模型" if value == "native" else LABELS.get(value, value)
    if field == "recognition_pairing" and value:
        from ..recognition.recognition_plans import plan_options
        return next((plan.label for plan in plan_options() if plan.key == value), value)
    return value or "自定"


def preview(settings, key, *, term_search=False):
    _, _, primary, timeline, review = WORKFLOWS[key]
    switches = dict(enable_ai_polish=False, use_ai_grouping=False, grouping_ai_editor=False)
    if key == "stream":
        switches["output_jianying_txt"] = True
    target = {"models": dict(zip(CONFIG_KEYS.values(), (primary, timeline, review))),
              "switches": switches, "ui": {"recognition_pairing": "quality" if key == "quality" else ""}}
    # Translation and online term verification can use the text provider
    # independently of proofreading, including after a later reconnection.
    if key == "local":
        target["subtitle_language"] = {"output": "original"}
    from ..recognition.speaker_strategy import resolve
    target["models"]["speaker_source"] = resolve(target)
    fields = tuple((section, field, settings[section][field], value)
                   for section, changes in target.items() for field, value in changes.items())
    return Plan(key, fields, key == "local" and bool(term_search))


def commit(settings, plan):
    if preview(settings, plan.key, term_search=plan.term_search) != plan:
        raise ValueError("设置已变化，请重新预览。")
    updated = deepcopy(settings)
    for section, field, _, value in plan.fields:
        updated[section][field] = value
    return updated


def undo(settings, plan):
    updated = deepcopy(settings)
    for section, field, before, after in plan.fields:
        if before == after:
            continue
        if settings[section][field] != after:
            raise ValueError("这些设置后来改过，已保留你现在的选择。")
        updated[section][field] = before
    return updated


def persist(desk, plan, reverse=False):
    from ..storage.settings import save_runtime_settings
    from PySide6.QtCore import QSignalBlocker
    window = desk.window
    if window._run_in_progress or (window.worker is not None and window.worker.isRunning()):
        raise ValueError("任务结束后再换搭配。")
    if window.current_project_profile is not None:
        raise ValueError("请先退出当前项目预设，以免改动已保存的搭配。")
    if reverse and (not getattr(desk, "_workflow_history", []) or desk._workflow_history[-1] != plan):
        raise ValueError("撤销记录已经变化，请重新预览。")
    if getattr(window, "_asr_config_dirty", False):
        raise ValueError("请先保存或放弃尚未保存的模型选择。")
    search = getattr(window, "term_search", None)
    if not reverse and plan.key == "local" and bool(search and search.isChecked()) != plan.term_search:
        raise ValueError("联网核验设置已变化，请重新预览。")
    current = window.legacy.RUNTIME_SETTINGS
    updated = (undo if reverse else commit)(current, plan)
    if not reverse:
        from ..recognition.recognition_choices import run_disclosure
        disclosure = run_disclosure(updated)
        if disclosure["uploads"] or disclosure["paid"]:
            raise ValueError("当前选择仍需在线服务，未应用。")
    boxes = []
    for section, field, _, _ in plan.fields:
        if field in BOXES:
            box = getattr(window, BOXES[field], None)
            if box is not None:
                if box.isChecked() != current[section][field]:
                    raise ValueError("请先保存进阶选项中的更改。")
                boxes.append((box, field))
    saved, _, warnings = save_runtime_settings(updated)
    window.legacy.adopt_profile_runtime_settings(saved, warnings)
    desk._workflow_history = (getattr(desk, "_workflow_history", [])[:-1] if reverse
                              else [*getattr(desk, "_workflow_history", [])[-9:], plan])
    for box, field in boxes:
        with QSignalBlocker(box):
            box.setChecked(saved["switches"][field])
    if plan.term_search and search is not None:
        with QSignalBlocker(search):
            search.setChecked(reverse and search.isEnabled())
    desk._origin = saved["ui"]["recognition_pairing"]
    desk.show_saved()
    window._refresh_workshop_after_asr_change()
    window._refresh_ai_summary()
    if plan.key == "local" and getattr(window, "subtitle_output", None) is not None:
        window._subtitle_language_changed(save=False)


def comparison(rows):
    lines = ["合成语音只在本机处理 · 预计 API 费用 0 元 · 不含程序启动和库导入"]
    texts = []
    for row in rows:
        key = row["model"]
        if "error" in row or row.get("sample") != SAMPLE:
            reason = ("缺少本机文件，请到模型工坊检查" if row.get("error") == "FileNotFoundError"
                      else "试跑失败或样本不一致")
            lines.append(f"{MODELS[key]}　{reason}，没有切换到云端。")
            continue
        lines.extend([f"{MODELS[key]}　载入 {row['load']:.3f} 秒 · 识别 {row['seconds']:.3f} 秒",
                      row["text"], "术语出现　" + ("、".join(row["terms"]) or "无")])
        texts.append("".join(c for c in row["text"] if category(c)[0] not in "PZ"))
    if len(texts) == 2:
        a, b = texts
        changes = [f"{a[i:j] or '空'} / {b[k:l] or '空'}" for op, i, j, k, l
                   in SequenceMatcher(None, a, b).get_opcodes() if op != "equal"]
        lines.append("分歧（忽略标点与空格）　" + ("、".join(changes) or "文字相同"))
    else:
        lines.append("需要两个模型都完成才能比较分歧。")
    return "\n".join(lines)
