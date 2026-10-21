# 工作台操作日誌與可分享診斷包

2026-10-20：沿用當日已有的編輯診斷、原生故障線索和恢復機制，補上統一事件、操作／資料／畫面關聯和易讀回報。本輪不將新增觀測等同於歷史問題已修復。

## Goal

使用者從工作台標記問題並匯出 ZIP；維護者能辨識執行版本、匿名工程、操作順序、最早可見異常、後續處置及缺失證據。

## Non-goals

不改工程、識別或 settings schema；不讀寫真實使用者工程／配置／reports；不自動上傳、不公開發布、不替換日常入口。完整記憶體 dump 不放進預設分享包。

## Acceptance criteria

- [x] 同一事件生成中文與 JSONL；時區毫秒、單調耗時、session/task/project/operation/revision 關聯及結果明確。
- [x] 預設捕捉工作台命令、資料提交、刷新、雙語關聯、時間映射、背景回寫、播放器與存取邊界；高頻事件有界。
- [x] 辨識／AI 驗證、模型／下載、子程序和錯誤接入統一來源；未執行不偽裝成功。
- [x] 工作台與說明共用回報入口，立即標記、描述、範圍、預覽大小、背景 ZIP、開啟資料夾／複製摘要、分頁篩選。
- [x] 寫前／匯出二次脫敏、內容預設排除、限時詳細獨立、14 天／200 MiB 與單檔／單筆／佇列限制、降級計數可見。
- [x] 實際窗口操作鏈、可控 AI／背景／程序／磁碟／壓力故障、落盤與 ZIP 隱私檢查、同環境前後耗時與增長量。
- [x] 含本輪變更的 Windows 測試 EXE，實際入口檢查；提供真實脫敏範例 ZIP 與維護說明，明列未測項。

## Current state

本輪功能與獨立測試包已交付；證據、限制與位置見文末 Acceptance review。以下保留開始時的基線調查。

初查：`editor_diagnostics` 有 2048 有界佇列、2 MiB 輪替、8 會話、Python/Qt/native 線索，`runtime_trace`、provider/download/process 各自獨立。現有匯出沒有一致截點／清單／中文分析，Qt 只有短雜湊，DEBUG 路徑有不同脫敏規則，工作台沒有就近回報入口。共享工作區有大量既存修改，先保存源碼基線，提交使用隔離索引，不能混收其他工作。

## Tasks

1. 保存基線、確認事件與資料邊界、量測現狀。
2. 統一有界事件與脫敏、會話／輪替／匯出、故障測試。
3. 接入工作台與 pipeline/provider/download/process，完成回報 UI。
4. 實際窗口／故障／效能／隱私驗收，修正觀測缺口。
5. 固定快照、測試 EXE、範例 ZIP、維護文件及交付。

## Verification strategy

測試資料與素材全部生成於 tmp；Qt 測試逐檔 offscreen，真實窗口使用既有隔離 Windows 桌面；外部 API 用可控回應，不使用真實金鑰。新舊在同素材、同工程、同操作下比較。包內實際事件與版本分開驗收，不用源碼結果代替 EXE。保留首次失敗與缺失資訊。

## Findings

- 既有玩家為外部 mpv + IPC；已有獨立 watchdog，沿用它，避免再造第二套取樣器。
- 既有資料交易 `StateTransaction`／`StateDelta` 是提交與 revision 的事實邊界。

## Decisions

- 新事件只記技術結構與長度；內容附加需明確選取並預覽。詳細模式不提高內容權限。
- 歷史診斷相容入口保留，統一到同一 recorder，舊事件以穩定名稱橋接。

## Blockers

暫無。真實使用者偶發故障、其他硬體與付費供應商結果不能由本機合成情境證明。

## Progress

- 2026-10-20：已讀需求、規範、當日診斷計畫、套件地圖與現有診斷／提交機制；開始基線與分段實作。

- 2026-10-20 22:00：統一有界事件、雙格式、寫前與匯出脫敏、快照屏障、背景 ZIP／回報 UI、提交／播放器／AI／程序接入完成第一輪。76 項相關測試與 6 項新邊界測試通過；source 正式窗口 editor-workflow 101 項通過。
- 首次窗口驗收停在保存錯誤框：診斷 decorator 對 frozen metadata tuple 使用 .get，保存已落盤但觀測拋錯。已修正不影響成功回傳，新增 frozen-save 真實回讀測試；保留 workflow-source-r1 失敗證據。
- 實際 mpv 情境可觀察到開啟後自動播放；目前 load() 明確將 _startup_play_requested 設為 True，READY 後重放意圖。這不證明歷史「未載完先出聲」的根因，也不宣稱修復；補播放器意圖的 caller frames、startup_state、暫停與實際回報狀態。驗收繼續記錄實際行為。
- 已修正翻譯舊工程／舊原文回寫：工程切換拒絕，改文排除過期 cue，取消保留原本已完成批次策略；真實 dialog 結果回調測試覆蓋三者。

- 2026-10-20：正式 Windows source 回報鏈 20 項通過；實際 mpv、工作台頂部入口、預設 ZIP、明確選取內容 ZIP、等級篩選與 100 筆分頁均有 native 截圖。證據：`tmp/support-diagnostics-20261020/support-source-final/`。初次新增字幕驗收直接改 model、未提交自動開啟的輸入框，保存被仍空的草稿覆蓋；改用真實編輯框確認後通過，未把測試驅動錯誤當成產品修復。
- 13 個相關測試檔分程序 offscreen：142 項通過（含追加的分類測試）；1 項既存失敗 `test_project_open_preserves_session_identity_and_undo`：期待 cue-b，實際 cue-a，未改動基線同一測試也失敗。整檔退出另見 0xc0000409；獨立基線單項正常返回 assertion 失敗。保留結果，不擴張本輪修改選取政策。
- 可控故障覆蓋：無效 JSON／語義違規及本地回退、跨工程／改文／取消回寫、真實執行緒原因鏈、子程序 exit 7、os._exit(23) 後下次匯出、權限／磁碟滿／格式化／輪替失敗、佇列壓力與錯誤風暴、4 個並行會話同一 HMAC key、native/hang 匯出脫敏。
- 快照測試偶見 Windows session metadata replace 的 PermissionError，單項重跑未重現；已將替換加上總計最多 30 ms 的有限重試，持續失敗仍向匯出回報，未將根因歸為確定防毒或其他程序。
- 效能：第一次三組對照顯示重複 view 事件與欄位名稱脫敏有成本；改成資料交易原 operation_id 下的 view.begin/applied，消除重複 before，並快取已脫敏欄位名。修訂後三組 before/after、同一 1000-cue 生成工程、Windows 正式窗口、各 8 次編輯／QW／拖動提交／undo／redo，結果保留 performance.json。啟動中位數 2911→2826 ms；開啟 756→796；編輯 83→96；拖動提交 149→121；QW 138→124；儲存 734→630。每組日誌約 125→1625 KiB。這是 callback 完成並處理排隊 Qt 事件，不是實體輸入到像素量測；drag P95 203→399 ms，仍有長尾，不以中位數宣稱全程無卡頓。
- 第一個打包作業尚在準備快照時停止，補上 translation.error 的失敗分類與 partial validation 後改建 build-r2；不交付舊快照。

- EXE build-r2 的實際 mpv 回報鏈 20 項通過。人工讀取真實 ZIP 發現舊 media.duration_ms 被摘要當作耗時、重複 encoder 探測失敗占滿摘要；修正媒體長度命名、只統計已知耗時邊界、按失敗類型列首次/次數、同時列標記工程最早失敗，優先保留字幕/有效譯文數改變。新增兩項回歸（含渲染指紋 HMAC），22 項診斷測試通過，合計 144 項相關通過與 1 項既存失敗；重建 build-r3 後重新驗 EXE。

- 最終 build-r3（0.7.1 / support-diagnostics-20261020；source 57edaf92a48f4d4d5bd63c1dbaa42dd197879cfa2bff5c8e9d4b3b9fe8240efb）已建置。EXE 編輯鏈 101 項通過；從 releases 交付目錄啟動的實際 mpv 診斷鏈 20 項通過。17,770 檔／2,112,813,872 bytes 逐檔 SHA-256 複製核對；38 個變更相關內嵌模組與快照編譯相符。首次檢查錯用 optimize=0，兩個含 assert 的模組不等；按 spec 的 optimize=1 核對全部相符，保留最初比較結果。
- 真實範例 report-b145e3c53fa54c5d：1073 事件、ZIP 196545 bytes。#705 合併：cue 24→23、儲存關聯 2→2、樣本有效譯文 2→0、revision 5→6；#714 undo 恢復，#721 redo 再失效。這證明此快照的資料提交已使樣本譯文無效，不將其誤稱單純渲染故障，也不宣稱本輪修復。#1026 AI 原因鏈、#1040 API 回退、#1048 本地回退、#1049 執行緒及 #1051/#1052 子程序可直接由 ZIP 追查。
- 為釐清拖動長尾，最終 source 同程式開／關新增診斷各跑兩次：編輯中位 off/on 95.9/97.2 ms；drag P95 423.5/409.7；QW P95 331.5/484.1。兩次額外 producer 探測共 1427 次主執行緒 record，p50 0.137–0.140 ms、P95 0.416–0.455，max 55.49/3.23；page_context P95 約0.12 ms、cue_summary 約0.03。記錄常態成本低，未見穩定 drag 退化，但長尾／實體輸入與其他硬體仍未全面證明。首次 profiler 放在 atexit 未輸出，因 Windows 既有入口在 recorder 收尾後 TerminateProcess；改測試 wrapper 在 close_store 保存後補跑兩次。完整數據與測量器隨交付。

## Acceptance review

以上勾選代表本輪功能、指定故障驗收、窗口操作、打包與前後量測都有證據；不代表歷史功能問題或所有硬體延遲已關閉。「無任何新增可感知卡頓」仍有量測範圍限制，具體長尾保留在 KNOWN_ISSUES。原始碼：144 項相關通過、1 項基線失敗；實際 source 窗口 20/101，最終 EXE 20/101。未測真實付費供應商、全部模型／鏡像下載、其他 GPU、實體輸入法／連續滑鼠拖動、長時運行與原始故障素材逐句聽審。部分主機資訊探測可返回非零，摘要保留其失敗並明確不推論因果。

交付：[使用、範例與效能](../../../releases/support-diagnostics-20261020/README.zh-TW.md)；架構：[診斷事件與回報](../../architecture/diagnostics.md)。日常程式與使用者配置／模型／工程未替換，沒有遠端上傳。

- 收尾核對：當前來源與固定快照僅 scripts/document_library.py 不同（共享文檔工作），應用模組相符；不將無關腳本變更混入已驗包。document_library build/check 通過，1369份文件、0錯誤。移動計畫後 TASKS 原 active 連結失效，已改為完成交付並重新檢查。所有程式與範例均保存在 releases/support-diagnostics-20261020，完整manifest及驗收紀錄隨包。
