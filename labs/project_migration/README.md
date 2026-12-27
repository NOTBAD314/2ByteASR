# 跨版本工程遷移、相容性及長期資料保存實驗室

用**真正的歷史版本**打開、修改、儲存合成工程，再用不依賴產品程式碼的比較器逐欄核對。「打得開」不算通過；每一個使用者資料都要還在。

實驗室不修改產品程式碼，也不讀取任何真實工程。所有工程都是合成的；要測自己的工程，只會使用您指定那一份的副本（見下方）。

| 文件 | 內容 |
|---|---|
| [MATRIX.md](MATRIX.md) | 相容矩陣與所有實測結果，由程式從 `evidence/` 產生 |
| [FINDINGS.md](FINDINGS.md) | 已確認的資料遺失與風險，附最小重現 |
| [COMPATIBILITY.md](COMPATIBILITY.md) | 相容性與降級策略，每項附實測依據 |
| [FORMAT_HISTORY.md](FORMAT_HISTORY.md) | 0.6.5 到 1.3.3 的格式考古 |
| [DESIGN.md](DESIGN.md) | 格式設計建議 |
| [WINDOWS_CHECKLIST.md](WINDOWS_CHECKLIST.md) | 這裡驗證不到、要在 Windows 主機完成的驗收 |

## 最重要的結果

1. **升級是安全的，有一個例外。** 42 個版本 × 25 種工程直升 1.3.3，1050 次中 1038 次所有欄位一致。例外是 0.8.4 以前的 AI 推薦片段：打開後「推荐」變成「待确认」，推薦範圍被清空（12 次）。
2. **1.3.2 起存過的工程，1.3.1 以前全部打不開**，訊息是英文的內部錯誤。原因只是多了一個空的字型欄位，`schema_version` 沒有變。
3. **舊版改過的工程回到新版後，從操作歷史跳回上一步可能改到另一句字幕**，沒有提示。條件是舊版刪除或插入過字幕、而且兩句文字相同。
4. **升級前的原檔在第 2 次存檔後就不存在了**，所有版本都一樣。
5. **一個辨識附件損壞，整個工程就打不開**，即使旁邊有完整的 `.bak`。附件「不見」時 1.3.1 起會自動復原，「損壞」時不會。
6. **保存的撤銷歷史沒有上限。** 600 句字幕整段平移再撤銷 6 次，歷史就是內容的 4.6 倍。
7. 長期反覆（最多 315 輪）沒有發現文字、時間、浮點數、樣式、譯文、ID、來源或附件漂移。
8. 存檔中斷與磁碟已滿共 112 個時間點，主檔每次都是完整的舊工程或完整的新工程。

## 執行

需要 Python 3.10（Windows 官方安裝檔最後一版 3.10.11 也可以）、`PySide6==6.9.2`、`Pillow`、`numpy`、`pypinyin`、`jieba`、`requests`、`pytest`，以及這個倉庫的版本標籤：

```bash
git fetch --filter=blob:none origin 'refs/tags/*:refs/tags/*'
```

在 `labs/project_migration` 目錄執行。全部階段約 12 分鐘（4 核心），也可以只跑幾個：

```bash
python -m pmlab.stages
```

```bash
python -m pmlab.stages pairs direct
```

| 指令 | 用途 |
|---|---|
| `python -m pmlab.stages [名稱]` | 自動化遷移測試；結果寫入 `evidence/<名稱>.json` |
| `python -m pmlab.report` | 由證據產生 `MATRIX.md` |
| `python -m pmlab.repro [R1 …] [--files 資料夾]` | 最小重現；`--files` 會留下每一步的工程檔 |
| `python -m pmlab.generate v0.6.5 v1.2.3 --out 資料夾` | 測試工程產生器：由指定版本自己的程式碼建立並存檔 |
| `python -m pmlab.own_copy 工程.2byteproj` | 用您有權使用的工程副本測試各版本 |
| `python -m pmlab.strategy needs 工程.2byteproj` | 不執行產品，列出哪些版本打得開、會丟什麼 |
| `python -m pmlab.archaeology` | 從各標籤的原始碼比較欄位、預設值、類型與規則 |
| `python -m pytest tests` | 實驗室自我檢查 |

`own_copy` 把工程與附件複製到實驗室自己的資料夾才使用；開始前與結束後核對原檔的 SHA-256。報告只列欄位名稱、數量與版本，不含字幕、路徑或人名。

## 怎麼確定結果可信

- **舊工程由舊程式寫出。** `pmlab/driver.py` 在獨立程序中載入該標籤的完整原始碼（`git archive`），用它自己的資料類別、編輯命令、Ctrl+S 流程與開檔準備。新增的只有 `assets/fonts`：標籤裡沒有字型檔，實驗室補上只含名稱與字重、沒有字形的檔案。
- **比較器不匯入產品。** `pmlab/digest.py` 直接讀 JSON 與附件，攤平成 `cues/<id>/text` 這樣的欄位表。不四捨五入、不去空白、不補預設值。
- **每一種「允許的差異」都有名稱、規則與次數**，寫在 `digest.EXPLAINED` 與 `matrix.ADDED`，結果裡看得到各解釋了幾個值。
- **自我檢查會故意弄壞東西**：完整工程的每一個值單獨改動或刪除，都必須被發現；另有 14 個故意弄壞存檔的「假版本」，全部必須被抓到，同一版本不弄壞時必須是一致。

## 測不到的地方

- 沒有開啟真正的視窗。實驗室使用視窗背後的同一套命令、歷史與存檔流程；對話框、按鈕與畫面要在 Windows 驗收。
- 在 Linux 執行。Windows 路徑只驗證「字串原樣保存」，沒有驗證找得到檔案；檔案鎖定、防毒軟體、網路磁碟、FAT/exFAT 都在 Windows 清單裡。
- 使用標籤的原始碼，不是當時發佈的安裝檔。
- 耐久測試每條路線約 15 秒，是數十到數百輪，不是數月。
- 沒有模型、媒體解碼與匯出；辨識與 AI 記錄都是合成內容。
- **Rust 2.0（`2BYTES01`）不在這個倉庫。** 實驗室留了接口：`PMLAB_EXTRA="名稱=原始碼資料夾|轉接器.py"` 可以把任何未公開的版本放進同一套矩陣，`digest.FORMATS` 可以加入非 JSON 的讀取器。這裡不放它的格式細節與結果。

## 目錄

| 路徑 | 內容 |
|---|---|
| `pmlab/sources.py`、`fonts.py` | 取得歷史版本 |
| `pmlab/driver.py`、`runner.py` | 在獨立程序中操作一個歷史版本；只准寫入實驗室資料夾 |
| `pmlab/generate.py`、`first_known.json` | 26 種合成工程；每個版本只會得到它當時認識的欄位 |
| `pmlab/digest.py` | 標準化資料摘要與逐欄比較 |
| `pmlab/matrix.py`、`faults.py`、`endurance.py`、`handover.py` | 矩陣、故障、耐久、策略驗證 |
| `pmlab/strategy.py` | 降級預檢、降級副本、接回、快照的原型 |
| `pmlab/stages.py`、`report.py`、`repro.py`、`own_copy.py`、`archaeology.py` | 指令 |
| `evidence/` | 每個階段的完整結果 |
| `tests/` | 自我檢查 |
