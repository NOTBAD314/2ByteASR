# 2ByteASR（兔白字幕）架構導覽

最後整理：2026-10-15（程式碼按功能分資料夾之後）。這份文件說明程式怎麼啟動、主要模組怎麼分工、一份素材從匯入到匯出經過哪些地方，以及各種資料由誰保存。想直接找「改某功能從哪個檔案開始」，看 [程式碼地圖](docs/CODE_MAP.md)；要在本機跑起來與測試，看 [開發與測試](docs/DEVELOPMENT.md)。

## 先用白話了解它怎麼工作

軟體主要做五件事：讀入影片和錄音，把話寫成文字，安排每句字幕的出現時間，讓人在工作台裡編輯和做效果，最後輸出字幕或影片。幾種模型各自提供辨識結果，軟體把它們放在一起比對；人工改過的內容要受到保護。工作台播放時看到的剪輯，與最後匯出的內容使用同一套時間換算。

## 程式碼放在哪裡

```text
2ByteASR/
├─ quick_start.py            程式入口（原始碼與打包 EXE 共用）
├─ moss_firered_pipeline.py  單一素材的辨識流程（歷史位置，見「刻意不動的部分」）
├─ subtitle_core.py          舊辨識核心的相容門面與全域設定
├─ *_worker.py               各模型的獨立子程序，在各自的 Python 環境執行
├─ twobyteasr/               主程式套件，按功能分資料夾（見 twobyteasr/README.md）
├─ renderer/                 Node + Remotion 的字幕渲染服務
├─ tests/                    pytest 測試（約 700 個檔案，逐檔執行）
├─ scripts/                  安裝、下載、打包、發布與真實視窗驗收腳本
├─ packaging/ installer/ launcher/   PyInstaller 設定、Inno Setup 安裝程式、C# 啟動器
├─ assets/ lexicons/ docs/   素材、詞表、文件
└─ tools/（不入庫）           ffmpeg、mpv、node 等隨附程式
```

`twobyteasr/` 的子套件：

| 層 | 子套件 | 一句話 |
| --- | --- | --- |
| 畫面與入口 | `app/` | 主視窗、首頁、進度頁、完成頁、新手教學、設定、更新 |
| | `studio/` | 工作台畫面：頁面、時間軸元件、影片畫布、面板、快捷鍵 |
| 功能 | `recognition/` | 辨識任務的協調、方案、結果與歷史、模型 worker 呼叫、說話人 |
| | `providers/` | 文字 AI 與雲端辨識服務、端點與金鑰 |
| | `glossary/` | 詞庫：資料、匯入、查詢、建庫、詞庫校對 |
| | `subtitle_rules/` | 斷句、校對、標點、數字、清理、翻譯、字幕時長 |
| | `projects/` | 工程資料模型與開啟、儲存、自動儲存、恢復 |
| | `timeline/` | 時間換算、剪輯序列、可撤銷的編輯指令 |
| | `playback/` | mpv、播放時鐘、音訊引擎、視訊解碼 |
| | `media/` | 媒體匯入、探測、索引、可用性 |
| | `exports/` | 字幕檔、壓制成片、單幀、音訊匯出 |
| | `caption_style/` | 字幕外觀（手動）：樣式、字型、效果、動效 |
| | `caption_design/` | AI 生成的網頁字幕主題 |
| | `rendering/` | LIVE 預覽、Remotion、ASS 編譯 |
| | `cover/` | 封面編輯 |
| | `local_models/` | 本機模型清單、下載、模型工坊 |
| | `local_mcp/` | 本機 MCP 連線 |
| 共用基礎 | `design/` | 軟體本身的主題、QSS、共用控制項 |
| | `system/` | Python 執行環境、子程序、硬體、作業系統差異 |
| | `storage/` | 設定檔、快取清點與清理、原子寫檔 |
| | `diagnostics/` | 追蹤、卡頓監看、建置身分、診斷報告 |
| 驗收 | `acceptance/` | 只在驗收模式執行的檢查腳本 |

```mermaid
flowchart TB
  subgraph UI[畫面與入口]
    app[app 主視窗]
    studio[studio 工作台]
  end
  subgraph FEAT[功能]
    recognition
    providers
    glossary
    subtitle_rules
    projects
    timeline
    playback
    exports
    caption_style
    rendering
    others[media / caption_design / cover / local_models / local_mcp]
  end
  subgraph BASE[共用基礎]
    design
    system
    storage
    diagnostics
    rootmods[twobyteasr 根目錄模組]
  end
  app --> studio
  UI --> FEAT
  FEAT --> BASE
  acceptance[acceptance 驗收] -. 只在驗收模式 .-> UI
```

依賴大致由上往下：畫面呼叫功能，功能使用共用基礎；共用基礎不反過來 import 畫面。功能資料夾裡也放自己的畫面模組（例如詞庫校對頁在 `glossary/`），讓改一個功能時畫面和規則在同一處。目前由測試守住的依賴規則見 [套件地圖](twobyteasr/README.md#依賴方向)。

## 程式怎麼啟動

1. **`2ByteASR.bat`**：有打包好的 `dist\2ByteASR\2ByteASR.exe` 就啟動它；否則啟動根目錄的 C# 啟動器 `2ByteASR.exe`；再不行就用 `.venv-main\Scripts\pythonw.exe quick_start.py`。
2. **C# 啟動器**（`launcher/2ByteASRLauncher.cs`，由 `scripts/build_launcher.ps1` 編譯）：優先啟動打包版；否則檢查環境，準備好了就以 `pythonw quick_start.py` 啟動，沒準備好就提示執行設定程式。
3. **`quick_start.py` 的 `main()`**（打包 EXE 的入口也是它）：
   - 先處理不開視窗的模式：`--mcp-stdio`（本機 MCP 伺服器）、驗收與自檢旗標、`--studio-video-worker` / `--studio-audio-worker` / `--asr-api-worker` 這些子程序角色。
   - 一般啟動：建立 `QApplication`，用 `app/single_instance.SingleInstanceGuard` 確認只開一個程式（第二次開啟會把檔案轉給已開的視窗），準備資料路徑（`runtime_paths.bootstrap_runtime_paths`）與建置身分，載入 `moss_firered_pipeline` 與 `subtitle_core`，然後呼叫 `app/ui.py` 的 `run_desktop_app`。
4. **`run_desktop_app`**：套用主題與字型，建立 `MainWindow`，顯示視窗。第一次畫面出現後才做更新檢查、在背景預先 import 工作台模組，並在需要時提示首次設定。

主視窗 `MainWindow`（`app/ui.py`）用一個 `QStackedWidget` 切換頁面：0 首頁（程式裡叫 `_settings_page`）、1 進度頁、2 完成頁、3 術語庫；模型工坊、辨識歷史、工作台第一次用到時才建立。

## 一份素材從匯入到匯出

```mermaid
flowchart LR
  A[首頁選擇素材與方案] --> B[service.run_media_queue]
  B --> C[moss_firered_pipeline.process_media]
  C --> D[模型 worker 子程序]
  C --> E[subtitle_rules 校對 斷句 時長]
  E --> F[projects 寫 .2byteproj]
  C --> G[recognition 任務報告]
  F --> H[完成頁]
  H --> I[工作台 SubtitleStudioPage]
  I --> J[timeline 指令 撤銷與自動儲存]
  J --> K[exports 字幕檔與壓制成片]
```

文字說明（依實際呼叫順序）：

1. **匯入**：首頁或拖放把檔案交給主視窗（`app/desktop_intake.py`、`media/media_intake.py`）。按「開始生成字幕」後，`MainWindow._start_run` 把設定與啟用的詞庫凍結成 `RunOptions`，交給背景執行緒 `PipelineWorker`。
2. **辨識**：`recognition/service.run_media_queue` 檢查環境，對每個檔案呼叫 `moss_firered_pipeline.process_media`。流程先統一音訊，再分別請各模型 worker 轉寫、標字詞時間、複核；細節見 [辨識流程](twobyteasr/recognition/README.md)。進度事件經 `PipelineEvent` 回到畫面。
3. **字幕規則**：詞庫替換（`glossary/terminology.py`）、選用的雲端校對（`subtitle_rules/polishing.py`）、斷句（`subtitle_rules/grouping.py`）、定稿時間（`recognition/pipeline_runtime.finalize_cues`、`subtitle_rules/display_timing.py`）。
4. **寫成工程**：`pipeline_runtime.complete_media_run` 依序做選用翻譯、`projects/studio_project.create_studio_outputs`（寫入工程庫的 `.2byteproj`）與任務報告；完成頁顯示結果。
5. **工作台編輯**：`SubtitleStudioPage` 由 `projects/studio_project_controller.py` 開啟工程。每次修改都是 `timeline/` 裡的可撤銷指令，經 `projects/studio_runtime_state.py` 的狀態交易套用，接著更新畫面並排程自動儲存；按儲存時寫回 `.2byteproj`（先備份舊檔，再原子替換）。詳見 [時間軸說明](twobyteasr/timeline/README.md)、[工作台說明](twobyteasr/studio/README.md)。
6. **匯出**：「導出字幕」走 `exports/studio_subtitle_export.export_subtitle_artifacts`（SRT／ASS／TXT／JSON）；「壓制成片」打開 `exports/studio_export_ui.py` 的匯出工作區，由 `exports/studio_render.run_render_job` 呼叫 ffmpeg（進階字幕走 `rendering/advanced_renderer.py` 的 Remotion）。兩者都用工程時間的字幕快照，和播放時看到的一致。

## 誰保存哪些資料

`%LOCALAPPDATA%\2ByteASR` 以下簡稱「使用者資料夾」（可用環境變數 `2BYTEASR_USER_DATA_ROOT` 改到別處，測試與驗收都靠它隔離）。

| 資料 | 由誰讀寫 | 存在哪裡 |
| --- | --- | --- |
| 一般設定：介面語言、模型選擇、啟用的詞庫等 | `storage/settings.py`（`load_runtime_settings` / `save_runtime_settings`） | 使用者資料夾的 `2byteasr_settings.json` |
| API 金鑰 | `providers/llm_config.py`（Windows DPAPI 加密；macOS 用鑰匙圈） | 使用者資料夾的 `secrets.dat` |
| 軟體主題 | `design/theme_manager.py` | Qt 設定 `appearance/theme` |
| 工程內容：字幕、剪輯序列、軌道、樣式 | `projects/studio_project.py` 的資料類別；修改經 `timeline/` 指令 | `.2byteproj`（JSON，`schema_version` 1），旁邊有 `backup/` 與 `autosave/` |
| 工作台偏好、最近工程、工程庫索引 | `projects/studio_project.py` | 使用者資料夾的 `SubtitleStudioPreview\`；工程庫預設在 `Projects\` |
| 詞庫 | `subtitle_core.py`（學到的詞）與 `glossary/` | 使用者資料夾的 `learned_game_terms.json`；內建 `game_profiles.json`、`lexicons/` |
| 辨識報告與歷史索引 | `recognition/reporting.py`、`recognition/recognition_history.py` | 使用者資料夾的 `reports\`；歷史索引在 `cache\` |
| 辨識快取 | `recognition/cache.py` | 使用者資料夾的 `cache\` |
| 模型存放位置 | `runtime_paths.py`（`set_model_root`）、`local_models/model_registry.py` | 預設在程式旁的 `models\`；位置記在使用者資料夾的 `runtime_paths.json` |
| 各角色的 Python 執行環境 | `system/runtime_registry.py` | 使用者資料夾的 `runtimes\registry.json` |
| 快取與暫存的清點、刪除 | `storage/storage_service.py` | 只刪除登記過、確認屬於本程式的資料夾 |

## 修改時要守的邊界

1. 畫面不直接呼叫模型或字幕規則，辨識只經過 `recognition/service.run_media_queue`。
2. 會改變模型輸出的參數必須進入快取簽名（`recognition/cache.py`）。
3. 工作台的播放位置只來自 `playback/playback_clock.py` 的 `PlaybackClock`，不要另存一份。
4. 工程修改一律經過可撤銷指令與狀態交易，畫面元件不直接改資料。
5. 所有子程序經 `system/processes.py` 以隱藏視窗啟動；打包版要重建 EXE 後在打包程式內驗收（見 [檢查方法](docs/VERIFICATION.md)）。

## 刻意不動的部分

- **根目錄的 `moss_firered_pipeline.py`、`subtitle_core.py` 與 `*_worker.py`**：worker 在其他 Python 環境裡以檔案方式執行，打包時複製到安裝目錄與 `workers/`；`subtitle_core.py` 與辨識各階段模組互相 `import *`。移動它們需要專門一輪並實際跑模型驗證。
- **`twobyteasr/` 根目錄的 10 個模組**（另有套件入口與介面語言）：被 worker、PowerShell 或打包設定按名稱或路徑載入，原因見 [套件地圖](twobyteasr/README.md#為什麼這些模組留在根目錄)。
- **大檔案**：`app/ui.py`（約 1.37 萬行，其中 `MainWindow` 約 9 千行）、`local_models/model_workshop.py`、`glossary/glossary_proofread.py`、`studio/studio_timeline.py` 這輪只搬位置、補說明，沒有拆分；拆分建議見 [程式碼地圖](docs/CODE_MAP.md#還沒拆開的地方)。
- 工程格式、設定檔格式、使用者資料與模型位置都沒有改變。

## 延伸閱讀

| 想了解 | 文件 |
| --- | --- |
| 改某個功能從哪裡開始 | [程式碼地圖](docs/CODE_MAP.md) |
| 本機啟動、測試、打包 | [開發與測試](docs/DEVELOPMENT.md) |
| 每個子套件放什麼 | [套件地圖](twobyteasr/README.md) |
| 辨識流程細節 | [辨識技術說明](docs/architecture/recognition.md) |
| 工作台、播放與視覺細節 | [工作台技術說明](docs/architecture/studio.md) |
| 安裝、模型下載與更新 | [安裝與打包說明](docs/architecture/packaging.md) |
| 專案現在怎樣 | [當前狀態](docs/PROJECT_STATE.md) |
