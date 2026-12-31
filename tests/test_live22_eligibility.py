from types import SimpleNamespace as Obj

import pytest

from twobyteasr.recognition.local_live import eligibility, admitted


@pytest.mark.parametrize("change,allowed,reason", [
    ({"seconds": 1499}, False, "25"),
    ({"seconds": 1500}, True, "就绪"),
    ({"seconds": 1501}, True, "就绪"),
    ({"seconds": 0}, False, "时长"),
    ({"language": "ja"}, False, "中文"),
    ({"language": "auto"}, False, "中文"),
    ({"primary": "moss"}, False, "Paraformer"),
    ({"timeline": "local"}, False, "时间轴"),
    ({"review": "api"}, False, "复核"),
    ({"purpose": "analysis"}, False, "分析"),
    ({"term_search": True}, False, "术语"),
    ({"recovery": True}, False, "恢复"),
    ({"ranged": True}, False, "范围"),
    ({"ranged": True, "recovery": True}, False, "恢复"),
    ({"separate_tracks": True}, False, "分轨"),
    ({"enabled": False}, False, "未勾选"),
    ({"output": "both"}, False, "原文"),
])
def test_panel_and_producer(change, allowed, reason):
    opts = dict(enabled=True, seconds=1500, language="zh", primary="paraformer",
                timeline="off", review="off")
    opts.update(change)
    decision, detail = eligibility(**opts)
    assert decision is allowed and reason in detail
    cfg = Obj(PRIMARY_ASR_BACKEND=opts["primary"], FIRERED_ASR_BACKEND=opts["timeline"],
              QWEN_ASR_BACKEND=opts["review"])
    snap = dict(live_edit=opts["enabled"], recognition_range_ms=[0, 100] if opts.get("ranged") else None,
                language_recovery_policy=opts.get("recovery"), subtitle_output=opts.get("output", "original"),
                audio_lanes=[1] if opts.get("separate_tracks") else [])
    ctx = Obj(recognition_snapshot=snap, recognition_purpose=opts.get("purpose", "final"),
              requested_language=opts["language"], enable_term_search=opts.get("term_search", False))
    assert admitted(ctx, cfg, opts["seconds"]) is decision
