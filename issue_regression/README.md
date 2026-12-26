# Issue Regression

把 GitHub 上回報過的問題變成可以重跑的案例，並在每個發行版上重播，確認問題真的修好了。

- 結果總表：[MATRIX.md](MATRIX.md)
- 還沒修好的：[OPEN_DEFECTS.md](OPEN_DEFECTS.md)
- 容易再發生的：[RECURRENCE.md](RECURRENCE.md)
- 先修什麼：[START_HERE_CODEX.md](START_HERE_CODEX.md)

只讀取 GitHub，沒有任何會留言、修改或關閉 Issue 的程式。

## 開始

在儲存庫根目錄執行，使用執行主程式的那個 Python：

```bash
python -m issue_regression run
```

```bash
python -m issue_regression show 28
```

```bash
python -m pytest -q tests/test_issue_regression_cases.py -k 28-
```

`run` 遇到已知未解決的案例不算失敗，其他案例失敗會回傳 1。加上 `--data-only` 可跳過視窗測試，約 3 秒完成。

## 指令

| 指令 | 用途 |
|---|---|
| `list`、`show 編號` | 每個 Issue 的實際狀態與完整紀錄 |
| `history 編號` | 每個案例在哪一版壞掉、哪一版修好，以及應該先看的提交 |
| `run` | 在目前的原始碼執行；`--open` 只跑未解決的，`--strict` 全部算 |
| `replay` | 在舊版本重播；`--save` 才會寫入 `evidence/replay.json` |
| `generate` | 產生 JSON、Python、Rust 測試、固定回覆、字幕、影片、工程、Windows 步驟；影片要加 `--kind video` |
| `serve 檔案` | 在本機提供固定的模型回覆，讓桌面程式連線重現翻譯問題 |
| `desktop 場景` | 逐步執行 Windows 步驟並存下結果 |
| `fetch` | 列出 GitHub 上還沒有紀錄的 Issue |
| `intake --number 編號` | 新 Issue 變成標準紀錄草稿，附上建議 |
| `suggest --file 檔案` | 只看建議，不建檔 |
| `validate`、`matrix --check`、`privacy 檔案` | 檢查紀錄、文件與個人資訊 |

`replay` 需要發行版標籤（`git fetch --tags`）。它把舊版本解壓到 `tmp/issue-regression/`，不會切換分支。

## 收到新 Issue

1. `python -m issue_regression intake --number 編號`。輸出會列出可能的模組、相關舊問題、要先跑的測試、最少要問的問題，以及修好後要驗證的變體。
2. 在草稿填好 `TODO` 和每個案例的 `expect`（正確的結果），刪掉 `draft`。草稿在 `tmp/issue-regression/inbox/`。
3. 移到 `issues/` 與 `cases/`，檔名用四位數編號，例如 `0029.json`。
4. `python -m issue_regression replay --issue 編號 --save`，確認它在有問題的版本真的失敗。沒有失敗就代表還沒重現。
5. 目前仍失敗的案例，編號寫進 `open_defects.json`。
6. `python -m issue_regression matrix --write`，再執行 `validate`。

建議來自 `modules.json` 的關鍵字，只是起點。對現有 14 個 Issue，第一個建議都正確，但關鍵字就是看著這些 Issue 寫的，不能當成準確率。

## 修好一個問題

1. 修產品程式，執行 `python -m issue_regression run --issue 編號`。
2. 輸出會指出哪些已知問題現在通過了。把這些編號從 `open_defects.json` 移除，它們從此就是永久測試。
3. 發行後執行 `replay --version v新版 --save` 與 `matrix --write`。

## 不能怎麼做

- 不改 `expect` 來配合程式。只有產品決定改變時才改，並在 `why` 寫明原因。
- 不把曾經通過的案例放進 `open_defects.json`。測試會檢查它在最新重播的版本確實失敗。
- 不用 skip 或 xfail。
- `role` 是 `guard` 的案例代表「這種情況仍要擋下」。關掉數字檢查可以讓 #28 其他案例全過，但會讓 guard 失敗。
- Issue 已關閉不代表修好了，以重播結果為準。

## 案例格式

```json
{"id": "28-ja-clock-half", "check": "translation.validate", "role": "boundary", "origin": "synthetic",
 "why": "30 分寫成「半」",
 "input": {"source": "10時30分に集合", "answer": "十点半集合", "language": "ja", "target": "zh-Hans"},
 "expect": {"error": ""}}
```

| 欄位 | 說明 |
|---|---|
| `check` | 問產品什麼，定義在 `checks.py`；`pytest` 表示執行 `input.file` 這個視窗測試 |
| `role` | `original` Issue 原資料、`boundary` 邊界、`language` 語言、`entry` 其他入口、`similar` 相似問題、`guard` 不可放寬 |
| `origin` | `issue-text` 來自 Issue 內文、`maintainer-sample` 來自維護者的測試或樣本、`synthetic` 自己編的 |
| `expect` | 只列要比較的部分；`null` 表示還沒決定，不會執行 |

沒有任何 `issue-text` 案例的 Issue 會標示「尚未重現原案例」。

## Rust

字幕規則目前都在 Python，`native/` 沒有對應的程式。`rust/` 是獨立的 crate，用同一份案例檔檢查產品；之後若把規則移到 Rust，實作 `Subject` 就能跑同樣的案例。不會影響 `native/`。

```bash
cd issue_regression/rust && ISSUE_REGRESSION_PYTHON=python cargo test
```

## 限制

- 使用者的截圖、診斷包和原始工程都無法取得，相關案例是依文字描述編的。
- Windows 步驟還沒有在 Windows 上執行過。視窗測試是在 Linux 的無畫面模式執行。
- 0.8.0 與 0.8.1 的程式結構不同，大部分案例無法執行。顯示「v0.8.2 起失敗」時，實際可能更早。
- 1.3.0 到 1.3.2 的公開原始碼缺少部分 `assets/`，工作台打不開。重播視窗測試時用目前版本的檔案補上。
- 公開歷史每一版只有很少的提交，所以多半只能定位到「哪一版」，無法定位到單一修改。
- 個人資訊過濾認得電子郵件、帳號、群號、電話、路徑、附件和金鑰，認不得人名。
- `scripts/release_public_tree.py` 會依私有來源重建 `tests/`。這些檔案若沒有合併回私有來源，下次發行時 `tests/test_issue_regression_*.py` 會被移除。
