# 兔白字幕 2.0 字幕索引

從 Studio production 的 `b2aeb4406` 分出。單獨接入只需取 `rust-subtitles/`。主線仍由原 Session 持有工程、鎖、版本圖和儲存權。此 crate 不讀寫工程檔，索引可以隨時丟棄。只有測試用的 Studio 範例會在臨時目錄建立合成工程。

## 主線最少接點

1. 在 `rust-document/Cargo.toml` 加入 `tubai-subtitles = { path = "../rust-subtitles" }`。在 Session 綁定或恢復後，由 Rust 端的 Document.rows 建一次 Index。每個 Session 獨用索引與頁快取，關閉或切工程時銷毀。參考 [studio.rs](examples/studio.rs) 的 hot 與 index。範例用 path 引入現有 binary 的私有模組，正式整合只需 crate 依賴。
2. 在 Session.run 已檢查 revision 的分支提供 read、plan。用正式 head 及 revision 建立 Stamp。讀取時持有 View，將必要結果投影後即釋放。plan 取自同一版本的**原始檔案行號和 ID**，與 Studio 的 cue_keys 順序一致。禁止把時間排序行號直接當作檔案行號。範例的合成資料刻意同序，並以 targets 再檢查。
3. 同一 Session 內由原有 studio_edit、studio_native、studio_checkout 或既有編輯器執行。成功後以回執 head 和 revision、刪除 ID 及從正式 Document 回讀的變更行呼叫 accepted，更新快取再發 Notice。時間排名連續且平移後順序不變時可用 shifted。重排改走 accepted。拒絕、取消或未決提案不發布。復原、重做、撤回暫寫也要消費正式結果。缺少完整變更集、跨版、恢復檔案、遇到未知變化或套用失敗，丟棄索引並從當前權威重建。不可重送已成功的交易。原核心部分回執的 ids 為空，不能據此認定沒有改動。
4. Qt 使用 [Python 範例](examples/qt_client.py) 的帶版本請求。示範用 subprocess 批次測試，正式使用時保留既有 Rust 行程及非阻塞佇列。鍵入、選取、播放不傳整份工程。正式 UI、播放路徑、工程格式與日常版本沒有改動。

## 資料和查詢契約

- Cue 只有原始穩定 ID、工程毫秒、正文、說話人、待核對與是否已有翻譯。時間半開，按 start、end、ID 升序。Arc 共用不可變字串。256 行起始分塊，超過 512 拆分。區塊有起始排名、最大結束時間、前綴最大值及延遲位移，ID 定位到穩定槽再查塊內。純文字修改不動時間索引。插刪重算受影響位置以後的區塊摘要，連續整塊位移只改偏移與摘要。大量長重疊會擴大掃描，刪除後稀疏塊沒有自動壓實。
- Stamp 是同一工作階段內的 head 和單調 revision。撤銷可回到舊 head，revision 仍加一。讀取固定於借用期內，過期請求報錯。跨執行緒的歷史快照由原核心 pin。Notice.ids 是變更 ID，ranks 是半開失效範圍，純平移允許只有範圍。稀疏修改的範圍是包住改動的最小連續區間，行數變化時覆蓋後續位移行。PageCache 僅保留一頁，漏事件即失效。
- page 及 resolve 上限 2048。get 返回排名和行。range 用於視窗，playing 返回同時命中的全部字幕。neighbours 取最後一條開始時間不晚於 T 和第一條晚於 T 的字幕。overlaps 輸出相交 ID 對，gaps 合併覆蓋再取補集。橋接時分頁或限制輸出，密集重疊對數可能為平方級。
- panel 以 Detail 按需取工程行、原文、來源時間、語言及多份譯文、樣式、逐字聲學資料、人工標記、鎖、品質、建議、證據及歷史節點。Detail 借用正式版本或既有服務的值，未提供的來源時間保留空值。鎖由 Studio 按說話人、字幕、翻譯軌等規則判定。示例 panel 僅展示正式行、收據、狀態及翻譯。AI 建議只讀，沒有自動採用入口。
- Filter 各條件取交集。支援精確子字串、多詞 AND、說話人、待核對、未譯及嚴格短於或長於。雙字倒排按正文局部更新，先找最小候選集，再以原文或等價字驗證。高頻詞、單字、純屬性可能掃描。搜尋保留原 ID，外部排序器用同版 resolve 保持結果順序，缺失 ID 留空。Windows 的 Fold::chinese 使用系統簡體映射建立單字表，其他平台用 Fold::new 注入表。未做詞組消歧、模糊或語意推斷。
- Selection 借用完整行、實際行號及 state，後者可只帶有關的容器和條目，必須如實區分缺鍵、空物件及已存在的值。輸出含 targets 及可逆 delta 的 studio_edit。Word 接受既有字串 word_id 或 id，無 ID 不猜。Replace 使用 Unicode 純量索引，跨詞替換不偽造發音。Shift 只平移工程和顯示聲學時鐘，保留來源資料。Translation 更新當前目標語言。
- Partition 由連續原行串接，按 until 指定各段累計字元終點，並明列 ID 和工程區間。涵蓋拆分、合併、跨句移字和重新分段。保留完整落入新區間的字及其 ID，跨界或對不齊者不估時，交付核對。已翻譯行必須提供每段譯文。不同樣式或說話人合併、逐字樣式、詞條覆寫、歧義對齊等不安全操作拒絕，由現有編輯器處理。跨語言編輯限既有目標譯文及共用時間軸，未建立額外語種的工程儲存格式。

## 重現

在此目錄執行。純函式庫及 tests 可獨立使用。兩個量測範例依賴相鄰的原版 rust-document 原始碼，Studio 範例還需要原版 twobyteasr/projects/project_fields.json。

```powershell
cargo test --locked --release --tests
cargo clippy --locked --lib --tests -- -D warnings
cargo run --locked --release --example scale
cargo run --locked --release --example studio
cargo run --locked --release --example studio -- compare
python -X utf8 examples/qt_client.py target/release/examples/studio.exe
```

如設 CARGO_TARGET_DIR，最後一行使用對應的 exe 路徑。[實測方法及限制](MEASUREMENTS.md)
