"""需要人工確認的操作，以及「舊格式／儲存／使用者資料」的判斷規則。

規則只看路徑、函式名稱與實際改動的行，不需要模型；新增規則時照同樣的格式加一列即可。
"""
from __future__ import annotations

import re

# (類別, 路徑或函式, 說明)
DATA_RULES = [
    ("工程檔格式", r"projects/(studio_project|studio_save|studio_revisions|studio_runtime_state|project_disk|project_open|project_read|persistence|recognition_evidence|field_flags|frozen_json|damaged|source_span)|timeline/(caption_revision|studio_caption_timeline)|::\w*\.?(to_dict|from_dict|to_payload|load_project|save_project\w*|validate)$",
     "用舊版工程各開一次再存檔，確認欄位沒有遺失；同一份工程來回存兩次內容要相同。"),
    ("自動保存與復原", r"autosave|editor_recovery|project_recovery|recovery_source|edit_journal|timing_journal|save_ownership|project_dirty",
     "編輯後強制結束程式再開啟，確認只提供較新的復原點，且不會覆蓋手動存檔。"),
    ("使用者設定", r"storage/(settings|studio_settings)|app/application_settings|settings_(profile|lifecycle|recovery)|model_root_settings",
     "用上一版的設定檔啟動，確認自訂值還在，沒有改動時不會問要不要保存。"),
    ("金鑰與登入", r"llm_config|keychain|container/secrets|link_authorization|browser_link|secret|credential",
     "確認既有金鑰仍可讀取；記錄與診斷包裡沒有出現金鑰。"),
    ("儲存位置與清理", r"storage/(?!settings|studio_settings)|local_models/(model_storage|model_removal|storage_)|system/runtime_(cache|download)",
     "會移動或刪除檔案。先用副本測試，確認不會碰到使用者的媒體、工程與模型。"),
    ("快取身分", r"cache|_signature|identity|fingerprint",
     "確認修改後舊快取會失效或仍正確；付費的雲端結果不可因此重跑。"),
    ("詞庫與學習紀錄", r"glossary/|lexicons/|knowledge_base",
     "用既有詞庫開啟一次，確認自訂詞、隱藏的內建詞與人工決定都還在。"),
    ("辨識紀錄與付費結果", r"recognition_history|paid_asr|cloud_asr_jobs|last_good_result|delivery_checkpoint|partial_result|usage_ledger",
     "取消後重試、斷線後續傳，確認不會重複計費，也不會把已完成的結果蓋掉。"),
    ("輸出檔案", r"exports/(srt_codec|subtitle_|recognition_subtitles|completion_export|video_export|export_validation)|subtitle_rules/output|storage/(atomic|guarded)",
     "匯出後讀回核對條數、時間、文字；失敗時不可覆蓋原檔。"),
]
LEGACY = re.compile(r"legacy|migrat|compat|upgrade|downgrade|schema|old_(?:project|version|format|path)|backward|兼容|舊版|旧版|旧工程|舊工程|version['\"]?\s*[\]:=)<>]|setdefault\(", re.I)

MANUAL_RULES = [
    ("Windows 視窗與原生畫面", r"native_video|platform_mpv|studio_mpv|mpv_|native_surfaces|window_(native|chrome|constraints)|windows_|secondary_video|native_visibility",
     "在 Windows 開一個工程：播放、暫停、拖曳跳轉、切換工程、最大化與還原，確認沒有黑塊、舊畫面或閃退（0xC0000005）。"),
    ("畫面縮放", r"zoom|device_pixels|window_|dialog|_qss|layout|rounded|combo_popup|soft_qss",
     "在 100%、125%、150% 縮放與最小視窗寬度各看一次，按鈕與文字不可被裁切。"),
    ("輸入法", r"text_edit|text_editing|caption_editor|inline_edit|cue_table|bunny_side_chat|text_canvas",
     "用中文輸入法在未確認選字時按 Enter、Esc、方向鍵與切換字幕，草稿不可遺失或寫空。"),
    ("GPU", r"cuda|gpu_|vulkan|effect_shader|nvenc|cut_shape",
     "在有 NVIDIA 顯示卡與沒有的電腦各匯出一次，比較片長、首末畫面與字幕位置。"),
    ("真實音訊裝置", r"audio_engine|audio_output|avsync|playback_clock|audio_playback|platform_audio|rolling_",
     "1×、2×、跳轉後各聽一次，聲音與字幕要同步；切換輸出裝置後能繼續播放。"),
    ("Mac", r"macos|keychain|mlx|haas_|platform_macos",
     "這個改動需要在 Mac 上啟動、辨識與匯出各跑一次；Linux 測試不能代替。"),
    ("雲端服務", r"providers/|cloud_|api_|mosi|mai_|qwen31|spark_asr",
     "以真實金鑰跑一段短音訊，確認重試、取消與計費提示。"),
    ("模型執行", r"_worker\.py|model_execution|resident_|vram|qwen_runtime|firered|moss|cohere",
     "以實際模型辨識一段 1 分鐘以上的錄音，確認進度、取消與顯存釋放。"),
    ("安裝與更新", r"installer/|launcher/|packaging/|scripts/(build|setup|bootstrap|apply)|updater|runtime_package|deployment",
     "在乾淨的 Windows 帳號安裝、從上一版更新、再解除安裝；中文路徑各做一次。"),
    ("執行緒與關閉", r"thread|process_job|worker|shutdown|closeEvent|teardown|persistence_queue|idle_pool",
     "工作進行中關閉視窗、切換工程與結束程式，確認沒有殘留程序、卡死或閃退。"),
    ("遲到的結果", r"translation|review|reasr|recognition_request|studio_ai|autosave|background|_flow|stage_retry",
     "工作進行中切換工程、修改或刪除同一句字幕，確認晚到的結果不會寫進別的工程，也不會蓋掉人工修改或鎖定的字幕。"),
    ("時間軸編輯", r"timeline/|studio_timeline|timeline_|studio_commands|clip_edit",
     "拆分、合併、波紋刪除、跨軌移動後各復原與重做一次；包含鎖定的軌、變速片段、超過 64 句的工程。"),
]
_DATA = [(name, re.compile(rule), text) for name, rule, text in DATA_RULES]
_MANUAL = [(name, re.compile(rule, re.I), text) for name, rule, text in MANUAL_RULES]


def data_flags(units, changed_lines):
    """units: 'path::qual' 清單；changed_lines: {路徑: [改動的行]}。"""
    out = []
    for name, rule, text in _DATA:
        hits = [u for u in units if rule.search(u)]
        if hits:
            out.append(dict(kind=name, because=hits[:6], check=text))
    legacy = []
    for path, lines in changed_lines.items():
        if path.startswith(("tests/", "docs/", "website/")):
            continue
        for line in lines:
            if LEGACY.search(line):
                legacy.append(f"{path}: {line.strip()[:110]}")
    if legacy:
        out.append(dict(kind="舊格式相容", because=legacy[:8],
                        check="改動的行與舊格式或版本判斷有關：用上一版與更早版本產生的檔案各測一次。"))
    return out


def manual_checks(units):
    out = []
    for name, rule, text in _MANUAL:
        hits = [u for u in units if rule.search(u)]
        if hits:
            out.append(dict(kind=name, because=hits[:4], check=text))
    return out
