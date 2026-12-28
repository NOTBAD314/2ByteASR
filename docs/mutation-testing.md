# 變異測試：確認測試真的抓得到錯誤

測試全部通過，只代表「沒有測試失敗」，不代表「錯誤會被發現」。這套工具在隔離副本裡故意放進一個小錯誤（一個「變異」），再跑相關測試：有測試失敗，代表抓到了；全部照常通過，就是盲區。

目前的分數、盲區與發現的產品缺陷見 [mutation-testing-results.md](mutation-testing-results.md)，新增的測試見 [mutation-testing-tests.md](mutation-testing-tests.md)。

## 改完核心演算法後（Codex 與開發者）

```bash
python -m scripts.mutation_testing gate --changed
```

它只看這次改到的檔案，做兩件事：

1. 重放必殺清單。`scripts/mutation_testing/sentinels.json` 記著過去確定抓得到的錯誤，`historical.json` 是真的發生過的事故。原本抓得到、現在抓不到，代表測試失去作用。
2. 在這次改動的行上另外放進最多 40 個新錯誤，列出沒有測試抓到的。

| 結束碼 | 意思 | 該做什麼 |
|--:|---|---|
| 0 | 已知錯誤全部抓到 | 看一下新錯誤的清單，處理 `survived` 與 `no_coverage` |
| 1 | 有已知錯誤抓不到，或它的測試本身已經失敗 | 修好測試或產品再交付；不要刪清單項目來變綠 |
| 2 | 環境無法執行 | 不是通過。修好環境再跑 |

已提交的分支用 `--changed origin/main`。`--strict` 讓新錯誤存活也算失敗。`--json 檔名` 輸出機器可讀的結果。

輸出裡的 `STALE` 表示原本的敘述已經改寫，舊錯誤放不進去。確認新寫法有測試守著，再更新清單。

### 交給 Codex 的指示

`AGENTS.md` 不在這個倉庫裡。把下面這段貼進 Codex 會讀的指示檔：

```text
改了 twobyteasr/ 底下的程式後，交付前執行：
python -m scripts.mutation_testing gate --changed
- 結束碼 0：讀新錯誤清單。對每個 survived 與 no_coverage 補一個行為測試，或在交付說明寫出為什麼結果相同。
- 結束碼 1：有已知錯誤抓不到了。修好產品或補回測試再交付。不要修改既有測試，也不要刪 sentinels.json 的項目來過關。
- 結束碼 2：環境無法執行。這不算通過，照實回報。
做法與分類見 docs/mutation-testing.md。
```

實際試過三種改動：只加註解，6 個已知錯誤全部抓到，結束碼 0；把片段速度漏算，結束碼 1，並列出是哪個測試守著；加了兩行沒有測試檢查的程式碼，結束碼 0，但列出 5 個沒抓到的新錯誤。在 4 核心的機器上用兩個工作程序，各花 20 秒到 5 分半。

### 遇到存活的錯誤時

```bash
python -m scripts.mutation_testing replay <編號>
```

會顯示差異並重跑。依序判斷：

1. 使用者看得出差別嗎？看不出（例如只影響記錄文字，或另一層已經擋住），用 `judge <編號> --same "理由"` 記進 `judged.json`。報告會把它列為等價；它不會被算成抓到。
2. 看得出來，就寫一個**行為測試**：從使用者的操作開始，檢查存下來的工程、輸出的檔案、畫面上的時間或音量。
3. 在正常產品上確認新測試通過，再用 `replay <編號> --tests <新測試檔>` 確認它抓得到這個錯誤。`<編號>` 也可以是歷史事故的名稱。

補測試時想知道還漏掉什麼，用 `try`。它把一個產品檔的全部錯誤對上指定的測試，列出沒抓到的，不必先有基準，也不影響已存的紀錄：

```bash
python -m scripts.mutation_testing try twobyteasr/timeline/studio_selection.py --lines 20-50 --tests tests/test_a_click_takes_the_whole_linked_clip.py
```

不要用「原始碼裡有這段文字」「某個內部函式被呼叫幾次」來殺死變異。變異只改記憶體裡的程式，不改磁碟，讀原始碼的測試本來就抓不到。也不要為了讓關卡通過而修改既有測試。

## 結果怎麼分類

| 分類 | 意思 | 算進分數嗎 |
|---|---|---|
| `killed` | 測試因為這個錯誤而失敗。同一個測試在沒有錯誤時重跑兩次都通過，而且不是靠前面的測試留下的東西才失敗 | 是 |
| `survived` | 選中的測試全部照常通過 | 是 |
| `no_coverage` | 沒有任何測試執行到這一行 | 是，算沒抓到 |
| `equivalent` | 位元組碼完全相同，或人工確認行為相同 | 否 |
| `invalid` / `compile_error` | 放不進去，或放進去後不能編譯 | 否 |
| `environment_blocked` | 測試程序起不來，或這一行的測試在目前環境本來就不通過 | 否 |
| `unstable` | 殺死它的測試在沒有錯誤時也會失敗 | 否 |
| `timeout` | 超過基準時間推得的上限 | 否，另外列出 |

變異分數 = `killed` ÷（`killed` + `survived` + `no_coverage`）。編譯失敗、環境錯誤與超時都不會變成「抓到」。

## 完整流程

需要能跑單元測試的 Python 3.10，另外安裝 `coverage`。所有產物都在 `tmp/mutation/`，可以整個刪除。

```bash
python -m scripts.mutation_testing baseline --round r1
```

```bash
python -m scripts.mutation_testing baseline --round r2 --mode branch
```

```bash
python -m scripts.mutation_testing run --count 500 --stage s1
```

```bash
python -m scripts.mutation_testing report
```

- 只有每一輪基準都通過的測試才有資格殺死變異。
- 順序固定：`--count 5000` 的前 500 個就是 `--count 500`。同一份原始碼與測試的結果會直接沿用，中斷後重跑同一行指令就會接著做。
- `--group`、`--path`、`--category` 可以只跑一部分；`plan --list` 先看會跑什麼。
- `confirm` 用大得多的測試上限複核存活的變異；`reproduce` 抽樣重跑，量測結果的可重現率。
- `inventory` 盤點測試本身：沒有檢查、恆真、只驗證呼叫、照抄實作等。
- `sentinels` 由結果重新挑選必殺清單，並更新 `coverage_map.json`（每個產品檔最相關的測試檔）。每個候選都會單獨重放，連續兩次抓到才收，所以清單在沒改任何程式時不該有失敗的項目。1,400 個約需半小時。

倉庫不收、但測試需要的工具，放進 `tmp/mutation/extras/`，會照相同路徑連進副本。例如 `extras/tools/ffmpeg/bin/ffmpeg`、`extras/renderer/node_modules`。補好之後只重跑沒通過的測試檔：

```bash
python -m scripts.mutation_testing baseline --round r1 --again
```

測試想連外部網路時一律拒絕（本機位址照常），想連哪些主機記在基準裡，`inventory` 會列出來。

產品或測試改過之後不必重建基準。再跑一次相同的 `baseline` 指令，它只重量「執行過那些產品檔的測試檔」與「改過的測試檔」。

### Rust 合成內核

```bash
python -m scripts.mutation_testing rust --name geom -- -p tb-geom
```

包裝 `cargo-mutants`。內核測試會往上找 `assets/`，直接執行 `cargo mutants` 時副本位置不對，基準就會失敗，所以要走這個入口。

### 新增一個歷史事故

在 `historical.json` 加一行：`edits` 寫出「會讓事故重現」的改動，`old` 必須在檔案裡只出現一次，或用 `after` 指定起點。然後找出抓得到它的測試：

```bash
python -m scripts.mutation_testing historical <名稱> --survey --save
```

`--survey` 用影響圖找既有測試。已經知道是哪個測試檔，就改用 `--tests <測試檔>`。`--save` 會把真正抓到它的那個測試寫回 `historical.json`。沒有測試抓得到，就先寫測試。

事故在產品裡還沒修好時，沒有東西可以「弄壞」。這種寫在同一個檔案的 `still_in_product`，並附一個標記為 `xfail(strict=True)` 的測試。每次跑關卡都會列出來。修好之後那個測試會變成失敗（XPASS），提醒你拿掉標記，並把它移到上面的清單。

## 它怎麼保證不污染正式原始碼

- 變異是「檔案的第幾個位元組換成什麼」，只套用在記憶體裡的程式碼，連副本的檔案都不寫。
- 測試在 `tmp/mutation/sandboxes/` 的副本裡跑；沒有標記檔的資料夾一律不碰。
- 每次執行前後比對所有檔案的雜湊。產品檔不同就報錯並列出檔名；`tests/`、`docs/` 與平台自己的變動不算，所以跑的時候可以繼續寫測試。
- 被測程式用 `sys.executable` 開的 Python 子程序會帶著同一個變異。以打包後的執行檔啟動的子程序不會。

## 為什麼不是現成工具

| 工具 | 試用結果（`clip_time_mapper.py`，228 行，5 個測試） | 結論 |
|---|---|---|
| mutmut 3.10 | 438 個變異，每秒約 15 個。把所有變異寫進同一個檔案（228 行變成 10,394 行），再切換 | 小型純函式模組好用。本專案的測試必須一檔一程序，而且沒有鎖定、版本、幀、增益、字幕 ID 這類領域錯誤，所以不當主力 |
| Cosmic Ray 8.9 | 550 個變異，每秒約 3.5 個。逐一改寫磁碟上的檔案，再重跑整個測試指令 | 沒有測試影響分析，兩千多個測試檔跑不動 |
| cargo-mutants 27 | 直接可用於 `native/twobyte_engine` | 採用，外面包一層讓測試找得到 `assets/` |
| 自製（AST 定位，文字替換） | 只套用在記憶體；依逐行影響圖挑測試；含 19 類錯誤 | 採用 |

Linux 與 macOS 用分叉執行；Windows 沒有分叉，每個變異開一個新的 Python，結果相同但較慢。
