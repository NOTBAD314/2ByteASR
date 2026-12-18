"""Strict theme authoring, repair and shared production round trip."""
import json
import os
from pathlib import Path

import pytest

from twobyteasr.caption_design.theme_generation import generate_theme
from twobyteasr.timeline.agent_handoff import HandoffError, preflight_theme
from .test_agent_handoff import mcp, THEME, MOVED

VALID = dict(THEME, concept="蓝色", appearance=dict(fontSize=59, color="#FFFFFF",
                                                 strokeColor="#000000", strokeWidth=3))


class Model:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def complete(self, messages, **kwargs):
        assert kwargs["stage"] == "caption_theme" and not kwargs["json_schema"]["additionalProperties"]
        self.calls.append(messages)
        raw = next(self.answers)
        return raw if isinstance(raw, str) else json.dumps(raw)


def test_two_precise_repairs():
    model = Model('{"name":', dict(VALID, cueCss=MOVED["cueCss"]), VALID)
    result = generate_theme(model, "蓝色")
    assert result["repairs"] == 2 and not result["applied"]
    assert "JSON" in model.calls[1][-1]["content"]
    assert ".wt-cue" in model.calls[2][-1]["content"]
    revised = generate_theme(Model(dict(VALID, name="深蓝")), "改名", result["theme"])
    assert revised["theme"]["name"] == "深蓝"


@pytest.mark.parametrize("key,value", [("appearance", {"fontSize": 300}), ("bogus", 2),
                                       ("palette", {"primary": "red", "text": "#FFFFFF"})])
def test_bad_output_never_applies(key, value):
    bad = {**VALID, key: value}
    with pytest.raises(HandoffError, match=key):
        preflight_theme(bad)
    model = Model(bad, bad, bad)
    with pytest.raises(HandoffError, match=key):
        generate_theme(model, "改色")
    assert len(model.calls) == 3


def test_production_round_trip(mcp, monkeypatch):
    from PySide6.QtTest import QTest
    from twobyteasr.local_mcp import production_text
    from twobyteasr.local_mcp.mcp_bridge import BridgeError
    from twobyteasr.providers import ai_providers
    from .test_w2e_object_mask_and_tracking import await_gui

    page, bridge, call = mcp
    monkeypatch.setattr(production_text, "_settings", lambda _: {})
    monkeypatch.setattr(ai_providers, "provider_for_stage", lambda *_: Model("truncated", VALID))
    job = call("generate_caption_theme", prompt="蓝色")
    def state():
        return bridge._production_call("get_job", {"job_id": job["job_id"]})
    await_gui(lambda: state()["status"] != "running", state, seconds=8)
    assert state()["status"] == "completed", state()
    result = state()["result"]
    assert result["repairs"] == 1 and page.undo_stack.index() == 0
    with pytest.raises(BridgeError):
        call("set_caption_style", theme=MOVED)
    with pytest.raises(BridgeError):
        call("export_caption_theme", name="蓝色", theme=result["theme"])
    bridge.settings["allow_export"] = True
    from twobyteasr.local_mcp.production_media import _output
    _, movie = _output(bridge.settings, page, "蓝色", "project_folder")
    movie.parent.mkdir(exist_ok=True)
    movie.touch()
    with pytest.raises(BridgeError, match="wt-cue"):
        bridge._production._handoff_start(None, None, MOVED, "default")
    path = Path(call("export_caption_theme", name="蓝色", theme=result["theme"])["path"])
    assert path.suffix == ".json"
    with pytest.raises(BridgeError):
        call("export_caption_theme", name="蓝色", theme=result["theme"])
    theme = call("import_caption_theme", path=str(path))["theme"]
    assert result["theme"] == theme == json.loads(path.read_text(encoding="utf8"))
    applied = call("set_caption_style", theme=theme)
    assert "安全区" in applied["preview_hint"] and applied["appearance"]["fontSize"] == 59
    assert call("import_caption_theme")["theme"] == theme
    assert page.undo_stack.index() == 1
    if output := os.environ.get("CAPTION_THEME_SCREEN"):
        assert QTest.qWaitForWindowExposed(page, 3000)
        QTest.qWait(500)
        assert page.grab().scaledToWidth(900).save(output)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtGui import QColor
        from twobyteasr.caption_design.web_theme import theme_archive_html
        view = QWebEngineView()
        view.resize(800, 450)
        view.page().setBackgroundColor(QColor("#182B47"))
        view.show()
        loaded = []
        view.loadFinished.connect(loaded.append)
        view.setHtml(theme_archive_html(theme, sample_text="主题回读 · 时间轴预览", auto_replay=False))
        await_gui(lambda: loaded, lambda: loaded, seconds=8)
        assert loaded[0]
        view.page().runJavaScript("window.__2byteSeek(800,800)")
        QTest.qWait(750)
        assert view.grab().save(str(Path(output).with_name("frame.png")))
        view.close()
        view.deleteLater()
    page.undo_stack.undo()
    assert page.undo_stack.index() == 0 and "default" not in page.project.style_recipes


def test_real_provider_schema_with_injected_transport():
    from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
    requests = []

    def send(messages, **options):
        requests.append(options)
        return json.dumps(VALID)

    provider = OpenAICompatibleProvider(dict(provider="deepseek", model="deepseek-v4-pro",
        url="https://api.deepseek.com/chat/completions", api_key="fixture"), sender=send)
    assert generate_theme(provider, "蓝色")["repairs"] == 0
    assert len(requests) == 1
    request = requests[0]
    assert request["url"].endswith("/beta/chat/completions")
    assert request["extra_body"]["tools"][0]["function"]["strict"]
