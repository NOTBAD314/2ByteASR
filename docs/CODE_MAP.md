# 程式碼地圖：我要改這個功能，該去哪裡？

最後整理：2026-10-15，對應程式碼按功能分資料夾之後的位置；同日晚上補上從 `app/ui.py` 拆出去的模組（端點編輯器、首次設定對話框、視窗外框等）。每一項先寫「從哪裡開始」，再寫「一起看、不能漏」。整體結構見 [架構導覽](../ARCHITECTURE.md)，每個資料夾放什麼見 [套件地圖](../twobyteasr/README.md)。

**找不到舊檔名時**：檔名大多沒變，只是搬了資料夾，直接用檔名搜尋即可。完整的「舊位置 → 新位置」在 [模組搬移對照表](MODULE_MOVES.md)；手上有按舊路徑寫的程式或 patch，可用 `python -X utf8 scripts/module_moves.py rewrite <檔案…>` 自動改成新路徑。

下文路徑都省略開頭的 `twobyteasr/`，除非是倉庫根目錄的檔案。

---

## 首頁、進度頁、完成頁、新手教學

**從這裡開始**：`app/ui.py` 的 `MainWindow`。

- 首頁：`MainWindow._settings_page`（名稱是歷史遺留，實際就是首頁，外層是 `settings_scroll`）。首頁上的區塊：「現在先做什麼」卡片 `app/onboarding.py`（`build_card`、`NextStepCard`）、工作台入口卡 `app/home_studio_entry.py`、快速選擇列與其他首頁元件 `app/home_widgets.py`（可收合面板 `CollapsibleFrame`、選擇媒體的卡片 `MediaPickCard`、拖放檔案時的遮罩 `DropOverlay`）、辨識方案三張角色卡 `app/ui_recognition.py`。底部按鈕在 `MainWindow._action_bar`。
- 視窗外框：標題列與最小化／最大化／關閉按鈕 `app/window_chrome_widgets.py` 的 `WindowTitleBar`（拖曳還原的規則在 `app/window_constraints.py`）；主視窗裡的對話框容器（變暗背景、卡片顯示在視窗內）是 `app/modal_host_widgets.py` 的 `ModalHost`。
- 進度頁：`MainWindow._progress_page`，元件在 `app/progress_widgets.py`（執行紀錄的捲動 `append_log_html_keep_left` 也在這裡），資料整理在 `app/progress_model.py`，事件文字在 `app/recognition_status_text.py`。辨識在背景執行緒 `app/pipeline_worker.py` 的 `PipelineWorker` 裡跑，它呼叫 `recognition/service.run_media_queue`。
- 完成頁：`MainWindow._result_page`，元件在 `app/completion_widgets.py`；摘要 `app/completion_summary.py`，完成頁的字幕匯出 `exports/completion_export.py`，重試 `app/completion_retry.py` + `completion_retry_ui.py`。任務結束跳出的提示卡是 `app/completion_dialog.py` 的 `CompletionDialog`，內容由 `app/ui.py` 的 `_completion_notification_spec` 決定。
- 新手教學：`MainWindow._start_home_tour(part)` → `app/home_tour.py` 的 `start_home_tour` / `GuidedTour`，步驟在 `tutorial_steps(window, part)`（2026-10-15 起分「基礎」`basic` 與「進階」`advanced` 兩段，2026-10-21 起「繼續學進階」在同一個教學層接上）；示範工程由 `app/sample_project.py` 產生。氣泡裡的動畫 2026-10-21 起由 `app/tour_motion.py` 依目前主題現畫（`SCENES` 裡的每個名稱一段：首頁、進階與「API Key 是什麼？」圖解），沒有對應場景的名稱才退回 `assets/onboarding/tutorial/*.webp`（來源 `assets/onboarding/source/tutorial.html`）。「API Key 是什麼？」圖解視窗是 `app/api_key_explainer.py`。一次性小提示是 `app/teach_hints.py`。
- 首次設定：`app/quick_setup.py`（簡易；2026-10-21 起雲端 MOSS Pro + FireRedASR2 排第一並預設選中，沒有可用 NVIDIA 顯示卡時時間軸改 Qwen3 對齊，見 `cloud_timeline`）與 `app/guided_setup_dialog.py` 的 `GuidedSetupDialog`（自訂，每個角色與模型）。何時跳出、選完之後怎麼儲存的流程留在 `app/ui.py`：`_offer_first_run_setup` → `_open_quick_setup`／`_open_guided_setup` → `_apply_setup_choice`（經 `persist_asr_configuration` 儲存）；選完後是否接著新手教學看 `_after_quick_setup`，雲端方案的時間軸模型在教學結束後由 `_start_first_run_downloads` 開始下載。

**一起看**：頁面切換在 `MainWindow._switch_page` / `_page_changed`；介面文字要能翻譯（見下方「介面翻譯」）；樣式來自 `design/`。

**不能漏**：首頁在程式裡處處叫 settings（`_return_to_settings` 也是回首頁）。改完要在真實視窗看（`scripts/verify_onboarding_headed.py`、`scripts/verify_tour_motion_headed.py`），offscreen 測試不能證明畫面正確。

## 打開工作台、工作台的畫面

**從這裡開始**：`studio/README.md`。所有入口都走 `app/ui.py` 的 `MainWindow.open_studio_project` → `_open_subtitle_studio` → `studio/studio_ui.SubtitleStudioPage`；有工程路徑時再呼叫 `studio/studio_project_flow.open_project` → `projects/studio_project_controller.StudioProjectController.open_project_entry`。

**一起看**：工程庫畫面是 `studio/studio_hub.py`（`StudioHubMixin`）；開啟後等待首幀的流程在 `studio/studio_readiness.py`。

## 新增或修改辨識模型

本機模型牽涉的地方很多，缺一處就會出現「工坊看得到但跑不起來」：

1. **模型檔與校驗**：倉庫根目錄 `dependencies.lock.json` 的 `models`（下載路徑、必要檔案、SHA-256）。
2. **工坊卡片與排序**：`local_models/model_workshop.py` 的 `MODELS`、`CANONICAL_MODEL_ORDER`；說明文字在 `local_models/model_task_metadata.py`、`model_evaluation_metadata.py`；卡片與首頁的語言徽章在 `local_models/model_languages.py`（每個模型六種語言的支援程度與官方來源，新模型要加一筆，`tests/test_model_language_badges.py` 會檢查）。
3. **使用者可選的後端與設定鍵**：`app/ui.py` 的 `persist_asr_configuration`（後端 ID 白名單）、`ASR_API_PRESETS`；預設值在 `storage/settings.py` 的 `DEFAULT_SETTINGS["models"]`。
4. **實際執行**：根目錄新增 `<名稱>_worker.py`；在 `recognition/asr.py` 加啟動函式（參考 `_transcribe_firered_worker`），用 `asr._run_isolated_asr_worker` 管理逾時與取消。需要獨立 Python 環境時，在 `system/runtime_registry.py` 的 `RUNTIME_ROLES` 登記。
5. **方案與語言**：`recognition/recognition_plans.py`（使用者可選方案）、`recognition/recognition_choices.py`（這台電腦能不能用）、`subtitle_rules/language_rules.py` 的 `MODEL_LANGUAGE_ROLES`。
6. **打包**：`packaging/2byteasr_main.spec` 的 worker 複製清單（根目錄與 `workers/` 兩處）。

**不能漏**：worker 在自己的 Python 環境執行，只能 import `twobyteasr` 根目錄那幾個標準函式庫模組（`model_integrity`、`read_only_weights` 等）；用 `model_integrity.verify_model_files` 先驗檔再載入。

## 新增雲端辨識或文字 AI 供應商

- **雲端語音辨識**：新增一個像 `providers/mosi_asr.py` 的模組（送出、輪詢、把回應轉成列），在 `providers/cloud_api_worker.py` 的 `run` 依模型 ID 分派；需要分段或續傳時接 `providers/cloud_asr_jobs.transcribe_chunks`。結果最後轉成 `recognition/asr_schema.py` 的標準格式。
- **文字 AI（LLM）**：端點目錄在 `providers/llm_config.py` 的 `AI_SERVICE_SPECS`；呼叫介面是 `providers/ai_providers.py` 的 `AIProvider`，所有使用處透過 `provider_for_stage` 取得；HTTP 細節在 `providers/llm_adapter.py`、串流在 `provider_stream.py`、常駐排程與重試在 `provider_service.py`。
- **設定畫面**：「申請與設定 API」對話框 `providers/api_setup_dialog.py`，每家供應商要填什麼在 `providers/api_setup_catalog.py`，連線測試在 `providers/cloud_api_test.py`；圖文教學在 `docs/api-setup/`；2026-10-18 起對話框一步一頁，步驟由 `api_setup_catalog.walkthrough` 產生（每家的短名、時間與費用、手動斷好的步驟文字、官網截圖記錄都在同一檔，截圖檔在 `assets/api-setup/`，重截用 `scripts/capture_api_setup_shots.mjs`），「充值」一步仍可用 `app/guide_steps.py` 的 `topup_step` 查。首頁「AI 智能斷句設定」裡每個階段的端點編輯器是 `providers/endpoint_editor_ui.py` 的 `EndpointEditor`；它的連線測試、CLI 登入與更新、模型清單都在同一檔的背景執行緒（`ProviderConnectionTester` 等），透過同檔的 `provider_for_stage` 取得客戶端。儲存仍在 `app/ui.py` 的 `persist_ai_configuration`；沒填 Key 的步驟在開始辨識時改用本地規則（`local_without_key` → `MainWindow._run_settings_snapshot`）。2026-10-21 起這些步驟在 AI 設定裡顯示關閉並鎖住（`ui.text_ai_roles_without_key` → `MainWindow._sync_ai_switches_with_keys` → `SwitchControl.set_forced_off`，`isChecked()` 仍是保存的選擇）；開始前的「開始前請確認」在 `MainWindow._confirm_run_limits` / `_run_limit_lines`，有沒有字級時間戳看 `recognition/recognition_choices.run_disclosure()['word_timing']`。
- **金鑰**：一律經 `providers/llm_config.py`（`read_secret_value`、`save_api_keys`、`read_asr_api_key`），不要自己讀環境變數或寫檔。

**不能漏**：錯誤分類目前分散在 9 處（見「還沒拆開的地方」）；新供應商請沿用最接近的一處，不要再新增一套。名稱裡的 `asr_http_transport`、`asr_provider_snapshot` 指的是「辨識任務裡的文字 AI 步驟」，不是語音辨識引擎。

## 模型下載與下載來源

**從這裡開始**：工坊的下載視窗 `local_models/model_workshop.py` 的 `ModelDownloadDialog`。它啟動 `scripts/download_models.ps1`，腳本先用 `python -m twobyteasr.download_sources` 選來源，再用 `scripts/run_repository_download.py` 呼叫 `twobyteasr/repository_download.py` 實際下載。

- 來源模式與主機：`download_sources.py` 的 `SOURCE_MODES`、`SOURCE_HOSTS`、`resolve_artifact`。
- 自動模式的順序：`repository_download.py` 的 `SOURCE_ORDER`（ModelScope → Hugging Face 官方 → 鏡像）；額外的 ModelScope 對照在 `scripts/model_download_sources.json`。
- PyPI、Python、uv 的鏡像：`scripts/runtime_sources.json`。
- 下載暫存與清理：`local_models/model_download_cache.py`；下載自檢：`local_models/model_download_diagnostic.py`。
- 模型存放位置：`runtime_paths.py` 的 `set_model_root`、`resolve_model_dir`；設定畫面 `local_models/model_root_settings.py`（「應用設定」與「存儲管理 → 更改」都走 `save_model_download_root`）。腳本收到的位置是環境變數 `2BYTEASR_MODEL_ROOT`，建資料夾用 `New-ModelDirectory`（接受磁碟根目錄）。
- 下載前的顯卡／顯存提醒：`system/vram_check.py`（各模型門檻與來源寫在檔頭），工坊 `ModelWorkshopPage._confirm_vram`，首次設定 `app/quick_setup.py`、`app/guided_setup_dialog.py`。
- macOS：`local_models/macos_model_prepare.py`。

**不能漏**：`download_sources.py`、`repository_download.py` 會在其他 Python 環境被直接執行，必須留在 `twobyteasr/` 根目錄、只用標準函式庫。

## 斷句、標點、數字

- **斷句**：`subtitle_rules/grouping.py` 的 `group_subtitles`（真正的斷句；`segmentation.group_subtitles` 只是轉接）；提示詞與批次大小在 `grouping_request.py`；斷點修補在 `segmentation.py`、`segmentation_alignment.py`；英語 `english_segmentation.py`；日語文節 `japanese_morphology.py`；過長字幕重切在 `timing.repair_overlong_cues_from_source`。工作台裡的 AI 斷句是 `subtitle_rules/sentence_refine.py` + `studio/studio_sentence_refine_ui.py`。
- **標點**：辨識時清掉標點在 `text_rules.clean_subtitle_text`；預覽、壓制與所有匯出的標點風格在 `subtitle_rules/punctuation_style.py`（`style_cues`，不改字幕原文）；工作台裡的選擇畫面 `studio/studio_punctuation.py`。
- **簡體 / 繁體**（2026-10-19）：轉換表與比對 `subtitle_rules/chinese_script.py`（`to_traditional`、`to_simplified`、`fold`、`project_script`、`for_project`；資料 `locales/zh-Hant-subtitles.json`、`zh-Hans-subtitles.json`，由 `scripts/make_zh_hant_subtitles.py` 用 OpenCC 產生）；辨識交付前轉換在 `recognition/pipeline_runtime.complete_media_run`；工作台工具列「簡繁」與可撤銷的整個工程轉換在 `studio/studio_chinese_script.py`；繁體工程的詞庫比對走 `TermResolver(..., script=...)`。見 [ADR 0132](adr/0132-traditional-chinese-subtitles-converted-at-delivery.md)。
- **數字**：`subtitle_rules/number_fidelity.py`（`format_numbers`、`preference`），由 `text_rules.normalize_chinese_numbers`、`apply_editorial_segment_rules` 與 `polishing.py` 呼叫。
- **其他文字整理**：`text_rules.normalize_output_text`、`cue_cleanup.py`（短句、懸空字合併）、`stutter_cleanup.py`、`intra_phrase_spacing.py`。

**不能漏**：這些模組多數從 `subtitle_core` `import *`，彼此有歷史循環（見「還沒拆開的地方」）；新增函式後要在 `tests/test_module_layout.py` 那類測試確認正式載入順序下仍能取得。會影響輸出的規則版本要進快取簽名（`recognition/cache.py`）。

## 詞庫、詞庫校對、批量替換

- **詞庫資料**：學到的詞存在使用者資料夾 `learned_game_terms.json`，讀寫在根目錄 `subtitle_core.py`（`add_learned_mapping` 等）；內建遊戲設定 `game_profiles.json`；參考詞表 `lexicons/`。
- **術語庫頁面（2026-10-17 改版：「我的詞庫」「線上詞庫」兩個分頁）**：版面在 `glossary/main_ui_glossary.py` 的 `TermLibraryDialog._build`；收不常用按鈕的小彈出層 `glossary/glossary_page_parts.py`（`ActionPopup`）；線上詞庫分頁 `glossary/glossary_hub_ui.py` 的 `HubPanel`；這一頁的樣式 `design/glossary_page_qss.py`。
- **術語庫頁面**：主視窗的術語庫頁外殼是 `glossary/term_library_ui.py` 的 `TermLibraryPage`（同檔還有選本批詞庫的 `GlossaryPickerDialog`），內容在 `glossary/main_ui_glossary.py`（匯入預覽 `preview_term_import`，逐行解析 `glossary/glossary_input.py`）、智慧建詞 `glossary/main_ui_smart_glossary.py` + `smart_glossary.py`、聯網更新 `glossary_skill.py` + `glossary_skill_ui.py`、完整建庫 `glossary_build.py`。
- **啟用哪些詞庫**：設定 `glossary.enabled_glossary_ids`；任務開始時由 `glossary/terminology.snapshot_glossaries` 凍結成快照，`TermResolver` 做最長匹配。
- **辨識時的替換**：`glossary/terminology.apply_to_segments`（辨識流程中跑兩次）；雲端校對拿到詞庫與證據在 `subtitle_rules/polishing.py`。
- **工作台詞庫校對**：頁面 `glossary/glossary_proofread.py` → `glossary/studio_glossary_service.preview_glossary_correction`（沿用 `polishing.call_correction_api` 與 `TermResolver`）→ `glossary/studio_glossary_review.py` 產生建議 → 套用時用 `timeline/studio_commands.BatchReplaceTextCommand`。
- **批量替換**：`studio/studio_find_replace.py` 的 `replace_all`、`apply_occurrences`（同樣用 `BatchReplaceTextCommand`）；手動修改學到的詞由 `glossary/glossary_learning.py` 記錄。視窗（2026-10-21 起沒有分頁）：`FindReplaceDialog`（批量替換）、`AiCleanupDialog`（字幕列表「AI 清理」）、`GlossaryReviewDialog`（完成頁的重試與按目前詞庫重新校對），共用預覽與套用的 `_TextPreviewDialog`。

**不能漏**：替換規則目前有三代並存（見「還沒拆開的地方」）。新的替換一律接 `terminology.TermResolver`，並經可撤銷指令寫回工程。

## 字幕時間映射、Q／W、撤銷重做

**從這裡開始**：[時間軸說明](../twobyteasr/timeline/README.md)（時間單位、三種座標、換算函式、指令流程都在裡面）。

- 時間換算：`timeline/clip_time_mapper.py`、`timeline/studio_sequence_mapper.py`、`timeline/media_time.py`、`timeline/studio_edit_sequence.projected_cues`。
- 可撤銷指令：`timeline/studio_commands.py`、`studio_edit_commands.py`、`studio_clip_edit.py`；狀態交易 `projects/studio_runtime_state.py`。
- Q／W：`studio/shortcut_registry.py`（按鍵定義）→ `studio/studio_ui.py` 的 `_trim_to_playhead` → `studio/studio_cue_controller.trim_to_playhead`（字幕）或 `studio/studio_video_flow._ripple_video_to_playhead`（影片，波紋刪除）。
- 時間軸畫面與滑鼠：`studio/studio_timeline.py` 的 `WaveformTimeline`。
- 片段之間的轉場（2026-10-17 起有推移模糊、甩鏡等效果）：資料與取樣 `timeline/studio_transitions.py`（`set_transition`、`transition_windows`、`transition_effect`），唯一的畫法 `playback/transition_looks.py`（預覽、播放執行緒、導出共用），面板與選單 `studio/studio_transition_ui.py`；見 [ADR 0130](adr/0130-video-transition-looks-shared-painter-and-look-field.md)。

**不能漏**：存檔時間是整數毫秒、區間 `[start, end)`；播放位置只來自 `PlaybackClock`；吸附目前有五處實作，改吸附行為要一起看（見「還沒拆開的地方」）。

## 工程儲存、自動儲存、舊工程相容

- **資料模型與存讀**：`projects/studio_project.py` 的 `SubtitleProject`、`save_project`（先備份舊檔再原子替換）、`load_project`、`from_dict`（`PROJECT_SCHEMA_VERSION = 1`，不同版本直接拒絕）。
- **開啟、儲存、恢復的流程**：`projects/studio_project_controller.py` 的 `open_project_entry`、`save`、`_resolve_project_recovery`（自動儲存恢復的詢問）。
- **自動儲存**：`studio/studio_ui.py` 的 `_schedule_autosave` → `_autosave` → 背景執行緒；時間規則 `projects/autosave_deadline.py`；檔案位置 `studio_project.autosave_path`。
- **未儲存提醒**：`projects/project_dirty_guard.py`。
- **舊工程相容**：沒有版本遷移器，而是在載入時逐項修補：`SubtitleProject.validate`（舊單一媒體、補 V1 軌道、字型身分、說話人名稱）、`timeline/studio_edit_sequence.ensure_edit_sequence`、開啟時的 `timeline/studio_caption_timeline.ensure_independent_captions`（字幕轉成工程時間並保留來源收據）。

**不能漏**：工程格式是使用者資料契約，不要改欄位語意；有幾處會繞過工作台直接寫工程檔（詞庫校對、工程庫、辨識恢復、匹配文稿、示範工程），改存檔規則時要一起檢查。

## 軟體主題、字幕樣式、輸出渲染

- **軟體配色與介面樣式**：主題定義 `design/ui_theme.py`（`ThemeDefinition`、`THEMES`、`DEFAULT_THEME_KEY`）→ 套用 `design/theme_manager.apply_application_theme` → 各區塊 QSS 在 `design/*_qss.py`、`design/main_ui_theme.py`、`design/studio_theme.py`、`design/timeline_theme.py`；外觀選擇畫面 `design/theme_gallery.py`。依 [ADR 0119](adr/0119-themes-are-tokens-plus-traits-not-key-branches.md)，不要寫「主題名稱等於某某」的分支。
- **字幕外觀（手動）**：樣式配方 `caption_style/style_recipe.py`（`StyleRecipe`）、內建與自訂預設 `style_presets.py`、樣式庫 `style_library.py`、每條字幕最終外觀 `style_resolution.resolve_cue_visual`；工作台的樣式面板 `caption_style/studio_style_controller.py`、`studio_style_panel.py`、`studio_style_widgets.py`；字型 `font_system.py`、`font_metadata.py`；效果 DSL `effect_dsl.py`；動效庫 `motion_library.py`。
- **AI 字幕主題**：`caption_design/web_theme.py`（`WebThemeDocument`、`import_theme_archive`）、產生流程 `authored_generation.py`、AI 建議 `studio_ai.py`；工作台面板 `studio/studio_ai_flow.py`。
- **輸出渲染**：ASS 編譯 `rendering/ass_compiler.py`（`compile_ass`）、Remotion 渲染 `rendering/advanced_renderer.py`（`AdvancedRendererBackend`）與常駐服務 `rendering/renderer_service.py`、LIVE 預覽 `rendering/advanced_live_renderer.py` 與 `rendering/visual_runtime.py`；Node 端在倉庫根目錄 `renderer/`。壓制成片的 ffmpeg 指令在 `exports/studio_render.py` 的 `build_render_command`。

**不能漏**：預覽（LIVE）與成片（Remotion／ffmpeg）是兩套渲染，視覺改動要兩邊都測，並在真實視窗看像素（見 [檢查方法](VERIFICATION.md)）。

## 匯出

- 字幕檔：「導出字幕」→ `studio/studio_ass_flow.py` 的 `export_subtitles` → `exports/studio_export_ui.SubtitleExportDialog`（對話框自己寫入並顯示結果頁；格式卡片、分段選擇、短路徑、檔案預覽在 `exports/subtitle_export_widgets.py`，預覽檔名來自 `studio_subtitle_export.planned_subtitle_files`）→ `exports/studio_subtitle_export.export_subtitle_artifacts` / `export_language_layers`。
- 說話人管理：`studio/studio_speaker_manager.py` 的 `SpeakerManagerDialog`（一人一張卡，卡片在 `studio/studio_speaker_cards.py`）；用途「主要 / 遊戲聲 / 忽略」→ `recognition/speaker_recovery.apply_candidate_role`；批量整理 → `projects/speaker_organization.organization_command`。
- 壓制成片：`exports/studio_export_ui.py` 的匯出工作區 → `exports/studio_render.run_render_job`（佇列 `studio_render_queue.py`）；輸出前驗證 `exports/export_validation.py`。
- 單幀 `exports/frame_export.py`；音訊混音 `exports/audio_export.py`、`playback/audio_graph.py`。

## 播放器與音訊

`playback/studio_mpv.py`（mpv 子程序與 IPC）、`playback/playback_clock.py`（唯一的播放時鐘）、`playback/audio_engine.py`（音訊引擎，另開程序）。播放器與時鐘由 `studio/studio_video_canvas.MpvCanvas` 持有；關閉流程在 `studio/studio_ui.begin_close_page`。

## 介面翻譯

根目錄 `i18n.py`（`tr`、`translate`、`apply_ui_language`、`save_language`）與 `i18n_widgets.py`；翻譯檔在 `locales/`，規則見 [locales/README.md](../twobyteasr/locales/README.md)。新增介面字串後執行 `python scripts/i18n_locales.py missing` 找缺的翻譯；繁體中文由 `scripts/make_zh_hant.py` 產生，不要手改。辨識語言、字幕輸出語言是另一套設定（`subtitle_rules/language_rules.py`、設定 `subtitle_language`），和介面語言無關。

## 設定、資料位置、快取清理

一般設定 `storage/settings.py`；設定對話框 `app/application_settings.py` + `application_settings_ui.py`（儲存空間分頁 `storage/storage_ui.py`）；資料根目錄 `runtime_paths.py`；快取清點與刪除 `storage/storage_service.py`。

## 執行環境與子程序

啟動子程序一律用 `system/processes.py`（`popen_hidden_subprocess`、`run_hidden_subprocess`、`stop_process_tree`）；環境檢查 `system/environment.py`（`fast_preflight`、`ensure_environment_ready`）；修復 `twobyteasr/environment_repair.py`；GPU／CUDA 偵測 `system/hardware.py`。

## Windows／macOS 打包

- **Windows**：`scripts/build_desktop_exe.ps1 -Clean`（產生 `dist\2ByteASR`）→ PyInstaller 設定 `packaging/2byteasr_main.spec`（入口 `quick_start.py`、隨包資料、worker 複製、`twobyteasr` 鬆散原始碼）→ 安裝程式 `installer/2ByteASR-frozen.iss`。正式發布用 `scripts/release_pipeline.py`（`freeze` / `feed` / `upload` / `gitcode` 等子命令），更新元件分類在 `app/update_manifest.py`。程式內更新：檢查、驗證、下載與套用的邏輯在 `app/updater.py`，「發現新版本」對話框與檢查／下載的背景執行緒在 `app/update_dialog.py`，由 `MainWindow` 串起來。
- **macOS**：`packaging/macos/2byteasr_macos.spec`（入口 `scripts/macos_launch.py`），在 GitHub Actions `.github/workflows/macos-experimental.yml` 建置；說明見 [macOS 部署](deployment/macos-experimental.zh-CN.md)。
- 建置身分與來源指紋：`diagnostics/build_identity.py`。

**不能漏**：打包設定在建置時會 import `storage/settings.py` 與 `diagnostics/build_identity.py`；`twobyteasr` 的鬆散原始碼是給外部 Python 環境用的，2026-10-15 起按資料夾結構遞迴複製。驗收要用獨立輸出目錄，不要覆蓋日常使用的 `dist\2ByteASR`（見 [開發與測試](DEVELOPMENT.md)）。

---

## 還沒拆開的地方

這輪只搬位置與補說明，下面這些已知問題沒有修，留作後續：

- **大檔案**：`app/ui.py`（2026-10-15 把主視窗以外的類別拆到各自模組後約 1.05 萬行，其中 `MainWindow` 約 9 千行、近 300 個方法，本身還沒拆。檔內刻意留下首次設定流程函式與辨識後端的選項、檢查與儲存函式（`populate_available_asr_choices`、`startup_model_preflight`、`persist_asr_configuration`、`persist_ai_configuration` 等）：它們和 `MainWindow` 共用 `installed_model_keys`、`read_api_key` 等測試替換點，要搬就得連 `MainWindow` 的呼叫一起改，見 [拆分計畫](exec-plans/completed/2026-10-15-ui-py-split.md)）；`local_models/model_workshop.py`（約 6800 行，資料目錄與畫面混在一起）；`glossary/glossary_proofread.py`（約 5200 行，畫面與規則混在一起）；`studio/studio_timeline.py`（`WaveformTimeline` 一個類別約 4600 行）。
- **歷史循環**：根目錄 `subtitle_core.py` 與 `recognition/asr.py`、`recognition/cache.py`、`subtitle_rules/` 的 `correction`、`segmentation`、`timing`、`output`、`text_rules` 互相 `import *`；`segmentation` 與 `grouping`、`cue_cleanup`、`segmentation_alignment` 在檔尾互相 import。這幾個模組單獨先 import 會失敗，正式載入順序下正常。
- **重複實作**：
  - 詞庫替換三代並存（`subtitle_core.apply_active_canonical_replacements`、`glossary/domain_terms` 的對照替換、`terminology.TermResolver`）；前兩代在有詞庫快照時自動停用。
  - 學到的詞對照、詞條解析在 `glossary_learning` / `glossary_input` 與 `glossary_proofread` 各有一份。
  - 時間換算公式散在 `projected_cues`、`studio_caption_timeline`、`MediaTimeMapping` 與 `studio_media_pool` 等處；吸附有五處（`WaveformTimeline._snap_time`、`_snap_video_interval`、`studio_group_snap`、`timeline_razor.resolve`、未使用的 `studio_timing.snap_candidates`）。
  - 主影片序列與 V1 軌道在三處同步；最近工程有兩個寫入者（保留 18 筆與 10 筆）。
  - SRT 編譯（`subtitle_rules/output.render_srt` 與 `exports/studio_subtitle_export.compile_srt`）、ASS 編譯（`compile_ass` 與 `compile_ass_revision`）、字幕匯出畫面各有兩套。
  - `provider_for_stage` 定義在 5 處（`providers/endpoint_editor_ui.py`（原在 `app/ui.py`，`ui` 仍匯出同名）、`studio/studio_ui.py`、`caption_design/studio_ai.py`、`studio/studio_ai_flow.py`、`providers/ai_providers.py`）。
  - 供應商錯誤分類分散在 9 處。
- **畫面元件改資料**：`WaveformTimeline.set_project` 會呼叫 `ensure_independent_captions` 改寫工程，沒有經過撤銷堆疊。
- **純資料模組 import Qt**：`projects/studio_project.py` 只為檢查顏色字串 import `QColor`；`timeline/` 的指令模組依賴 `QUndoCommand`。
- **跨資料夾的共用小工具**：`studio/studio_helpers.py`、`studio/studio_widgets.py` 被 `projects/`、`media/`、`rendering/`、`caption_style/` 使用。

## 舊位置 → 新位置（常用模組）

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/ui.py` | `twobyteasr/app/ui.py` |
| `twobyteasr/service.py` | `twobyteasr/recognition/service.py` |
| `twobyteasr/runtime.py` | `twobyteasr/recognition/run_context.py`（改名） |
| `twobyteasr/models.py` | `twobyteasr/recognition/transcript_data.py`（改名） |
| `twobyteasr/recognition_plan.py` | `twobyteasr/recognition/text_ai_plan.py`（改名） |
| `twobyteasr/project_profiles.py` | `twobyteasr/recognition/recognition_profiles.py`（改名） |
| `twobyteasr/theme_persistence.py` | `twobyteasr/storage/atomic_files.py`（改名） |
| `twobyteasr/asr.py`、`cache.py`、`reporting.py` | `twobyteasr/recognition/` |
| `twobyteasr/segmentation.py`、`grouping.py`、`polishing.py`、`text_rules.py`、`timing.py`、`output.py` | `twobyteasr/subtitle_rules/` |
| `twobyteasr/settings.py` | `twobyteasr/storage/settings.py` |
| `twobyteasr/studio_ui.py`、`studio_timeline.py`、`studio_workspace.py` | `twobyteasr/studio/` |
| `twobyteasr/studio_project.py`、`studio_project_controller.py`、`studio_session.py` | `twobyteasr/projects/` |
| `twobyteasr/studio_commands.py`、`studio_edit_sequence.py`、`media_time.py`、`clip_time_mapper.py` | `twobyteasr/timeline/` |
| `twobyteasr/studio_mpv.py`、`playback_clock.py`、`audio_engine.py` | `twobyteasr/playback/` |
| `twobyteasr/ui_theme.py`、`theme_manager.py`、`studio_theme.py` | `twobyteasr/design/` |
| `twobyteasr/llm_config.py`、`ai_providers.py`、`provider_service.py` | `twobyteasr/providers/` |
| `twobyteasr/model_workshop.py`、`model_registry.py` | `twobyteasr/local_models/` |
| `twobyteasr/processes.py`、`environment.py`、`hardware.py`、`runtime_registry.py` | `twobyteasr/system/` |
| `twobyteasr/build_identity.py`、`startup_trace.py` | `twobyteasr/diagnostics/` |
| `twobyteasr/*_audit.py` 等驗收腳本 | `twobyteasr/acceptance/` |

全部 680 筆見 [模組搬移對照表](MODULE_MOVES.md)（由 `scripts/module_moves.json` 產生）。
