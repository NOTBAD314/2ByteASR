# Studio Performance Lab

在檢出根的 sources/studio-performance-lab 使用 Windows PowerShell。程式預設不載入記錄器。這個分支沒有換入日常。所有操作只用合成工程與離線媒體。實窗由 devq 排 exclusive，借用 verify_document_matched 的隔離桌面、獨立設定、離線限制和 Windows Job。不要把使用者工程當作參數。

## 先重播，再決定是否需要實窗

```powershell
$py = (Resolve-Path ../../.venv-main/Scripts/python.exe).Path
$q = (Resolve-Path ../../tmp/studio2-intake/devtools/devq/devq.py).Path
& $py -B -X utf8 scripts/studio_lab.py replay --out ../../tmp/performance-lab/replay
```

讀取檢出根的 tmp/rust7/pairs 原始批次和 artifacts/rust-studio-2-dev/evidence/production-r2。缺原始資料會失敗。已交付的 index.html 可直接離線使用。r2-compareA 先看 split，再切「每次開啟首筆」「排除首筆」。r2-ledgerE 選 W 看獨占時間。r2-lanes-ABBA 選 W 看 4 個尖峰。r3-scaleACDE 看四種規模、RSS 與缺頁。r3-localACDE 選 caption-write。小寫代號沿用原測試，提交在頁尾。不同批次不合併。

## 一鍵兩版比較

在下列命令中填入兩棵乾淨的 Studio 2.0 工作樹及各自相符的 release Worker。正式判斷不要用帶計時的 Rust 副本。輸出須為 tmp/rust7 下的新目錄。

```powershell
& $py -B -X utf8 scripts/studio_lab.py compare --a $treeA $workerA --b $treeB $workerB --sizes A --rounds 2 --repeat 2 --out ../../tmp/rust7/lab-compare-01
```

每個規模單獨 AB、BA 交錯。A、C、D、E 分別 50/3、500/250、2500/1000、10000/5000 句和片段。以 --dpr 1.75 選存在的螢幕，找不到拒絕比較。--depth 10 先寫十次文字並驗證撤銷深度。--extended 加入保存重讀、拖曳、縮放、播放暫停、字幕列表、剪貼簿物件、改字拆合、匯出面板與兩秒 320×180 H.264 合成輸出。複製貼上使用記憶體剪貼簿，沒有改系統剪貼簿。第一幀是呼叫 Studio run_render_job 到 FFmpeg 首次回報 frame > 0 的上界，不含建工程、開面板，也不是 GPU 首幀時間戳。音訊為靜音。

每次啟動新程序與新設定目錄，open 是建立頁面及開工程分派，startup 是進入測試子程序 run 到播放器就緒，包含固定等待。第一輪是首次程序樣本，後輪可能有 OS 快取，未清系統快取，無法宣稱真正冷機。連續操作保留真實操作順序與穩定等待。資源壓力依實際量測分層，不主動擠占記憶體。沒有足夠時段就分別量受影響的規模，每個實窗子程序最多 300 秒，總時限 1150 秒。不用拆批延長測試預算。

## 追蹤與診斷包

```powershell
$target = "$PWD/../../tmp/performance-lab/worker-new"
python -B -X utf8 $q run build --writes $target --who studio-lab --why "private worker" --max 510 -- $py -B scripts/performance_lab/worker.py . $target
$worker = "$target/target/release/twobyte-document.exe"
& $py -B scripts/studio_lab.py compare --a . $worker --b . $worker --mode native --extended --rounds 1 --repeat 1 --out ../../tmp/rust7/lab-probe-01
& $py -B scripts/studio_lab.py trace ../../tmp/rust7/lab-probe-01/A-0-A/A/diagnostic.zip --out ../../tmp/performance-lab/trace
& $py -B scripts/studio_lab.py report ../../tmp/rust7/lab-probe-01 --out ../../tmp/performance-lab/review
python -B -X utf8 $q run bench --who studio-lab --why "paired light record cost" --max 120 -- $py -B -m scripts.performance_lab.cost ../../tmp/performance-lab/cost
```

off 僅跑測試。light 記錄操作、GC、心跳及卡頓。detail 增加指定類別事件、IPC、背景工作和資源。native 需兩邊都使用各自的私有 Worker，Windows QPC 同機對時，請求的 _lab 和回覆中的計時只存在診斷路徑。Rust 副本在 session.run、studio.apply 到索引更新及 beside 佇列鎖計時，未量出所有原生鎖。只對物件回覆附加，精確時間需有完整回覆。主線改變導致來源錨點不符時，拒絕建置。Python 未收到 core 事件時 native 重播失敗。Worker、GUI 和背景各有獨立時間軸。只在同一執行緒對巢狀時間切分，dispatch 是外框。

正式接入先單獨引入 recorder.py。於 GUI 就緒後在主執行緒建立 Recorder(獨立目錄).start(app)，輸入入口用 with rec.span('operation', revision)，在內部用 rec.span('projection') 等固定階段。傳給佇列的是 rec.wrap(callback, 'save')，它複製目前操作上下文。每次建立新操作時使用當下文件版本，reply 另帶確認版本。關閉前先停止接受輸入，再 rec.close()。未開啟時不要匯入 hooks。詳細 hooks.install 只供獨立程序驗證，須在建構視窗前安裝並在收尾還原，不能直接常駐日常。實窗詳細記錄在播放器已就緒後啟動。啟動時只量外層耗時。

環形緩衝預設 16000 筆。12 ms 心跳，50/100/250/500/1000 ms 取樣，預設前 3 秒後 0.5 秒，密集觸發合併。秒級仍未返回先保存 partial，恢復後再寫完整包。只記已知模組和行號，不記程式碼、區域變數或任意字串。GIL 長時間不釋放時只能事後記下間隔，未必有當時的堆疊。超過容量會淘汰舊事件，程序被原生中止前最後一段可能遺失。時間精度與完整度以實際樣本為準。

只有 diagnostic.zip 和 gaps 下的 ZIP 經過匿名欄位重建。也可用 export events.json --out 新檔.zip。包內 events.json 和 Chrome Trace JSON 使用程序相對時間。不要直接傳送測試目錄、原始收據、截圖、系統追蹤或任意本機 HTML。工具不會上傳。GPU 為第一張 NVIDIA 卡整卡取樣，RSS 為該程序，子程序分組記 CPU 累計秒數和 RSS。執行緒活動以 CPU 增量估計，非 Windows 排程狀態。PDH 磁碟為全機平均，缺頁含軟缺頁。不可用的計數器留空。

## CI 及定位

compare 和 report --ci 的退出碼為 0 未檢出超額退化，1 退化，2 待複核或無法比較。replay、trace 和普通 report 僅表示報告能否生成。CI 讀 ci.json。按最近秩給出 P50/P95/P99、最大值、五級超時、資源與掉幀。以獨立程序對為單位做差，每對取 P50、P95，對差值中位數求二項次序統計區間。少於 6 對只給最小、中位和最大，不以大量同程序重複取代獨立輪次。下界超過 2 ms 與基準 10% 中較大者才判定一般退化。新秒級尖峰單輪複核，至少三對中兩輪重現才判退化。兩邊都有則列既有長尾。啟動、保存、重開、編碼單列。CPU 整機均值超過 35%、跨輪差超過 12 個百分點或最低可用量低於 3200 MiB 只判負載干擾。這些是可調的實驗判準。沒有各輪相符的環境、正確結果與完整樣本，不能當通過。實驗中有機器干擾仍須尊重 devq 警告。

```powershell
& $py -B scripts/studio_lab.py locate $good $bad $pair1 $pair2 --repo . --size A --op split --out ../../tmp/performance-lab/range
```

輸入各次 compare 目錄，A 固定為 good，B 對應範圍內各個候選。只讀 Git 第一父鏈，按時間查收據，允許中間恢復又退化。未量、受干擾或不等價的提交保留缺口，不假設單調。只在所有更早提交都有相符的非退化證據時標 exact。未找到 Claude 的 Git 回歸工作樹或介面，不另外自動切換分支。可將既有平台輸出的同格式收據交給 locate。

## 本機調查及重播方法

1. **第一次切割。** r2-compareA 的 629603ffe 與 e9022960c 每邊 30 刀，P95 從 61.942 到 97.955 ms，但後者兩次第一刀分派佔 55.942、63.654 ms，完整 97.955、124.207 ms。排除每次第一刀，28 刀 P95 反而由 60.692 降到 54.259 ms。單看全程 P50 或 P95 都會誤判。用 Python pstats 讀取 tmp/rust7/pairs/r2-prof-cold*/A-0-studio/A/2-split.prof 的 _find_and_load 累計時間，三個程序分別約 48、38、未出現。9e88a4e57 已在 twobyteasr/studio/studio_ui.py:1338 把依賴移入預載。建議分開監控首刀、後續和開工程總時長，避免首刀成本轉移。第一個與第三個 profiler 的開啟分派為 8379.7 與 8640.0 ms，不能推論整體啟動改善。
2. **Qt 重畫。** r2-ledgerE 的 Q、W 各 30 次，全部控制項繪製獨占 P95 是 44.626、58.758 ms。其中 WaveformTimeline 是 12.790、29.730 ms。W 有 22/30 次畫兩次，Q 為 10/30。r3-scaleACDE 的 E 在慢操作取樣中 30 筆包含時間軸 paintEvent，其中 19 筆含 _render_static。取樣有偏差，不能換算百分比耗時。優先在 twobyteasr/studio/studio_timeline.py:980、1031、1129 和 timeline_paint.py:354 記錄第二次靜態層失效原因。只有相同版本、可見區、縮放和素材狀態才能合併重畫。驗收要比對前後可見軌道、波形和播放頭。
3. **播放器入口。** 同一批 Q/W 的 _seek 獨占 P95 為 26.934、22.595 ms，分別有 27、26 次超過 10 ms。對照 twobyteasr/studio/studio_playback_flow.py:1177、studio_video_flow.py:3048、playback/list_map.py:156、285。r3-samplerE 曾取到 _between。cost 命令在本分支實跑相同 2 秒前裁、重複來源，3 到 5000 段的熱態 find P95 從 0.35 至 2.18 ms。這個子案例不能解釋全部入口時間。下輪分開計圖重建、字幕準備與發送命令，保留正確畫格驗證。不要用 GUI 兩輪事件代替解碼或桌面呈現。
4. **記憶體壓力下的長尾。** r2-lanes-ABBA 各 840 筆。第一輪平均可用 3086、2564 MiB 時，舊、新各有 4、6 次超過 1 秒。新 W 最慢 1798.779 ms，其中分派 1620.743 ms，GC 1.689 ms。舊 redo 最慢 2237.097 ms，分派 2006.472 ms。第二輪平均 2726、2528 MiB，兩邊均無秒級操作。記憶體偏低是風險訊號，沒有證據可單獨歸因。這批沒有同步磁碟及堆疊樣本。先查 native_intent.py 的 push、refresh 和 document_client.py:144 的等待範圍，對照下次事件包的 worker、IPC 與執行緒活動。不能拼接另一次測試的缺頁數。
5. **連續操作。** 在 r2-large-840 選 Q，把 30 筆按原始順序三等分，P95 223.571、130.902、130.178 ms。W 為 220.145、141.340、149.820 ms。這個實驗沒看到逐段惡化。r3-localACDE 的 4 種規模都在首次改字出現大於 175 ms 的尖峰，萬句 268.748 ms，其中命令 45.697 ms，第一輪 Qt 返回時累計 221.406 ms。優先檢查 studio_cue_controller.py 的 set_text 之後排隊的工作、影片屬性和重畫，保留撤銷與存取一致性。
6. **啟動。** r2-compareA 兩輪開啟分派，日常 7924、8658 ms，對照 9022、8524 ms，方向不一致。沒有誠實的首個變慢提交可報。用固定 good、多個候選、同負載的 compare 收據交給 locate。追加場景需記錄最早可以接受操作與最早可見正確畫格，不能用固定等候後的時間代替。

### 追蹤選型

- [Windows QPC](https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps) 對齊同機的 Python perf_counter_ns 和 Rust。沒有同步其他電腦的時鐘。
- [Perfetto 的 Chrome JSON 支援](https://perfetto.dev/docs/getting-started/other-formats) 可讀匿名包的 chrome.json。追蹤檔採 X 事件與微秒時間。離線 HTML 不需要載入 Perfetto。
- [WPR 與 ETW](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/windows-performance-recorder) 適合補排程、磁碟與硬缺頁證據。沒有預設開全機追蹤，本輪沒有收 ETL。ETL 可能含其他程序私密資訊，不可納入匿名包。
- [Python profiler](https://docs.python.org/3/library/profile.html) 只用於指定問題的呼叫歸因。不要拿開 profiler 的時間與普通版做速度比較。

10 組交錯成本試驗使用 5000 片段映射、Qt 核心事件及每次一個操作範圍。每組 40 次，外部 CPU 32%，中位 +3.88%，95% 區間 −15.58% 至 +14.06%。未達成 ≤2% 的驗收。日常保持不接入，需要復現才開 light，必要時在隔離副本開詳細追蹤。詳細模式的程序查詢在本機單次約 141～154 ms，另有子程序枚舉約 46～47 ms，已移至獨立程序。未宣稱詳細模式有 2% 保證。


## 這次交付的實窗收據

devq #161 與 #168 皆在隔離桌面跑 50 句、3 片段、DPR 1.75，分別從 0、10 步歷史開始。兩次各 45 筆，保存、重開、讀回前一版本、編碼及程序退出通過。GPU 合成引擎沒有載入，測試只用了本機 libx264。條碼 25、150、50、200 均由 mpv 視訊讀回，桌面擷取的預覽區黑色，實際螢幕呈現未驗證。較早的 #148 及 #156 曾在全域 notify 攔截下原生崩潰，後者在 export_subtitle_page.py 建構控制項，已移除全域攔截。二次短測不能排除其他原生風險。

交付報告的 GUI-1 使用 #168，源碼 2820cc899。45 筆、26 個核心區段、3 個佇列鎖區段。選 paste 看 trace 812 的 Rust 鎖，save 看 684 在工程修訂 31 的主執行緒與背景寫入。完整保存 69.513 ms，重開 115.176 ms。one-frame 以 trace 918 取得首次正幀回報 824.513 ms。export-panel 的 752.216 ms 含 307.540 ms 分派，trace 883 有約 343、365 ms 兩段心跳間隔。參見 studio_ui.py:4466、exports/studio_export_ui.py:1076 和 exports/unified_preflight.py:230，下一輪應拆出面板建構、首次排版與預檢分頁建構。這裡的另一次 #161 也出現雙峰，但含舊的程序取樣干擾。#168 的外部 CPU 33%，兩者皆不可作正式速度驗收。沒有觸發真實自動保存的明確事件證據，程序退出也不代表所有原生背景工作均已逐項追蹤。

若要在原機重建本次 HTML，在 replay 命令附加 --append ../../tmp/rust7/lab-gui6 及 --cost ../../artifacts/studio-performance-lab-20261226/overhead.json。保留此批的本機原始收據，對外只選經白名單重建的 diagnostic.zip。報告共 37 個程序樣本，含 36 個既有程序和這一個新程序。CI 的 84 組操作配對中 44 組輪數不足，40 組有負載干擾。退出碼 2 表示證據不足，不得標成產品通過。
