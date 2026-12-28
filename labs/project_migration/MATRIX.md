# 跨版本相容矩陣

由 `python -m pmlab.report` 從 `evidence/*.json` 產生，請勿手改。每一次都是真正的歷史版本打開、儲存檔案後，與原檔逐欄比較的結果。版本範圍（如 1.2.2–1.3.1）只指該階段實際測過的版本。

## 全部測試

| 階段 | 內容 | 次數 | 結果 |
|---|---|---|---|
| `self_trip` | 同一版開啟再另存自己的工程 | 1050 | 一致 1050 |
| `direct` | 42 個舊版各自直升最新正式版 | 1050 | 一致 1038、遺失或改變 12 |
| `first_open` | 第一次在工作台打開辨識原稿 | 42 | 遺失或改變 42 |
| `all_versions` | 一個工程依序經過全部 42 版 | 25 | 一致 24、遺失或改變 1 |
| `minors` | 經過每個次版本的最後一版 | 25 | 一致 24、遺失或改變 1 |
| `pairs` | 任兩版互開：每版寫、每版讀後再存 | 4335 | 一致 3629、拒絕開啟 576、遺失或改變 130 |
| `every_pair` | 42 × 42：多軌工程互開 | 1764 | 一致 1684、拒絕開啟 80 |
| `edits` | 匯入舊工程後修改再存 | 168 | 一致 168 |
| `there_and_back` | 新版工程交給舊版修改，再回到最新版 | 64 | 一致 64 |
| `repeat` | 另存、打開、再另存 10 次 | 48 | 一致 48 |
| `unknown` | 各層的未知欄位 | 216 | 拒絕開啟 96、一致 64、遺失或改變 56 |
| `duplicates` | 重複 ID | 112 | 拒絕開啟 80、一致 30、遺失或改變 2 |
| `optional` | 逐一缺少欄位 | 312 | 一致 221、拒絕開啟 63、多出未說明的值 16、遺失或改變 12 |
| `encodings` | 檔案編碼 | 64 | 一致 37、拒絕開啟 27 |
| `open_only` | 只打開不儲存 | 64 | 一致 64 |
| `backups` | 升級前的原檔還在不在 | 34 | 第 2 次存檔後原檔已不存在 34 |
| `cut_off` | 升級存檔在每一次磁碟操作前中斷 | 56 | 一致 56 |
| `disk_full` | 升級存檔在每一次磁碟操作時磁碟已滿 | 56 | 一致 56 |
| `attachments` | 部分附件損壞 | 280 | 拒絕開啟 256、一致 24 |
| `autosaves` | 自動存檔跨版本復原 | 47 | 一致 43、遺失或改變 4 |
| `two_writers` | 兩個程式先後存同一個檔案 | 17 | 覆寫，對方內容只剩備份 14、拒絕覆寫並說明 3 |
| `history_conflicts` | 舊版改過之後，新版使用保存的撤銷歷史 | 30 | 拒絕並保留現狀 12、正確撤銷 10、撤銷到錯的字幕 8 |
| `carried` | 降級副本：給舊版修改，再接回新版 | 180 | 一致 180 |
| `snapshots` | 升級前快照：原檔與附件之後還在不在 | 3 | 一致 3 |
| `nodes` | 每個歷史節點各自恢復成獨立工程 | 20 | 一致 20 |
| `endure` | 反覆開啟、修改、儲存、換版本、撤銷重做 | 12 | 沒有漂移 12 |
| `ripples` | 600 句字幕整段平移，工程檔大小 | 4 | 歷史持續增長 3、沒有增長 1 |

合計 10078 次。

## 任兩版互開（17 × 17 版，每格 15 種工程）

列是寫檔的版本，欄是打開後再存檔的版本。✓＝15 種全部一致；✗n＝n 種拒絕開啟（檔案沒有改動）；△n＝n 種打開了，但存檔後有資料遺失或改變。對角線右上是升級，左下是把新工程交給舊版。

| 寫入 ＼ 讀取 | 0.6.5 | 0.7.5 | 0.8.3 | 0.8.4 | 0.8.5 | 0.8.8 | 0.9.8 | 1.0.2 | 1.1.3 | 1.1.4 | 1.2.1 | 1.2.2 | 1.2.3 | 1.3.0 | 1.3.1 | 1.3.2 | 1.3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **0.6.5** | ✓ | ✓ | ✓ | ✓ | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 |
| **0.7.5** | ✓ | ✓ | ✓ | ✓ | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 |
| **0.8.3** | ✓ | ✓ | ✓ | ✓ | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 |
| **0.8.4** | ✗1 | ✗1 | ✗1 | ✓ | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 | △1 |
| **0.8.5** | ✗1 △1 | ✗1 △1 | ✗1 △1 | △1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **0.8.8** | ✗1 △1 | ✗1 △1 | ✗1 △1 | △1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **0.9.8** | ✗1 △1 | ✗1 △1 | ✗1 △1 | △1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.0.2** | ✗1 △1 | ✗1 △1 | ✗1 △1 | △1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.1.3** | ✗1 △1 | ✗1 △1 | ✗1 △1 | △1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.1.4** | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗1 △1 | ✗1 | ✗1 | ✗1 | ✗1 | ✗1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.2.1** | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗1 △1 | ✗1 | ✗1 | ✗1 | ✗1 | ✗1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.2.2** | ✗2 △2 | ✗2 △2 | ✗3 △1 | ✗2 △1 | ✗2 | ✗2 | ✗2 | ✗2 | ✗2 | ✗1 | ✗1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.2.3** | ✗2 △2 | ✗2 △2 | ✗3 △1 | ✗2 △1 | ✗2 | ✗2 | ✗2 | ✗2 | ✗2 | ✗1 | ✗1 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **1.3.0** | ✗2 △3 | ✗2 △3 | ✗3 △2 | ✗2 △2 | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗1 △1 | ✗1 △1 | △1 | △1 | ✓ | ✓ | ✓ | ✓ |
| **1.3.1** | ✗2 △3 | ✗2 △3 | ✗3 △2 | ✗2 △2 | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗2 △1 | ✗1 △1 | ✗1 △1 | △1 | △1 | ✓ | ✓ | ✓ | ✓ |
| **1.3.2** | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✓ | ✓ |
| **1.3.3** | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✗15 | ✓ | ✓ |

### 為什麼

| 結果 | 寫檔版本 | 讀檔版本 | 工程 | 次數 | 欄位或訊息 |
|---|---|---|---|---|---|
| 拒絕開啟 | 1.3.2–1.3.3 | 0.6.5–1.3.1 | ai_records、animation、attached_evidence、bilingual、extremes、glossary、history、new_effects、old_history、old_speakers、single、streams、styles、tracks、unknown_maps | 426 | SubtitleStyle.__init__() got an unexpected keyword argument 'latin_font_family' |
| 拒絕開啟 | 1.1.4–1.3.3 | 0.6.5–1.1.3 | styles | 72 | StudioSpeaker.__init__() got an unexpected keyword argument 'name_bold' |
| 遺失或改變 | 0.6.5–0.8.4 | 0.8.5–1.3.3 | ai_records | 52 | `grade`、`end_ms`、`start_ms` |
| 遺失或改變 | 0.8.5–1.3.1 | 0.6.5–0.8.4 | ai_records | 44 | `boundary_refs`、`clip_reason`、`event_summary`、`kind`、`ref`… |
| 拒絕開啟 | 0.8.4–1.3.3 | 0.6.5–0.8.3 | streams | 42 | AudioTrack.__init__() got an unexpected keyword argument 'stream_ordinal' |
| 拒絕開啟 | 1.2.2–1.3.1 | 0.8.3–1.2.1 | attached_evidence | 36 | 第 1 条字幕：字幕引用的来源证据不存在。 |
| 遺失或改變 | 1.3.0–1.3.1 | 0.6.5–1.2.3 | new_effects | 26 | `blendMode` |
| 遺失或改變 | 1.2.2–1.3.1 | 0.6.5–0.7.5 | attached_evidence | 8 | `confidence`、`end_ms`、`final_text`、`source`、`speaker_id`… |

## 全部 42 版互開（多軌工程）

| 結果 | 寫檔版本 | 讀檔版本 | 組合數 | 說明 |
|---|---|---|---|---|
| 一致 | 0.6.5–1.3.3 | 0.6.5–1.3.3 | 1684 |  |
| 拒絕開啟 | 1.3.2–1.3.3 | 0.6.5–1.3.1 | 80 | SubtitleStyle.__init__() got an unexpected keyword argument 'latin_font_family' |

## 升級：42 版各自直升 1.3.3

| 工程 | 內容 | 結果 |
|---|---|---|
| `single` | 單字幕 | 一致：0.6.5–1.3.3 |
| `many` | 大量字幕（600 句） | 一致：0.6.5–1.3.3 |
| `bilingual` | 雙語字幕與譯文記錄 | 一致：0.6.5–1.3.3 |
| `no_cues` | 沒有字幕的工程 | 一致：0.6.5–1.3.3 |
| `empty_text` | 空白字幕 | 一致：0.6.5–1.3.3 |
| `tracks` | 多視訊軌與多音訊軌 | 一致：0.6.5–1.3.3 |
| `assets` | 多素材 | 一致：0.6.5–1.3.3 |
| `old_speakers` | 舊說話人標籤 | 一致：0.6.5–1.3.3 |
| `old_history` | 舊編輯記錄 | 一致：0.6.5–1.3.3 |
| `history` | 可撤銷歷史與分支 | 一致：0.6.5–1.3.3 |
| `emoji` | Emoji 與特殊 Unicode | 一致：0.6.5–1.3.3 |
| `scripts` | 繁簡中文、日文、韓文與空白 | 一致：0.6.5–1.3.3 |
| `special_paths` | 特殊路徑 | 一致：0.6.5–1.3.3 |
| `relative_paths` | 相對路徑 | 一致：0.6.5–1.3.3 |
| `network_paths` | 網路磁碟路徑 | 一致：0.6.5–1.3.3 |
| `missing_source` | 遺失來源 | 一致：0.6.5–1.3.3 |
| `unknown_maps` | 開放欄位裡的未知自訂鍵 | 一致：0.6.5–1.3.3 |
| `styles` | 樣式、描邊與每句外觀 | 一致：0.6.5–1.3.3 |
| `glossary` | 詞庫與校對決定 | 一致：0.6.5–1.3.3 |
| `ai_records` | AI 記錄、精彩片段與標記 | 遺失或改變：0.6.5–0.8.4（`grade`、`end_ms`、`start_ms`）；一致：0.8.5–1.3.3 |
| `attached_evidence` | 大型辨識附件 | 一致：0.6.5–1.3.3 |
| `animation` | 關鍵影格、摳像與轉場 | 一致：0.6.5–1.3.3 |
| `new_effects` | 1.3 才有的混合模式與 3D 圖層 | 一致：0.6.5–1.3.3 |
| `streams` | 來源有兩條音訊串流 | 一致：0.6.5–1.3.3 |
| `extremes` | 極端時間與浮點數 | 一致：0.6.5–1.3.3 |

## 未知欄位

| 情況 | 結果 | 讀檔版本 | 說明 |
|---|---|---|---|
| 未知欄位在 最上層 | 遺失或改變 | 0.6.5–1.3.3 | `number`、`value` |
| 未知欄位在 media | 拒絕開啟 | 0.6.5–1.3.3 | StudioMedia.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 media_pool[0] | 拒絕開啟 | 0.6.5–1.3.3 | MediaAsset.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 video_tracks[0] | 拒絕開啟 | 0.6.5–1.3.3 | VideoTrack.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 video_tracks[0].clips[0] | 拒絕開啟 | 0.6.5–1.3.3 | VideoClip.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 clip.transform | 拒絕開啟 | 0.6.5–1.3.3 | VideoTransform.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 clip.effects | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 clip.effects.chromaKey | 遺失或改變 | 0.6.5–1.3.3 | `number`、`value` |
| 未知欄位在 audio_tracks[0] | 拒絕開啟 | 0.6.5–1.3.3 | AudioTrack.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 audio_tracks[0].clips[0] | 拒絕開啟 | 0.6.5–1.3.3 | AudioClip.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 av_track_groups[0] | 拒絕開啟 | 0.6.5–1.3.3 | AVTrackGroup.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 cues[0] | 拒絕開啟 | 0.6.5–1.3.3 | StudioCue.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 cues[0].appearance_override | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 speakers[0] | 拒絕開啟 | 0.6.5–1.3.3 | StudioSpeaker.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 styles[0] | 拒絕開啟 | 0.6.5–1.3.3 | SubtitleStyle.__init__() got an unexpected keyword argument 'x_future' |
| 未知欄位在 studio_state | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 studio_state.clip_transitions[0] | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 generation_metadata | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 render_settings | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 effects | 一致 | 0.6.5–1.3.3 |  |
| 未知欄位在 edit_sequence | 遺失或改變 | 0.6.5–1.3.3 | `number`、`value` |
| 未知欄位在 edit_sequence.markers[0] | 遺失或改變 | 0.6.5–1.3.3 | `number`、`value` |
| 未知欄位在 edit_sequence.segments[0] | 遺失或改變 | 0.6.5–1.3.3 | `number`、`value` |
| 未知欄位在 edit_sequence.clip_candidates[0] | 遺失或改變 | 0.6.5–1.3.3 | `number`、`value` |
| 未知欄位在 edit_history[0] | 一致 | 0.6.5–1.3.3 |  |
| 未知的混合模式名稱 | 遺失或改變 | 0.6.5–1.3.3 | `blendMode` |
| schema_version = 2 | 拒絕開啟 | 0.6.5–1.3.3 | unsupported project schema_version 2 |

## 重複 ID

| 情況 | 結果 | 讀檔版本 | 說明 |
|---|---|---|---|
| 重複 ID：字幕 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate cue id cue-0000#clip-a |
| 重複 ID：說話人 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate speaker id S01 |
| 重複 ID：樣式 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate style id default |
| 重複 ID：素材 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate media asset id asset-main |
| 重複 ID：視訊軌 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate video track id V1 |
| 重複 ID：視訊片段 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate video clip id clip-a |
| 重複 ID：音訊片段 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate audio clip id sound-a |
| 重複 ID：音訊軌 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate audio track id A1 |
| 重複 ID：軌道分組 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate AV track group id group-V1 |
| 重複 ID：轉場 | 一致 | 0.6.5–1.3.3 |  |
| 重複 ID：標記 | 一致 | 0.6.5–1.3.3 |  |
| 重複 ID：來源段落 | 一致 | 0.6.5–1.3.3 |  |
| 重複 ID：精彩片段 | 遺失或改變 | 0.6.5–0.7.5 | `boundary_refs`、`clip_reason`、`event_summary`、`kind`、`ref`… |
| 重複 ID：兩句不同的字幕 | 拒絕開啟 | 0.6.5–1.3.3 | duplicate cue id cue-0000#clip-a |
| 重複 ID：精彩片段 | 一致 | 0.8.8–1.3.3 |  |

## 缺少欄位

其餘 221 次缺少後以預設值補回，沒有其他改變。

| 情況 | 結果 | 讀檔版本 | 說明 |
|---|---|---|---|
| 缺少 media | 拒絕開啟 | 0.9.8–1.3.3 | project media must be a JSON object |
| 缺少 media_pool | 拒絕開啟 | 0.9.8–1.3.3 | video clip clip-a references missing asset asset-main |
| 缺少 video_tracks | 遺失或改變 | 0.9.8–1.3.3 | `#order`、`asset_id`、`enabled`、`gain_db`、`id`… |
| 缺少 audio_tracks | 多出未說明的值 | 0.9.8–1.3.3 | `asset_id`、`enabled`、`gain_db`、`id`、`link_group_id`… |
| 缺少 av_track_groups | 多出未說明的值 | 0.9.8–1.3.3 | `#order`、`asset_id`、`enabled`、`gain_db`、`id`… |
| 缺少 render_settings | 拒絕開啟 | 0.9.8–1.3.3 | 第 1 条字幕：字幕引用的原始字幕不在保存的来源快照中。 |
| 缺少 edit_sequence | 多出未說明的值 | 0.9.8 | `id`、`source_in_ms`、`source_out_ms`、`source_path`、`timeline_in_ms`… |
| 缺少 project_id | 拒絕開啟 | 0.9.8–1.3.3 | project_id must not be empty |
| 缺少 schema_version | 拒絕開啟 | 0.9.8–1.3.3 | unsupported project schema_version 0 |
| 缺少 media.path | 拒絕開啟 | 0.9.8–1.3.3 | StudioMedia.__init__() missing 1 required positional argument: 'path' |
| 缺少 素材.asset_id | 拒絕開啟 | 0.9.8–1.3.3 | MediaAsset.__init__() missing 1 required positional argument: 'asset_id' |
| 缺少 視訊軌.name | 拒絕開啟 | 0.9.8–1.3.3 | VideoTrack.__init__() missing 1 required positional argument: 'name' |
| 缺少 視訊軌.id | 拒絕開啟 | 0.9.8–1.3.3 | VideoTrack.__init__() missing 1 required positional argument: 'id' |
| 缺少 視訊片段.source_out_ms | 遺失或改變 | 0.9.8–1.3.3 | `source_out_ms`、`timeline_out_ms` |
| 缺少 視訊片段.id | 拒絕開啟 | 0.9.8–1.3.3 | VideoClip.__init__() missing 1 required positional argument: 'id' |
| 缺少 音訊軌.name | 拒絕開啟 | 0.9.8–1.3.3 | AudioTrack.__init__() missing 1 required positional argument: 'name' |
| 缺少 音訊軌.id | 拒絕開啟 | 0.9.8–1.3.3 | AudioTrack.__init__() missing 1 required positional argument: 'id' |
| 缺少 音訊片段.linked_video_clip_id | 多出未說明的值 | 0.9.8–1.3.3 | `#order`、`asset_id`、`enabled`、`gain_db`、`id`… |
| 缺少 音訊片段.id | 拒絕開啟 | 0.9.8–1.3.3 | AudioClip.__init__() missing 1 required positional argument: 'id' |
| 缺少 分組.video_track_id | 多出未說明的值 | 0.9.8–1.3.3 | `#order`、`asset_id`、`enabled`、`gain_db`、`id`… |
| 缺少 分組.id | 拒絕開啟 | 0.9.8–1.3.3 | AVTrackGroup.__init__() missing 1 required positional argument: 'id' |
| 缺少 分組.audio_track_id | 多出未說明的值 | 0.9.8–1.3.3 | `#order`、`asset_id`、`enabled`、`gain_db`、`id`… |
| 缺少 字幕.speaker_id | 拒絕開啟 | 0.9.8–1.3.3 | 第 1 条字幕：字幕引用的说话人不在工程名册中。 |
| 缺少 字幕.text | 拒絕開啟 | 0.9.8–1.3.3 | StudioCue.__init__() missing 1 required positional argument: 'text' |
| 缺少 字幕.start_ms | 拒絕開啟 | 0.9.8–1.3.3 | StudioCue.__init__() missing 1 required positional argument: 'start_ms' |
| 缺少 字幕.end_ms | 拒絕開啟 | 0.9.8–1.3.3 | StudioCue.__init__() missing 1 required positional argument: 'end_ms' |
| 缺少 字幕.id | 拒絕開啟 | 0.9.8–1.3.3 | StudioCue.__init__() missing 1 required positional argument: 'id' |
| 缺少 說話人.name | 遺失或改變 | 0.9.8–1.3.3 | `name` |
| 缺少 說話人.id | 拒絕開啟 | 0.9.8–1.3.3 | StudioSpeaker.__init__() missing 1 required positional argument: 'id' |
| 缺少 樣式.id | 拒絕開啟 | 0.9.8–1.3.3 | SubtitleStyle.__init__() missing 1 required positional argument: 'id' |
| 缺少 edit_sequence.segments | 遺失或改變 | 0.9.8–1.3.3 | `#order`、`boundary_refs`、`category`、`clip_reason`、`context_in_ms`… |

## 檔案編碼

| 情況 | 結果 | 讀檔版本 | 說明 |
|---|---|---|---|
| UTF-8 有 BOM | 一致 | 0.6.5–1.3.3 |  |
| UTF-8 CRLF 換行 | 一致 | 0.6.5–1.3.3 |  |
| 全部以 \u 轉義 | 一致 | 0.6.5–1.3.3 |  |
| 單行緊密 JSON | 一致 | 0.6.5–1.3.3 |  |
| UTF-16 | 拒絕開啟 | 0.6.5–0.8.8 | could not read project scripts.2byteproj: 'utf-8' codec can't decode byte 0xff in position 0: invalid start by |
| GB18030 | 拒絕開啟 | 0.6.5–1.3.3 | could not read project scripts.2byteproj: 'utf-8' codec can't decode byte 0xb7 in position 1146: invalid start |
| Big5（以 ? 取代無法表示的字） | 拒絕開啟 | 0.6.5–1.3.3 | could not read project scripts.2byteproj: 'utf-8' codec can't decode byte 0xc1 in position 1146: invalid start |
| 夾雜無效位元組 | 拒絕開啟 | 0.6.5–1.3.3 | could not read project scripts.2byteproj: 'utf-8' codec can't decode byte 0xff in position 11484: invalid star |
| UTF-16 | 一致 | 0.9.8–1.3.3 |  |

## 附件損壞

| 附件 | 旁邊有完整 .bak | 結果 | 讀檔版本 | 訊息 |
|---|---|---|---|---|
| 遺失一個附件 | 沒有 | 拒絕開啟 | 1.2.2–1.3.3 | 工程缺少识别证据附件 |
| 遺失全部附件 | 沒有 | 拒絕開啟 | 1.2.2–1.3.3 | 工程缺少识别证据附件 |
| 附件被截短 | 沒有 | 拒絕開啟 | 1.2.2–1.2.3 | Compressed file ended before the end-of-stream marker was reached |
| 附件翻轉一個位元 | 沒有 | 拒絕開啟 | 1.2.2–1.2.3 | CRC check failed |
| 附件換成另一份有效內容 | 沒有 | 拒絕開啟 | 1.2.2–1.3.3 | 识别证据摘要不符 |
| 附件是空檔 | 沒有 | 拒絕開啟 | 1.2.2–1.3.3 | 识别证据摘要不符 |
| 工程檔裡的摘要被改 | 沒有 | 拒絕開啟 | 1.2.2–1.3.3 | 识别证据引用无效 |
| 遺失一個附件 | 有 | 拒絕開啟 | 1.2.2–1.2.3 | 工程缺少识别证据附件 |
| 遺失全部附件 | 有 | 拒絕開啟 | 1.2.2–1.2.3 | 工程缺少识别证据附件 |
| 附件被截短 | 有 | 拒絕開啟 | 1.2.2–1.2.3 | Compressed file ended before the end-of-stream marker was reached |
| 附件翻轉一個位元 | 有 | 拒絕開啟 | 1.2.2–1.2.3 | CRC check failed |
| 附件換成另一份有效內容 | 有 | 拒絕開啟 | 1.2.2–1.3.3 | 识别证据摘要不符 |
| 附件是空檔 | 有 | 拒絕開啟 | 1.2.2–1.3.3 | 识别证据摘要不符 |
| 工程檔裡的摘要被改 | 有 | 拒絕開啟 | 1.2.2–1.3.3 | 识别证据引用无效 |
| 附件被截短 | 沒有 | 拒絕開啟 | 1.3.1–1.3.3 | 识别证据附件损坏 |
| 附件翻轉一個位元 | 沒有 | 拒絕開啟 | 1.3.1–1.3.3 | 识别证据附件损坏 |
| 遺失一個附件 | 有 | 一致 | 1.3.1–1.3.3 |  |
| 遺失全部附件 | 有 | 一致 | 1.3.1–1.3.3 |  |
| 附件被截短 | 有 | 拒絕開啟 | 1.3.1–1.3.3 | 识别证据附件损坏 |
| 附件翻轉一個位元 | 有 | 拒絕開啟 | 1.3.1–1.3.3 | 识别证据附件损坏 |

## 存檔中斷與磁碟已滿

| 情況 | 次數 | 主檔的內容 | 結果 |
|---|---|---|---|
| 升級存檔在每一次磁碟操作前中斷 | 56 | 舊工程 52、新工程 4 | 一致 56 |
| 升級存檔在每一次磁碟操作時磁碟已滿 | 56 | 舊工程 47、新工程 9 | 一致 56 |

## 原檔、兩個程式、自動存檔、撤銷歷史、策略原型

| 階段 | 結果 | 次數 | 版本 | 訊息或欄位 |
|---|---|---|---|---|
| 升級前的原檔還在不在 | 第 2 次存檔後原檔已不存在 | 34 | 0.6.5–1.3.3 |  |
| 兩個程式先後存同一個檔案 | 覆寫，對方內容只剩備份 | 14 | 0.6.5–1.3.0 |  |
| 兩個程式先後存同一個檔案 | 拒絕覆寫並說明 | 3 | 1.3.1–1.3.3 | 磁盘上的工程已被更改或移除。当前修改已保留。 |
| 自動存檔跨版本復原 | 遺失或改變 | 4 | 0.6.5–0.7.5、1.3.3 | `is_host`、`hidden` |
| 自動存檔跨版本復原 | 一致 | 43 | 0.6.5–1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：沒有衝突：舊版改的是別的句子 | 拒絕並保留現狀 | 4 | 1.2.3、1.3.3 | 字段已在历史之外改变，未覆盖当前内容 |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版改了同一句 | 拒絕並保留現狀 | 4 | 1.2.3、1.3.3 | 字段已在历史之外改变，未覆盖当前内容 |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版刪掉前一句，位置前移，文字不同 | 拒絕並保留現狀 | 4 | 1.2.3、1.3.3 | 字段已在历史之外改变，未覆盖当前内容 |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版刪掉前一句，位置前移，兩句文字相同 | 撤銷到錯的字幕 | 4 | 1.2.3、1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版在前面插入一句，位置後移，兩句文字相同 | 撤銷到錯的字幕 | 4 | 1.2.3、1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版插入一句，再撤銷刪除 | 正確撤銷 | 5 | 1.2.3、1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：沒有衝突：舊版改的是別的句子 | 正確撤銷 | 1 | 1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版改了同一句 | 正確撤銷 | 1 | 1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版刪掉前一句，位置前移，文字不同 | 正確撤銷 | 1 | 1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版刪掉前一句，位置前移，兩句文字相同 | 正確撤銷 | 1 | 1.3.3 |  |
| 舊版改過之後，新版使用保存的撤銷歷史：舊版在前面插入一句，位置後移，兩句文字相同 | 正確撤銷 | 1 | 1.3.3 |  |
| 新版工程交給舊版修改，再回到最新版 | 一致 | 64 | 1.3.3 |  |
| 降級副本：給舊版修改，再接回新版 | 一致 | 180 | 0.6.5–1.3.1 | 撤銷歷史：內容在舊版改過，歷史已封存，沒有接回 |
| 升級前快照：原檔與附件之後還在不在 | 一致 | 3 | 0.6.5、1.2.3、1.3.1 | 快照沒有變動，重複建立得到同一份 |
| 每個歷史節點各自恢復成獨立工程 | 一致 | 20 | 1.2.2–1.2.3、1.3.1、1.3.3 |  |

## 長期反覆

| 路線 | 工程 | 輪數 | 漂移的值 | 歷史拒絕撤銷（舊版改過） | 內容 位元組 | 歷史 位元組 | 歷史節點 |
|---|---|---|---|---|---|---|---|
| 同一版反覆（1.3.3） | old_history | 129 | 0 | 0 | 13855 → 20680 | 2 → 384894 | 0 → 516 |
| 同一版反覆（1.3.3） | animation | 124 | 0 | 0 | 17382 → 24578 | 2 → 383165 | 0 → 496 |
| 同一版反覆（1.2.3） | old_history | 97 | 0 | 0 | 13832 → 20646 | 2 → 295953 | 0 → 388 |
| 同一版反覆（1.2.3） | animation | 95 | 0 | 0 | 17359 → 24544 | 2 → 299835 | 0 → 380 |
| 無保存歷史的版本輪替（0.6.5 → 1.2.1） | old_history | 315 | 0 | 0 | 12388 → 18789 | 2 → 2 | 0 → 0 |
| 無保存歷史的版本輪替（0.6.5 → 1.2.1） | animation | 273 | 0 | 0 | 15636 → 22380 | 2 → 2 | 0 → 0 |
| 有保存歷史的版本輪替（1.2.2 → 1.3.1） | old_history | 78 | 0 | 0 | 13832 → 20646 | 2 → 232441 | 0 → 312 |
| 有保存歷史的版本輪替（1.2.2 → 1.3.1） | animation | 75 | 0 | 0 | 17359 → 24544 | 2 → 231086 | 0 → 300 |
| 新舊往返（1.3.1 ⇄ 1.0.2） | old_history | 88 | 0 | 43 | 13832 → 20617 | 2 → 139645 | 0 → 176 |
| 新舊往返（1.3.1 ⇄ 1.0.2） | animation | 77 | 0 | 38 | 17359 → 24544 | 2 → 127427 | 0 → 156 |
| 新舊往返（1.3.3 ⇄ 1.3.2） | old_history | 74 | 0 | 0 | 13855 → 20669 | 2 → 221136 | 0 → 296 |
| 新舊往返（1.3.3 ⇄ 1.3.2） | animation | 72 | 0 | 0 | 17382 → 24567 | 2 → 224390 | 0 → 288 |

600 句字幕整段平移再撤銷，每輪存檔一次：

| 版本 | 輪數 | 內容 位元組 | 歷史 位元組 | 歷史／內容 |
|---|---|---|---|---|
| 1.2.1 | 6 | 724913 | 2 | 0.0 |
| 1.2.2 | 6 | 724943 | 3370870 | 4.6 |
| 1.3.1 | 6 | 724943 | 3370870 | 4.6 |
| 1.3.3 | 6 | 724966 | 3370870 | 4.6 |
