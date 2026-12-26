# 時間軸核心驗證平台（timeline lab）

可以連續執行數小時的自動化平台，用來找出時間軸核心的資料錯誤。它不修改、也不引用 `twobyteasr/` 與 `native/twobyte_engine` 的任何程式碼；只有轉接器會載入現行 Python 核心來當被測對象。

- 規則與來源：[`CONTRACT.md`](CONTRACT.md)
- 本輪結果、反例、已修復與未修復問題：[`REPORT.md`](REPORT.md)
- 補丁：[`patches/`](patches)
- 完整的執行證據：[`evidence/`](evidence)

**這個倉庫裡沒有 Rust 時間軸核心，也沒有 2BYTES01 的實作。** 現階段的被測對象是 Python 正式核心；接上 Rust 核心的方法見下方。

## 組成

| 位置 | 內容 |
|---|---|
| `crates/tl-contract` | 資料型別、39 個命令、核心介面、不靠模型的不變條件 |
| `crates/tl-model` | 獨立參考模型。每次提交都保留完整工程副本，來源時間用精確分數計算 |
| `crates/tl-lab` | 產生器、比較、縮減、可續跑的長測、邊界測試、報告、proptest |
| `crates/tl-standin` | 模型的回聲核心與 56 種故意放入的錯誤，用來檢查平台本身抓不抓得到 |
| `crates/tl-store` | 模擬磁碟、暫代存檔格式與故障注入（**不是** 2BYTES01） |
| `bridge/python_core.py` | 把 Python 正式核心接到管道協定 |
| `regressions/` | 對正式核心的永久回歸測試，以及存檔中斷測試 |

## 準備

```bash
cd native/timeline_lab
```

```bash
cargo build --release
```

測試 Python 核心還需要 `PySide6`、`numpy`、`pytest`，並設定：

```bash
export QT_QPA_PLATFORM=offscreen TIMELINE_LAB_PYTHON=python3
```

| 環境變數 | 作用 |
|---|---|
| `TIMELINE_LAB_PYTHON` | 執行轉接器的 Python |
| `TIMELINE_LAB_SOURCE` | 要測的原始碼目錄（預設是這個倉庫） |
| `TIMELINE_LAB_KNOWN` | 已知差異清單，以逗號分隔；產生器會繞開它們並計數。未設定時使用 1.3.3 的清單 |
| `TIMELINE_LAB_CAPTIONS` | `auto`（預設）或 `legacy`，兩種字幕資料路徑 |

套用全部補丁之後，請把已知差異縮到只剩未修復的兩項：

```bash
export TIMELINE_LAB_KNOWN=adjacent_replaced_words,manual_mark_lost_when_captions_divide_or_join
```

## 工程規模

| 名稱 | 片段與字幕 |
|---|---|
| `tiny`、`small` | 最多 24 句字幕，適合大量短序列 |
| `dense` | 少量片段、60～110 句字幕。正式核心從 64 句起改走另一條程式路徑，所以單獨列出 |
| `medium` | 約 80～240 句 |
| `large` | 約 1,200～2,400 句 |
| `huge` | 約 8,000～12,000 句 |

## 執行

第一層，每個命令的邊界（約 80 秒）：

```bash
target/release/timeline-lab boundaries
```

第二至第四層，長時間執行。達到任一上限就停；用同一個命令再執行一次會接著跑：

```bash
target/release/timeline-lab run --out runs/night --changes 1000000 --minutes 240 --seed 1 --workers 3
```

看結果（覆蓋率、每種操作次數、每個規模、失敗）：

```bash
target/release/timeline-lab report runs/night
```

重播反例，以及把反例縮短：

```bash
target/release/timeline-lab replay runs/night/failures/*.json
```

```bash
target/release/timeline-lab shorten runs/night/failures/某個反例.json --seconds 300
```

縮短以重放時最先出現的失敗為準。若失敗取決於核心產生的隨機 ID，重放可能通過，請多試幾次。

對正式核心的永久回歸測試：

```bash
python3 -m pytest regressions -q
```

平台自我檢查（模型、性質測試、故意放入的錯誤、存檔故障）：

```bash
cargo test --release
```

```bash
target/release/timeline-lab mutants --changes 15000
```

```bash
target/release/timeline-lab faults --histories 6 && target/release/timeline-lab faults --defects yes
```

```bash
python3 regressions/sabotage_saves.py
```

### 執行結果放在哪裡

`--out` 目錄內：`plan.json`（種子與設定）、`batches/NNNNNN.json`（每批的規模、情境、每個序列的種子、步數與指紋、每種操作計數）、`failures/*.json`（初始工程、操作序列、失敗步驟、第一個錯誤欄位、預期與實際），以及同名 `.min.json`（縮減後）。原始序列與縮減序列都會保留。

同一種失敗在一次長測裡只存前 3 個完整檔案，並縮短第 1 個；其餘的種子、失敗步驟、錯誤欄位、預期與實際都在批次檔內。任何序列，不論有沒有失敗，都能由種子完整重建：

```bash
target/release/timeline-lab rebuild --seed 0x種子 --scale small --scenario ripple --length 150
```

大型工程每個受測行程約需 0.5 GB 記憶體，請依此決定 `--workers`。

## 接上 Rust 核心

有兩種方法，擇一即可。

**直接連結**：為核心實作 `tl_contract::TimelineCore`（`crates/tl-contract/src/core.rs`），並在 `crates/tl-lab/src/main.rs` 的 `make_core` 加一個名稱。

**管道**：寫一個小程式，從標準輸入每行讀一個 JSON，向標準輸出每行回一個 JSON，然後執行：

```bash
target/release/timeline-lab run --out runs/rust --core "pipe:/path/to/program" --changes 100000
```

| 請求 | 回覆的 `ok` |
|---|---|
| `{"ask":"capabilities"}` | `{"core_name":…,"is_production_code":true,"commands":[…],"native_envelope":true,"persistence":true,"copies":true,"names_reasons":true}` |
| `{"ask":"open","project":{…}}` | `{"revision":0,"project":{…}}` |
| `{"ask":"submit","envelope":{"project_id":…,"base_revision":…,"request_id":…,"command":{"op":"ripple_start","at":1200}}}` | `{"revision":…,"project":{…},"answer":{"outcome":"committed","revision":…}}`，或 `{"outcome":"duplicate",…}`、`{"outcome":"rejected","reject":{"code":"locked","message":…}}` |
| `{"ask":"reopen"}` | 存檔、關閉、再開啟之後的 `{"revision":…,"project":{…}}` |
| `{"ask":"copy_project"}`、`{"ask":"read_copy"}` | `{}`、`{"project":{…}}` |

核心內部出錯時回 `{"fault":"說明"}`，平台會當成失敗記錄。`commands` 只列已實作的命令即可，其餘不會送出，也會在報告中看得到。工程與命令的 JSON 形狀以 `tl-contract` 的型別為準，`failures/*.json` 裡有現成例子。

接上後建議依序：`boundaries` → `run --scales tiny --changes 10000` → 全規模長測。`proptest` 也可以指向它：

```bash
TIMELINE_LAB_CORE="pipe:/path/to/program" cargo test --release --test properties
```

真正的 2BYTES01 存檔要實作 `tl_store::ProjectStore`，之後 `faults` 的全部故障就能直接套用。
