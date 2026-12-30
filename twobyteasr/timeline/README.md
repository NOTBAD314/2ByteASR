# timeline：時間怎麼算、編輯怎麼落地

這裡放工作台時間軸背後的資料與規則，不放畫面。滑鼠、鍵盤與繪製在 `studio/studio_timeline.py`（`WaveformTimeline`），它只發出訊號，真正改工程的是這裡的指令。

## 時間單位

| 在哪裡 | 單位 | 例子 |
| --- | --- | --- |
| 存進工程檔的時間 | **整數毫秒** | `StudioCue.start_ms / end_ms`（`projects/studio_project.py`）、片段的 `*_in_ms / *_out_ms` |
| 播放器與 seek 訊號 | 浮點秒 | `seek_requested = Signal(float)`、`playback/studio_mpv.py` 的 `MpvController.seek` |
| 播放時鐘與媒體時間對照 | 浮點毫秒 | `playback/playback_clock.py` 的 `PlaybackClock`、`media_time.MediaTimeMapping` |
| 需要精確換算時 | `Fraction`（秒） | `clip_time_mapper.project_to_source_exact`、`caption_frame_time` |
| 輸出 ASS | 百分之一秒 | `caption_frame_time.ass_frame_ms` |
| 辨識流程交進來的字幕 | 浮點秒 | 在 `projects/studio_project.py` 的 `project_from_runtime_cues` 轉成整數毫秒 |

所有會刪除或切開時間的編輯都用半開區間 `[start, end)`。

## 三種時間座標

1. **來源媒體時間**：每個素材自己的毫秒數。
2. **工程（時間軸）時間**：剪輯後時間軸上的毫秒數，播放時鐘以它為準。
3. **串流時間戳／取樣位置**：解碼器看到的 PTS 與音訊取樣索引；FLV 常見音訊從 21 ms、視訊從 998 ms 起算，所以不能直接當成來源時間。`media_time.MediaTimeMapping` 專門處理這一步，資料存在 `studio_state['media_time_mapping']`。

字幕存在哪一種時間裡，看 `project.render_settings['_cue_domain']`：

- 沒有這個欄位（舊工程）：字幕存在來源時間，畫面上顯示的是 `studio_edit_sequence.projected_cues` 投影後的結果；時間編輯要用 `map_timing_to_source` 換回來源時間。
- `'timeline'`：字幕直接存在工程時間（`studio_caption_timeline.independent_captions`）。舊工程開啟時由 `ensure_independent_captions` 一次性轉換，原始位置保存在 `studio_state['caption_timeline']` 的收據裡（`caption_source_receipts.py`）。

## 換算函式

| 要做什麼 | 用哪個 |
| --- | --- |
| 某個片段：工程時間 ↔ 來源時間（多軌播放、匯出、波形、縮圖） | `clip_time_mapper.project_to_source` / `source_to_project` / `map_project_time` |
| 主影片序列：工程時間 ↔ 來源時間、產生 mpv EDL | `studio_sequence_mapper.timeline_to_source` / `source_to_timeline` / `export_source_slices` / `write_mpv_edl` |
| 字幕顯示：依序列投影字幕 | `studio_edit_sequence.projected_cues`、`map_timing_to_source` |
| 對齊到影格 | `caption_frame_time` |

公式（`clip_time_mapper.py` 開頭）：`來源時間 = 來源入點 + (工程時間 − 時間軸入點) × 播放速率`。新程式不要自己再寫一份換算；目前仍有幾處重複實作（見 [程式碼地圖](../../docs/CODE_MAP.md) 的「還沒拆開的地方」）。

## 編輯與撤銷

- 撤銷堆疊是 `SubtitleStudioPage` 建立的一個 `QUndoStack`（上限 500），存成 `StudioSession.undo_stack`。開啟工程時會清空。
- 一次編輯的路徑：控制器或混入 `push` 一個 `QUndoCommand` → `redo()` 呼叫 `studio_commands._commit_mutation` → `projects/studio_runtime_state.py` 的交易（每個資料面向先存快照，失敗就還原、驗證、遞增版本）→ 發出 `StateDelta` → 工作台更新畫面並排程自動儲存。
- 指令分類：

  | 檔案 | 指令 |
  | --- | --- |
  | `studio_commands.py` | 字幕欄位（`SetCueFieldsCommand`，連續打字會合併）、拆分／合併／刪除／新增、區間與批次時間 |
  | `studio_edit_commands.py` | 主影片序列（V1）的剃刀、波紋、產生與還原 |
  | `generated_cut_captions.py` | 產生剪輯與返回完整錄影時字幕怎麼走：被剪掉或縮短的整句原文存在 `studio_state['generated_edit_caption_stash']`，每次都從整段錄影的字幕重新剪，剪輯裡改過的內容寫回原句（規則見檔案開頭） |
  | `left_out_captions.py` | 收在上面那個 stash 裡的字幕怎麼跟上全片的變動：剪輯期間合併或刪除說話人、簡繁轉換，還有每句自己的譯文 |
  | `set_aside_captions.py` | 被忽略的說話人：記下這段期間全片做過的剪輯，恢復時讓收起來的字幕走過同樣的剪輯；也負責查出某位說話人的字幕現在歸誰 |
  | `studio_clip_edit.py` | 多軌片段編輯，含波紋刪除 `ripple_ranges_command` 與播放頭編輯 `playhead_edit_command` |
  | `studio_media_commands.py`、`studio_track_delete.py`、`studio_selection.py` | 素材池與多軌、刪除軌道、跨軌選取的移動／複製／刪除 |
  | `range_replace.py` | 「只重新識別這一段字幕」的整段替換（字幕、證據、字級回執、來源快照、譯文一步撤銷） |

- **Q／W**：`trim_start` / `trim_end`。明确选中或指定字幕层仍改字幕边界，只有播放高亮不算明确选择。时间轴上没有画面片段时，字幕只能剪短，不会被拉长。音视频由 `studio_ripple_target` 确定播放头下的目标与时间范围，再由 `studio_clip_edit.playhead_edit_command` 一次修改可参与波纹的轨道，撤销名为 Q/W 波纹删除。锁定的音画联动保持原位。
- **收成一段后的声音**：`nest_sound` 每次从时间轴判断哪些声音属于嵌套片段（同一素材、同一时刻、同一速度，且大半在画面底下），剪切、波纹删除、拆分和移动时与画面一起走；工程文件不记录归属。用户移开的声音和锁定音轨上的声音不动。
- **有多条声音的素材收成一段**：`nest_sound.stay` 让每一条声音都留在原处。跟随画面的声音轨变成普通轨；轨上还有别的片段时，另开一条静音、音量、曲线、独奏都相同的轨。需要分开的轨若已锁定，就说明原因、不收合。
- **有多条声音的素材换到别的视频轨**：`further_sounds.take_along` 让第二条以后的声音连同各自的音量和开关一起过去；目标轨没有对应的声音轨时，开一条静音、独奏、音量都相同的。素材上“哪些视频轨已经分过声音轨”的记录只随正式的编辑改变，拖动时的预览不写，撤销时一并恢复。用户删掉的声音轨不会因为换轨再出现。
- **收成一段前后听到的一样**：关掉或隐藏的声音留在原处但保持无声，右键「启用片段」可再打开。独奏（S）和指定声音按整条声音轨计算，没有画面的声音也算在内（`audio_graph` 的 `pair_of`）。
- **独奏按钮**：S 亮不亮只问 `playback/audio_playback_graph.tracks_with_solo`，和混音用同一份判断；旧工程的 `audio_solo_track_ids` 也算在内，按一次就关掉。不要直接读 `track.soloed`。
- **标记与章节**：波纹剪切和插入定格时，时间轴标记与 `chapter_bar` 的章节随主画面移动；整段剪掉的章节移除，撤销后恢复。
- **拖动磁吸**：`studio_snap_policy` 使用 Qt 逻辑像素。同轨及全局播放头、标记、镜头切点沿用 8 px；跨轨 3 px，吸上后到 4.5 px 释放。同轨或全局目标可优先；Alt 暂时旁路。
- 吸附：`studio_group_snap.snap_group_delta`（整組移動）；時間軸元件內另有 `_snap_time` 等實作。

## 不能破壞的事

- 存檔裡的時間永遠是整數毫秒，區間是 `[start, end)`。
- 播放時間只由 `PlaybackClock` 推進；其他播放器、波形、縮圖只讀不寫。
- 會改工程的動作都要經過可撤銷的指令和狀態交易，畫面元件不直接改資料。
