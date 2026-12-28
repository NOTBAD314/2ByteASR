"""半個字元（表情符號斷成一半後剩下的 ``\\ud83d``）：外面來的文字先清掉它；工程裡已經有的，也照樣存得了檔。

JSON 寫得出半個字元，UTF-8 寫不出。一則 AI 回覆帶了它，之後工程每一種存檔都會失敗（2026-12-26）。
"""
import base64
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_native_asr_backends import FILETRANS, FLASH, MODEL as SPARK, Response, Storage, URL as SPARK_URL, sentence, spark_packet
from twobyteasr.storage import half_characters
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, load_project_to_edit, project_content_fingerprint,
    save_autosave_revision, save_project, save_project_revision,
)
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.subtitle_rules import subtitle_translation as translation

HALF, OTHER_HALF, EMOJI = "\ud83d", "\ude00", "\U0001f600"
KEPT = f"好耶{EMOJI}👩‍👩‍👧𠮷\\ud83d"          # 完整的表情符號與「反斜線加五個字」都不是半個字元
WAYS = ["direct", "formal", "compact", "recovery"]


def halves(value):
    """``value`` 裡任何一處（含鍵）有沒有半個字元。"""
    return any("\ud800" <= char <= "\udfff" for char in json.dumps(value, ensure_ascii=False))


def project(*texts, **extra):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000),
                        cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, text, original_text=text)
                              for n, text in enumerate(texts)], **extra)
    p.generation_metadata["language"] = {"code": "ja"}
    p.validate()
    return p


def write(name, p, path):
    if name == "direct":
        return save_project(p, path)
    state_for(p)
    revision = StudioRevisionStore(p).refresh_persistence(1, deep=True)
    if name == "recovery":
        return save_autosave_revision(revision, path)[0]
    return save_project_revision(revision, path, compact=name == "compact")[0]


def content(p):
    payload = p.to_dict()
    payload.pop("updated_at")
    return payload


# ---------------------------------------------------------------- 工程裡已經有半個字元

@pytest.mark.parametrize("accelerated", [False, True], ids=["plain", "accelerated"])
@pytest.mark.parametrize("name", WAYS)
def test_a_project_that_already_holds_one_is_saved_and_reads_back_the_same(tmp_path, monkeypatch, name, accelerated):
    if accelerated:
        pytest.importorskip("orjson")
    else:
        monkeypatch.setitem(sys.modules, "orjson", None)
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    p = project(f"字幕{HALF}", f"{OTHER_HALF}開頭", KEPT)
    p.cues[0].original_text = f"原文{HALF}"
    translation.set_manual(p, "c1", "译文")
    p.generation_metadata["translation_records"]["records"]["c1"]["text"] = f"译文{HALF}"
    p.generation_metadata["translations"]["c1"] = f"译文{HALF}"
    p.generation_metadata["notes"] = {f"鍵{HALF}": [f"值{HALF}", {"深": f"{HALF}層"}]}
    # 夠大的辨識證據另存成附件檔，走的是另一條寫檔的路。
    p.generation_metadata["speech_coverage"] = {"rows": [{"text": f"證據{HALF}{n}"} for n in range(6000)]}
    p.asr_evidence = {"e0": {"text": f"辨識{HALF}", "words": [{"word": HALF}]}}
    before, path = content(p), tmp_path / "工程.2byteproj"
    opened = load_project(write(name, p, path))
    assert content(p) == before, "存檔不能改動正在編輯的工程"
    assert content(opened) == before
    assert project_content_fingerprint(opened) == project_content_fingerprint(p)
    # 打開之後再改、再存，也一樣。
    opened.cues[2].text = f"再改{HALF}"
    again = load_project(write(name, opened, tmp_path / "again.2byteproj"))
    assert content(again) == content(opened)


@pytest.mark.parametrize("name", WAYS)
def test_two_halves_that_make_one_emoji_are_written_as_that_emoji(tmp_path, monkeypatch, name):
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    p = project("一", "二")
    p.cues[0].text = "好" + HALF + OTHER_HALF
    opened = load_project(write(name, p, tmp_path / "工程.2byteproj"))
    assert opened.cues[0].text == "好" + EMOJI
    assert project_content_fingerprint(opened) == project_content_fingerprint(p), "內容沒變，指紋就不能變"


def test_the_save_button_works_with_half_an_emoji_in_a_caption(tmp_path):
    from PySide6.QtGui import QUndoCommand
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from tests.test_studio_manual_save import _Page, drain
    p = project("字幕", "第二句")
    page = _Page(p, save_project(p, tmp_path / "工程.2byteproj"))
    try:
        for text in (f"改過{HALF}", f"再改{HALF}一次"):
            p.cues[0].text = text
            page.undo_stack.push(QUndoCommand("edited"))
            page.save()
            drain(page)
            assert page.errors == [] and page.undo_stack.isClean()
            assert load_project(page.session.project_path).cues[0].text == text
    finally:
        page.deleteLater()
        app.processEvents()


# ---------------------------------------------------------------- AI 回覆

class Service:
    """本機的假 AI 服務：每一句的譯文是 ``answer``，用 JSON 逃逸寫法回覆，和真的服務一樣。"""

    def __init__(self, answer, streamed):
        self.bodies = bodies = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                bodies.append(body)
                asked = body["messages"][-1]["content"]
                ids = json.loads(asked)["output_ids"] if asked.startswith("{") else []
                # 半個字元在最外層的 JSON 裡直接出現，或還躲在回覆文字自己的 JSON 裡。
                text = json.dumps({"items": [{"id": key, "translation": answer} for key in ids]}, ensure_ascii=streamed != "escaped")
                if streamed == "escaped":
                    raw, kind = json.dumps({"id": "x", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                        "role": "assistant", "content": text}}]}).encode(), "application/json"
                else:
                    pieces = [text] if len(text) < 2 else list(text)          # 一個 UTF-16 單位一段，表情符號會被切開
                    rows = [{"id": "x", "choices": [{"index": 0, "delta": {"content": unit}, "finish_reason": None}]}
                            for piece in pieces for unit in units(piece)]
                    rows.append({"id": "x", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                    raw = "".join(f"data: {json.dumps(row)}\n\n" for row in rows).encode() + b"data: [DONE]\n\n"
                    kind = "text/event-stream"
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def client(self):
        from twobyteasr.providers import llm_config
        from twobyteasr.providers.provider_service import ProviderService
        base = f"http://127.0.0.1:{self.http.server_port}/v1"
        service = dict(provider="custom", base_url=base, model="m", protocol="openai_compatible_chat", transport="openai_compatible")
        return ProviderService(workers=2).client_for_stage({"switches": {}, "models": {
            **{f"polish_{key}": value for key, value in service.items()},
            llm_config.ACTIVE_SERVICE_KEY: "custom", llm_config.PROFILES_KEY: {"custom": service}}}, "polish")


def units(text):
    raw = text.encode("utf-16-le", "surrogatepass")
    return [raw[at:at + 2].decode("utf-16-le", "surrogatepass") for at in range(0, len(raw), 2)]


@pytest.mark.parametrize("streamed", ["escaped", "split"])
def test_a_reply_through_the_real_service_layer_holds_none(tmp_path, monkeypatch, streamed):
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    service = Service(f"译文{EMOJI}真好{HALF}", streamed)
    try:
        p = project("やった", f"行く{HALF}ぞ")          # 原文已經有半個字元的工程，也要翻得了
        result = translation.translate(p, None, service.client(), target="zh-Hans", retry_wait=lambda _seconds: True)
        assert service.bodies and not result.failed and not result.fatal_error
        assert result.translations["c0"].text == result.translations["c1"].text == f"译文{EMOJI}真好"
        translation.apply_translation_result(p, result)
        assert p.generation_metadata["translations"] == {"c0": f"译文{EMOJI}真好", "c1": f"译文{EMOJI}真好"}
        assert set(translation.statuses(p).values()) == {translation.DONE}
    finally:
        service.http.shutdown()
        service.http.server_close()


def test_a_claude_reply_split_inside_an_emoji_is_joined_again():
    from twobyteasr.providers.anthropic_messages import messages_body, messages_final
    rows = [{"type": "message_start", "message": {"id": "m", "model": "x"}},
            *({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}
              for text in ("好" + HALF, OTHER_HALF + "完" + HALF)),
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}, {"type": "message_stop"}]
    raw = "".join(f"event: {row['type']}\ndata: {json.dumps(row)}\n\n" for row in rows).encode()
    assert messages_body([raw], {}) == f"好{EMOJI}完"
    whole = {"type": "message", "id": "m", "content": [{"type": "text", "text": "好" + HALF}], "stop_reason": "end_turn"}
    assert messages_final(whole, {}) == "好"


def test_a_responses_reply_split_inside_an_emoji_is_the_same_text_as_its_final():
    from twobyteasr.providers.provider_stream import responses_body
    final = {"id": "r", "status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": f"好{EMOJI}完{HALF}"}]}]}
    rows = [{"type": "response.output_text.delta", "delta": text} for text in ("好" + HALF, OTHER_HALF + "完" + HALF)]
    rows.append({"type": "response.completed", "response": final})
    raw = "".join(f"data: {json.dumps(row)}\n\n" for row in rows).encode()
    assert responses_body([raw], {}) == f"好{EMOJI}完"


def test_what_the_assistant_wants_to_write_into_a_caption_holds_none():
    from twobyteasr.providers.provider_stream import chat_body
    arguments, reply = json.dumps({"text": f"好{EMOJI}完{HALF}"}), {}
    pieces = [arguments[:20], arguments[20:], None]
    rows = [{"id": "x", "choices": [{"index": 0, "finish_reason": None if piece else "tool_calls", "delta": {"tool_calls": [
        {"index": 0, "id": "t", "type": "function", "function": {"name": "edit", "arguments": piece}}]} if piece else {}}]} for piece in pieces]
    raw = "".join(f"data: {json.dumps(row)}\n\n" for row in rows).encode() + b"data: [DONE]\n\n"
    assert chat_body([raw], {}, native_reply=reply) == "[tool_calls]"
    assert json.loads(reply["tool_calls"][0]["function"]["arguments"]) == {"text": f"好{EMOJI}完"}


@pytest.mark.parametrize("reply", [
    '{"text": "\\ud83d好"}', '```json\n{"text": "好\\uDE00"}\n```', '[{"\\ud83d好": 1}]', ' "好\\ud83d\\n"'])
def test_a_reply_that_is_json_holds_none_after_it_is_parsed(reply):
    clean = half_characters.whole_reply(reply)
    parsed = json.loads(clean.removeprefix("```json").removesuffix("```"))
    assert "好" in json.dumps(parsed, ensure_ascii=False) and not halves(parsed)


@pytest.mark.parametrize("reply", [
    "const half = /[\\ud800-\\udfff]/g;", "```js\nx = '\\ud83d'\n```", KEPT, "", None, {"items": [KEPT, 1, None, 2.5, True]},
    json.dumps({"source": "/[\\ud800-\\udfff]/", "text": KEPT}), json.dumps({"text": KEPT}, ensure_ascii=False)])
def test_code_and_whole_characters_in_a_reply_stay_as_they_are(reply):
    assert half_characters.whole_reply(reply) is reply or half_characters.whole_reply(reply) == reply


# ---------------------------------------------------------------- 雲端辨識

def filetrans_rows(folder, text):
    from twobyteasr.providers.cloud_asr_jobs import filetrans
    answer = {"transcripts": [{"sentences": [dict(begin_time=0, end_time=1000, text=text, words=[
        dict(text=text, begin_time=0, end_time=900)])]}]}

    class Client:
        def post(self, *_args, **_kwargs):
            return Response({"output": {"task_id": "x"}})

        def get(self, url, **_kwargs):
            if "/tasks/" not in url:
                return Response(answer)
            return Response({"output": {"task_status": "SUCCEEDED", "results": [{"subtask_status": "SUCCEEDED",
                "transcription_url": "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/r"}]}})
    endpoint = dict(model=FILETRANS, protocol="dashscope_filetrans", provider="qwen31_filetrans", api_key="k",
                    url="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription")
    return filetrans(np.zeros(32000), endpoint, folder, Storage(), client=Client(), sleep=lambda _seconds: None)


def mosi_rows(folder, text):
    from tests.test_mosi_segment_timing import Mosi, run
    return run(folder, Mosi([{"speaker": "S01", "text": text, "start": .1, "end": .9}]))[0]


def qwen_flash_rows(folder, text, streamed=True):
    from twobyteasr.providers.qwen31_asr import flash
    packet = {"output": {"sentence": sentence(text)}}

    class Reply:
        status_code = 200
        headers = {"Content-Type": "text/event-stream" if streamed else "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *_error):
            pass

        def iter_content(self, _size):
            return [f"data: {json.dumps(packet)}\n\n".encode()]

        def json(self):
            return packet
    client = SimpleNamespace(post=lambda *_args, **_kwargs: Reply())
    return flash(np.zeros(32000, np.float32), dict(model=FLASH, api_key="k", url="https://x.example", audit_root=str(folder)),
                      requests_module=client)


def spark_rows(folder, text):
    from twobyteasr.providers.spark_asr import transcribe
    sent = []

    class Socket:
        def send(self, body):
            sent.append(json.loads(body))

        def recv(self, **_kwargs):
            while not sent or sent[-1]["header"]["status"] != 2:
                threading.Event().wait(.001)
            return json.dumps(spark_packet(1, text, status=2))

        def close(self):
            pass
    return transcribe(np.zeros(160), dict(url=SPARK_URL, model=SPARK, app_id="a", api_key="k", api_secret="s", audit_root=str(folder)),
                      connection_factory=lambda *_args, **_kwargs: Socket())


def openai_rows(folder, text):
    from twobyteasr.recognition import asr
    reply = SimpleNamespace(status_code=200, reason="ok", json=lambda: {
        "text": text, "segments": [{"text": text, "start": 0., "end": 1.}], "words": [{"word": text, "start": 0., "end": 1.}]})
    endpoint = dict(protocol="openrouter_verbose_json", provider="openrouter_word", model="google/chirp-3", api_key="k",
                    url="https://openrouter.ai/api/v1/audio/transcriptions", audit_root=str(folder))
    return asr.call_qwen_asr_api(np.zeros(16000, np.float32), "", endpoint=endpoint, requests_module=SimpleNamespace(post=lambda *_a, **_k: reply))


def downloaded_rows(_folder, text):
    from twobyteasr.recognition import asr
    return asr._filetrans_download(SimpleNamespace(get=lambda *_args, **_kwargs: Response({"transcripts": [{"text": text}]})), "https://x.example")


@pytest.mark.parametrize("recognize", [
    filetrans_rows, mosi_rows, qwen_flash_rows, lambda folder, text: qwen_flash_rows(folder, text, False), spark_rows, openai_rows,
    downloaded_rows], ids=["filetrans", "mosi", "qwen-stream", "qwen-whole", "spark", "openai", "downloaded"])
def test_a_cloud_recognition_reply_holds_none(tmp_path, monkeypatch, recognize):
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setattr("twobyteasr.glossary.glossary_skill.is_safe_web_url", lambda _url: (True, ""))          # 不查 DNS
    rows = recognize(tmp_path / "job", f"你好{HALF}{EMOJI}")
    text = json.dumps(rows, ensure_ascii=False)
    assert f"你好{EMOJI}" in text and not halves(rows)


# ---------------------------------------------------------------- 匯入字幕

def test_an_imported_subtitle_json_holds_none(tmp_path):
    from twobyteasr.projects.subtitle_import import read_subtitles
    p = project("字幕", KEPT)
    translation.set_manual(p, "c0", "译文")
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    result = export_subtitle_artifacts(p, tmp_path / "out", "字幕", SubtitleExportOptions(frozenset({"json"})))
    path, = [item for item in (tmp_path / "out").rglob("*.json")]
    path.write_text(path.read_text("utf-8").replace("字幕", "字幕\\ud83d").replace("译文", "\\ude00译文"), "utf-8")
    assert result and "\\ud83d" in path.read_text("utf-8")
    parsed = read_subtitles(path)
    assert [row.text for row in parsed.rows] == ["字幕", KEPT]
    assert not halves([vars(row) for row in parsed.rows])


def test_captions_downloaded_with_a_video_hold_none():
    from twobyteasr.media.link_subtitles import parse_subtitles
    parsed = parse_subtitles(json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 900, "segs": [{"utf8": f"你好{EMOJI}{HALF}"}]}]}).encode())
    assert [caption.text for caption in parsed.captions] == [f"你好{EMOJI}"]


# ---------------------------------------------------------------- 共用的小工具

def test_text_without_one_is_returned_untouched_and_not_copied():
    value = {"a": [KEPT, {"b": 1.5, "c": None}], "d": (HALF,)}
    assert half_characters.whole(value) is value          # 只看 JSON 會有的形狀
    assert half_characters.whole(KEPT) is KEPT


@pytest.mark.parametrize("raw", [
    '{"\\ud83d鍵": ["值\\uDE00", "\\ud83d\\ude00"]}', b'\xef\xbb\xbf{"\\uD83D\xe9\x8d\xb5": ["\xe5\x80\xbc", "\\ud83d\\ude00"]}',
    f'{{"鍵": ["值{HALF}", "{EMOJI}"]}}'], ids=["escaped", "bytes", "raw"])
def test_json_from_outside_is_read_without_one(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig").encode()
    assert half_characters.loads(raw) == {"鍵": ["值", EMOJI]}


def test_a_large_document_without_one_reads_as_json_does():
    raw = base64.b64encode(b"x" * 90).decode()
    assert half_characters.loads(json.dumps({"a": raw, "b": KEPT}), parse_float=str) == {"a": raw, "b": KEPT}


# ---------------------------------------------------------------- 匯出：工程裡已經有半個字元

SPOTS = ["caption", "translation", "speaker"]


def film(spot, path="a.mp4"):
    """每一處都有完整的表情符號，``spot`` 那一處另外有半個。"""
    def text(name, value):
        return value.replace("|", HALF if name == spot else "")
    p = SubtitleProject(StudioMedia(str(path), duration_ms=3000, width=320, height=180), cues=[
        StudioCue("c0", 0, 900, text("caption", f"好|耶{EMOJI}")), StudioCue("c1", 1000, 1900, "第二句", "S01")])
    p.generation_metadata["language"] = {"code": "ja"}
    p.speakers = [StudioSpeaker("S00", text("speaker", "阿|一")), StudioSpeaker("S01", "阿二")]
    p.validate()
    translation.set_manual(p, "c0", f"yes{EMOJI}")
    translation.set_manual(p, "c1", "two")
    if spot == "translation":
        p.generation_metadata["translation_records"]["records"]["c0"]["text"] = f"y{HALF}es{EMOJI}"
        p.generation_metadata["translations"]["c0"] = f"y{HALF}es{EMOJI}"
    if spot == "names":
        p.media.display_name = p.media_pool[0].display_name = f"片{HALF}"
        p.video_tracks[0].name, p.studio_state["project_name"] = f"軌{HALF}", f"工程{HALF}"
    return p


def written(folder):
    """資料夾裡每個檔案的（檔名, 文字）；文字裡提到的資料夾本身（剪映草稿會寫）換成「夾」。"""
    return {str(path.relative_to(folder)): path.read_text("utf-8-sig").replace(json.dumps(str(folder), ensure_ascii=False)[1:-1], "夾").replace(str(folder), "夾") for path in sorted(folder.rglob("*")) if path.is_file()}


def without_ids(files):
    """去掉每次匯出都不同的編號、時間與雜湊。"""
    return {name: re.sub(r"[0-9a-fA-F]{8}-?[0-9a-fA-F-]{8,}|\d{4}-\d\d-\d\dT[\d:.+Z]+|\b\d{10,}\b", "#", text) for name, text in files.items()}


@pytest.mark.parametrize("spot", SPOTS)
@pytest.mark.parametrize("name", ["srt", "ass", "vtt", "txt", "json", "bcc", "fcpxml", "jianying"])
def test_every_subtitle_format_leaves_the_half_out_and_keeps_the_rest(tmp_path, name, spot):
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts

    def export(p, folder):
        for layers in ((), ("original", "translation", "bilingual")):
            options = SubtitleExportOptions(frozenset({name}), speaker_mode="both", label_combined_txt=True, language_layers=layers)
            export_subtitle_artifacts(p, folder / str(len(layers)), f"片{HALF if p is broken else ''}", options)
        return without_ids(written(folder))

    broken, clean = film(spot), film("none")
    broken.project_id = clean.project_id
    before = content(broken)
    files = export(broken, tmp_path / "broken")
    assert files == export(clean, tmp_path / "clean"), "除了半個字元，其他都和沒有它的工程一樣"
    assert content(broken) == before, "匯出不能改動正在編輯的工程"
    assert any(EMOJI in text or "\\ud83d\\ude00" in text.lower() for text in files.values())


@pytest.mark.parametrize("spot", SPOTS)
def test_the_language_files_and_the_preview_leave_the_half_out(tmp_path, spot):
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_language_layers
    from twobyteasr.exports.subtitle_file_preview import PreviewFile, file_text
    p = film(spot)
    result = export_language_layers(p, tmp_path, "片", ("original", "translation", "bilingual", "json"), speaker_mode="both")
    files = written(tmp_path)
    assert result.artifacts and not halves(files)
    assert f"好耶{EMOJI}" in files["片.ja.srt"] and f"yes{EMOJI}" in files["片.bilingual.srt"]
    assert f"好耶{EMOJI}" in file_text(p, PreviewFile("srt"), SubtitleExportOptions())


def test_the_export_process_of_the_export_window_writes_it_too(tmp_path):
    from twobyteasr.exports.studio_subtitle_export import export_language_layers, export_subtitle_artifacts
    from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
    from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
    task = SubtitleExportTask(SubtitleSnapshot.capture(film("caption")), tmp_path, "片", {"srt"}, (), "combined", True,
                              export_subtitle_artifacts, export_language_layers)
    task.start()
    assert task.done.wait(90) and task.error is None, task.details
    assert f"好耶{EMOJI}\n" in (tmp_path / "片.srt").read_text("utf-8")


def test_a_caption_that_is_only_half_an_emoji_does_not_stop_the_others(tmp_path):
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    p = project(HALF, "第二句")
    export_subtitle_artifacts(p, tmp_path, "片", SubtitleExportOptions(frozenset({"srt", "ass", "vtt", "txt", "json"})))
    assert all("第二句" in text and not halves(text) for name, text in written(tmp_path).items() if "2byte" not in name)
    assert p.cues[0].text == HALF


@pytest.mark.parametrize("spot", SPOTS + ["names"])
def test_the_captions_burned_into_a_film_leave_the_half_out(tmp_path, spot):
    from twobyteasr.exports.export_timeline import write_export_ass
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import detached_snapshot_payload
    p = film(spot, path := tmp_path / f"檔名{HALF}.mp4")
    before = content(p)
    snapshot = write_export_ass(p, tmp_path / "字幕.ass")
    assert f"好耶{EMOJI}" in (tmp_path / "字幕.ass").read_text("utf-8-sig")
    assert content(p) == before
    # 影片檔的路徑要和磁碟上的一樣，所以原樣留著；其餘交給匯出的資料都沒有半個字元。
    assert snapshot.media.path == snapshot.media_pool[0].canonical_source == str(path)
    handed_over = json.dumps([detached_snapshot_payload(snapshot), capture_video_graph(snapshot)], ensure_ascii=False, default=str)
    assert not halves(handed_over.replace(path.name, ""))


def test_the_export_page_prepares_a_film_and_its_sound(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports import studio_export_ui
    from twobyteasr.exports.audio_export_ui import audio_job
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "config.ini"), QSettings.IniFormat)
    monkeypatch.setattr(studio_export_ui, "QSettings", lambda *_args: settings)
    monkeypatch.setattr(studio_export_ui, "encoder_choices_from_snapshot", lambda *_args: ["libx264"])
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    p = film("names", tmp_path / f"檔名{HALF}.mp4")
    p.cues[0].text = f"好{HALF}耶{EMOJI}"
    page = studio_export_ui.StudioExportWorkspace(p, str(tmp_path / "preview.ass"))
    try:
        job = page._job(tmp_path / "成片.mp4", settings=page._render_settings())
        with open(job.ass_path, encoding="utf-8-sig") as subtitles:
            assert f"好耶{EMOJI}" in subtitles.read()
        assert job.media_path == p.media.path and job.export_project_data["cues"][0]["text"] == f"好耶{EMOJI}"
        assert audio_job(page, tmp_path / "聲音.m4a", page._render_settings()).audio_graph["segments"] is not None
    finally:
        page.close()
        page.deleteLater()
        app.processEvents()
    assert p.cues[0].text == f"好{HALF}耶{EMOJI}"


def test_a_queued_film_and_its_log_are_written_with_half_an_emoji_in_a_name(tmp_path, monkeypatch):
    from twobyteasr.exports.export_run_log import ExportRunLog
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderQueueStore
    from twobyteasr.exports.video_export import capture_video_graph
    monkeypatch.setenv("TWOBYTEASR_EXPORT_LOG_ROOT", str(tmp_path / "logs"))
    p = film("names", tmp_path / f"檔名{HALF}.mp4")
    job = RenderJob(p.media.path, "", str(tmp_path / "成片.mp4"), RenderSettings(), duration_seconds=3.0,
                    video_graph=capture_video_graph(p), export_project_data=p.to_dict())
    store = RenderQueueStore(tmp_path / "queue.json")
    store.save([QueuedRenderJob(id="一", job=job)])
    again, = store.load()
    assert again.job.media_path == p.media.path and again.job.video_graph == json.loads(json.dumps(job.video_graph))
    log = ExportRunLog(sys.executable, job)
    assert json.loads((log.path / "manifest.json").read_text("utf-8"))["job_id"] == job.export_context["job_id"]


def test_a_saved_frame_can_be_named_after_a_project_with_half_an_emoji(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.export_preferences import output_basename
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.video_export import capture_video_graph
    _app = QApplication.instance() or QApplication([])
    p = film("names")
    p.video_tracks[0].clips = []                      # 空的畫面就夠了：這裡只看檔名寫不寫得出來
    result = save_project_frame(export_project_snapshot(p), capture_video_graph(p), 500, tmp_path, p.studio_state["project_name"], subtitles=False)
    assert [path.name for path in tmp_path.iterdir()] == ["工程_00-00-00-500_001.png"] and result["path"].endswith("工程_00-00-00-500_001.png")
    assert output_basename(f"工程{HALF}{EMOJI}") == f"工程{EMOJI}"


def test_a_timeline_for_another_editor_leaves_the_half_out(tmp_path):
    from twobyteasr.exports.cut_interchange import export_all
    p = film("names")
    p.cues[0].text = f"好{HALF}耶{EMOJI}"
    before = content(p)
    export_all(p, tmp_path, fps=30, name=f"片{HALF}", missing=[f"缺{HALF}的"])
    files = written(tmp_path)
    assert {"片.otio", "片.xml", "片.srt", "导出说明.md"} <= set(files) and not halves(files)
    assert f"好耶{EMOJI}" in files["片.srt"] and "- 缺的" in files["导出说明.md"]
    assert content(p) == before


@pytest.mark.parametrize("suffix", [".json", ".lottie"])
def test_a_lottie_file_leaves_the_half_out_of_a_layer_name(tmp_path, suffix):
    import zipfile
    from tests import lottie_lab
    from twobyteasr.timeline import lottie_export
    shape = dict(ty="gr", nm="組", it=[dict(ty="rc", d=1, p=dict(a=0, k=[0, 0]), s=dict(a=0, k=[40, 20]), r=dict(a=0, k=0)),
                                      dict(ty="fl", c=dict(a=0, k=[1, 0, 0, 1]), o=dict(a=0, k=100), r=1), dict(ty="tr")])
    source = dict(v="5.7.0", fr=30, ip=0, op=60, w=320, h=180, assets=[], layers=[dict(ty=4, nm="形", ind=1, ks={}, ip=0, op=60, st=0, sr=1, shapes=[shape])])
    (tmp_path / "來源.json").write_text(json.dumps(source), "utf-8")
    made, _plan, clips = lottie_lab.imported(tmp_path / "來源.json", tmp_path)
    for asset in made.media_pool:
        asset.display_name = f"形{HALF}狀{EMOJI}"
    path = lottie_export.save(lottie_export.export(made, clips, 30), tmp_path / f"動畫{suffix}")
    raw = zipfile.ZipFile(path).read("animations/animation.json") if suffix == ".lottie" else path.read_bytes()
    assert json.loads(raw)["nm"] == f"形狀{EMOJI}"


def test_rescued_subtitles_leave_the_half_out_and_say_so(tmp_path):
    from twobyteasr.exports.subtitle_rescue import rescue_subtitles
    source = save_project(film("caption"), tmp_path / "工程.2byteproj")
    folder = rescue_subtitles(source, tmp_path / "救援")
    assert f"好耶{EMOJI}" in (folder / "工程_全部.srt").read_text("utf-8")
    assert (folder / "input-copy.json").read_bytes() == source.read_bytes(), "原檔原樣留著"
    notes = json.loads((folder / "rescue-manifest.json").read_text("utf-8"))["notes"]
    assert any(note.startswith("1 条字幕里有断成一半的表情符号") for note in notes)
    assert not any("表情符号" in note for note in json.loads((rescue_subtitles(
        save_project(film("none"), tmp_path / "好的.2byteproj"), tmp_path / "救援") / "rescue-manifest.json").read_text("utf-8"))["notes"])


def test_only_what_holds_one_is_changed_in_a_record():
    p = film("caption")
    p.cues[0].transform, p.cues[1].transform = {"層": [f"字{HALF}"]}, {"x": 0.5}
    path = p.media.path = f"檔{HALF}.mp4"
    other = p.cues[1].transform
    half_characters.make_whole(p, keep=("path",))
    assert p.cues[0].text == f"好耶{EMOJI}" and p.cues[0].transform == {"層": ["字"]}
    assert p.cues[1].transform is other and p.media.path == path


def test_a_float_whose_bytes_look_like_a_half_is_no_half():
    import struct
    odd = struct.unpack("<d", b"\x00\x00\xed\xa0\x80\x00\xf0\x3f")[0]
    value = {"start": odd, "rows": [{"end": odd, "text": KEPT}]}
    assert half_characters.whole(value) is value
    assert half_characters.whole({"start": odd, "text": f"字{HALF}"}) == {"start": odd, "text": "字"}


# ---------------------------------------------------------------- 工作台：打開來編輯

def opened_in_the_studio(tmp_path, monkeypatch, p):
    """真正的工作台頁面打開 ``p`` 的檔案；``errors`` 收下介面事件裡丟出的每個錯誤。"""
    import tests.test_review_replay_and_window_bounds as studio
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: errors.append(error))
    monkeypatch.setattr(studio, "SubtitleProject", lambda **_fields: p)
    app, page = studio._page(tmp_path, monkeypatch, p.cues)
    page.ass_failed_signal.connect(lambda _generation, message: errors.append(message))
    return app, page, errors


@pytest.mark.parametrize("captions", [2, 70], ids=["few", "many"])
@pytest.mark.parametrize("spot", SPOTS)
def test_a_caption_with_half_an_emoji_can_be_typed_in_and_copied_in_the_studio(tmp_path, monkeypatch, spot, captions):
    from PySide6.QtTest import QTest
    from twobyteasr.studio.caption_clipboard import copy_captions, paste_captions
    p = film(spot)
    p.media.duration_ms = p.media_pool[0].duration_ms = 100_000
    p.cues += [StudioCue(f"m{n}", n * 1000, n * 1000 + 900, f"第{n}句") for n in range(2, captions)]
    app, page, errors = opened_in_the_studio(tmp_path, monkeypatch, p)
    saved = page.project_path
    try:
        assert page.undo_stack.isClean(), "只是打開，不算改過"
        first = page.project.cues[0].id
        for layer, before in (("original", f"好耶{EMOJI}"), ("translation", f"yes{EMOJI}")):
            page.select_cue(first)
            page._open_caption_editor(first, layer)
            page.subtitle_edit_input.setFocus()
            QTest.qWait(200)
            draft = page._caption_draft
            assert page.subtitle_edit_input.toPlainText() == before
            QTest.keyClicks(page.subtitle_edit_input, "ok")
            assert set(page._live_edit_text_overrides.values()) == {before + "ok"}, "預覽跟著打的字走"
            page._flush_edit_preview()
            page._refresh_ass_preview()
            QTest.qWait(400)
            assert page._caption_trigger_commit("button")
            assert draft.target.read(page.project) == before + "ok"
            QTest.qWait(200)
        page.select_cue(first)
        assert copy_captions(page) and app.clipboard().text() == f"好耶{EMOJI}ok"
        page.timeline.set_playhead(90_000)
        assert paste_captions(page)
        assert [cue.text for cue in page.project.cues].count(f"好耶{EMOJI}ok") == 2
        QTest.qWait(200)
        assert errors == []
        assert not halves(page.project.to_dict())
        assert halves(json.loads(saved.read_text("utf-8"))), "檔案要等下一次存檔才會變"
    finally:
        app.clipboard().clear()
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_only_text_is_cleaned_when_a_project_is_opened_to_edit(tmp_path):
    p = film("translation")
    p.media.path = p.media_pool[0].canonical_source = str(tmp_path / f"檔{HALF}.mp4")
    p.cues[1].text, p.studio_state["筆記"] = KEPT, [f"記{HALF}", 0.5]
    path = save_project(p, tmp_path / "工程.2byteproj")
    raw, plain = path.read_bytes(), load_project(path)
    opened = load_project_to_edit(path)
    assert opened.generation_metadata["translations"]["c0"] == f"yes{EMOJI}"
    assert opened.cues[1].text == KEPT and opened.studio_state["筆記"] == ["記", 0.5]
    assert opened.media.path == p.media.path and opened.media_pool[0].canonical_source == p.media.path, "檔名要和磁碟上的一樣"
    assert path.read_bytes() == raw and content(load_project(path)) == content(plain)


def test_a_project_without_one_opens_to_edit_as_it_always_did(tmp_path):
    p = film("none")
    p.cues += [StudioCue(f"m{n}", 2000 + n, 2001 + n, KEPT) for n in range(70)]
    p.asr_evidence = {f"e{n}": {"text": KEPT, "words": [{"word": EMOJI, "start": n / 7}]} for n in range(70)}
    path = save_project(p, tmp_path / "工程.2byteproj")
    assert content(load_project_to_edit(path)) == content(load_project(path))


def test_an_autosave_that_only_differs_by_the_half_is_no_newer_version(tmp_path):
    """正式檔與自動保存都要用同一種方式讀，否則每次打開都會說有較新的內容。"""
    from twobyteasr.projects.project_recovery_inspection import inspect_recovery
    from twobyteasr.projects.studio_project import save_autosave
    p = film("caption")
    path = save_project(p, tmp_path / "工程.2byteproj")
    (tmp_path / "autosave").mkdir()
    autosaved = save_autosave(p, path)
    found = path.stat()
    os.utime(path, ns=(found.st_atime_ns, found.st_mtime_ns - 1_000_000_000))
    for sidecar in autosaved.parent.glob("*.fingerprint.json"):
        sidecar.unlink()
    inspection = inspect_recovery(path, load_project_to_edit(path))
    assert inspection is not None and inspection.equivalent
    p.cues[1].text = "真的改過"
    save_autosave(p, path)
    changed = inspect_recovery(path, load_project_to_edit(path))
    assert not changed.equivalent and changed.recovered.cues[1].text == "真的改過"
    assert not halves(changed.recovered.to_dict()), "恢復的內容也會拿來編輯"


def test_the_history_still_goes_back_to_the_step_before_the_half_came_in(tmp_path):
    """歷史會核對現在的內容和當時記的一樣才跳；只清其中一邊，它就會拒絕。"""
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio import history_drawer_ui as history
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    app = QApplication.instance() or QApplication([])

    def workspace(p):
        page = QWidget()
        page.project, page._revision_store = p, StudioRevisionStore(p)
        state_for(p).subscribe(page._revision_store.consume)
        return page, history.HistoryStack(page)
    p = film("none")
    page, stack = workspace(p)
    start = history.journal(p)["head"]
    for text in (f"壞{HALF}了{EMOJI}", f"又壞{OTHER_HALF}一次"):
        stack.push(SetCueFieldsCommand(p, "c0", {"text": text}, "字幕"))
    end = history.journal(p)["head"]
    path = save_project(p, tmp_path / "工程.2byteproj")
    again = load_project_to_edit(path)
    reopened, stack = workspace(again)
    middle = history.journal(again)["nodes"][end]["parent"]
    for node, text in ((middle, f"壞了{EMOJI}"), (start, f"好耶{EMOJI}"), (end, "又壞一次")):
        assert stack.checkout(node) and again.cues[0].text == text
    assert not halves(again.to_dict())
    for widget in (page, reopened):
        widget.deleteLater()
    app.processEvents()


@pytest.fixture
def desk():
    """只有複製貼上要用到的部分；工程直接在記憶體裡，沒有經過打開檔案。"""
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication.instance() or QApplication([])

    def make(p, layer="original"):
        timeline = SimpleNamespace(active_subtitle_layer=layer, translation_selected_ids={"c0"}, playhead_ms=2000,
                                   set_subtitle_layer=lambda _layer: None, _publish_clip_selection=lambda _ids: None)
        return SimpleNamespace(project=p, timeline=timeline, selected_cue_ids=lambda: ["c0"], undo_stack=QUndoStack(),
                               save_state=QLabel(), clipboard=app.clipboard())
    yield make
    app.clipboard().clear()
    app.processEvents()


@pytest.mark.parametrize("spot, layer, text", [
    ("caption", "original", f"好耶{EMOJI}"), ("translation", "original", f"好耶{EMOJI}"), ("translation", "translation", f"yes{EMOJI}")])
def test_a_copied_caption_holds_none(desk, spot, layer, text):
    from twobyteasr.studio.caption_clipboard import copy_captions, paste_captions
    p = film(spot)
    page, before = desk(p, layer), content(p)
    assert copy_captions(page) and page.clipboard.text() == text
    assert content(p) == before, "複製不能改動工程"
    assert paste_captions(page), page.save_state.text()
    pasted = next(cue for cue in p.cues if cue.start_ms == 2000)
    assert pasted.text == text
    if layer == "original":
        assert p.generation_metadata["translations"][pasted.id] == f"yes{EMOJI}"


def test_a_copied_translation_holds_none(desk):
    from twobyteasr.studio.studio_translation_edit import MIME, copy_translation
    page = desk(film("translation"))
    assert copy_translation(page) and page.clipboard.text() == f"yes{EMOJI}"
    assert json.loads(bytes(page.clipboard.mimeData().data(MIME)))["entries"][0]["text"] == f"yes{EMOJI}"


def test_captions_pasted_from_elsewhere_hold_none(desk):
    from PySide6.QtCore import QMimeData
    from twobyteasr.studio.caption_clipboard import MIME, paste_captions
    from twobyteasr.timeline.caption_copy_command import capture_captions
    page = desk(film("none"))
    mime = QMimeData()
    mime.setData(MIME, json.dumps(capture_captions(film("caption"), ["c0"])).encode("ascii"))
    page.clipboard.setMimeData(mime)
    assert paste_captions(page), page.save_state.text()
    assert next(cue for cue in page.project.cues if cue.start_ms == 2000).text == f"好耶{EMOJI}"
