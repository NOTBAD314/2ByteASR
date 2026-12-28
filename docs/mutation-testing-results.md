# 變異測試結果

2026-12-27。測的是 `4d3ca87` 這一版的產品程式碼。這個分支沒有改過產品；後來從 `main` 併入的新功能（長影片理解、粗剪提醒）沒有測到。工具用法見 [mutation-testing.md](mutation-testing.md)。

## 結論

**原本的測試，大約每兩個錯誤只抓得到一個。** 我們在 19 個高風險模組放進 5,000 個小錯誤，原本的測試抓到 51.8%。補了 240 個測試檔之後是 **74.1%**。

- **跑到不等於檢查到。** 測試執行過 81.4% 的敘述、69.9% 的分支，高風險模組多在 85–99%。但測試明明跑過那一行，錯誤仍有四成沒被發現（只看有執行到的程式碼，抓到率是 58.9%，現在 77.6%）。
- **沒看過的錯誤也進步了。** 補測試時我們看過那 5,000 個錯誤，所以中途另外抽了 3,000 個從沒看過的：49.2% → 62.2%。最後又抽了 1,000 個全新的：46.7% → **63.1%**，這才是現在的真實水準。
- **歷史真實問題：** 九類事故中有八類重做成 21 個錯誤，現在全部有測試抓得到。另有三個在產品裡**還沒修**：F29 的兩種表現，以及鎖定字幕仍可單句重翻。
- **過程中找到 64 個產品缺陷**，其中 19 個會弄壞使用者內容，或讓工程存不了檔、匯不出字幕。每一個都附了最小重現測試，20 個已有修正 PR（2026-12-27 起陸續合併，現況見缺陷表前的說明）。
- **CI 目前只跑 8 個測試檔。** 負責整套測試的那一步載入就中止，一項都沒執行。測試再好，不執行就沒有用，應該最先處理。

## 最該先做的事

1. 讓 CI 真的執行整套單元測試（[PR 38](https://github.com/NOTBAD314/2ByteASR/pull/38) 處理這件事，2026-12-27 已合併）。
2. 合併修正「會弄壞使用者內容」的 PR（見下表 1–7），並修正還沒有人處理的十二個。最要緊的是第 46 個：生成一次精彩剪輯，沒選到的字幕就失去譯文，返回完整錄播也拿不回來。其他十一個：第 36 個會把錯誤的單字替換存進詞庫，之後每次辨識都受影響；第 38 個會在存檔後把素材長度改錯；第 39–41 個讓「再生成一次剪輯」的新片段沒有字幕，或讓字幕掉字；第 42 個在剪輯期間合併說話人後，匯不出字幕；第 43 個在復原又重做之後，一直存不了檔；第 47 個讓忽略過的說話人恢復後，字幕停在剪片之前的時間；第 54 個讓做過人聲分離的片子剪輯後，有一段沒有聲音或聲音對不上畫面；第 57 個讓刪掉再新建的音軌沿用舊設定，有幾秒完全沒有聲音；第 58 個讓交給新說話人的那句字幕看不見，也匯不出去。另外第 63 個讓「对齐选区歌词」整個功能不能用，一個測試早就在報這件事。
3. 把約 20 個不在版本庫裡的測試素材補進來，恢復 188 個測試。
4. 每次改核心演算法後執行 `python -m scripts.mutation_testing gate --changed`。

## 分數

變異分數 = 抓到 ÷（抓到 + 跑過但沒抓到 + 沒有測試跑到）。編譯失敗、環境阻擋、超時、等價都不算分，也不會被當成「抓到」。

### 用來補測試的 5,003 個錯誤

| 分類 | 補測試前 | 補測試後 |
|---|--:|--:|
| 抓到 | 2,558 | 3,664 |
| 跑過但沒抓到 | 1,783 | 1,060 |
| 沒有測試跑到 | 594 | 219 |
| 超時 | 31 | 26 |
| 環境阻擋 | 17 | 13 |
| 等價 | 19 | 20 |
| 編譯失敗 | 1 | 1 |
| 無效 | 0 | 0 |
| 測試不穩定 | 0 | 0 |
| **變異分數** | **51.8%** | **74.1%** |
| 只看有執行到的 | 58.9% | 77.6% |

抓到的方式：斷言不成立 2,531、產品丟出例外 1,127、程序中止 6。

| 模組 | 試過 | 補測試前 | 補測試後 | 還漏掉 |
|---|--:|--:|--:|--:|
| 取消、子程序與資源回收 | 267 | 36.2% | 54.2% | 114 |
| 快取 | 261 | 46.7% | 65.1% | 89 |
| 工程持久化 | 265 | 45.1% | 65.9% | 90 |
| 工程交易（本倉庫由 Python 實作） | 159 | 60.4% | 67.3% | 52 |
| 匯出邊界 | 394 | 43.1% | 67.8% | 127 |
| 字幕 ID 與字幕拼接 | 287 | 49.6% | 68.1% | 90 |
| 檔案恢復 | 302 | 55.2% | 72.6% | 82 |
| 關鍵幀與動畫 | 280 | 60.5% | 73.1% | 73 |
| Q/W 與波紋刪除 | 168 | 55.8% | 74.5% | 42 |
| 翻譯提交 | 238 | 53.0% | 74.6% | 60 |
| 智慧聽校 | 251 | 55.2% | 75.2% | 62 |
| 時間軸剪輯 | 326 | 53.1% | 77.8% | 72 |
| 音訊增益與播放映射 | 264 | 53.1% | 79.7% | 53 |
| 字幕與音訊時間映射 | 232 | 46.1% | 80.0% | 46 |
| 聲學時間 | 247 | 52.2% | 80.0% | 49 |
| Undo/Redo | 220 | 58.6% | 80.5% | 43 |
| 個人化學習與詞庫 | 260 | 58.3% | 81.1% | 49 |
| AI 任務恢復 | 316 | 54.3% | 82.7% | 54 |
| 軌道鎖定與多軌聯動 | 266 | 56.2% | 88.0% | 32 |

| 放進去的錯誤 | 試過 | 補測試前 | 補測試後 | 還漏掉 |
|---|--:|--:|--:|--:|
| 多一格或少一格 | 56 | 35.7% | 50.0% | 28 |
| 常數改變 | 191 | 38.3% | 51.9% | 91 |
| 大於改成大於等於 | 259 | 22.6% | 53.3% | 119 |
| 快取該失效沒失效 | 188 | 47.0% | 62.4% | 70 |
| 忽略一個欄位 | 617 | 39.4% | 63.9% | 221 |
| 取消沒有作用 | 132 | 36.6% | 65.1% | 45 |
| 略過版本檢查 | 263 | 45.9% | 68.0% | 83 |
| 略過驗證 | 396 | 38.8% | 69.1% | 121 |
| 少做一步 | 235 | 48.7% | 71.1% | 67 |
| 略過鎖定檢查 | 174 | 55.7% | 75.3% | 42 |
| 把失敗當成功 | 140 | 48.6% | 76.3% | 33 |
| 加減乘除互換 | 272 | 51.1% | 76.3% | 64 |
| 忽略部分回覆 | 278 | 54.8% | 77.1% | 62 |
| 時間偏移、開始與結束對調 | 325 | 52.3% | 78.6% | 69 |
| 編號對錯 | 224 | 50.9% | 79.2% | 46 |
| 略過一次保存 | 298 | 67.9% | 85.4% | 43 |
| 音量算錯 | 38 | 60.5% | 89.5% | 4 |
| 條件反轉 | 548 | 71.3% | 89.9% | 55 |
| 提前返回 | 369 | 85.7% | 95.6% | 16 |

### 最後再抽 1,000 個全新的錯誤：現在的真實水準

前面兩組錯誤，後來補測試時都看過了，現在的分數會偏高。所以全部做完後又抽了一批誰都沒看過的，各用原本的測試與現在的測試跑一次。**要知道現在的測試有多可靠，看這一組。**量完之後又針對其中漏掉的補了一個測試檔（多抓到 18 個），沒有算進這個分數。

| 分類 | 補測試前 | 補測試後 |
|---|--:|--:|
| 抓到 | 458 | 625 |
| 跑過但沒抓到 | 408 | 322 |
| 沒有測試跑到 | 115 | 43 |
| 超時 | 8 | 9 |
| 環境阻擋 | 11 | 1 |
| 等價 | 0 | 0 |
| 編譯失敗 | 0 | 0 |
| 無效 | 0 | 0 |
| 測試不穩定 | 0 | 0 |
| **變異分數** | **46.7%** | **63.1%** |
| 只看有執行到的 | 52.9% | 66.0% |

| 模組 | 試過 | 補測試前 | 補測試後 | 還漏掉 |
|---|--:|--:|--:|--:|
| 快取 | 55 | 36.5% | 50.0% | 27 |
| 工程交易（本倉庫由 Python 實作） | 33 | 39.4% | 54.5% | 15 |
| 智慧聽校 | 52 | 45.1% | 54.9% | 23 |
| 翻譯提交 | 48 | 38.3% | 55.3% | 21 |
| 取消、子程序與資源回收 | 58 | 41.5% | 55.6% | 24 |
| 音訊增益與播放映射 | 55 | 41.8% | 56.4% | 24 |
| 工程持久化 | 57 | 58.9% | 59.6% | 23 |
| AI 任務恢復 | 67 | 26.2% | 61.5% | 25 |
| 聲學時間 | 52 | 44.2% | 63.5% | 19 |
| 字幕 ID 與字幕拼接 | 59 | 48.3% | 63.8% | 21 |
| 關鍵幀與動畫 | 58 | 56.1% | 63.8% | 21 |
| Q/W 與波紋刪除 | 34 | 50.0% | 64.7% | 12 |
| 匯出邊界 | 83 | 48.8% | 65.1% | 29 |
| 時間軸剪輯 | 68 | 54.4% | 66.2% | 23 |
| 檔案恢復 | 49 | 44.9% | 69.4% | 15 |
| 軌道鎖定與多軌聯動 | 37 | 33.3% | 70.3% | 11 |
| 個人化學習與詞庫 | 54 | 57.4% | 72.2% | 15 |
| Undo/Redo | 41 | 61.0% | 73.2% | 11 |
| 字幕與音訊時間映射 | 40 | 60.0% | 85.0% | 6 |

### 從沒看過的 3,000 個錯誤

補測試時沒有看過這些，用來確認進步不是只對那 5,000 個有效。

| 分類 | 補測試前 | 補測試後 |
|---|--:|--:|
| 抓到 | 1,449 | 1,846 |
| 跑過但沒抓到 | 1,168 | 927 |
| 沒有測試跑到 | 327 | 193 |
| 超時 | 13 | 11 |
| 環境阻擋 | 35 | 14 |
| 等價 | 5 | 5 |
| 編譯失敗 | 0 | 0 |
| 無效 | 0 | 0 |
| 測試不穩定 | 3 | 4 |
| **變異分數** | **49.2%** | **62.2%** |
| 只看有執行到的 | 55.4% | 66.6% |

| 模組 | 試過 | 補測試前 | 補測試後 | 還漏掉 |
|---|--:|--:|--:|--:|
| 取消、子程序與資源回收 | 159 | 38.0% | 45.2% | 85 |
| 翻譯提交 | 144 | 42.7% | 50.7% | 71 |
| 智慧聽校 | 154 | 41.1% | 53.6% | 70 |
| 快取 | 158 | 38.5% | 54.7% | 67 |
| 工程交易（本倉庫由 Python 實作） | 94 | 50.5% | 55.3% | 42 |
| 工程持久化 | 160 | 45.2% | 56.1% | 69 |
| 個人化學習與詞庫 | 157 | 53.8% | 60.3% | 62 |
| 匯出邊界 | 241 | 45.5% | 61.3% | 93 |
| 音訊增益與播放映射 | 155 | 53.6% | 61.4% | 59 |
| 字幕 ID 與字幕拼接 | 172 | 49.1% | 63.5% | 62 |
| 關鍵幀與動畫 | 166 | 60.0% | 63.6% | 60 |
| Q/W 與波紋刪除 | 99 | 59.2% | 64.3% | 35 |
| AI 任務恢復 | 193 | 42.4% | 64.6% | 68 |
| 聲學時間 | 145 | 46.5% | 65.3% | 50 |
| 時間軸剪輯 | 197 | 56.2% | 66.7% | 65 |
| 檔案恢復 | 179 | 50.6% | 69.1% | 55 |
| 字幕與音訊時間映射 | 137 | 50.0% | 71.3% | 39 |
| Undo/Redo | 134 | 61.9% | 72.4% | 37 |
| 軌道鎖定與多軌聯動 | 156 | 55.6% | 80.1% | 31 |

### 全部 20,003 個錯誤，現在的分數

第三階段另外跑了 12,000 個錯誤。第一次跑完是 **61.4%**（只看有執行到的 65.8%），那時已有 156 個新測試檔，但寫測試時沒有看過這些錯誤，所以這個數字和前一節的 62.2% 互相印證。之後針對漏掉的再補測試，現在是 69.6%（72.8%）。

三個階段合計：**70.8%**，只看有執行到的 74.0%。

| 抓到 | 跑過但沒抓到 | 沒有測試跑到 | 超時 | 環境阻擋 | 等價 | 編譯失敗 | 無效 | 測試不穩定 |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 13,974 | 4,899 | 870 | 120 | 69 | 57 | 3 | 0 | 11 |

| 模組 | 試過 | 分數 | 只看有執行到的 | 還漏掉 |
|---|--:|--:|--:|--:|
| 取消、子程序與資源回收 | 1077 | 54.2% | 63.9% | 469 |
| 快取 | 1060 | 61.6% | 66.1% | 388 |
| 工程持久化 | 1072 | 64.1% | 67.2% | 382 |
| 工程交易（本倉庫由 Python 實作） | 632 | 64.9% | 65.9% | 221 |
| 匯出邊界 | 1599 | 65.2% | 70.6% | 554 |
| 智慧聽校 | 1032 | 65.5% | 69.9% | 353 |
| 字幕 ID 與字幕拼接 | 1154 | 66.3% | 67.2% | 382 |
| 關鍵幀與動畫 | 1124 | 67.4% | 70.6% | 361 |
| 翻譯提交 | 961 | 67.4% | 71.5% | 311 |
| Q/W 與波紋刪除 | 669 | 73.4% | 75.7% | 176 |
| 個人化學習與詞庫 | 1054 | 73.7% | 76.0% | 275 |
| 音訊增益與播放映射 | 1059 | 74.0% | 75.8% | 272 |
| 時間軸剪輯 | 1315 | 74.4% | 76.3% | 333 |
| 檔案恢復 | 1169 | 74.6% | 79.8% | 294 |
| 聲學時間 | 989 | 75.7% | 76.8% | 239 |
| Undo/Redo | 863 | 76.1% | 77.5% | 205 |
| AI 任務恢復 | 1275 | 80.5% | 83.1% | 247 |
| 字幕與音訊時間映射 | 909 | 83.5% | 85.6% | 149 |
| 軌道鎖定與多軌聯動 | 990 | 84.0% | 84.3% | 158 |

| 放進去的錯誤 | 試過 | 分數 | 只看有執行到的 | 還漏掉 |
|---|--:|--:|--:|--:|
| 多一格或少一格 | 167 | 45.2% | 51.4% | 91 |
| 大於改成大於等於 | 988 | 45.7% | 47.2% | 529 |
| 常數改變 | 933 | 49.5% | 52.3% | 466 |
| 忽略一個欄位 | 2762 | 58.7% | 61.0% | 1131 |
| 快取該失效沒失效 | 626 | 63.8% | 65.8% | 225 |
| 取消沒有作用 | 474 | 64.3% | 70.3% | 163 |
| 略過版本檢查 | 1037 | 65.7% | 66.7% | 348 |
| 略過驗證 | 1644 | 66.1% | 70.8% | 552 |
| 少做一步 | 995 | 66.8% | 73.6% | 324 |
| 編號對錯 | 596 | 70.6% | 72.7% | 173 |
| 把失敗當成功 | 407 | 73.0% | 83.6% | 109 |
| 略過鎖定檢查 | 609 | 73.8% | 75.3% | 155 |
| 忽略部分回覆 | 1117 | 74.3% | 79.1% | 282 |
| 時間偏移、開始與結束對調 | 1363 | 74.4% | 76.5% | 344 |
| 加減乘除互換 | 1139 | 77.0% | 80.2% | 258 |
| 略過一次保存 | 1052 | 82.9% | 86.8% | 177 |
| 音量算錯 | 77 | 84.4% | 86.7% | 12 |
| 條件反轉 | 2491 | 86.7% | 89.5% | 329 |
| 提前返回 | 1526 | 93.3% | 96.1% | 101 |

## 最危險的測試盲區

這些是反覆出現的樣子，不是單一檔案的問題。左欄是現在的狀況，右欄是要抓住它們時，測試該怎麼寫。

| 盲區 | 為什麼原本沒發現 | 該怎麼測 |
|---|---|---|
| 剛好在邊界上的時間 | 素材都是整數秒，沒有「剛好相接」「剛好等於上限」的情況。大於改成大於等於，原本只抓到 23% | 每條規則都測剛好相等、差 1 ms、差一格 |
| 大工程走另一條快速路徑 | 測試工程只有三五句，64 句以上才啟用的那套程式碼沒有被檢查 | 同一個操作在小工程與大工程各做一次，結果必須相同 |
| 取消只在開始前測 | 多數測試一開始就取消。做到一半、快完成時取消，原本只抓到 37% | 在每一個階段取消，檢查舊檔還在、沒有殘檔、沒有殘留程序 |
| 改完沒有存檔重開 | 只看記憶體裡的結果。漏存一個欄位，畫面上看不出來 | 存檔、重開，再和原本的內容逐項比對 |
| 復原只做一輪 | 有些錯誤每多做一輪就多偏一點（缺陷 3） | 復原、重做至少三輪，每輪都要回到同一個樣子 |
| 一筆壞資料混在好資料裡 | 測試不是全好就是全壞。AI 少回一筆、多回一筆、編號重複時會怎樣，沒有檢查 | 在正常回覆裡混進一筆壞的，好的要留下，壞的要列出來 |
| 素材只有一兩項 | 迴圈少跑最後一圈也看不出來。匯出漏掉最後一句字幕，原本沒有測試會發現 | 至少放三項，讓問題只發生在最後一項 |
| 剪輯之後，別的資料沒有跟著動 | 剪輯測試只看片段本身。音量曲線、人聲分離的範圍、標記、跟隨關係、淡出、忽略中的說話人，都記著舊的時間或舊的片段編號，沒有人檢查（缺陷 47、49–56） | 剪輯前先設好這些資料，剪完後逐刻比對：留下來的每一刻，看到與聽到的都要和剪之前一樣 |
| 刪掉的東西留下設定 | 測試都用新工程，不會先刪再建。新軌道沿用同一個編號，就接收了舊軌道的音量、隱藏或人聲分離設定（缺陷 57、58） | 設好各種設定、刪掉、再新建一個，新的必須和全新工程裡的一樣 |
| 畫面上的文字和原文不同 | 標點設定會改顯示文字，測試句子裡卻沒有問號或感嘆號，所以記著字數的資料（標色、K 軸）偏掉也看不出來（缺陷 61、62） | 素材加入「？！」、引號、連續標點，並在每一種標點設定下各檢查一次 |
| 只測單一步驟 | 每個動作單獨做都對，連起來才出錯：合併說話人、加軌、復原兩步再重做，工程就存不了檔（缺陷 43） | 隨機連做十幾步，每一步後存檔重開，最後全部復原再重做 |
| 只檢查「有拒絕」 | 丟出任何錯誤都算通過，理由錯了也看不出來 | 檢查拒絕的理由，並先確認拿掉那個條件時真的可以做 |

以下部分這次仍然測不到，需要對應的機器：

- **NVIDIA 顯示卡：** 平行匯出的硬體編碼、分格轉檔（`parallel_video_export.py`、`native_frame_windows.py`、`roughcut_windows.py`）。
- **Windows：** 程序群組與結束子程序（`process_job`、`taskkill`）。「取消、子程序與資源回收」分數最低，主要是這個原因。
- **沒有人呼叫的程式碼：** 高風險模組裡有 47 個函式，用名稱搜尋只找得到定義，找不到使用的地方；其中 16 個連測試也沒有。放進去的錯誤有 93 個落在這裡而沒被發現，全部算在「沒抓到」。搜尋看不出動態呼叫，刪除前請再確認。例如：
  - 連測試也沒有：`structured_failure.recover_saved_directions`、`recovery_source_review.rejected_source_cues`、`glossary_proofread.resolve_overlaps`、`sentence_refine._parse_results`、`nested_sequences.tracks_from`、`studio_edit_commands.ensure_project_sequence`、`studio_edit_sequence.is_derived_cue_id`、`MediaTimeMapping.stream_pts_to_source_ms`
  - 只有測試在用：`split_overlong_caption_commands`、`caption_group_transform.apply_all_command`、`studio_edit_sequence.overwrite_insert_segment`、`studio_media_pool.reassign_video_clip`、`studio_timing.snap_candidates`、`karaoke_timing.karaoke_pieces`、`display_timing.protect_project_display_tails`、`TermResolver.resolve_batch`、`translation_actions.retranslate_cue`，以及系列庫的 `enroll_voiceprint`、`clear_voiceprint`、`set_rule_graduated`（登記與刪除聲紋、規則畢業：介面上沒有接）

## 歷史真實問題

把過去發生過的事故重做成錯誤，放回現在的產品，看測試會不會發現。清單在 `scripts/mutation_testing/historical.json`，每次跑關卡都會重放。

| 事故 | 重做的版本 | 現在 |
|---|--:|---|
| F29 已復原字號重新套用 | 2 | **2 個在產品裡還沒修**：復原字號後改顏色並切到「全部」，復原掉的字號套到全部字幕、復原字號後，樣式面板仍顯示復原前的數字 |
| 鎖定字幕被重新翻譯 | 4 | 3 個都抓得到；**1 個在產品裡還沒修**：單句或整軌鎖定的字幕按「重翻此句」，照樣送出並改掉譯文 |
| F30 旋轉污染縮放動畫 | 2 | 2 個都抓得到 |
| AI 回覆錯位 | 2 | 2 個都抓得到 |
| 剪輯接縫多一格畫面 | 3 | 3 個都抓得到 |
| 播放已刪除音訊 | 3 | 3 個都抓得到 |
| 詞庫損壞後清空 | 2 | 2 個都抓得到 |
| 取消匯出後程序殘留 | 2 | 2 個都抓得到 |
| 工程儲存落掉欄位 | 4 | 4 個都抓得到 |

F29 和鎖定字幕重翻的「還沒修」，指現在的產品就是錯的，沒有東西可以再弄壞。它們附了 `xfail(strict=True)` 的測試，修好之後會提醒把它們移進必殺清單。

## 過程中發現的產品缺陷

寫行為測試時，有些測試在正常產品上就不通過。這些不是測試寫錯，是產品的錯誤。每一項都附了標記為 `xfail(strict=True)` 的測試；修好後該測試會變成失敗，提醒拿掉標記。

**2026-12-27 現況：** PR 38、39、53、54、55、56、57、60、61，以及後來的 63、64、66、67、68、75、76 已合併，對應的 `xfail` 標記也已拿掉；PR 50、52、58、59、62 還沒合併，標記保留。以下是合併前的紀錄。

20 個缺陷已有修正 PR，當時都還沒合併。我把這些 PR 併起來試過（只在本機，沒有推送；PR 62 建立在 PR 52 之上，另外單獨試），再跑新測試：這 20 個缺陷的測試都通過，其他新測試也沒有因此失敗。合併後要拿掉對應的 `xfail` 標記，各 PR 的說明裡有列。

### 會弄壞使用者內容，建議先修

| # | 現象 | 位置 | 測試 | 修正 |
|--:|---|---|---|---|
| 1 | 改字號 → 復原 → 對「全部」改描邊，已復原的字號會套到所有字幕（F29） | `caption_style/studio_style_controller.py` `_apply_property_changes` | `test_undone_style_stays_undone.py` | [PR 57](https://github.com/NOTBAD314/2ByteASR/pull/57) |
| 2 | AI 譯文回覆裡有半個表情符號時照樣收下，之後手動與自動存檔全部失敗 | 翻譯提交；`timeline/content_text.py` 已有清理工具，沒接上 | `test_unusual_text_survives_every_way_of_saving.py` | [PR 58](https://github.com/NOTBAD314/2ByteASR/pull/58) |
| 3 | 會讓位的字幕移動後復原，逐字時間沒有移回來；每次重做再復原又多偏一次，而且存進工程檔（移動 70 ms、三輪後偏 210 ms） | `timeline/studio_caption_timeline.py` `sync_caption_interval_words` | `test_overlapping_lines_are_handled_the_same_in_a_large_project.py` | [PR 50](https://github.com/NOTBAD314/2ByteASR/pull/50) |
| 4 | 鎖定的字幕可以被單句重新翻譯。單句鎖定有兩種記號，斷句看的那一種在 PR 39 之後仍擋不住重翻；目前介面上做不出這種鎖定 | `studio/translation_actions.py` `retranslate_cue` | `test_a_locked_line_is_not_translated_again.py` | [PR 39](https://github.com/NOTBAD314/2ByteASR/pull/39) |
| 5 | 下載字幕剪掉中間的詞後，兩句疊在一起 | `timeline/link_timing.py` `remap_download_captions` | `test_downloaded_captions_follow_the_cut.py` | [PR 52](https://github.com/NOTBAD314/2ByteASR/pull/52) |
| 6 | 輸出 OTIO 時每段長度各自取整，誤差累積：300 刀最多偏 11 格、1,000 刀最多 22 格，聲音與畫面對不上 | `exports/cut_interchange.py` `to_otio` | `test_other_editors_get_the_same_cut.py` | [PR 53](https://github.com/NOTBAD314/2ByteASR/pull/53) |
| 7 | 交給 Final Cut 與剪映的字幕檔影格率永遠寫 30，因為讀的是從未寫過的欄位 | `exports/studio_subtitle_export.py` `_project_fps` | `test_every_subtitle_file_says_what_the_screen_says.py` | [PR 56](https://github.com/NOTBAD314/2ByteASR/pull/56) |
| 36 | **會改錯別的字。** 校對頁對只差一個字的名字按「批量替换」或「记住」時，只記下不同的那一個字。例如「那→娜」會把全片的「那边」變成「娜边」；「丽→莉」存進詞庫後，之後每次辨識都會把「美丽」改成「美莉」 | `glossary/glossary_proofread.py` `single_replacement` | `test_names_and_reviews_survive_a_second_editor.py` | 還沒有 |
| 38 | **素材的長度會被改掉。** 剪輯後存檔（或重新打開），素材長度會變成「時間軸上最後一段的結尾」。4 秒的影片往後搬 3 秒、存檔再開，長度變成 7 秒；之後片段可以拉到不存在的畫面，「返回完整錄播」也變成 7 秒。複製到後面、切開後搬動後半段也會。重新讀取影片檔的真實長度也改不回來 | `projects/studio_project.py` `_repair_primary_media_contract` | `test_a_film_keeps_its_real_length_and_a_drag_shows_what_it_does.py` | 還沒有 |
| 39 | **換過精彩片段再生成，新片段沒有字幕。** 先用一段生成剪輯，再加一段按「生成」：第二段有畫面有聲音，但一句字幕都沒有。一次選好兩段就正常。先「返回完整錄播」再生成可以避開 | `timeline/studio_caption_timeline.py`、`studio_edit_commands.py` `_replace_primary_sequence` | `test_making_the_cut_again_brings_the_right_lines.py` | 還沒有 |
| 40 | **剪兩次以上會掉字。** 第一次生成把一句字幕剪掉一半，第二次又改了範圍；之後「返回完整錄播」只拿回第一次剪剩的字，存檔後就找不回來。若第二次整句沒選，文字回得來，但逐字時間是半句的 | `timeline/studio_caption_timeline.py` `restore_generated_edit_captions` | `test_making_the_cut_again_brings_the_right_lines.py` | 還沒有 |
| 41 | 沒有逐字時間的字幕被剪掉半句後，「返回完整錄播」時間仍停在剪點 | 同上 `remap_captions_to_sequence` | `test_making_the_cut_again_brings_the_right_lines.py` | 還沒有 |
| 42 | **剪輯期間併掉或刪掉說話人，之後匯不出字幕。** 先生成精彩剪輯，再合併兩個說話人（或「確認只有一位」、刪除一條字幕軌），然後「返回完整錄播」：收起來的字幕還掛在已經不存在的說話人名下。匯出被拒絕（「字幕引用的说话人不在工程名册中」），其他說話人也不能改名。把那幾句手動指給別人，或復原，才能繼續 | `timeline/studio_caption_timeline.py` `restore_generated_edit_captions` | `test_a_long_row_of_edits_leaves_a_sound_project.py` | 還沒有 |
| 43 | **復原再重做之後存不了檔。** 合併說話人或刪除字幕軌 → 新建字幕軌 → 復原兩次 → 重做兩次：名單裡有兩條同號的軌，之後每次存檔都是「保存失败：duplicate speaker id」。在真正的工作室頁面上確認過；自動恢復點仍可打開 | `timeline/studio_track_delete.py` `AddSubtitleTrackCommand`（直接加進前一步共用的名單） | `test_a_long_row_of_edits_leaves_a_sound_project.py` | 還沒有 |
| 46 | **剪一次精彩片段，譯文就沒了。** 按「生成剪輯」時，沒選到的字幕連譯文一起刪掉；畫面說「N 条字幕不在保留区间，返回完整录播可恢复」，但返回後只有原文回來，譯文變成「未翻譯」，存檔後也找不回來。在真正的工作室頁面上，21 句譯文只剩 5 句。立刻按 Ctrl+Z 才救得回來 | `timeline/studio_caption_timeline.py` `stash_generated_edit_captions`、`restore_generated_edit_captions`（只收起原文與逐字時間） | `test_a_long_row_of_edits_leaves_a_sound_project.py` | 還沒有 |
| 47 | **忽略過的說話人恢復後，字幕時間是錯的。** 在說話人管理把某人設為「忽略」，接著修剪片頭、刪掉幾段或生成精彩剪輯，再按「恢复」：他的字幕停在剪之前的時間（例如差 5 秒），剪短很多時還會排到片尾之後；期間轉過繁體的話，他的字幕仍是簡體 | `recognition/speaker_recovery.py` `apply_candidate_role`（收起來的字幕不跟著剪輯移動） | `test_a_speaker_set_aside_comes_back_in_place.py` | 還沒有 |

### 會讓功能失效或結果不對

| # | 現象 | 位置 | 測試 | 修正 |
|--:|---|---|---|---|
| 8 | 修改離得很近的前一句時，讓位被取消，兩人的字幕又重疊；復原也不恢復 | `subtitle_rules/display_timing.py` `reconcile_editorial_handoffs` | `test_overlapping_lines_…` | [PR 50](https://github.com/NOTBAD314/2ByteASR/pull/50) |
| 9 | 首頁辨識的工程改讓位句文字或在旁邊加一句，讓位消失，要重開工程才恢復 | 同上 | 同上 | [PR 50](https://github.com/NOTBAD314/2ByteASR/pull/50) |
| 10 | 大工程的快速編輯刪掉接手那句時，前一句仍維持縮短，和一般編輯結果不同 | `timeline/managed_caption_splice.py` | 同上 | [PR 50](https://github.com/NOTBAD314/2ByteASR/pull/50) |
| 11 | 改字幕文字後復原再重做，編輯歷史就不能跳到那一步 | 編輯歷史 `checkout` | `test_history_returns_to_every_step.py` | [PR 59](https://github.com/NOTBAD314/2ByteASR/pull/59) |
| 12 | 工程裡有自動錯開的重疊字幕時，跳歷史會改動其他約十句的結束時間（最多 118 ms） | 同上 | 同上 | [PR 59](https://github.com/NOTBAD314/2ByteASR/pull/59) |
| 13 | 切開或合併有譯文的字幕，存檔重開後，歷史不能跳過那一步 | `subtitle_rules/subtitle_translation.py` | 同上 | [PR 59](https://github.com/NOTBAD314/2ByteASR/pull/59) |
| 14 | 波形快取寫到一半斷電後，該素材的波形永遠出不來；空檔會讓整條波形執行緒停掉 | `studio/source_media_cache.py` `SourceWaveCache._work` | `test_source_waveform_is_the_right_sound.py` | [PR 60](https://github.com/NOTBAD314/2ByteASR/pull/60) |
| 15 | 存好的譯文從不被採用，續跑時重新付費翻譯 | `recognition/delivery_checkpoint.py` `resume` | `test_delivery_can_be_finished_after_a_restart.py` | [PR 54](https://github.com/NOTBAD314/2ByteASR/pull/54) |
| 16 | 助理改譯文後畫面仍是舊的；連續改同一句兩次，回報「沒改成」其實已改 | `app/bunny_subtitle_tools.py` `_edit_cue` | `test_the_assistant_edits_like_a_person.py` | [PR 61](https://github.com/NOTBAD314/2ByteASR/pull/61) |
| 17 | AI 剪輯讀回再編一次，「完整顯示」變成「填滿裁切」；還缺檔的圖改指向產生的提示檔 | `timeline/cut_compile.py` `read_back` | `test_an_ai_cut_keeps_everything_when_done_again.py` | [PR 55](https://github.com/NOTBAD314/2ByteASR/pull/55) |
| 18 | FCPXML 開始與長度各自取整，相接的字幕交替重疊一格、空一格 | `exports/subtitle_formats_extra.py` | `test_every_subtitle_file_…` | [PR 56](https://github.com/NOTBAD314/2ByteASR/pull/56) |
| 19 | 影片有約 15% 以上完全無聲時，字幕自動對齊找不到位置 | `subtitle_rules/subtitle_sync.py` `envelope_activity` | `test_captions_can_be_moved_onto_the_voice.py` | 還沒有 |
| 20 | 清除聲音或刪除方案後，備份檔仍留著聲音特徵（隱私） | `projects/series_store.py` | `test_a_saved_scheme_knows_the_right_people.py` | 還沒有 |
| 21 | 詞本身帶「」或《》且整行超過 16 字時，匯入詞庫會丟掉「聽成的寫法」，甚至改掉詞本身 | `glossary/glossary_words.py` | `test_the_word_box_reads_what_people_write.py` | 還沒有 |
| 33 | 貼上「某詞（武器）」時分類變成「其它」；「裝備、怪物、敵人、常用」也一樣，寫成「武器：某詞」則正確 | `glossary/smart_glossary.py` `PastedTextSource` | `test_combining_or_retrying_drops_nothing.py` | 還沒有 |
| 34 | 下載的字幕按過「重新对齐字词时间」後再移動影片：字幕跟著走，每個字的時間卻留在原地 | `timeline/link_timing.py` `_follow_words` | `test_measured_times_stay_measured_and_odd_input_is_refused.py` | [PR 62](https://github.com/NOTBAD314/2ByteASR/pull/62) |
| 35 | 切開或停格一個帶調色關鍵幀的片段（例如掛了有關鍵幀的 Premiere 預設）：右半段的調色從頭再來一次，切點處畫面亮度會跳 | `timeline/studio_clip_edit.py` `_split` | `test_linking_trimming_and_retrying_land_exactly.py` | 還沒有 |
| 44 | 剪成精彩片段時把字幕轉成繁體（或簡體），再「返回完整錄播」：收起來的字幕沒有跟著轉，全片簡繁混在一起。再轉一次可以補救 | `timeline/studio_caption_timeline.py` `restore_generated_edit_captions` | `test_a_long_row_of_edits_leaves_a_sound_project.py` | 還沒有 |
| 45 | 說話人的「恢复原归属」：合併後切開過的字幕，後半句留在別人名下；第一次整理之後手動改過的說話人，再合併、再恢復一次就被改回最早的自動結果；連續合併幾次再拆開時，按「恢复」也可能把字幕送給別人（隨機連做找到） | `projects/speaker_organization.py` `organize` | `test_a_long_row_of_edits_leaves_a_sound_project.py` | 還沒有 |
| 48 | 把某人併入別人（或標成遊戲聲）之後切開他的字幕，再分回來：前半句回到本人，後半句留在別人名下 | `recognition/speaker_recovery.py` `apply_candidate_role` | `test_a_speaker_set_aside_comes_back_in_place.py` | 還沒有 |
| 49 | 時間軸上的標記不跟著剪輯移動：用 Q、W 或波紋刪除剪掉前面的內容後，標記留在原來的時間，指到別的畫面。用文稿粗剪刪同一段、或插入定格時會跟著移。章節進度條的章節也不會移，而且會畫進匯出的影片（這一點沒有測試，請確認是否刻意如此） | `timeline/studio_clip_edit.py` `_prepare_ripple_ranges` | `test_the_same_cut_by_any_way_gives_the_same_film.py` | 還沒有 |
| 50 | 影片片段的聲音設了淡入或淡出後，按「分離音頻」或把片段收成嵌套序列：淡化不見了，聲音突然開始或停止 | `timeline/studio_media_pool.py` `detach_clip_audio`（換了聲音編號，轉場還記著舊的） | `test_sound_taken_off_its_picture_sounds_the_same.py` | 還沒有 |
| 51 | 結尾有淡出的配樂，切成兩段或用波紋刪除從中間刪掉一截之後：淡出跑到切點，音樂在中間變小聲，結尾卻突然停 | `timeline/studio_clip_edit.py` `split_audio_command`、`_ripple_independent_audio` | `test_sound_taken_off_its_picture_sounds_the_same.py` | 還沒有 |
| 52 | 圖層或字幕「跟隨」一個會移動的片段後，用 Q 修掉前面、或從中間刪掉一段：Q 之後不再跟隨、停在原地；刪中間之後位置照剪掉前的時間計算，跟領頭的片段錯開 | `timeline/studio_clip_edit.py`（留下的那段換了新編號）＋`timeline/parenting.py`（`parentRef` 還記著舊編號） | `test_followers_keep_following_after_a_cut.py` | 還沒有 |
| 53 | 音軌的音量曲線與 BGM 自動閃避，在 Q、W 或波紋刪除之後留在舊的時間：該小聲的地方變大聲，該大聲的地方變小聲（預覽與匯出都是） | `timeline/studio_clip_edit.py` `_prepare_ripple_ranges`（沒有處理 `audio_keyframes`） | `test_sound_settings_move_with_the_cut.py` | 還沒有 |
| 54 | 人聲分離放進時間軸後再用 Q 或波紋刪除：「改播分離聲音」的時間範圍不跟著移。Q 之後分離的人聲跟畫面對不上，刪掉中間之後有一段完全沒有聲音 | 同上（沒有處理 `audio_stem_replacements`） | `test_sound_settings_move_with_the_cut.py` | 還沒有 |
| 55 | 字幕加了移動或淡入淡出的關鍵幀後，切成兩句、用 Q 剪掉句首或從中間刪掉一段：動畫從頭再播，字幕瞬間跳回起點 | `timeline/studio_commands.py` `split_cue_command` 與波紋刪除（關鍵幀從句首起算，沒有一起換算） | `test_a_moving_caption_keeps_its_path_when_cut.py` | 還沒有 |
| 56 | 片段切成幾段，在前面某一段設淡出，之後編輯任何別的東西：淡出跳到最後一段的結尾，原本設定的地方變成突然切掉（畫面與聲音都會） | `timeline/studio_transitions.py` `reconcile_transitions`（把切出來的後面幾段也當成同一段，再取最後一段） | `test_a_fade_stays_on_the_piece_it_was_put_on.py` | 還沒有 |
| 57 | 刪掉一條音軌（或影片軌連同它的聲音）再新建一條：新音軌沿用舊的音量曲線或自動閃避；舊音軌做過人聲分離的話，新音軌在那幾秒完全沒聲音 | `timeline/studio_track_delete.py` `DeleteTrackCommand`（只清掉音量與獨聽，沒有清 `audio_keyframes` 與 `audio_stem_replacements`；`_next_audio_track_id` 會重用編號） | `test_a_new_track_starts_clean.py` | 還沒有 |
| 58 | 隱藏一條字幕軌後把它刪掉，再叫兔白把某句改成「新的人」說：那句字幕看不見，也不在匯出的檔案裡，時間軸上的眼睛卻是開著的 | `timeline/studio_track_delete.py` `DeleteSubtitleTracksCommand`（沒有清 `subtitle_track_visibility`）；`app/bunny_readback.py` `assign`（重用 S 編號） | `test_a_line_given_to_a_new_person_stays_visible.py` | 還沒有 |
| 59 | 說話人管理：把某人放進「游戏声」後再拖到「已忽略」，他的字幕消失了，卡片卻還在「游戏声」；拖到「主要」或「次要」也可能放進另一框 | `studio/studio_speaker_manager.py` `_apply_move`、`_box_of`（「游戏声」的分類沒有清掉，也沒有看放下的是哪一框） | `test_the_people_board_shows_where_everyone_is.py` | 還沒有 |
| 60 | 按「确认全片只有一人」，存檔重開後再按「拆开」某人：畫面顯示成功，但一句字幕都沒有回到那個人名下，「拆开」選項也從此消失 | `projects/single_speaker.py` 有記下每句原本是誰（`cue_origins`），但沒有任何地方讀它；`recognition/speaker_recovery.py` `apply_candidate_role` 只看 `cue_cache` | `test_one_person_for_the_whole_film_can_be_taken_back.py` | 還沒有 |
| 61 | 句子裡單獨標了顏色（或粗體）的字，只要前面有「？！」「！！！」這類標點，畫面與匯出的顏色就跑到旁邊的字：「真的？！**重点**来了」變成「**点来**」是紅的。預設的標點設定就會；選「纯文字（去标点）」時更常見，譯文也一樣 | `subtitle_rules/punctuation_style.py` `_style_cue`（改了顯示文字，沒有用現成的對照表移動 `text_marks`） | `test_a_marked_word_stays_marked_on_screen.py` | 還沒有 |
| 62 | 對好 K 軸的歌詞匯出 ASS：句子裡有問號或感嘆號（預設標點設定）就整句不寫逐字標籤；選「添加标点」時幾乎每句都不寫。匯出視窗仍然說這幾句會寫，沒有提示 | `rendering/ass_compiler.py` 呼叫 `karaoke_timing.status` 時，拿照標點設定改過的顯示文字去比對原文 | `test_sung_lines_keep_their_timing_when_exported.py` | 還沒有 |
| 63 | **「对齐选区歌词」做不完。** 對齊好歌詞、按「新增歌词轨道」，一句都沒有加進去，畫面也沒有任何說明。每次都這樣 | `studio/subtitle_import_ass.py` `bind_ass_placement` 要讀歌詞檔的路徑，`studio/studio_lyrics_alignment.py` `_import_plan` 沒有給；錯誤發生在計時器裡，沒有人接 | `test_lyrics_matched_to_the_song_reach_the_film.py` | 還沒有 |
| 64 | 有逐字時間的歌詞移動過，或前面剪掉一段之後，再打開 K 軸編輯或按「重新对齐」：句首每個字只剩 0.01 秒，或整句逐字時間偏移。目前被第 63 個擋住，只有舊工程會遇到；修好 63 之後會很常見 | `subtitle_rules/karaoke_timing.py` `lyrics_words`（讀匯入時記下的絕對時間，字幕移動時沒有一起換算） | `test_lyrics_matched_to_the_song_reach_the_film.py` | 還沒有 |

### 影響小或目前碰不到

| # | 現象 | 位置 | 修正 |
|--:|---|---|---|
| 22 | 辨識檢查點某列不是物件時丟 `AttributeError` | `recognition/firered_checkpoints.py` `read_row` | 還沒有 |
| 23 | OTIO 沒有寫出隱藏的畫面軌與靜音的音軌 | `exports/cut_interchange.py` | [PR 53](https://github.com/NOTBAD314/2ByteASR/pull/53) |
| 24 | 音訊快取變成空檔時辨識直接失敗，不會重新解碼 | `recognition/cache.py` `load_shared_audio` | 還沒有 |
| 25 | 放慢到 0.5 倍以下的片段，播放頭停在最後 1–2 ms 時剪別處，播放頭跳到結尾 | `studio_sequence_mapper.py` | 還沒有 |
| 26 | MKV 中間少一整秒畫面仍算匯出完成（MP4 會擋下） | `export_validation.py` | 還沒有 |
| 27 | 送給常駐程序的內容無法打包時丟例外，不是照說明回傳「沒做成」 | `system/resident_worker.py` | 還沒有 |
| 28 | 沒有畫面訂閱時，替換字幕的通知出錯會讓字幕退回但證據已提交，仍回報成功 | `timeline/range_replace.py` | 還沒有 |
| 29 | 一句切成三句以上時，暫時句的譯文紀錄留在工程檔裡 | `timeline/sentence_refine_command.py` | 還沒有 |
| 30 | 音樂閃避的恢復時間設 0 且聲音很短時，音樂完全沒降 | `playback/audio_ducking.py` | 還沒有 |
| 31 | 舊格式工程刪除一段時，離片段邊緣 40 ms 內的切點會讓內容錯位（新格式不走這條路） | `studio_edit_sequence.py` `delete_timeline_range` | 還沒有 |
| 32 | 時間紀錄的資料夾位置被檔案占住時，收拾暫存檔自己又出錯（Windows 不會） | `recognition/timing_ledger.py` `save` | 還沒有 |
| 37 | 一段關鍵幀只在一端加緩動時，速度圖在另一端的把手停在 0，那裡其實最快。只影響顯示 | `timeline/easing.py` `slope` | 還沒有 |

## 測試套件本身的問題

盤點範圍：2,260 個測試檔、18,239 個測試函式（含這個分支新增的）。逐一執行，量每個測試實際跑到哪些產品程式碼、執行了哪些斷言。

### 先修這三件，測試才會真的發揮作用

1. **CI 只跑了 8 個測試檔（49 項），整套測試一項都沒有執行。** 負責整套測試的步驟在收集階段遇到 13 個載入就出錯的檔，pytest 因此整批中止。2026-12-26 最新的 main 仍是如此（[執行紀錄](https://github.com/NOTBAD314/2ByteASR/actions/runs/51951538282)）。[PR 38](https://github.com/NOTBAD314/2ByteASR/pull/38) 會讓它跳過壞檔繼續跑。
2. **13 個壞檔與 169 個失效測試。** 它們大多引用已經不存在的模組或名稱（例如 `recognition.optional_models`、`recognition.ctc_alignment`），或用假物件頂替頁面，而假物件缺少後來新增的屬性。它們永遠失敗，等於沒有。
3. **約 20 個測試素材沒有進版本庫，188 個測試因此跑不起來。** 主要是斷句、術語重播與 Lottie 的樣本（`tests/fixtures/grouping_contract/`、`tests/fixtures/lottie/`、`official_dictionary/terms_all.jsonl.zst` 等）。素材只在某一台電腦上，換了電腦就沒有這些保護。

### 只在 Windows 才會跑的核心測試

102 個測試檔把 `tools/ffmpeg/bin/ffmpeg.exe` 寫死，29 個直接用 `subprocess.CREATE_NO_WINDOW`。匯出、波形與音訊的核心測試因此在 Linux 上全部失敗或略過。新測試改用 `ffmpeg_tool()`，找不到才用系統的 ffmpeg，兩邊都會真的執行。

### 有些紅燈其實是真的

基準裡有一千多個測試不通過。多數是環境不同或測試過時，但我們挑了約 60 個最可疑的逐一看原因，**其中 3 個一直在報真正的缺陷**，只是被其他紅燈淹沒：

| 測試 | 它在報什麼 |
|---|---|
| `test_studio_lyrics_alignment.py::test_measured_lyrics_use_project_time_and_one_additive_undo` | 缺陷 63：「对齐选区歌词」一句都加不進去 |
| `test_six_usage_fixes.py::test_return_to_full_recording_restores_left_out_captions_at_source_time` | 缺陷 41：返回完整錄播後，字幕時間停在剪點 |
| `test_studio_interaction_style.py::test_panel_swatch_rehydrates_after_undo_and_reselection` | 缺陷 1（F29） |

其餘的沒有逐一看完，裡面可能還有。把過時的測試清掉、讓平常全是綠燈，新的紅燈才會有人注意。

### 不會抓到錯誤的測試

| 問題 | 數量 |
|---|--:|
| 沒有任何檢查，不丟例外就通過 | 44 |
| 寫了斷言，但通過時一個都沒執行到 | 8 |
| 丟出任何例外都算通過，連打錯字造成的錯也算 | 3 |
| 只檢查「不是空的」或型別 | 29 |
| 假物件遠多於檢查 | 19 |
| 預期值照抄產品裡的運算式，產品錯了它也跟著錯 | 38 |
| 只讀產品原始碼的文字，不執行 | 152 |
| 嘗試連外部網站（已擋下） | 13 個檔 |

恆真的斷言、斷言失敗被 `except` 吃掉、只驗證「假物件被呼叫」的測試：0 個。大多數測試確實有檢查結果；問題在於檢查的**輸入**不夠刁鑽，見下面的盲區。

### 為什麼在這個環境不通過

| 原因 | 測試數 |
|---|--:|
| 結果和預期不同（多數是算圖環境不同，或規則改了但舊測試沒有更新） | 799 |
| 略過（Windows、顯示卡、字型） | 793 |
| 缺少執行環境（`torch`、`scipy`、PowerShell、Windows 專用功能） | 135 |
| 缺素材 | 188 |
| 測試已經過時 | 169 |
| 其他（硬體編碼器、瀏覽器、外部程式） | 201 |

這些測試一律不參與變異測試，也不會算成「抓到」。兩輪基準之間有 21 個測試結果不同，它們同樣被剔除。

## Rust 合成內核

用 `cargo-mutants` 跑了 6 個模組（crate），共 1,012 個變異：

| 分類 | 數量 |
|---|--:|
| 抓到 | 794 |
| 存活 | 103 |
| 不能編譯 | 110 |
| 超時 | 5 |

抓到的比例是 88.5%（只計抓到與存活）。這個數字偏低估：`tb-text` 漏掉的多數由 Python 的 `tests/test_tb_text_engine.py` 檢查，`cargo-mutants` 不會跑它；`tb-gpu` 有一部分要兩張顯示卡才測得到。盤點中補了 7 個 Rust 測試檔。

## 新增的測試與永久回歸案例

- **240 個 Python 測試檔、7 個 Rust 測試檔**，都從使用者看得到的結果下手：存下來的工程、輸出的檔案、每一格畫面、每一段聲音。逐檔說明見 [mutation-testing-tests.md](mutation-testing-tests.md)。沒有修改任何既有測試。
- **必殺清單 1,438 個錯誤**（`scripts/mutation_testing/sentinels.json`）與 **21 個歷史事故**（`historical.json`）。每次改到相關檔案，關卡就會重放它們；原本抓得到、現在抓不到，關卡會失敗。
- 每個產品檔最相關的測試檔在 `coverage_map.json`。

## 這些數字的限制

- **分數只代表抽樣。** 19 個模組共有 100,874 個可放的錯誤，這次跑了 20,000 個，依重要性與各類錯誤分配。分數不會是 100%：存活的錯誤裡有一部分其實不影響行為，只有人工確認過的 57 個被列為等價，其餘都算沒抓到。
- **說話人整理不在這 19 個模組裡。** `recognition/speaker_recovery.py`、`projects/speaker_organization.py` 等五個檔原本沒有列入，後來發現缺陷 45、47、48、59、60 都在那裡。另外跑了這五個檔的 1,626 個錯誤：補測試前抓到 50.1%，補了 8 個測試檔後是 **64.6%**。還漏掉的有一部分只影響「誰話少」的紀錄，目前沒有任何功能會讀它。
- **每個錯誤只跑最相關的測試。** 有上限，超過就停，沒跑完也算存活。20,000 個裡有 2,885 個屬於這種。從中抽 150 個用大得多的上限重跑，21 個（14%）其實有測試抓得到。照這個比例，全部的分數大約低估 2 個百分點（70.8% 應為 73% 左右）；報告裡的分數沒有加上這個推估。
- **環境是 Linux、沒有顯示卡。** Windows 與硬體編碼的測試在這裡本來就不通過，一律不參與。在 Windows 上跑，分數會不同。
- **程序中止要發生兩次才算抓到。** 測試程序偶爾會自己當掉。24 個靠中止算成抓到的結果全部重新確認過，有 1 個只發生一次，已改列為不穩定；引擎現在會自動重跑確認。
- **靠前面的測試才失敗的，不算抓到。** 一次會連續跑好幾個相關的測試。前一個留下東西，後一個就可能失敗，和放進去的錯誤無關。後來才發現有這種情況，所以把每一筆「前面還跑過別的測試」的結果都拿出來，只跑抓到它的那個測試再驗一次：共 5,070 筆，4,963 筆（97.9%）單獨也抓得到；其餘 107 筆用新標準重跑，33 筆改列為沒抓到。報告裡所有的分數，包括補測試之前的，都已照這個標準重算；引擎現在會自動檢查。
- **超時不算抓到。** 20,000 個裡有 120 個錯誤讓程式卡住，超過基準時間推得的上限，另外列出。
- **結果可以重現。** 1,464 個曾經抓到的錯誤（必殺清單的候選與歷史事故）重跑，1,453 個照樣抓到（99.2%）。其餘 11 個裡，7 個是測試要等二三十秒才宣告失敗而超過時限，3 個要整檔一起跑才抓得到或時好時壞，1 個是測試本身不穩定；它們都沒有收進必殺清單。
- **補測試用過的檔案有偏差。** 14 個檔在寫測試時把所有錯誤都試過一遍。3,000 個沒看過的樣本裡，扣掉這些檔之後是 49.3% → 61.9%。
- **新測試自己也檢查過。** 約 140 處「應該要拒絕」的檢查逐一核對真正的拒絕理由，找到 1 處寫錯（因為找不到片段而拒絕，不是因為鎖定），已改正。
- **三個新測試還有條件。** `test_final_cut_titles_sit_on_whole_frames` 在 23.976 與 59.94 fps 需要 PR 56（已合併）。`test_audio_export_delivers_or_leaves_nothing.py` 有 4 項取消測試在電腦很忙時會失敗，不是產品錯誤；同樣的事由 `test_an_audio_export_can_be_stopped_at_every_step.py` 穩定地檢查。 `test_a_finished_run_leaves_nothing_running` 單獨執行會失敗，整檔執行會通過：第一次開子程序時，產品會啟動一條整個程式共用的診斷執行緒，這項測試把它算成漏收。不依賴順序的版本是 `test_a_second_run_leaves_as_little_behind_as_the_first`。其他新測試都單獨跑過，沒有依賴鄰居的。
