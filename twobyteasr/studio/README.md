# studio：工作台畫面

這裡是「兔白字幕 Studio」（工作台）的畫面層：頁面、面板、時間軸元件、影片畫布與快捷鍵。工程資料在 `projects/`，時間換算與可撤銷的編輯指令在 `timeline/`，播放器與時鐘在 `playback/`。

## 頁面怎麼組成

`studio_ui.SubtitleStudioPage` 是整個工作台頁面。主視窗第一次用到時才建立（`app/ui.py` 的 `MainWindow.studio_page` 屬性），啟動後約 2.5 秒會先在背景 import 這個模組。

頁面本身持有四個物件：

| 物件 | 檔案 | 負責 |
| --- | --- | --- |
| `StudioSession` | `projects/studio_session.py` | 目前的工程、撤銷堆疊、選取 |
| `StudioProjectController` | `projects/studio_project_controller.py` | 開啟、儲存、恢復、關閉工程 |
| `StudioCueController` | `studio_cue_controller.py` | 字幕選取與修改、Q／W、接收狀態變化並排程自動儲存 |
| `StudioStyleController` | `caption_style/studio_style_controller.py` | 字幕樣式與動效 |

畫面元件由 `studio_workspace.StudioWorkspaceBuilder` 建立並接好訊號（時間軸的剃刀、時間編輯等訊號在 `build()` 裡連到控制器）。

頁面另外由 13 個混入（mixin）分工，每個檔案負責一塊功能：

| 混入 | 檔案 | 負責 |
| --- | --- | --- |
| `StudioHubMixin` | `studio_hub.py` | 工程庫（專案列表）與偏好設定 |
| `StudioProjectFlowMixin` | `studio_project_flow.py` | 開啟／切換／關閉工程、拖入檔案 |
| `StudioMediaFlowMixin` | `studio_media_flow.py` | 匯入素材、探測、匯入字幕、波形、重新辨識 |
| `RecognitionRoleRow`、`LanguageBadges` | `recognition_role_rows.py` | 「識別字幕」彈窗左欄的三行模型（logo、角色、模型名與支援語言、就緒狀態） |
| `StudioVideoFlowMixin` | `studio_video_flow.py` | 影片軌、變形、多軌預覽、自動剪氣口 |
| `StudioPlaybackFlowMixin` | `studio_playback_flow.py` | 播放、暫停、seek、音量與速度 |
| `StudioEditAssemblyMixin` | `studio_edit_assembly.py` | 入點／出點、標記、精華候選 |
| `StudioCanvasEditMixin` | `studio_canvas_edit.py` | 在畫面上直接編輯字幕 |
| `StudioStylePanelMixin` | `caption_style/studio_style_panel.py` | 樣式檢視器 |
| `StudioAssFlowMixin` | `studio_ass_flow.py` | ASS 預覽與「導出字幕」對話框 |
| `StudioAdvancedFlowMixin` | `studio_advanced_flow.py` | 進階 LIVE 預覽 |
| `StudioAIFlowMixin` | `studio_ai_flow.py` | AI 字幕設計面板 |
| `StudioReviewMixin` | `studio_review_ui.py` | 審核（品質檢查結果）介面 |
| `StudioSentenceRefineMixin` | `studio_sentence_refine_ui.py` | AI 斷句／句內節奏 |

## 常改的地方

| 想改 | 從哪裡開始 |
| --- | --- |
| 時間軸的外觀、滑鼠與鍵盤行為 | `studio_timeline.py` 的 `WaveformTimeline`（狀態、`paintEvent`、靜態畫面快取）；2026-12-06 起各部分拆在同目錄的 `timeline_*.py` mixin：座標 `timeline_geometry`、字幕索引 `timeline_caption_index`、視窗與跟隨 `timeline_viewport`、影音軌 `timeline_media_lanes`／`timeline_waveform_lanes`、繪製 `timeline_paint`、命中 `timeline_hit_testing`、選取 `timeline_selection`、行內改字 `timeline_inline_edit`、滑鼠 `timeline_pointer_press`／`timeline_pointer_motion`、鍵盤 `timeline_keyboard`、局部重畫 `timeline_static_damage`、平移捲動 `timeline_static_pan`、波紋後先平移再精確重畫 `timeline_static_ripple`、縮放預覽 `timeline_static_zoom`；軌道繪製在 `studio_video_track.py`、`studio_track_header.py` |
| 字幕列表 | `studio_cue_table.py`；雙擊行內改字 `cue_list_inline_edit.py` |
| 影片畫面與字幕疊加 | `studio_video_canvas.py` 的 `MpvCanvas`（建構、播放器啟動與恢復）；2026-12-07 起其餘拆在同目錄的 `canvas_*.py` mixin：疊加層 `canvas_overlays`、載入／換源／空隙 `canvas_media_binding`、原生視窗範圍 `canvas_native_region`、播放時鐘與時間域 `canvas_clock`、跟隨播放器 `canvas_reconcile`、跳轉與逐幀 `canvas_seek`、播放／暫停／速度 `canvas_transport`；播放狀態（暫停、播放、空隙、待切、等跳轉）由 `playback/transport_coordinator.py` 統一持有 |
| 章節嚮導（分章、外觀、位置） | 視窗 `chapter_wizard.py`，三步各一個檔案：`chapter_wizard_split.py`、`chapter_wizard_look.py`、`chapter_wizard_place.py`。分章來源：AI 在 `chapter_plan_ai.py`；「本机分析」在 `chapter_content.py`（轉接 `media/understanding`，不含 Qt），重點清單在 `chapter_wizard_moments.py` |
| 文稿粗剪（剪輯助手的三步） | 面板 `rough_cut_ui.py`，標記與剪口 `ai_rough_cut.py`、`rough_cut_timeline.py`，動作在 `studio_video_flow.py`。「这 N 处先别剪」：清單 `rough_cut_reminders.py`，判斷 `rough_cut_guard.py`（轉接 `media/understanding`，不含 Qt）；只提醒，按「保留」才取消標記。「让 AI 看一遍…」：報價與讀取 `ai_reading.py`（不含 Qt），同意畫面 `ai_reading_consent.py`；沒按「同意并发送」就不送出任何東西 |
| 不擋畫面的工作（分析、AI 請求） | `background_job.py` 的 `BackgroundJob` |
| 快捷鍵 | 定義在 `shortcut_registry.py`，派送在 `studio_ui.py` 的 `_dispatch_shortcut_sequence`，Windows 原生按鍵過濾在 `studio_shortcuts.py` |
| 工具列排版 | `studio_toolbar_layout.py` |
| 批量替換、AI 清理、應用術語庫（三個視窗共用預覽與套用） | `studio_find_replace.py`、`studio_text_tools.py` |
| 開啟工程後的「就緒」等待與首幀 | `studio_readiness.py` |
| 只重新識別入點到出點這一段（右鍵選單、彈窗範圍模式、完成後整段替換） | `studio_range_recognition.py`；規則在 `recognition/range_recognition.py`，撤銷指令在 `timeline/range_replace.py` |

## 不能破壞的事

- 畫面元件只發訊號，修改工程一律經過 `timeline/` 的可撤銷指令。
- 播放時間只來自 `PlaybackClock`；不要在畫面裡另存一份播放位置。
- 關閉頁面要走 `begin_close_page` 的流程（先停音訊、分離播放器，再由背景執行緒寫完自動儲存並關閉 mpv），不要直接結束程式。
