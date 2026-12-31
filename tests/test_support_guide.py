from tests.test_support_dialog_lifecycle import environment, pump_until
from twobyteasr.diagnostics.support_dialog import open_support_dialog
from twobyteasr.diagnostics.support_guide import explain, scoped_traces


def test_scoped_evidence():
    common = dict(session_id="s", task_id="t", pid=9, role="asr")
    rows = [dict(common, event_name="resources", processes=[dict(pid=1, role="main", read_bytes=n)])
            for n in (20, 1048596)]
    rows += [dict(common, event_name="model.started", monotonic_ms=5),
             dict(common, event_name="model.loaded", monotonic_ms=1805),
             dict(event_name="input.paint", paint_ms=260),
             dict(event_name="video.export.export.route.fallback",
                  value=dict(route="raster_compositor", reason="input_media", direct_error="private"))]
    trace = dict(event="StudioPlaybackSource", kind="original", reason="exact_seek",
                 time="2026-12-29T10:00:00Z", project_id="p")
    recent = lambda: [trace, dict(trace, project_id="q"), dict(trace, time="2026-12-29T08:00:00Z")]
    marked = dict(project_id="p", marked_at="2026-12-29T10:01:00Z")
    traces = scoped_traces(dict(scope="recent"), marked, recent)
    assert traces == [trace] and not scoped_traces(dict(scope="previous"), marked, recent)
    advice = explain(rows, traces)
    print(advice)
    assert {a.title for a in advice} == {"读盘","代理","重绘","模型等待","导出退回"}
    assert "private" not in str(advice)
    for detail in ("1.00 MiB", "1.80 秒", "260.0", "源视频解码失败", "精确定位"):
        assert detail in str(advice)
    assert not explain([rows[2], dict(rows[3], task_id="other"), dict(paint_ms=float("nan"),event_name="input.paint")])
    assert not explain([], [dict(trace, kind="proxy")])


def test_preview_then_adopt(environment):
    app,owner,store = environment
    store.record("INPUT_PAINT",dict(paint_ms=355))
    store.record("video.export.export_route_fallback",dict(value=dict(route="raster_compositor",reason_characters=11)))
    for count in (1, 2200000):
        store.record("RESOURCES", dict(processes=[dict(pid=91, role="main", read_bytes=count)]))
    for event in ("MODEL_STARTED", "MODEL_LOADED"):
        store.record(event, dict(pid=92, role="asr", task_id="local1"))
    store.flush_pending()
    dialog=open_support_dialog(owner)
    try:
        pump_until(lambda:hasattr(dialog,"_data"))
        dialog.show_view("summary")
        dialog.description.setText("原说明")
        print(dialog._advice)
        assert {item.title for item in dialog._advice} == {"重绘", "读盘", "模型等待", "导出退回"}
        assert any("未保留具体原因" in item.evidence for item in dialog._advice)
        index=next(i for i,a in enumerate(dialog._advice) if a.title=="重绘")
        dialog.guide_choice.setCurrentIndex(index)
        assert "355" in dialog.guide_text.text()
        assert dialog.description.text()=="原说明"
        dialog.guide_note.click()
        dialog.guide_note.click()
        assert dialog.description.text().count("【重绘】")==1
        dialog.description.undo()
        assert dialog.description.text()=="原说明"
        dialog.description.setText("满"*999)
        dialog.guide_note.click()
        assert dialog.description.text()=="满"*999
        dialog.guide_filter.click()
        assert dialog.views.currentIndex()==1
        assert dialog.keyword.text()==f"#{dialog._advice[index].sequence}"
    finally:
        dialog.close()
