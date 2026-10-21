# 2026-10-15 程式架構重整：讓人看得懂、找得到

日期：2026-10-15 下午起。分支 `claude/architecture-readability-20261015`（worktree `C:\Users\12\Desktop\2ByteASR-arch`），基線是共享工作區 14:55 的快照 `1a384e5c`（`claude/arch-baseline-20261015`）。共享工作區在 18:26 併入之前沒有被改動。

最後更新：2026-10-15 18:40（已完成，已歸檔；18:26 已併入共享工作區，寫入前的共享工作區備份在分支 `claude/arch-handback-backup-20261015-182658`；未打包進日常）。

## Goal

打開專案的人能回答：程式從哪裡啟動、首頁和工作台入口在哪、一個功能牽涉哪些檔案、哪些是畫面／流程／模型與 API 接入、工程與設定由誰保存、想改某功能從哪個檔案開始、哪些模組可以跨目錄使用。原本能用的功能照常能用。

## Non-goals

- 不新增功能、不改畫面設計、不改辨識／校對／時間軸行為。
- 不改 `.2byteproj` 工程格式、辨識結果 schema、設定檔 schema、使用者資料與模型位置。
- 不改版本號、不推送、不發布、不覆蓋日常程式（`dist/2ByteASR`、根目錄 `2ByteASR.exe`）。
- 不做全專案格式化或大量改名；不把 tests/、scripts/ 重新分資料夾。

## Acceptance criteria

1. `twobyteasr/` 根目錄只剩套件入口、介面語言、以及被套件外程式按名稱或路徑載入的模組；其餘按功能放進子套件，每個子套件 `__init__.py` 只有說明、沒有 import。
2. `scripts/module_moves.json` 列出每個舊模組 → 新位置；`scripts/module_moves.py check` 回報 0 個舊引用。
3. 重整前後同一環境、同一批測試檔逐檔執行，失敗測試名單除已說明者外完全相同。
4. 原始碼入口實際開啟首頁與工作台；工程開啟、編輯、撤銷重做、儲存、重開、匯出在真實視窗裡走過一次。
5. 冷啟動到可互動時間與重整前相比沒有明顯變慢（同機、同條件量測）。
6. 打包：候選輸出目錄重建 EXE，確認新子套件的鬆散原始碼有隨包複製、凍結程式能啟動；不換入日常。
7. 文件：README「開發者從這裡開始」、`ARCHITECTURE.md`、`docs/CODE_MAP.md`、`docs/DEVELOPMENT.md`、`twobyteasr/README.md` 與各子套件說明都對應實際路徑。

## Current state（重整前盤點，2026-10-15）

- `twobyteasr/` 是單層資料夾：約 690 個模組、28.5 萬行，其中 161 個是驗收腳本（`*_audit` 等）和產品碼混在一起。
- 啟動：`2ByteASR.bat` → 根目錄 C# 啟動器或 `quick_start.py` → `twobyteasr.ui.run_desktop_app` → `MainWindow`。凍結 EXE 的入口也是 `quick_start.py`。
- `ui.py` 13,753 行（`MainWindow` 約 9,100 行、298 個方法，沒有拆成混入）；工作台 `studio_ui.SubtitleStudioPage` 由 13 個 `*Mixin` 組成。
- 「首頁」在程式裡叫 `_settings_page` / `settings_scroll`；`runtime` 一詞同時指辨識佇列狀態、Python 執行環境、路徑、快取、追蹤五種東西；`models.py` 是字幕資料類別而不是模型清單；`theme_*` 大多是字幕主題而不是軟體主題。
- 模型 worker 在其他 Python 環境裡 `import twobyteasr.model_integrity` 等模組，打包設定只複製 `twobyteasr/*.py`（不含子資料夾）。
- 辨識核心 `subtitle_core.py` 與 `asr/cache/correction/segmentation/timing/output/text_rules` 互相 `import *` 並把函式寫回，是歷史留下的循環；本輪不動其結構。

詳細盤點見 `tmp/arch-round/findings/`（本機，未入庫）與下方 Findings。

## Tasks

- [x] 第一批：盤點分支、工作區、入口、依賴方向、特殊路徑；建立隔離 worktree 與重整前測試基線。
- [x] 第一批：架構設計（下方 Decisions；ADR 0122）。
- [x] 第二批：用 `scripts/module_moves.py` 依 `scripts/module_moves.json` 搬移並改寫引用；修正 `__file__` 路徑、打包複製、動態模組名稱。
- [x] 第二批驗證：全部模組可匯入（與基線同樣只有 5 個歷史循環模組單獨匯入失敗）、`__file__` 58 處逐一核對、逐檔測試對照。
- [x] 文件：`ARCHITECTURE.md`、`docs/CODE_MAP.md`、`docs/DEVELOPMENT.md`、`docs/MODULE_MOVES.md`、`twobyteasr/README.md` 與 recognition／timeline／studio／acceptance 說明、README「開發者從這裡開始」、AGENTS.md 讀序。
- [x] 第三批：套件入口延遲載入、`design/__init__` 不載入 Qt、重複定義清理、布局護欄測試、易誤解名稱與時間單位的說明。
- [x] 第四批：整體回歸、真實視窗操作、啟動時間、候選打包、文件核對與目錄重建。
- [x] 交回：18:26 併入共享工作區（`scripts/module_moves_handback.py`，96 處人工修改 0 衝突），併入後在共享工作區複查。

## Findings

- 平鋪資料夾的真正問題是「看不出歸屬」：前綴不可靠（`theme_*` 多是字幕主題、`models.py` 是字幕資料、`runtime` 有五種意思），161 個驗收腳本和產品碼混放。
- 驗收腳本多半是葉節點；產品碼只在函式內、驗收開關打開時 import 它們（`ui.py`、`single_instance`、`audio_process`、`data_roots_inspect`），模組層級沒有依賴。`playback_probe`、`composed_text_probe`、`startup_selftest` 名稱像驗收但是產品執行時會用到，留在產品資料夾。
- 模型 worker 在別的 Python 環境 import `twobyteasr` 根目錄模組；任何 `import twobyteasr.x` 都先執行 `twobyteasr/__init__.py`。打包設定原本只複製 `twobyteasr/*.py`。
- `__file__` 相對路徑 58 處（多為找 repo 根、assets、tools、renderer）；搬移後需多一層。另有測試以 `Path(asr.__file__).parents[1]` 找根目錄、字串裡寫 `from twobyteasr import x`、`"\ttwobyteasr/ui.py"` 這類跳脫序列後的路徑，第一次搬移時漏掉，已補進工具規則並修正。
- 搬移後 `design/__init__.py` 會在 import `ui_theme` 這類無 Qt 模組時連帶載入 Qt 元件（17 個模組、約 157 ms，原本 5 個、約 81 ms）；以延遲載入修正。
- `studio_hub` 兩個 `_save_hub_preferences` 行為不同（生效的那份會蓋掉 `reduce_motion`、`startup_page`）；未改行為，記入 KNOWN_ISSUES。
- 其他重複實作、循環與大檔案記在 `docs/CODE_MAP.md`「還沒拆開的地方」與 KNOWN_ISSUES。

## Decisions

- **按功能分 22 個子套件，功能資料夾內可含自己的畫面模組**；工作台頁面、混入與時間軸元件在 `studio/`，時間換算與可撤銷指令在 `timeline/`，工程模型與存讀在 `projects/`。理由：使用者要從「辨識、字幕文字、詞庫、時間軸、工程、匯出」找到程式；把畫面另放一層會讓改一個功能跨好幾個資料夾。
- **名稱調整**：使用者提議的 `terminology/` 改為 `glossary/`（已有 `terminology.py` 模組，同名會讓舊點分名稱指向兩種東西；程式與介面本來就叫 glossary／術語庫）；`subtitle_text/` 改為 `subtitle_rules/`（除了文字規則還有字幕時長、品質檢查）；`runtime/` 分成 `system/`（執行環境、子程序、硬體）與 `local_models/`（模型清單、下載、工坊），因為 `runtime.py` 已存在且「模型清單與使用者選擇不應與程序生命週期混在一起」；`exports/` 保留；新增 `caption_style/`、`caption_design/`、`rendering/` 以分開「字幕外觀」「AI 字幕主題」「輸出渲染」，`design/` 只放軟體本身的外觀。
- **根目錄允許清單**：入口、介面語言、10 個被外部程式按名稱或路徑載入的模組。
- **保留原檔名**，只改 5 個誤導的名稱；不轉成 src layout、不改 tests/ 與 scripts/ 的結構、不拆大檔案（列為後續）。
- **搬移以程式重放**（`module_moves.py`），整合時在共享樹當下的內容上重放，再以三方合併帶入人工修改（`module_moves_handback.py`）。

## Blockers

- 共享工作區同時有其他工作階段在改 `ui.py`、`asr.py` 等檔案。本輪在獨立分支完成；整合需要一段沒有其他工作階段寫入的時間，由使用者安排。（已解除：18:15 起三個進行中的工作階段回覆暫停寫入、其餘閒置，18:26 併入。）

## Progress

- 2026-10-15 14:55 建立快照 `1a384e5c` 與 worktree；14:57–15:20 重整前全套逐檔測試：694 檔，6226 通過、269 失敗（131 檔，含 3 個逾時與數個 0xC0000409 閃退，皆為既有）。
- 15:27 搬移 commit `a8ed0c7a`：680 個模組、1564 個檔案改寫；匯入結果與基線一致；`check` 0 個舊引用。
- 15:30–15:55 重整後全套逐檔測試（同環境）；第一批對照找出 4 個測試檔的 11 項新失敗，全是測試或工具自己按舊結構寫的路徑（`Path(asr.__file__).parents[1]`、字串內 import、跳脫序列後的路徑、fixture 少建資料夾），已修正並各自重跑通過。
- 15:56 第三批 commit `b7f4ea77`（延遲載入、刪除三處不會執行的重複定義、布局護欄測試、名稱說明）與文件 commit `31df66b3`；之後補上邊界 A–G（`f33d39c8`）、quick_start 說明保留「Developer / source-mode」字樣（`2e500e6a`，發布檢查測試依賴這句）、翻譯掃描範圍恢復與搬移前相同（`8e886cd5`）。
- 16:00 交回工具對「當前」共享工作區試跑（只讀，鏡像到暫存目錄）：680 個模組搬移、1564 個檔案改寫，本分支 94 處人工修改全部乾淨合併、0 衝突；期間發現工具會把一個只因簽出換行正規化而不同的測試資料（`tests/fixtures/death_stranding_original.txt`）當成修改，已改為跳過。
- 16:05–16:10 獨立候選打包（`build/arch-candidate/`，不碰日常 `dist`）：打包內的應用模組涵蓋目前日常版全部 671 個（按新名稱對照，0 缺漏），第三方模組集合相同；給外部 Python 的鬆散原始碼 721/721 且各子套件 `__init__` 齊全；模型下載 worker 依賴檢查通過；MOSS 環境的 Python 3.12 能從安裝目錄匯入 worker 用的模組；凍結 EXE 的 `--data-roots-inspect` 與舊版相同（全新設定檔缺 `Projects` 資料夾的同一個既有提示）。
- 16:11 凍結候選版真實視窗：空白工程情境 36 項全部通過，正常關閉、結束碼 0。
- 全倉庫靜態 import 檢查（含測試不會執行的 `scripts/verify_*`）：與基線相同，只有 5 個既有的過時引用。
- 15:56–16:23 重整後最終全套逐檔測試（695 檔，含新的 `test_package_layout.py`）：與基線比對只有兩項不同——`test_release_readiness::test_p74c_official_entries_prefer_packaged_exe` 是我把 `quick_start.py` 說明改掉了測試依賴的「Developer / source-mode」字樣，已改回並重跑（只剩基線原有的 3 項失敗）；`test_p73c_runtime_stability::test_ai_uses_configured_model_deadline_without_ui_override` 是牆鐘斷言，舊布局重跑 3 次失敗 2 次、新布局 3 次全過，屬既有的時好時壞。另有 3 項基線失敗的測試這次通過（同樣時好時壞）。
- 16:12–16:25 真實視窗（私人桌面，自動化驅動，舊布局與新布局輪流）：空白工程 36 項兩邊全過；新手引導（首次啟動、重啟、舊設定升級並雙擊開啟工程）49 項兩邊全過；外觀主題畫廊 28 項兩邊全過；介面語言兩邊同樣通過 11 項、同樣卡在「英文離線卡片狀態」（既有）；2026-09 的 feedback 情境兩邊同樣在第一項後逾時（腳本過時，已記入 KNOWN_ISSUES）。
- 16:24 交回工具修正後再次試跑：93 處人工修改乾淨合併、0 衝突（另 3 個正確略過：兩個自動產生的目錄檔與一個只因換行正規化不同的測試資料）。
- 16:25 第二批真實視窗比對：選取與轉場工作流程 43 項兩邊全過；Q/W 獨立字幕工作流程兩邊同樣通過前 5 項（含「一次 Q 鍵盤操作是一個交易」）、同樣停在第 6 項（預期的片段區間早於後來的 Q/W 自動選目標規則，既有）。
- 16:26–16:29 啟動時間 A/B（同機、全新空白設定檔、私人桌面、新舊輪流各 8 次，皆正常關閉）：可互動中位數 新 2228 ms／舊 2628 ms；視窗出現 2103／2452 ms；匯入完成 902／1217 ms。沒有變慢；差異一部分來自套件入口延遲載入。只代表這台電腦。
- 16:30 清掉本輪測試在 14:57–16:23 間留下、父程序已結束的閒置測試 mpv（18 個，皆為 `tools\mpv`、`2byteasr-studio-*` 管線）；14:50 那 3 個不是本輪建立，未動。
- 後續（不在本計劃驗收範圍）：打包進日常、Mac 驗證、拆大檔案（`app/ui.py` 由另一個工作階段接手）。
- 16:36 交回工具最終試跑（對當時的共享工作區）：96 處人工修改全部可寫入、0 衝突；`PROJECT_STATE.md`、`RECENT_CHANGES.md` 因其他工作階段也在頂部新增條目，改為按位置插入本輪條目。收尾：比對用的舊布局 worktree 已刪除（證據摘要留在本分支 worktree 的 `tmp/arch-round/base-evidence/`）；兩個 worktree 的 junction 已用 `rmdir` 拆除，共享的 `tools`、`.venv-main`、`wheels`、`renderer/node_modules` 確認完好；本輪 headed 執行向 Windows 登記的 24 個圖示字型已取消登記。獨立候選打包留在 `C:\Users\12\Desktop\2ByteASR-arch\build\arch-candidate\`（約 2 GB，可刪）。
- 18:15–18:24 併入前確認：三個進行中的工作階段（工程庫偏好、三個驗收情境、拆 `ui.py`）回覆已暫停寫入，其餘工作階段閒置；共享工作區最近 15 分鐘沒有檔案變動。
- 18:26 寫入：在當時的共享工作區上重放搬移（680 個模組、1564 個檔案改寫），96 處人工修改全部乾淨合併、0 衝突（3 個正確略過）；寫入前的共享工作區快照存為分支 `claude/arch-handback-backup-20261015-182658`（`18356e18`），文件目錄重建。基線之後其他工作階段的修改（線上 API 進度與 Token 用量：`app/progress_model.py`、`app/recognition_status_text.py`、`app/ui.py`、四種語言檔、對應測試與驗收腳本）一起改到新路徑。
- 18:27–18:34 併入後在共享工作區複查：`module_moves.py check` 只剩 5 處說明文字裡刻意寫的原名，與分支相同；725 個模組逐個匯入，只有基線就有的 5 個歷史循環模組單獨匯入失敗；全倉庫靜態 import 與分支相同；`document_library.py check` 通過。12 個測試檔逐檔執行（隔離資料）：結構測試 `test_package_layout` 8 項全過；`test_module_layout`、`test_update_components`、`test_widget_teardown`、`test_model_download_bundle_contract`、`test_update_helper`、`test_development_storage_maintenance`、`test_ui_localization`、`test_qwen_unified_contract`、`test_release_readiness`、`test_api_progress_token_usage`、`test_progress_presentation` 共 135 通過、5 失敗，5 項失敗與整理前基線名稱完全相同（`test_module_layout` 2 項、`test_release_readiness` 3 項）。併入後沒有重跑全套 695 檔與真實視窗（這些在分支上比對過；併入只多了上面那批其他工作階段的修改）。
- 18:34 通知三個暫停的工作階段可以繼續，並告知新路徑；計劃移入 completed。
