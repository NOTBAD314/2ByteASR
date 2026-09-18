"""AI 断句/句内节奏（2026-09-18 III）：必过样例 917/919 + 护栏 + 幂等 + 撤销。"""

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.sentence_refine import (
    build_replacement_cues,
    refine_cues_with_llm,
    validate_action,
)
from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


def _cue(cue_id, start_ms, end_ms, text):
    return StudioCue(id=cue_id, start_ms=start_ms, end_ms=end_ms, text=text)


# —— 校验器 —— (样例来自真实附件 2026-09-17 10-30-25)

def test_sample_917_split_passes_guard():
    action = validate_action(
        "这个直言不讳的说啊其实我想要的是",
        {"action": "split", "split_after_chars": [8]},
    )
    assert action is not None and action.action == "split"


def test_sample_919_space_passes_guard():
    action = validate_action(
        "啊我很喜欢这个角色",
        {"action": "space", "space_after_chars": [0]},
    )
    assert action is not None and action.action == "space"


def test_split_segments_conserve_characters_and_are_monotonic():
    cue = _cue("c917", 3408783, 3412383, "这个直言不讳的说啊其实我想要的是")
    action = validate_action(cue.text, {"action": "split", "split_after_chars": [8]})
    parts = build_replacement_cues(cue, action)
    assert len(parts) == 2
    assert "".join(p.text for p in parts) == cue.text  # 字符守恒
    assert parts[0].text == "这个直言不讳的说啊"
    assert parts[1].text == "其实我想要的是"
    assert parts[0].end_ms <= parts[1].start_ms  # 时间单调
    assert parts[0].start_ms == cue.start_ms and parts[1].end_ms == cue.end_ms
    assert parts[0].speaker_id == cue.speaker_id and parts[0].style_id == cue.style_id
    assert action.estimated_timing is True  # 无词级证据 → 估算标记


def test_space_uses_u0020_and_keeps_single_cue():
    cue = _cue("c919", 3416483, 3418233, "啊我很喜欢这个角色")
    action = validate_action(cue.text, {"action": "space", "space_after_chars": [0]})
    parts = build_replacement_cues(cue, action)
    assert len(parts) == 1
    assert parts[0].text == "啊 我很喜欢这个角色"
    assert parts[0].text.count(" ") == 1
    assert parts[0].id == cue.id
    assert parts[0].text.replace(" ", "") == cue.text


@pytest.mark.parametrize("text,raw", [
    # 反例保护：固定搭配不得因单字被拆/插空格
    ("好像还不错", {"action": "space", "space_after_chars": [1]}),   # “好”后插空格
    ("这个好厉害", {"action": "split", "split_after_chars": [2]}),   # “好”后切
    ("对这个角色很满意", {"action": "space", "space_after_chars": [1]}),  # “对”后
    ("队伍搭配", {"action": "split", "split_after_chars": [2]}),     # “伍”后切出2字段
    ("我喜欢这个角色啊", {"action": "split", "split_after_chars": [7]}),  # “啊”成1字段
])
def test_counterexamples_rejected(text, raw):
    assert validate_action(text, raw) is None


def test_out_of_range_and_short_segments_rejected():
    assert validate_action("十二三四五六七八", {"action": "split", "split_after_chars": [99]}) is None
    assert validate_action("一二三四五六", {"action": "split", "split_after_chars": [1]}) is None


def test_genuine_standalone_interjection_allowed():
    assert validate_action("嗯今天天气不错", {"action": "split", "split_after_chars": [0]}) is not None  # 真实独立"嗯"可成句
    assert validate_action("嗯今天天气不错", {"action": "space", "space_after_chars": [0]}) is not None


# —— LLM 全链（fake provider）———

class _FakeProvider:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append(messages)
        return self._responses.pop(0)


def _patch_provider(monkeypatch, responses):
    holder = {"provider": _FakeProvider(responses)}

    def fake_for_stage(settings, stage, sender=None):
        return holder["provider"]

    import twobyteasr.sentence_refine as module
    import twobyteasr.ai_providers as providers
    monkeypatch.setattr(providers, "provider_for_stage", fake_for_stage)
    # refine 模块从 ai_providers 延迟 import，patch 源模块即可
    return holder


def test_refine_end_to_end_applies_split_and_space(qapp, tmp_path, monkeypatch):
    cues = [
        _cue("c916", 3405783, 3408783, "嗯那既然出了阿比我就"),
        _cue("c917", 3408783, 3412383, "这个直言不讳的说啊其实我想要的是"),
        _cue("c919", 3416483, 3418233, "啊我很喜欢这个角色"),
    ]
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "m.flv")), cues=list(cues))
    response = json.dumps({"results": [
        {"cue_id": "c917", "action": "split", "split_after_chars": [8]},
        {"cue_id": "c919", "action": "space", "space_after_chars": [0]},
        {"cue_id": "c916", "action": "split", "split_after_chars": [1], "reason": "护栏应拒绝（1字段）"},
    ]}, ensure_ascii=False)
    _patch_provider(monkeypatch, [response])
    outcome = refine_cues_with_llm(cues, project=project, runtime_settings={"models": {"polish": {}}})
    assert outcome.llm_status == "completed"
    actions = {a.cue_id: a for a in outcome.actions}
    assert set(actions) == {"c917", "c919"}  # c916 被 1 字段护栏拒绝
    # 端到端替换
    used = {c.id for c in project.cues}
    for cue in cues:
        action = actions.get(cue.id)
        if action is None:
            continue
        replacement = build_replacement_cues(cue, action, project=project, used_ids=used)
        index = project.cues.index(cue)
        project.cues[index:index + 1] = replacement
    texts = [cue.text for cue in project.cues]
    assert "这个直言不讳的说啊" in texts and "其实我想要的是" in texts
    assert "啊 我很喜欢这个角色" in texts
    assert "嗯那既然出了阿比我就" in texts  # 原文保留
    # 保存重开：空格守恒
    path = tmp_path / "refined.2byteproj"
    save_project(project, path)
    reloaded = __import__("twobyteasr.studio_project", fromlist=["load_project"]).load_project(path)
    reloaded_texts = [cue.text for cue in reloaded.cues]
    assert "啊 我很喜欢这个角色" in reloaded_texts


def test_srt_export_keeps_intra_sentence_space(qapp, tmp_path):
    from twobyteasr.studio_subtitle_export import compile_srt

    cues = [
        _cue("c919", 3416483, 3418233, "啊 我很喜欢这个角色"),
        _cue("c917", 3408783, 3411000, "这个直言不讳的说啊"),
        _cue("c917r1", 3411000, 3412383, "其实我想要的是"),
    ]
    exported = compile_srt(cues)
    assert "啊 我很喜欢这个角色" in exported
    assert "这个直言不讳的说啊" in exported
    assert "其实我想要的是" in exported


def test_page_apply_undo_and_idempotency(qapp, tmp_path, monkeypatch):
    from twobyteasr.studio_ui import SubtitleStudioPage

    cues = [
        _cue("c917", 3408783, 3412383, "这个直言不讳的说啊其实我想要的是"),
        _cue("c919", 3416483, 3418233, "啊我很喜欢这个角色"),
    ]
    path = tmp_path / "refine-page.2byteproj"
    save_project(SubtitleProject(media=StudioMedia(path=str(tmp_path / "m.flv")), cues=list(cues)), path)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *a, **k: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *a, **k: None)
    page.open_project(path)
    try:
        response = json.dumps({"results": [
            {"cue_id": "c917", "action": "split", "split_after_chars": [8]},
            {"cue_id": "c919", "action": "space", "space_after_chars": [0]},
        ]}, ensure_ascii=False)
        _patch_provider(monkeypatch, [response])

        from twobyteasr.studio_sentence_refine_ui import refine_cues_with_llm as _unused  # noqa: F401
        from twobyteasr import sentence_refine as engine
        # 直接走页面应用路径（绕过 QThread，结果等价）
        outcome = engine.refine_cues_with_llm(
            list(page.project.cues), project=page.project,
            runtime_settings={"models": {"polish": {}}})
        assert len(outcome.actions) == 2
        page._apply_sentence_refine(outcome, list(page.project.cues))

        texts = [cue.text for cue in page.project.cues]
        assert "这个直言不讳的说啊" in texts and "其实我想要的是" in texts
        assert "啊 我很喜欢这个角色" in texts
        assert page.undo_stack.canUndo()

        # 幂等：已处理 cue 被跳过
        scoped = page._collect_refine_scope(whole_project=True)
        assert scoped == [], [c.id for c in scoped]

        # 撤销宏：一步恢复全部
        page.undo_stack.undo()
        restored = [cue.text for cue in page.project.cues]
        assert restored == ["这个直言不讳的说啊其实我想要的是", "啊我很喜欢这个角色"]
    finally:
        page.close_page()
