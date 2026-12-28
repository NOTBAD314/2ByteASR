# START HERE：字幕搜尋核心交接

> **2026-12-27：已經接進 Studio。** 接在哪裡、怎麼編譯，看 [README.md](README.md)。以下是原型交接時寫的；「建議順序」的第 1 項已由 [NOTBAD314/2ByteASR#39](https://github.com/NOTBAD314/2ByteASR/pull/39) 修好，第 4、5 項照做了。沒有用 `ProjectFeed`：Studio 查找前本來就會取一份字幕快照，客戶端直接比對兩份快照，只送有變的。審片台、素材庫和跨工程還沒有接。

| 項目 | 內容 |
| --- | --- |
| 分支 | `claude/subtitle-search-next`（草稿 PR [NOTBAD314/2ByteASR#36](https://github.com/NOTBAD314/2ByteASR/pull/36)，未合併） |
| HEAD | 用 `git log -1 --format=%H -- native/subtitle_search` 查；以分支最新提交為準 |
| 基準提交 | 開始於 `4d3ca87839e1d08a73f39a6164ac48eba1b99f5c`（1.3.3）；已合併 `main` 到 `03301c7`，沒有衝突 |
| 改動範圍 | 只新增 `native/subtitle_search/`，沒有改任何正式程式或測試 |
| 優先閱讀 | 本檔 → [REPORT.md](REPORT.md) → [docs/CONTRACT.md](docs/CONTRACT.md) → [docs/RESEARCH.md](docs/RESEARCH.md) |
| 需要 Windows 複驗 | **要。** 只在 Linux 編譯和測試過 |
| 需要 GPU 複驗 | 不用，這裡沒有渲染或匯出 |

## 接進 Studio 的建議順序

1. **先修鎖定軌道的缺陷**，和搜尋核心無關：`studio_find_replace.py:282` 的 `_locked_ids` 沒有讀 `locked_speakers`。重現：`python native/subtitle_search/evidence/studio_locks.py`。
2. **先改結果清單，再換比對。** 現在比對文字只佔一次查找的 5% 以下；清單不改，換引擎也感覺不到。
3. 用 `bridge/studio_rows.py` 的 `ProjectFeed` 接上 `StateDelta`，先讓 Ctrl+F 用 `find` 組合。這樣繁簡和數字就通了，而且誤中很少。
4. `smart` 和「問一句話」建議放在萬能秒搜或審片台，不要當 Ctrl+F 的預設：它會給同音和聽錯的字，適合找東西，不適合核對。
5. 取代仍由 `submit_text_changes` 寫入，不要另開寫入路徑。

## 要先由使用者決定

- 人工確認過、人工改過的字幕，批量取代時是否一律擋下。這裡照要求全部擋下；現在的 Studio 會改。
- 用獨立行程還是 PyO3 模組。行程已經能用，當掉不會拖垮 Studio；PyO3 少一次 JSON 傳輸，要多打包一個檔案。建議先用行程。
- 跨工程找字幕要用哪一套：`media/understanding/library.py`（剛合併的長影片理解）和這裡有一部分重疊，比較在 docs/RESEARCH.md。建議章節和角色留在那邊，字幕文字用這裡。
- 要不要做「意思相近」的搜尋：要多帶一個 24 MB 的模型和 ONNX Runtime。實測數字在 REPORT.md。

## 可以直接搬用

- `crates/ss-core`：沒有 `unsafe`，不碰網路，只有存讀索引會碰檔案。
- `bridge/subtitle_search.py`：只用標準函式庫。
- `scenarios/cases.jsonl`：換任何搜尋實作都能拿來當驗收題。

## 需要改寫，不要直接搬用

- `crates/ss-files/src/project.rs` 自己讀 `.2byteproj`，給命令列用。Studio 裡要用 `bridge/studio_rows.py`，它走正式的 `iter_text_entries`。
- `demo/`：示範，不是產品介面。
- `crates/ss-bench`：只為了比較，帶進 Tantivy 和 SQLite，不要放進產品。

## 測試與已知狀況

- 跑法在 [README.md](README.md)。目前全部通過，沒有跳過的測試。
- [scenarios/CORRECTIONS.md](scenarios/CORRECTIONS.md) 列出 7 筆改過的預期，都是題目自己寫錯，請過目。
- 正式專案的 CI 不會跑這裡的測試。`unit` 工作在 main 上也是紅的；套件已由 [NOTBAD314/2ByteASR#30](https://github.com/NOTBAD314/2ByteASR/pull/30) 補齊，剩下的是 main 自己缺少測試資料檔。
- 換掉 `crates/ss-core/data` 的字表會改變索引內容；舊索引檔會被拒絕並重建。
