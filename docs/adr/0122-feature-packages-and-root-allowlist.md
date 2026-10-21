# 0122 twobyteasr 按功能分子套件，根目錄只留外部程式直接載入的模組

日期：2026-10-15　狀態：採用（分支 `claude/architecture-readability-20261015`，2026-10-15 18:26 已併入共享工作區；未打包進日常程式）

## 背景

- 使用者（2026-10-15）：功能一直增加後，專案對人已經不好讀；希望打開專案就知道程式從哪裡啟動、一個功能牽涉哪些檔案、想改功能從哪個檔案開始、哪些模組可以跨目錄使用。
- 整理前 `twobyteasr/` 是一個平鋪資料夾：約 690 個模組、28.5 萬行，其中 161 個是驗收腳本，和產品碼混在一起；只能靠檔名前綴（`studio_`、`glossary_`…）猜歸屬，而前綴不可靠（`theme_*` 多數是字幕主題，`models.py` 是字幕資料類別，`runtime` 同時指五種東西）。
- 模型 worker 在其他 Python 環境裡 `import twobyteasr.model_integrity` 等模組，PowerShell 用 `python -m twobyteasr.download_sources`，`moss_worker.py` 以檔案路徑載入 `read_only_weights.py`；打包設定只複製 `twobyteasr/*.py`（不含子資料夾）給這些外部環境使用。
- 共享工作區同時有多個工作階段在改同一批檔案，一次性的大量搬移無法用一般的 patch 交回。

## 決定

1. **按功能分 22 個子套件**（`app`、`studio`、`recognition`、`providers`、`glossary`、`subtitle_rules`、`projects`、`timeline`、`playback`、`media`、`exports`、`caption_style`、`caption_design`、`rendering`、`cover`、`local_models`、`local_mcp`、`design`、`system`、`storage`、`diagnostics`、`acceptance`）。功能資料夾裡可以有自己的畫面模組，讓改一個功能時畫面和規則在同一處；工作台的頁面、混入與時間軸元件在 `studio/`。
2. **根目錄只留三類**：套件入口（`__init__`、`__main__`、`test_isolation`）、介面語言（`i18n`、`i18n_widgets`），以及被套件外的程式按名稱或路徑直接載入的 10 個模組（`model_integrity`、`read_only_weights`、`forced_alignment`、`python_runtime_identity`、`optional_speaker_evidence`、`runtime_paths`、`environment_probe`、`download_sources`、`environment_repair`、`repository_download`）。這些模組的路徑是 worker 與腳本的契約，搬動它們只有實際跑模型才驗證得到。
3. **檔名不變，只換資料夾**；只有 5 個名稱會誤導的模組改名：`runtime` → `recognition/run_context`、`recognition_plan` → `recognition/text_ai_plan`、`project_profiles` → `recognition/recognition_profiles`、`models` → `recognition/transcript_data`、`theme_persistence` → `storage/atomic_files`。重複的前綴（如 `studio/studio_ui.py`）刻意保留，讓舊文件與搜尋舊檔名仍有效。子套件名稱不得與任何舊模組同名，避免同一個點分名稱前後指不同東西。
4. **搬移是可重放的程式，不是一次性的 diff**：`scripts/module_moves.json` 記錄每個舊名 → 新名；`scripts/module_moves.py apply` 在任何快照上搬檔並改寫 import、monkeypatch 字串、`python -m`、檔案路徑與打包設定裡的引用（保留每個檔案自己的換行與 BOM），`rewrite` 用來移植按舊路徑寫的分支或 patch，`check` 列出殘留的舊引用。`__file__` 相對路徑不自動改，逐一人工核對（58 處都與原目標相同）。
5. **子套件 `__init__.py` 只寫說明、不 import**；`twobyteasr/__init__.py` 的公開名稱與 `design/__init__.py` 的便利名稱改成第一次使用時才載入（PEP 562），避免 import 一個小模組就連帶載入辨識服務或 Qt 元件。
6. **打包設定改為遞迴複製 `twobyteasr` 鬆散原始碼並保留資料夾結構**，外部環境的 import 跟著新路徑走。
7. 規則由 `tests/test_package_layout.py` 守住：根目錄允許清單、子套件 `__init__` 不 import、產品碼不在模組層級 import `acceptance/`、`subtitle_rules/`／`system/`／`media/` 與列名例外以外的 `recognition/`／`providers/`／`storage/`／`local_models/` 不在模組層級載入 Qt、`system/` 與 `diagnostics/` 只依賴根目錄模組、worker 載入的模組只用標準函式庫。

## 影響

- 新人與 AI 先看 `ARCHITECTURE.md`、`docs/CODE_MAP.md`、`twobyteasr/README.md`；舊計畫、ADR、報告裡的平鋪路徑不改寫，查 `docs/MODULE_MOVES.md`。
- 正在進行、按舊路徑寫的工作要先用 `scripts/module_moves.py rewrite` 移植；併入共享工作區時（2026-10-15 18:26，其他工作階段暫停寫入）是在當時的工作樹上重放 `apply`，再三方合併本輪的人工修改；之後其他分支或 worktree 上按舊路徑寫的修改，同樣先用 `rewrite` 移植再合併。
- 不改變行為：工程格式、設定與使用者資料位置、辨識結果 schema、快捷鍵與播放器行為都沒變。`recognition/cache.py` 內容變動會讓 FireRed-LLM 複核階段的快取在第一次重跑時重新計算一次（該階段的快取簽名包含此檔內容），結果不變。
- 用 Setup 覆蓋舊版安裝時，舊的平鋪鬆散原始碼會殘留在安裝目錄但不會被載入；程式內更新按元件清單會刪除它們。
- 沒有做的：`subtitle_core.py` 與各辨識階段的 `import *` 循環、`app/ui.py` 等大檔案的拆分、`tests/` 與 `scripts/` 的分資料夾，都留給之後專門處理。
