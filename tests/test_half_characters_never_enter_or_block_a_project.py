"""半個字元（表情符號斷成一半後剩下的 ``\\ud83d``）：外面來的文字先清掉它；工程裡已經有的，也照樣存得了檔。

JSON 寫得出半個字元，UTF-8 寫不出。一則 AI 回覆帶了它，之後工程每一種存檔都會失敗（2026-12-26）。
"""
import base64
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_native_asr_backends import FILETRANS, FLASH, MODEL as SPARK, Response, Storage, URL as SPARK_URL, sentence, spark_packet
from twobyteasr import half_characters
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, SubtitleProject, load_project, project_content_fingerprint, save_autosave_revision, save_project,
    save_project_revision,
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
