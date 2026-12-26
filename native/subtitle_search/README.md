# 字幕搜尋核心（原型）

獨立的 Rust 搜尋引擎，專門找字幕：打錯字、聽錯字、繁簡、拼音、數字寫法都找得到，也能把文字、時間、說話人和笑聲合在一起問。每個結果都指回字幕的穩定 ID、原文的字元範圍和時間。

**沒有接進正式 Studio**，也沒有改動這個資料夾以外的任何檔案。

- [REPORT.md](REPORT.md)：結果、數字、限制
- [docs/CONTRACT.md](docs/CONTRACT.md)：要接的人看這份（查詢契約與 Rust 介面）
- [docs/RESEARCH.md](docs/RESEARCH.md)：現有搜尋的研究、方案比較、設計理由
- [START_HERE_CODEX.md](START_HERE_CODEX.md)：接手的人先看這份

## 三分鐘試用

需要 Rust 工具鏈（rustup）。在這個資料夾：

```bash
cargo build --release -p ss-cli
```

```bash
target/release/subsearch search dimo scenarios/stream.2byteproj -g demo/glossary.json
```

```bash
target/release/subsearch ask 兔白说完之后小鹿笑了 scenarios/stream.2byteproj
```

```bash
target/release/subsearch ask --at 0:36.5 刚刚那个技能 scenarios/stream.2byteproj -g demo/glossary.json
```

```bash
target/release/subsearch replace 迪莫 迪摩 scenarios/stream.2byteproj -g demo/glossary.json
```

最後一個只會列出會改什麼。`replace` 永遠不改原檔：確認後要加 `--confirm 迪莫 --out 新檔案`，而且只有 `.srt` 和 `.jsonl` 會產生新檔；`.2byteproj` 只印出新的文字，要由 Studio 自己寫入。

來源可以是 `.2byteproj`、`.srt`、`.jsonl`（一行一條）、資料夾或 `.ssidx` 索引檔。檔案多的時候先建索引，之後只重做有變的部分：

```bash
target/release/subsearch index -o library.ssidx 一個放工程的資料夾
```

不想裝東西就用瀏覽器打開 `demo/subtitle-search.html`，引擎編譯成 WASM 放在裡面，離線也能用。

## 資料夾

| 位置 | 內容 |
| --- | --- |
| `crates/ss-core` | 引擎：正規化、索引、查詢、一句話、取代、存檔 |
| `crates/ss-files` | 讀工程、SRT、詞庫 |
| `crates/ss-cli` | `subsearch` 命令列與 JSON 行服務 |
| `crates/ss-wasm` | 給網頁用的薄層 |
| `crates/ss-bench` | 和 SQLite FTS、Tantivy、倒排索引、掃描的比較 |
| `bridge` | Python 端：呼叫服務、把 Studio 工程變成資料列、跟著 `StateDelta` 更新 |
| `scenarios` | 遊戲直播場景測試（108 題）和改過的預期清單 |
| `evidence` | 量測結果與可重跑的實驗 |
| `tools/make_data.py` | 重建引擎內建的字表 |

## 測試

```bash
cargo test -p ss-core -p ss-files -p ss-cli
```

```bash
python -m pytest native/subtitle_search/bridge -p no:cacheprovider -q --rootdir native/subtitle_search/bridge
```

第二個在專案根目錄執行，需要 Studio 的 Python 環境和已經編譯好的 `subsearch`。

示範頁（需要 Node 和 Playwright）：

```bash
cargo build --profile wasm -p ss-wasm --target wasm32-unknown-unknown
```

```bash
python demo/build.py
```

```bash
node demo/test_page.js
```

更久的隨機測試用 `SS_SEEDS=250 cargo test --release -p ss-core --test model`。

## 授權

程式跟著專案用 GPL-3.0-only。內建字表的來源見 [crates/ss-core/data/NOTICE.md](crates/ss-core/data/NOTICE.md)。
