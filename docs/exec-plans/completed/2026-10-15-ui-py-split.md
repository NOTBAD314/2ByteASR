# 2026-10-15 把 ui.py 裡不屬於主視窗的類別拆成獨立模組

日期：2026-10-15 晚上。直接在共享工作區進行：架構整理 18:26 併入之後，開始前用 `git status` 與工作階段清單確認沒有其他工作階段在改 `ui.py`；寫入前再核對檔案雜湊與產生時相同。

最後更新：2026-10-15 晚上（已完成並歸檔：程式與測試在共享工作區，全套逐檔測試與真實視窗檢查都做過；未打包、未提交）。

## Goal

`twobyteasr/app/ui.py`（13,756 行）除了 `MainWindow` 以外還放著 AI 端點編輯器、各種背景執行緒、首次設定對話框、視窗內對話框容器、視窗外框、首頁小元件、術語庫頁等。把這些按功能搬到各自的模組，讓改某個功能的人不必在 1.37 萬行裡找；`ui.py` 用 import 保留原名稱，既有呼叫與 `ui.X` 都照常可用。

## Non-goals

- 不拆 `MainWindow` 本身，不改它的方法。
- 不改任何行為、畫面、設定或工程格式。被搬的程式碼逐字搬移，只有兩處例外：`providers/` 內的 `from ..providers.x` 改成 `from .x`；沒有人呼叫的 `ConnectionTester` 把 `subtitle_core` 的 import 移進函式，免得 `providers/` 在載入時依賴 `subtitle_core`。
- 不清理 `ui.py` 裡因此變成沒用到的 import：測試與腳本仍以 `ui.X` 讀取或替換它們（例如 `ui.run_llm_json_self_test`、`ui.validate_endpoint`）。
- 不修順手看到的既有問題（記在 [已知問題](../../KNOWN_ISSUES.md)）。
- 不打包、不換入日常程式、不提交。

## Acceptance criteria

1. 逐檔測試（`scripts/run_test_suite.py`，3 路並行）的失敗測試名稱與改前相同。
2. 主視窗、應用設定、首次設定、API 端點編輯在真實視窗檢查過。
3. `tests/test_package_layout.py` 通過。
4. `docs/CODE_MAP.md` 與 `twobyteasr/README.md` 對應新位置。
5. 測試裡替換 `twobyteasr.app.ui.X`、而 X 實際由被搬走的程式使用的，逐一改打在擁有該屬性的模組上，並記錄原因。

## Current state（改前）

- `ui.py` 13,756 行；`MainWindow` 9,119 行。
- 主視窗以外的內容：`EndpointEditor`（1,041 行）與它的四個供應商背景執行緒、`provider_for_stage` 接縫；更新、辨識、雲端模型清單、術語搜尋等背景執行緒；`GuidedSetupDialog`（390 行）；`ModalHost`（283 行）；視窗外框；首頁小元件；`CompletionDialog`；`TermLibraryPage`／`GlossaryPickerDialog`；執行紀錄捲動輔助函式；首次設定流程函式；辨識後端選項與儲存函式。
- 測試、腳本與驗收程式以字串或模組屬性替換 `ui.X` 的地方共 73 處；另有 7 個測試直接讀 `ui.py` 原始碼文字做斷言。

## Tasks

- [x] 確認前提：`twobyteasr/app/ui.py` 存在；`git status` 與工作階段清單沒有其他人在改 `ui.py`。
- [x] 盤點：每個頂層定義用到哪些 `ui.py` 內的名稱；所有 `ui.X` 替換點與讀原始碼的測試。
- [x] 改前逐檔測試基線（`tmp/ui-split-20261015/baseline`）。
- [x] 用腳本在暫存區產生新模組與新 `ui.py`；pyflakes 與執行期名稱解析檢查沒有新增未定義名稱；每個新模組單獨 import 都不會載入 `ui.py`。
- [x] 寫入共享工作區（寫入前核對雜湊；備份在 `tmp/ui-split-20261015/pre-write-backup/`）；調整 17 個測試／腳本／驗收檔的替換目標（第 17 個是全套測試找出來的，見 Findings）。
- [x] 33 個直接相關的測試檔改後逐檔重跑：失敗名稱與改前相同。
- [x] 改後全套逐檔測試，比對失敗測試名稱。
- [x] 真實視窗：主視窗、應用設定、首次設定、API 端點編輯。
- [x] 文件：`docs/CODE_MAP.md`、`twobyteasr/README.md`、`docs/VERIFICATION.md`、`docs/KNOWN_ISSUES.md`。
- [x] `PROJECT_STATE`、`RECENT_CHANGES`；重建文件目錄；計畫移入 completed。

## Findings

- 拆後 `ui.py` 10,481 行（少 3,275 行，含開頭新增的位置說明）。新模組與內容：

  | 模組 | 內容 |
  | --- | --- |
  | `app/window_chrome_widgets.py`（新） | `BrandLabel`、`WindowTitleBar`、`_NativeResizeHandle` |
  | `app/completion_dialog.py`（新） | `CompletionDialog` |
  | `app/pipeline_worker.py`（新） | `PipelineWorker`、`SignalTextStream` |
  | `app/update_dialog.py`（新） | `UpdateCheckWorker`、`UpdateDownloadWorker`、`UpdateOfferDialog` |
  | `app/modal_host_widgets.py`（新） | `ModalHost`、`_ModalBackdrop` |
  | `app/guided_setup_dialog.py`（新） | `GuidedSetupDialog`、`_CudaProbeRelay` |
  | `providers/endpoint_editor_ui.py`（新） | `EndpointEditor`、`ProviderConnectionTester`、`ProviderCLIUpdateWorker`、`ProviderLoginWorker`、`ProviderModelDiscoveryWorker`、`AsrModelsFetchWorker`、`ConnectionTester`、`PromptDialog`、`provider_for_stage` |
  | `glossary/term_library_ui.py`（新） | `TermLibraryPage`、`GlossaryPickerDialog`、`build_term_library_page_qss`、`TERM_LIBRARY_PAGE_QSS` |
  | `glossary/ai_term_search.py`（新） | `parse_ai_game_terms`、`request_ai_game_terms`、`TermSearchWorker` |
  | `app/home_widgets.py`（加入） | `FlowStage`、`WorkflowStrip`、`MediaPickCard`、`MediaNameLabel`、`CollapsibleFrame`、`DropOverlay` |
  | `app/progress_widgets.py`（加入） | `keep_log_view_at_left`、`append_log_html_keep_left`、`set_log_html_keep_left` |
  | `app/main_ui_helpers.py`（加入） | `_icon`、`_active_theme_definition`（多個新模組共用，原本只在 `ui.py`） |

- `MainWindow` 建兩個 `EndpointEditor`，所以替換 `ui.read_api_key`／`ui.resolve_api_key` 再建主視窗的測試，拆分後編輯器那一半不再被替換。以下逐一調整（「改打」= 改成替換新模組；「兩處」= `app.ui` 與新模組都替換）：

  | 檔案 | 替換的名稱 | 調整 | 原因 |
  | --- | --- | --- | --- |
  | `tests/test_model_discovery_ui_identity.py` | `ProviderModelDiscoveryWorker`、`read_api_key` | 改打 `providers.endpoint_editor_ui` | 只建 `EndpointEditor` |
  | `tests/test_p64_studio_runtime_style.py` | `provider_for_stage` | 改打 `endpoint_editor_ui` | 測 `ProviderConnectionTester` |
  | `tests/test_p74_provider_discovery.py` | `provider_for_stage` | 改打 `endpoint_editor_ui` | 測 `ProviderModelDiscoveryWorker` |
  | `tests/test_release_blocker_profile_llm.py` | `ProviderConnectionTester`、`ProviderLoginWorker` | 改打 `endpoint_editor_ui` | 由 `EndpointEditor` 建立 |
  | 同上 | `read_api_key`、`resolve_api_key` | 兩處 | 夾具建 `EndpointEditor`，也跑 `MainWindow` 方法 |
  | `tests/test_login_json_contract.py` | `read_api_key` | 改打 `endpoint_editor_ui` | 只建 `EndpointEditor` |
  | `tests/test_cli_upgrade_diagnostics.py` | `read_api_key` | 兩處 | 建 `EndpointEditor`，也跑 `MainWindow._refresh_ai_summary` |
  | `tests/test_ai_model_selection_persistence.py` | `read_api_key`、`resolve_api_key` | 兩處 | 夾具同時服務 `persist_ai_configuration` 與 `EndpointEditor` |
  | `tests/test_ui_information_architecture.py` | `read_api_key`、`resolve_api_key` | 兩處 | 建整個 `MainWindow` |
  | `tests/test_ui_polish_round.py` | `resolve_api_key`（兩個測試） | 兩處 | 建整個 `MainWindow` |
  | `tests/test_mlx_backend.py`、`tests/test_review_features.py` | `detect_cuda_runtime` | 改打 `app.guided_setup_dialog` | 測 `GuidedSetupDialog` |
  | `tests/test_p74c_theme_matrix.py` | `theme_key` | 改打 `app.home_widgets` | 測 `DropOverlay` |
  | `tests/test_ui_motion.py` | 讀 `ui.py` 原始碼的兩個測試 | 同時讀 `update_dialog.py`／`completion_dialog.py` | 被斷言的類別搬走了；這兩個測試改前就因別的舊字串失敗 |
  | `tests/test_package_layout.py` | — | `providers` 允許載入 Qt 的畫面模組加上 `endpoint_editor_ui` | 依 ADR 0122 的列名規則 |
  | `scripts/verify_cli_diagnostics_runtime.py` | `provider_for_stage` | 改打 `endpoint_editor_ui` | 驗收編輯器的 CLI 更新確認框 |
  | `twobyteasr/acceptance/terminology_polish_audit.py` | `run_media_queue` | 改打 `app.pipeline_worker` | `PipelineWorker` 呼叫它 |
  | `tests/test_widget_teardown.py` | 子程序前置碼字串裡的 `ui.detect_cuda_runtime = …` | 改打 `app.guided_setup_dialog` | 寫在字串裡，靜態掃描沒找到；全套測試時這個 GC 壓力測試讓 `GuidedSetupDialog` 跑了上百次真的 CUDA 探測，子程序以 0xC0000005 結束。改後連跑 3 次通過 |

  其餘替換點不需要改：它們替換的是 `MainWindow`、`persist_*`、首次設定流程或 `ui.py` 仍定義的函式所用的名稱（例如 `installed_model_keys`、`missing_selected_local_models`、`startup_model_preflight`、`GuidedSetupDialog`（流程函式從 `ui` 取用）、`save_runtime_settings`、`PipelineWorker`（`MainWindow` 從 `ui` 取用））；`ui.SpringDialog`、`ui.current_language` 等替換只影響 `MainWindow` 自己建的物件。
- 證明調整有作用：把 8 個調整前的測試檔原樣拿來跑新程式，6 個檔失敗（假的模型清單、CUDA 偵測、主題鍵、供應商客戶端沒有被用上）；調整後同樣 8 個檔與改前結果相同。
- 執行期名稱解析檢查順手看到 `MainWindow` 兩處既有的未 import 名稱（`QFileDialog`、`QByteArray`），記在已知問題，沒有修。
- 全套逐檔測試（同一環境、各 3 路並行）：改前通過 6,267、失敗 268；改後通過 6,265、失敗 270。名稱比對多出 2 個失敗：`test_widget_teardown::test_guided_setup_dialogs_survive_varied_collection_orders`（上表最後一列，已改並重跑通過）；`test_ui_localization::test_bound_messages_have_both_translations` 抓到的是另一個工作階段 19:34 在 `local_models/model_workshop.py` 新增、還沒有英文／日文翻譯的「模型存储位置不可用」提示，與本輪無關。沒有不再失敗的測試；檔案層級狀態（逾時、沒有結果）相同，`test_run_reentry_guard` 改前改後都逾時。`tests/test_package_layout.py` 8 項通過。
- 真實視窗（私人桌面、隔離資料、DNS 拒絕連外，自動化驅動 `tmp/ui-split-20261015/real_window_check.py` 走正式啟動路徑 `quick_start.main`）13 項全過、程式正常結束：首次啟動的簡易設定 → 「自己选择模型…」打開 `GuidedSetupDialog`（偵測到本機 RTX 5070 Ti，點「在线疾速」主力轉寫換成 API）→ 取消；主視窗標題列最大化／還原各點一次；「AI 智能断句设置」裡兩個端點編輯器，換成 DeepSeek、輸入金鑰、按眼睛顯示、按「测试连接」由 `ProviderConnectionTester` 送出請求並在離線下失敗、按鈕恢復；本批詞庫選擇器在 `ModalHost` 裡開啟並用 × 關閉；術語庫頁；完成提示卡按「知道了」；應用設定 8 個分頁逐一打開後取消。另跑專案的新手引導真實視窗檢查 `scripts/verify_onboarding_headed.py`：首次啟動 40 項、重開 5 項、舊使用者 4 項全過，示範工程檔沒有被改。截圖在 `tmp/ui-split-20261015/real-window/r4/shots/`、`tmp/ui-split-20261015/onboarding-after/`。
- 真實視窗順手看到：應用設定只是逐頁看過、沒有改任何值，按取消也會問「保存这些设置更改吗？」（記在已知問題）。
- 19:38 另一個工作階段（顯示卡記憶體提醒）已在新位置 `app/guided_setup_dialog.py` 上加功能；`ui.py` 與其餘新模組在本輪結束時與寫入時逐位元相同。

## Decisions

- **首次設定流程函式與辨識後端選項／儲存函式留在 `ui.py`。** `_apply_setup_choice` 要用 `persist_asr_configuration`、`populate_available_asr_choices`，`_run_first_run_wizard` 要用 `startup_model_preflight`；這些函式和 `MainWindow` 共用 `installed_model_keys`、`read_asr_api_key` 等測試替換點（`MainWindow` 本身也直接呼叫 `installed_model_keys` 四處）。把流程搬出去只能反向 import `ui`（循環），或連這些函式一起搬、讓每個建主視窗的測試多替換一處。兩者都比留在原處更難讀，所以只搬 `GuidedSetupDialog`，流程留在 `run_desktop_app` 旁邊，並在 `ui.py` 開頭說明。
- **端點編輯器放 `providers/`，術語庫頁放 `glossary/`**（套件地圖「某功能專用的畫面放在該功能資料夾」）；其餘主視窗元件留在 `app/`。`providers/` 原本只允許 `api_setup_dialog` 在載入時用 Qt，這次在 `tests/test_package_layout.py` 的列名加上 `endpoint_editor_ui`；它的背景執行緒只服務這個畫面，所以放同一檔，不另開會載入 Qt 的非畫面模組。
- **`_icon`、`_active_theme_definition` 放進 `app/main_ui_helpers.py`**，讓 `ui.py` 與新模組共用同一份，不再多一份重複；`glossary/`、`providers/` 的畫面模組從 `app/main_ui_helpers` 取用，與既有的 `glossary/main_ui_glossary.py` 取 `app/main_ui_branding._icon` 同一做法。
- **`ui.py` 內原有的 import 一個都不刪。** 測試與腳本以 `ui.X` 讀取或替換它們；刪掉會讓 `monkeypatch.setattr(ui, ...)` 直接報錯。

## Blockers

無。

## Progress

- 2026-10-15 18:3x：前提確認（`app/ui.py` 存在，雜湊 `5c2398a9…`；只有工程庫偏好、驗收情境兩個工作階段在跑，都不碰 `ui.py`）。
- 改前全套逐檔測試：695 個檔，通過 6,267、失敗 268（128 個檔有問題；`test_run_reentry_guard` 逾時）。期間另有兩個工作階段改了 `studio/studio_hub.py` 與 `acceptance/feedback_acceptance_audit.py`。
- 寫入共享工作區；33 個直接相關的測試檔改後重跑，失敗名稱與改前相同（新失敗 0、不再失敗 0）。
- 改後全套逐檔測試：新增 2 個失敗名稱，1 個是漏改的字串內替換（已改、重跑通過），1 個是其他工作階段同時新增的未翻譯字串。
- 真實視窗兩組檢查通過（見 Findings）。文件更新、目錄重建；計畫歸檔。沒有打包、沒有提交（`twobyteasr/` 整個資料夾在共享工作區仍是未提交狀態，由整理併入的工作階段一起處理）。
