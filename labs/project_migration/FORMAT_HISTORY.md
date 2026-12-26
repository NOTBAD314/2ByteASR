# 工程格式考古：0.6.5 → 1.3.3

來源是這個倉庫的 42 個正式版本標籤（v0.6.5 到 v1.3.3；v0.1.5 還沒有工作台工程）。欄位、類型、預設值與規則由 `python -m pmlab.archaeology` 從每個標籤的原始碼取得；開放欄位（`studio_state` 等）的首次出現記在 `pmlab/first_known.json`。

## 結論

- 全部 42 版的 `schema_version` 都是 **1**。格式其實改過 4 次讓舊版打不開，版本號沒有反映出來。
- **沒有任何類型化欄位被移除、改名、改類型或改預設值。** 只有新增。
- 新增欄位有兩種命運：放在開放欄位裡的，舊版會原樣保留；放在記錄裡的（字幕、樣式、說話人、音軌），舊版直接拒絕開啟。

## 各階段

| 階段 | 日期 | 格式變化 | 舊版遇到新工程 |
|---|---|---|---|
| **0.6.x**（0.6.5） | 2026-10-11 | 起點：JSON、多軌、樣式、說話人、`translations`、摳像、6 種混合模式、`clip_transitions` | — |
| **0.7.x**（0.7.0–0.7.5） | 10-13 起 | `translation_records`（譯文帶來源與修改清單）、`speaker_roles`、`highlight_analysis`、`subtitle_output`；0.7.1 `script_match`；0.7.5 `math_formulas` | 全部保留 |
| **0.8.x**（0.8.0–0.8.8） | 10-18 起 | 0.8.2 存檔改用凍結快照，自動存檔不再漏掉說話人標記；**0.8.4 `AudioTrack.stream_ordinal`**；**0.8.5 精彩片段多 9 個欄位**，並開始寫出 `event_summary`、`clip_reason`；0.8.6 `link_imports` | 有多音訊串流的工程：0.8.3 以前拒絕。精彩片段的新欄位：0.8.4 以前默默丟掉 |
| **0.9.x**（0.9.0–0.9.8） | 10-31 起 | `segmentation_source_spans`、`intentional_empty_sources`、`translation_terminology`、`speech_coverage`；0.9.6 起存檔不再縮排 | 全部保留 |
| **1.0.x**（1.0.0–1.0.2） | 11-12 起 | 軌道鎖定的讀取規則、`asr_replacement_receipts` | 全部保留 |
| **1.1.x**（1.1.0–1.1.5） | 11-16 起 | 響度與總增益、`chapters`；**1.1.4 `StudioSpeaker.name_color/name_font/name_bold`**（有設定才寫出）、`independent_asr_runs`；1.1.5 `sound_event_notes` | 設定過名牌樣式的工程：1.1.3 以前拒絕 |
| **1.2.x**（1.2.0–1.2.3） | 11-28 起 | **1.2.2 辨識附件移到工程旁的 `recognition_evidence.*.json.gz`**（每欄 64 KiB 起）、**`editor_branch_journal_v1` 保存撤銷歷史與分支**、遮蓋、LUT、關鍵影格 | 有外部附件的工程：0.8.3–1.2.1 拒絕；0.6.5–0.7.5 打開後存檔會丟掉附件內容 |
| **1.3.x**（1.3.0–1.3.3） | 12-12 起 | 1.3.0 混合模式 6 → 26 種、`layer3d`、`camera3d`、巢狀序列；1.3.1 存檔前核對磁碟上的檔案；**1.3.2 `SubtitleStyle.latin_font_family`（一定寫出）** | 新混合模式：1.2.3 以前默默變成 `normal`。1.3.2 起的任何工程：1.3.1 以前拒絕 |
| **Rust 2.0** | 未發佈 | `2BYTES01` 單檔增量格式。原始碼不在這個倉庫，這裡不記錄細節 | 不是 JSON，1.3.3 以前都無法讀取 |

## 依資料種類

| 種類 | 存放位置 | 歷史 |
|---|---|---|
| 時間單位 | 所有 `*_ms` | 一直是整數毫秒。`playback_rate`、`gain_db`、位置與縮放是浮點數；`segmentation_source_spans` 的 `source_time` 是秒（浮點數） |
| 字幕 ID | `cues[].id` | 格式未變。第一次在工作台打開時，綁定片段的字幕改成 `<id>#<片段 id>`；之後不再改變 |
| 樣式 | `styles[]`、`cues[].appearance_override`、`raw_ass_override` | 只在 1.3.2 新增英文字型。字重與家族在打開時依內附字型校正 |
| 說話人 | `speakers[]`、`generation_metadata.speaker_names` | 機器標籤（`NEMO_0`、`SPEAKER_00`、`UNASSIGNED`…）第一次打開時換成可讀名稱，ID 不變。`speaker_roles` 0.7.0、`speaker_categories` 1.1.4、名牌樣式 1.1.4 |
| 音訊 | `audio_tracks[]`、`av_track_groups[]` | 0.8.4 起每條音訊串流有自己的跟隨音軌（`stream_ordinal` ≥ 0 才寫出）。舊工程在新版打開時補上靜音的跟隨音軌，不影響聽到的內容 |
| 媒體來源 | `media`、`media_pool[]` | 結構未變。`media` 重複主素材的內容。找不到檔案時只改 `offline`、`relink_state` |
| 辨識附件 | `asr_evidence`、`generation_metadata.*` | 1.2.2 起外置，工程裡留檔名與 SHA-256（`recognition_evidence_files`） |
| 詞庫 | `glossary_ids`、`studio_state.glossary_proofread_*` | 校對決定 0.8.8、校對審閱 0.9.0、譯文術語 0.9.3 |
| 翻譯 | `generation_metadata.translations`、`translation_records` | 0.6.x 只有譯文；0.7.0 起另有記錄。舊版只改 `translations`，新版打開時把差異當成人工修改收下 |
| AI 記錄 | `generation_metadata`、`edit_sequence.clip_candidates` | 0.8.5 起未註明 `range_status` 的 AI 片段一律視為未確認——這是唯一一次對舊資料改變解讀 |
| 動畫與效果 | `clips[].effects`、`appearance_override.motion` | 開放欄位。只有 `blendMode` 與 `chromaKey` 會被整理：不認得的混合模式變 `normal`，`chromaKey` 內的未知鍵被丟掉 |
| 轉場 | `studio_state.clip_transitions` | 結構未變；0.8.0 增加預設外觀 |
| 歷史 | `edit_history`、`studio_state.editor_branch_journal_v1` | `edit_history` 是說明文字，一直保留。可撤銷歷史從 1.2.2 起保存在工程裡：每步記錄 `[路徑, 舊值, 新值]`，字幕以**位置**而不是 ID 指定；只增加，不清理 |
| 工程標識 | `project_id`、`schema_version` | 未變 |

## 讀取規則改變過的版本

欄位沒變、但開檔、驗證或存檔規則改過的版本：0.8.2–0.8.6、0.8.8、0.9.0、0.9.2、0.9.3、1.0.0、1.1.3–1.1.5、1.2.1–1.2.3、1.3.0–1.3.2。42 版全部經過直升、逐版接力與 42 × 42 互開；15 種工程的完整互開矩陣取其中 17 版。各版的規則清單用 `python -m pmlab.archaeology` 列出。
