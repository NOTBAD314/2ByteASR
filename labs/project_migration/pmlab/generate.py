"""Synthetic projects, one per thing that has to survive, written by the version that is named.

A case is a neutral description: typed records plus the open maps (``studio_state``, ``generation_metadata`` ...). The
named version builds it with its own dataclasses, applies the edits with its own commands and writes it with its own
writer. A field or a key that version does not have is left out and reported, so a "0.7 project" holds only what a 0.7
program could have written. Every text here is invented for this lab.

``python -m pmlab.generate v0.6.5 --out <folder>`` writes them for use outside the lab."""
from __future__ import annotations

import copy
import json
from pathlib import Path

FIRST_KNOWN = json.loads(Path(__file__).with_name("first_known.json").read_text(encoding="utf-8"))
DRIVE = "D:\\合成素材"
STAMP = "2026-01-02T03:04:05+00:00"


def _order(version: str) -> tuple:
    try:
        return tuple(map(int, version.lstrip("v").split(".")))
    except ValueError:
        return (99,)                             # a source with a name of its own is newer than every tag


def known(key: str, version: str) -> bool:
    row = FIRST_KNOWN.get(key)
    return row is None or _order(row["first"]) <= _order(version)


# ------------------------------------------------------------------------------------------------- parts

def media(path=DRIVE + "\\主片.mp4", duration=600_000, name="主片.mp4"):
    return dict(path=path, display_name=name, duration_ms=duration, fingerprint="sha1:" + "a1" * 20,
                width=1920, height=1080)


def asset(asset_id="asset-main", source=DRIVE + "\\主片.mp4", duration=600_000, name="主片.mp4", **more):
    return dict(asset_id=asset_id, canonical_source=source, display_name=name, fingerprint="sha1:" + "a1" * 20,
                duration_ms=duration, video_metadata=dict(width=1920, height=1080, has_video=True, fps=59.94),
                audio_metadata=dict(has_audio=True, sample_rate=48000, channels=2), **more)


def video(clip_id="clip-main", asset_id="asset-main", at=0, length=600_000, start=0, rate=1.0, **more):
    return dict(id=clip_id, asset_id=asset_id, source_in_ms=start, source_out_ms=start + round(length * rate),
                timeline_in_ms=at, timeline_out_ms=at + length, playback_rate=rate, **more)


def sound(clip, clip_id, gain=0.0, group="group-V1"):
    keep = ("asset_id", "source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms", "playback_rate")
    return dict({key: clip[key] for key in keep}, id=clip_id, linked_video_clip_id=clip["id"],
                link_group_id=group, gain_db=gain)


def cue(number, text, start=None, length=1500, speaker="S01", **more):
    start = number * 2000 if start is None else start
    return dict(id=f"cue-{number:04d}", start_ms=start, end_ms=start + length, text=text, speaker_id=speaker,
                original_text=more.pop("original_text", text), **more)


def style(style_id="default", **more):
    return dict(dict(id=style_id, name="默认", font_family="Source Han Sans SC Heavy", font_size=52.0), **more)


def base(cues, **more):
    """One film on V1/A1 with these captions: what most cases stand on."""
    main = video()
    spec = dict(
        project_id="synthetic-0001", created_at=STAMP, media=media(), media_pool=[asset()],
        video_tracks=[dict(id="V1", name="V1", clips=[main])],
        audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1", clips=[sound(main, "sound-main")])],
        av_track_groups=[dict(id="group-V1", video_track_id="V1", audio_track_id="A1", linked=True)],
        cues=cues, speakers=[dict(id="S01", name="兔白", color="#66CCFF"), dict(id="S02", name="客人甲")],
        styles=[style()], render_settings=dict(play_res_x=1920, play_res_y=1080), studio_state={},
        generation_metadata={}, edit_history=[])
    for key, value in more.items():
        if isinstance(value, dict) and isinstance(spec.get(key), dict):
            spec[key].update(value)
        else:
            spec[key] = value
    return spec


TALK = ("大家好，歡迎回來。", "今天要示範怎麼遷移舊工程。", "先打開一個很久以前的檔案。", "字幕、樣式和譯文都要留下來。", "我們開始吧！")


def talk(count=5):
    return [cue(i, TALK[i % len(TALK)], speaker="S01" if i % 3 else "S02") for i in range(count)]


def evidence(cues, words=True):
    """Recognition rows for these captions, in the shape 0.6 to 1.3 read: one row per segment, words with times."""
    rows = {}
    for number, row in enumerate(cues):
        length = max(1, len(row["text"]))
        step = (row["end_ms"] - row["start_ms"]) / length
        rows[f"segment:{number}"] = dict(
            text=row["text"], final_text=row["text"], speaker_id=row["speaker_id"], start_ms=row["start_ms"],
            end_ms=row["end_ms"], confidence=0.987654321, source="synthetic", words=[
                dict(text=char, start_ms=round(row["start_ms"] + i * step), end_ms=round(row["start_ms"] + (i+1) * step))
                for i, char in enumerate(row["text"])] if words else [])
        row["evidence_refs"] = [f"segment:{number}"]
    return rows


# ------------------------------------------------------------------------------------------------- cases

def single():
    return base([cue(0, "只有這一句。")])


def many():
    return base([cue(i, f"第 {i} 句：{TALK[i % 5]}", speaker=f"S{i % 4 + 1:02d}") for i in range(600)],
                media=media(duration=1_500_000), media_pool=[asset(duration=1_500_000)],
                video_tracks=[dict(id="V1", name="V1", clips=[video(length=1_500_000)])],
                audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1",
                                   clips=[sound(video(length=1_500_000), "sound-main")])],
                speakers=[dict(id=f"S{i:02d}", name=f"人物{i}") for i in range(1, 5)])


def bilingual():
    cues = [cue(0, "こんにちは、兎白です。"), cue(1, "今日は字幕を直します。"), cue(2, "まだ訳していません。")]
    return base(cues, studio_state=dict(bilingual=dict(mode="bilingual"), subtitle_track_mode="bilingual"),
                generation_metadata=dict(language="ja"))


BILINGUAL_STEPS = [dict(do="translate", cue="cue-0000", value="大家好，我是兔白。"),
                   dict(do="translate", cue="cue-0001", value="今天來修字幕。"),
                   dict(do="translate", cue="cue-0001", value="今天要修改字幕。")]


def no_cues():
    return base([])


def empty_text():
    return base([cue(0, ""), cue(1, "   "), cue(2, "中間這句有字。"), cue(3, "", original_text="原本有字")],
                studio_state=dict(intentional_empty_sources=["cue-0000"]))


def tracks():
    one, two = video("clip-a", length=300_000), video("clip-b", at=300_000, length=100_000, start=300_000, rate=1.5)
    over = video("clip-pip", "asset-pip", at=20_000, length=30_000, start=1_000, rate=0.8,
                 transform=dict(position_x=0.7512345, position_y=0.2198765, scale_x=0.3333333333333333,
                                scale_y=0.3333333333333333, rotation=350.25, opacity=0.8499999999999999))
    return base(talk(), media_pool=[asset(), asset("asset-pip", DRIVE + "\\小窗.mov", 90_000, "小窗.mov"),
                                    asset("asset-bgm", DRIVE + "\\配樂.flac", 240_000, "配樂.flac")],
                video_tracks=[dict(id="V1", name="V1", clips=[one, two], locked=True),
                              dict(id="V2", name="小窗", clips=[over], z_index=1, muted=True)],
                audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1",
                                   clips=[sound(one, "sound-a", -3.1), sound(two, "sound-b", 0.30000000000000004)]),
                              dict(id="A2", name="A2", linked_video_track_id="V2", z_index=1,
                                   clips=[sound(over, "sound-pip", -12.0, "group-V2")]),
                              dict(id="A3", name="配樂", z_index=2, soloed=False, clips=[dict(
                                  id="music", asset_id="asset-bgm", source_in_ms=0, source_out_ms=200_000,
                                  timeline_in_ms=5_000, timeline_out_ms=205_000, gain_db=-18.5)])],
                av_track_groups=[dict(id="group-V1", video_track_id="V1", audio_track_id="A1"),
                                 dict(id="group-V2", video_track_id="V2", audio_track_id="A2")],
                studio_state=dict(audio_track_gain_db={"A3": -2.5}, clip_transitions=[dict(
                    id="fade-1", media="video", track_id="V1", edge="in", right_clip_id="clip-a", left_clip_id="",
                    duration_ms=500, start_ms=0, end_ms=500, type="cross_dissolve")]))


def assets():
    pool = [asset()] + [asset(f"asset-{i}", f"{DRIVE}\\第{i}段\\素材 {i}.mp4", 60_000 + i, f"素材 {i}.mp4")
                        for i in range(1, 8)]
    return base(talk(), media_pool=pool)


def old_speakers():
    labels = ["NEMO_0", "MOSS-1", "SPEAKER_00", "S03", "说话人 2", "UNASSIGNED"]
    cues = [cue(i, f"{label} 說的話。", speaker=label) for i, label in enumerate(labels)]
    cues.append(cue(9, "人工改過名字的人。", speaker="NEMO_4"))
    return base(cues, speakers=[dict(id=label, name=label) for label in labels]
                + [dict(id="NEMO_4", name="阿明", is_host=True, color="#FFAA00"), dict(id="S09", name="已隱藏", hidden=True)])


def old_history():
    return base(talk(), edit_history=[
        dict(at="2026-01-02T03:05:00+00:00", action="edit_text", cue_id="cue-0001", before="今天要示範", after=TALK[1]),
        dict(at="2026-01-02T03:06:00+00:00", action="split", cue_id="cue-0002", result=["cue-0002", "cue-0003"]),
        dict(at="2026-01-02T03:07:00+00:00", action="自訂動作", note="沒有人認得的欄位也要留", value=1.25)])


HISTORY_STEPS = [dict(do="text", cue="cue-0001", value="第一次修改"), dict(do="text", cue="cue-0002", value="第二次修改"),
                 dict(do="undo"), dict(do="text", cue="cue-0002", value="另一個分支"),
                 dict(do="speaker", speaker="S02", value=dict(name="改名的客人"))]


def emoji():
    lines = ["😀👍🏽🇹🇼", "👨‍👩‍👧‍👦 家族", "❤️ 與 ❤ 不同", "é 與 e\u0301 不同", "ハ\u309a と パ", "零寬\u200b空格\u200d連接",
             "分行\n第二行", "分隔\u2028符\u2029號", "從右到左 \u202eABC\u202c", "\ufeff開頭有 BOM", "𠮷野家 𩸽", "\ue000 私用區"]
    return base([cue(i, line) for i, line in enumerate(lines)])


def scripts():
    lines = ["繁體：臺灣國語、著作權、裏面", "简体：台湾国语、著作权、里面", "日本語：漢字かな交じり、々〆ヶ", "ﾊﾝｶｸｶﾅ と 全角ＡＢＣ",
             "한국어 자막도 있습니다", "English, Español, Русский", "引號「」『』“”‘’、省略……——", "全形空格　之後", " 前後有空白 "]
    return base([cue(i, line) for i, line in enumerate(lines)], generation_metadata=dict(language="mixed"))


SPECIAL_PATHS = ("D:\\影片 (最終版)\\#1 100% & 'a' ;b=c.mp4", "D:\\很長\\" + "資料夾\\" * 40 + "尾巴.mp4",
                 "\\\\?\\D:\\長路徑前綴\\a.mp4", "D:/正斜線/混用\\b.mp4", "D:\\表情🐰\\兔.mp4", "D:\\結尾有點.\\ 空格開頭.mp4",
                 "D:\\e\u0301 組合字\\a.mp4")


def _paths(paths):
    pool = [asset(f"asset-{i}", path, 600_000, f"素材{i}") for i, path in enumerate(paths)]
    main = video(asset_id="asset-0")
    return base(talk(), media=media(paths[0], name="素材0"), media_pool=pool,
                video_tracks=[dict(id="V1", name="V1", clips=[main])],
                audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1", clips=[sound(main, "sound-main")])],
                original_outputs=dict(srt=paths[0] + ".srt"), report_path=paths[0] + ".json")


def special_paths():
    return _paths(SPECIAL_PATHS)


def relative_paths():
    return _paths(("..\\素材\\主片.mp4", ".\\主片.mp4", "素材/主片.mp4", "主片.mp4"))


def network_paths():
    return _paths(("\\\\NAS\\共用影片\\主片.mp4", "Z:\\錄影\\a.mp4", "\\\\192.0.2.10\\share$\\b.mp4", "smb://nas/影片/c.mp4"))


def missing_source():
    spec = base(talk())
    spec["media_pool"] = [asset(offline=True, relink_state="offline"),
                          asset("asset-gone", "E:\\已拔除的磁碟\\失去的素材.mp4", 30_000, "失去的素材.mp4", offline=True,
                                relink_state="offline")]
    return spec


def unknown_maps():
    """Unknown keys inside the open maps: every version promises to keep these."""
    look = cue(0, "每句的外觀裡也有", appearance_override=dict(x_look=dict(a=1)), transform=dict(x_move=[0.1, 0.2]))
    return base([look], studio_state=dict(x_custom=dict(note="自訂", list=[1, 2.5, None, True], nested=dict(a="甲"))),
                generation_metadata=dict(x_plugin=dict(version=3, rows=[dict(k="v")])),
                render_settings=dict(x_render="保留"), effects=dict(x_effect=dict(level=0.123456789)))


def styles():
    return base([cue(0, "標題", style_id="title", effect_id="fade", appearance_override=dict(primary_color="#FFEE00"),
                     transform=dict(x=0.123456789012345, y=0.9, scale=1.1)),
                 cue(1, "旁白", style_id="note", raw_ass_override="{\\blur2\\fad(100,200)}"), cue(2, "預設")],
                styles=[style(), style("title", name="標題 🐰", font_family="Arial", font_size=72.5,
                                       primary_color="#FFFFFF", outline_color="#112233", outline_width=4.25,
                                       outline2_color="#FFFFFF", outline2_width=1.5, shadow=0.5, bold=True, italic=True,
                                       underline=True, spacing=1.25, alignment=8, margin_v=33, position_x=960, position_y=120,
                                       scale_x=101.5, scale_y=99.25, latin_font_family="Consolas"),
                        style("note", name="旁白", font_size=36.0, border_style=3, back_color="#203040")],
                speakers=[dict(id="S01", name="兔白", style_id="title", color="#66CCFF", name_color="#FF8800",
                               name_font="Arial", name_bold=True), dict(id="S02", name="客人甲")])


def glossary():
    # The locked caption is one the laboratory's own edits leave alone, as the window makes the user leave it alone.
    return base(talk(6), glossary_ids=["glossary-shared", "glossary-game", "自訂詞庫"], studio_state=dict(
        locked_cue_ids=["cue-0005"], manual_caption_text={"cue-0001": TALK[1]},
        glossary_proofread_decisions=dict(version=1, rows={"cue-0002": dict(action="ignore", term="舊工程")})),
        generation_metadata=dict(source_glossary_enabled=False, translation_terminology=dict(
            version=1, terms=[dict(source="兎白", target="兔白", locked=True)])))


def ai_records():
    cues = talk(4)
    rows = evidence(cues)
    return base(cues, asr_evidence=rows, generation_metadata=dict(
        language="zh", model="合成模型", request_id="synthetic-req-1", runs=[dict(stage="asr", seconds=12.5, model="m1"),
                                                                       dict(stage="polish", seconds=3.25, model="m2")],
        highlight_analysis=dict(version=2, summary="合成摘要", tokens=1234),
        speaker_recovery=dict(source="moss", raw_segments=[], roles={})),
        edit_sequence=dict(version=1, video_track_locked=False, source_path=DRIVE + "\\主片.mp4",
                           source_duration_ms=600_000, segments=[dict(
                               id="segment-1", source_path=DRIVE + "\\主片.mp4", source_in_ms=0, source_out_ms=600_000,
                               timeline_in_ms=0, timeline_out_ms=600_000)], danmaku_path=DRIVE + "\\彈幕.xml",
                           in_point_ms=1_000, out_point_ms=590_000,
                           markers=[dict(id="mark-1", time_ms=12_345, label="重點 ⭐", kind="note")],
                           clip_candidates=[dict(
                               id="cand-1", title="精彩片段", source_in_ms=10_000, source_out_ms=30_000, score=0.875,
                               reason="合成理由", quotes=[TALK[0]], status="accepted", origin="ai", hook="開場",
                               event_summary="合成事件", clip_reason="節奏好", risk_notes=["無"], category="funny",
                               range_status="manual", grade="推荐", evidence=[dict(kind="caption", ref="cue-0001", text="證據")],
                               boundary_refs=["cue-0000", "cue-0003"], key_moment_ms=15_500, key_moment_ref="cue-0001",
                               user_adjusted=True, user_confirmed=True)]))


def attached_evidence():
    """More than 64 KiB of recognition rows: from 1.2.2 they live in files beside the project."""
    cues = [cue(i, f"第 {i} 句：{TALK[i % 5]}") for i in range(120)]
    rows = evidence(cues)
    return base(cues, asr_evidence=rows, generation_metadata=dict(segmentation_source_spans=dict(version=1, cues={
        row["id"]: dict(origin="synthetic", timing_basis="linked_source_reference", parts=[dict(
            source_id=str(i), char_start=0, char_end=len(row["text"]), raw_text=row["text"],
            index_unit="python_unicode_codepoint", source_time=[row["start_ms"]/1000, row["end_ms"]/1000], audible=True,
            note="合成" * 60)]) for i, row in enumerate(cues)})))


def animation():
    spec = tracks()
    clip = spec["video_tracks"][1]["clips"][0]
    pose = dict(position_x=0.5, position_y=0.5, scale_x=1.0, scale_y=1.0, opacity=1.0)
    clip["effects"] = dict(
        blendMode="screen", chromaKey=dict(enabled=True, color="#00FE01", similarity=0.41, smoothness=0.07,
                                           spillSuppression=False),
        pip_keyframes=[dict(pose, source_ms=1_000, curve="linear", rotation=0.0),
                       dict(pose, source_ms=9_000, curve="ease-in-out", rotation=359.5, opacity=0.25)])
    spec["cues"][0]["appearance_override"] = dict(motion=dict(kind="fade", in_ms=120, out_ms=240))
    return spec


def new_effects():
    """What only 1.3 draws: blend modes added there, and a 3D layer."""
    spec = animation()
    effects = spec["video_tracks"][1]["clips"][0]["effects"]
    effects["blendMode"] = "colorDodge"
    effects["layer3d"] = dict(enabled=True, position_z=0.75, rotation_x=12.5, rotation_y=-30.0)
    return spec


def streams():
    """A recording with two audio streams: since 0.8.4 the second one has a lane of its own under the first."""
    spec = base(talk())
    spec["media_pool"][0]["audio_metadata"].update(streams=[
        dict(index=1, ordinal=0, codec="aac", channels=2, sample_rate=48000, title="遊戲", default=True),
        dict(index=2, ordinal=1, codec="aac", channels=1, sample_rate=48000, title="麥克風", default=False)])
    return spec


def extremes():
    """Numbers at the edges: a film longer than a day, thirds, a rate near one, the largest exact integers."""
    day, long = 86_400_000, 100_000_000
    main = video(length=long)
    tail = video("clip-slow", at=long, length=30_000, start=7, rate=1.0000001)
    return base([cue(0, "第 0 毫秒", start=0, length=1), cue(1, "過了一天", start=day + 1, length=999),
                 cue(2, "接近結尾", start=long - 1500, length=1499, appearance_override=dict(size=1 / 3, big=2**53 - 1))],
                media=media(duration=long), media_pool=[asset(duration=long + 40_000)],
                video_tracks=[dict(id="V1", name="V1", clips=[main, tail])],
                audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1", clips=[
                    sound(main, "sound-main", 0.1 + 0.2), sound(tail, "sound-slow", -1 / 3)])],
                styles=[style(font_size=52.123456789012345, outline_width=1e-7)])


RAW = {"never_opened"}                           # left as recognition wrote it

CASES = dict(
    never_opened=("辨識後從未在工作台打開過", tracks, []),
    single=("單字幕", single, []), many=("大量字幕（600 句）", many, []),
    bilingual=("雙語字幕與譯文記錄", bilingual, BILINGUAL_STEPS), no_cues=("沒有字幕的工程", no_cues, []),
    empty_text=("空白字幕", empty_text, []), tracks=("多視訊軌與多音訊軌", tracks, []), assets=("多素材", assets, []),
    old_speakers=("舊說話人標籤", old_speakers, []), old_history=("舊編輯記錄", old_history, []),
    history=("可撤銷歷史與分支", old_history, HISTORY_STEPS), emoji=("Emoji 與特殊 Unicode", emoji, []),
    scripts=("繁簡中文、日文、韓文與空白", scripts, []), special_paths=("特殊路徑", special_paths, []),
    relative_paths=("相對路徑", relative_paths, []), network_paths=("網路磁碟路徑", network_paths, []),
    missing_source=("遺失來源", missing_source, []), unknown_maps=("開放欄位裡的未知自訂鍵", unknown_maps, []),
    styles=("樣式、描邊與每句外觀", styles, []), glossary=("詞庫與校對決定", glossary, []),
    ai_records=("AI 記錄、精彩片段與標記", ai_records, []), attached_evidence=("大型辨識附件", attached_evidence, []),
    animation=("關鍵影格、摳像與轉場", animation, []), new_effects=("1.3 才有的混合模式與 3D 圖層", new_effects, []),
    streams=("來源有兩條音訊串流", streams, []), extremes=("極端時間與浮點數", extremes, []))


def without_history(payload):
    """「無歷史」：the key is not there at all, as in files other tools write."""
    payload.pop("edit_history", None)
    return payload


def spec_for(case: str, version: str) -> tuple[dict, list, list]:
    """(description, edits, keys of the open maps left out because the version does not know them)"""
    _, make, steps = CASES[case]
    spec, left_out = copy.deepcopy(make()), []
    for group in ("studio_state", "generation_metadata"):
        for key in list(spec.get(group, {})):
            if not key.startswith("x_") and not known(key, version):
                del spec[group][key]
                left_out.append([group, key])
    for track in spec["video_tracks"]:
        for clip in track["clips"]:
            effects = clip.get("effects", {})
            if effects.get("blendMode") == "colorDodge" and not known("layer3d", version):
                effects["blendMode"] = "screen"  # both came with 1.3.0
                left_out.append(["effects", "blendMode=colorDodge"])
            for key in [key for key in effects if not known(key, version)]:
                del effects[key]
                left_out.append(["effects", key])
    return spec, steps, left_out


ENCODINGS = {
    "UTF-8 有 BOM": lambda text: b"\xef\xbb\xbf" + text.encode("utf-8"),
    "UTF-8 CRLF 換行": lambda text: text.replace("\n", "\r\n").encode("utf-8"),
    "全部以 \\u 轉義": lambda text: json.dumps(json.loads(text), ensure_ascii=True).encode("ascii"),
    "單行緊密 JSON": lambda text: json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
    "UTF-16": lambda text: text.encode("utf-16"),
    "GB18030": lambda text: text.encode("gb18030"),
    "Big5（以 ? 取代無法表示的字）": lambda text: text.encode("big5", "replace"),
    "夾雜無效位元組": lambda text: text.encode("utf-8").replace("兔白".encode("utf-8"), b"\xff\xfe\x80", 1),
}


def main():
    import argparse
    from . import runner, sources
    parser = argparse.ArgumentParser(description="用指定版本自己的程式碼產生合成工程")
    parser.add_argument("versions", nargs="*", default=[])
    parser.add_argument("--cases", nargs="*", default=list(CASES))
    parser.add_argument("--out", required=True)
    options = parser.parse_args()
    folder = Path(options.out).resolve()

    def work(source):
        rows = []
        with runner.Worker(source, folder / source.name) as version:
            for case in options.cases:
                spec, steps, left_out = spec_for(case, source.name)
                answer = version("create", spec=spec, steps=steps, raw=case in RAW, home=str(folder / source.name / ".home"),
                                 path=str(folder / source.name / case / f"{case}.2byteproj"))
                rows.append(dict(version=source.name, case=case, title=CASES[case][0], ok=answer["ok"],
                                 omitted=answer.get("omitted", []) + left_out, message=answer.get("message", "")))
        return rows

    rows = [row for part in runner.each(sources.select(options.versions or None), work) for row in part]
    (folder / "index.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [row for row in rows if not row["ok"]]
    print(f"{len(rows)} 個合成工程，{len(failed)} 個無法產生 → {folder}")
    for row in failed:
        print(row["version"], row["case"], row["message"][:200])


if __name__ == "__main__":
    main()
