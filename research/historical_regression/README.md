# 完整 Git 演化、歷史回歸與缺陷產生機制研究

這個資料夾只有研究結果、資料與工具；沒有改動任何產品程式或既有測試。`patches/` 裡的補丁只是參考，沒有套用。

| 想看什麼 | 檔案 |
|---|---|
| 結論、歷史回歸、缺陷怎麼產生、重構建議 | [REPORT.md](REPORT.md) |
| 十五個重點模組各自的風險 | [MODULES.md](MODULES.md) |
| 給 Codex 的修復順序，含重現指令 | [CODEX_FIX_LIST.md](CODEX_FIX_LIST.md) |
| 修改影響分析工具 | [impact/](impact/) |
| 歷史反例與重播工具 | [replay/](replay/) |
| 要在 Windows 主機執行的重播 | [replay/windows/](replay/windows/) |
| 演化資料庫的產生與查詢 | [history/](history/)、[data/](data/) |

以下指令都在倉庫根目錄執行。Windows 請把 `python` 換成專案的 `.venv-main\Scripts\python.exe`（另需安裝 pytest 與 pytest-timeout）。

## 修改影響分析

改完程式、提交前：

```bash
python research/historical_regression/impact/impact.py --tests-out run.txt
```

```bash
python -m pytest -q @run.txt
```

它會列出：受影響的功能、同一呼叫鏈上修過的問題、該跑的測試與每個測試被選中的理由、要人工確認的操作、是否碰到工程格式、設定、快取或使用者檔案；
以及三種歷史上真的發生過的危險：**函式退回舊版寫法**、**匯入已經搬走的模組**、**同一個名字定義兩次**。

常用參數：

| 參數 | 用途 |
|---|---|
| `--base 1.3.3 --head HEAD` | 比較兩個版本；可用提交、分支或發行版號 |
| `--patch a.patch b.patch` | 分析還沒套用的補丁，可以依序給好幾個 |
| `--budget 30`、`--minutes 5` | 限制測試檔數或單一行程的時間；`--budget 0` 列出全部 |
| `--json out.json` | 給其他程式讀 |
| `--fail-on-risk` | 有上述三種危險時以 2 結束，可放進 CI |

工具只讀 Git 與原始碼，不執行產品，也不改工作樹。第一次建立索引約半分鐘，之後使用 `.git` 裡的快取。

**每次發行後**重建一次資料，否則新函式沒有動態覆蓋，只能靠靜態關係選測試（輸出會註明）：

```bash
python research/historical_regression/impact/build_data.py lineage --repo . --out research/historical_regression/data
```

```bash
python research/historical_regression/impact/build_data.py cochange --repo . --out research/historical_regression/data --ref main
```

```bash
python research/historical_regression/impact/build_data.py coverage --repo . --out research/historical_regression/data --run --jobs 5
```

最後一個會執行整套測試，四核心約一到兩小時，中斷後用同一個指令續跑。

**每修好一個缺陷**，在 `data/history.json` 的 `fixes` 加一筆，之後改到同一個函式的人就會被提醒，並且一定會跑到那個測試：

```json
{"id": "1.3.4:tail_sound", "version": "1.3.4", "test": "tests/test_tail_sound.py", "cases": ["test_tail_sound"], "failure": "IndexError", "note": "", "functions": ["twobyteasr/projects/studio_project.py::_ensure_linked_av_contract"]}
```

選測試的準確度用 `impact/evaluate.py` 檢驗：在函式裡放一個小錯，看選到的測試抓不抓得到，並抽查沒被選到的測試。結果見 [REPORT.md](REPORT.md)。

## 歷史反例重播

需要完整歷史（淺層複製請先執行 `git fetch --unshallow`）。每一版都解到暫存資料夾執行，不會切換你的工作樹。

```bash
python research/historical_regression/replay/replay.py --cases research/historical_regression/replay/cases/case_older_program_opens.py --versions releases
```

用專案自己的測試，換成別版的原始碼：

```bash
python research/historical_regression/replay/replay.py --tests-from 0.8.0 --tests tests/test_p74d_applied_visual_multitrack.py --versions 0.8.0,0.8.2,1.3.3
```

- `replay/releases.json`：46 個發行版與對應提交。其中 `0.8.0-withdrawn` 是撤回的第一次 0.8.0，`0.8.1-docker` 是合併容器支援後、0.8.2 之前的主線。
- `replay/causal.py`：把壞版本的單一函式換成好版本的寫法，反例翻轉才算證實。
- `replay/project_formats.py`：各版本存的工程互相開啟、再存檔、逐欄比對。
- `replay/cases/` 刻意命名為 `case_*.py`，平常的 `pytest` 不會收集到；有些案例在現行版本**本來就會失敗**，因為缺陷還在。

## Windows 主機重播

這裡是 Linux 環境，以下兩個**還沒有在 Windows 上執行過**：

```powershell
.venv-main\Scripts\python.exe research\historical_regression\replay\windows\host_replay.py --repo .
```

```powershell
.venv-main\Scripts\python.exe research\historical_regression\replay\windows\share_lock.py --source .
```

第一個把 16 組只能在 Windows 判斷的歷史修復放到修正前、修正後與現行版本執行；標示 desktop 的會開真的視窗，執行時請不要操作滑鼠。
第二個用真的檔案鎖檢查各種存檔會不會等待。設定與資料都指到暫存資料夾，不碰使用者資料。

## 資料檔

| 檔案 | 內容 |
|---|---|
| `defects.json` | 本次所有缺陷：狀態、哪一版開始、證據種類、成因、修法、重播方式。報告與 `MODULES.md` 以它為準 |
| `history.json` | 影響分析使用的歷史失敗紀錄：以重播確認的修復與回歸，對應到函式 |
| `replayed_fixes.csv` | 逐一重播過的歷史修復：修正前失敗、修正後通過，以及 1.3.3 的結果 |
| `known_defects.json` | 已用反例證實有缺陷的函式，用來檢驗排名 |
| `rollbacks.csv` | 退回舊版寫法的函式與逐一判讀 |
| `szz_check.json` | 推定引入版本與重播結果的對照 |
| `commits.csv`、`releases.csv` | main 每個提交的分類與規模、每次發行的規模 |
| `files.csv`、`functions.csv` | 檔案與函式的改動次數（函式列出改過三次以上的） |
| `module_timeline.csv`、`modules.json` | 模組 × 版本的時間線、十五個模組的統計 |
| `fixes.json` | 發行說明中的 216 項修復，標上模組與回歸類型 |
| `function_history.json.xz` | 每個函式在各發行版的寫法雜湊，用來發現退回舊版 |
| `cochange.json` | 小型提交裡一起改的檔案 |
| `coverage.json.xz` | 現行版本每個測試檔實際執行過哪些函式 |
| `ranking.csv`、`structure.json` | 高風險函式排名、重複實作與結構掃描 |
| `ci_main.csv` | main 上每次 CI 的結果與失敗步驟 |
| `red_tests.json` | 1.3.3 沒有通過的測試檔：Linux 與 Windows 的結果、原因、從哪一版開始失敗 |
| `main_status.csv` | 29 個缺陷在 2026-12-27 的 main、各自的修復 PR，以及全部修復 PR 合在一起時的反例結果 |
| `impact_check.json` | 影響分析準確度檢驗的 24 個小錯與結果 |

SQLite 演化資料庫約 120 MB，沒有放進倉庫；用 `history/history_db.py` 重建約十分鐘。
