<!-- daily-vm2-performance-20261119:start -->
2026-11-19。「回報問題」先讀顯示範圍，較早事件在背景準備，產生診斷包時重用已讀會話。 [實測、完整來源與回退](../../releases/daily-vm2-performance-20261119/README.zh-CN.md)。
<!-- daily-vm2-performance-20261119:end -->

<!-- daily-vm2-polish-20261118:start -->
2026-11-19。問題回報採用共用圓角視窗，首次開啟顯示詳細記錄。初始篩選隨事件資料選擇，操作後保留使用者所選篩選。 [實測、完整來源與回退](../../releases/daily-vm2-polish-20261118/README.zh-CN.md)。
<!-- daily-vm2-polish-20261118:end -->

<!-- model-loading-daily-20261115:start -->
2026-11-15。上一异常会话尾部独立预留预算，原生栈不再仅靠当前会话筛选；旧进程退出码与dump不可取得时明确未知。工程操作ID和带phase_name的阶段区间与累计时间分列。原事故仍在active计划，不把修订风险路径视作唯一根因证明。[本轮实测与回退](../../releases/daily-model-loading-project-stability-20261115/README.zh-CN.md)。
<!-- model-loading-daily-20261115:end -->

<!-- stability-performance-20261109:start -->
## 2026-11-09 独立持续回放与证据保留

候选的stability-performance验收场景由真实Qt定时事件写心跳，独立驱动进程使用QPC计时观察UI和完成量。父进程采样进程树CPU/RSS/私有提交/线程/句柄/I/O，另采整卡GPU指标。发生3秒心跳失联时先取自有进程minidump；静默与进度期限分别检查，失败返回非零。4秒冻结恢复和20秒冻结取证后强制结束已有实际回执。

应用既有脱敏事件、保存timeline、版本与资源诊断继续沿反馈系统保存。外部capture_stalls按session/sequence去重，在应用日志轮转前保留慢事件与持久化timeline。最终保留800条gui.stall及393条持久化事件。每个场景保存配置、种子、素材指纹、原始JSON/CSV与stderr。驱动received_at属于注入调用边界；Qt Paint、mpv帧元数据、实际截图和物理扫描口径分别说明。[专项证据与限制](../reports/archive/2026-11-09-stability-performance.md)。
<!-- stability-performance-20261109:end -->

# 從工作台操作追到診斷回報

2026-11-05：0.9.4导出日志增加低频阶段计时与路线原因，请求/实际编码器分开记录。bitrate优先真实独立流元数据，缺失或full时合并packet扫描；重叠流水线不伪拆阶段。检查日志标识quick/full，窗口完成前低于100%，计时包含按钮之后的工程快照。新stills脚本纳入构建来源指纹。硬件/磁盘累计数不作为单任务精确资源归属。[计划](../exec-plans/completed/2026-11-05-release-094.md)。

<!-- studio-reliability-20261101:start -->
## 2026-11-01：编辑会话、实际时间范围与可部分导出

编辑事件以edit_session_id串接打开、提交校验、内存结果与持久化结果；目标、锁定来源、相关代次及文本长度/摘要均有界，异常仅留类型与帧链。确认空闲、真实并发文本、实体重构、换工程及轨道锁定分别有原因码。导出后台以作业task_id记录实际执行及结果，诊断包只附引用作业的白名单技术清单，不附渲染属性全文、字幕或任意进程输出。

recent使用同一个当前UTC上下界，隐藏日期控件只影响range；比较/排序按解析后的时间，不按ISO字符串字典序。范围外工程背景放context_events，不扩大界面时间轴；ZIP中标context_only且计数单列。输出预算按序列化后的实际大小约束，关键失败/编辑关联优先，重复可读日志和可选附件可降级；坏清单逐项记缺失。带回报标记的无有效行情况仍能生成最小部分包。临时ZIP检查通过后才原子替换目标，失败阶段与可复制详情保留旧文件。
<!-- studio-reliability-20261101:end -->

<!-- macos-compatibility-20261023:start -->
## 2026-10-24：Mac 相容診斷與隔離 worker

獨立 Mac 相容候選會在 Qt 之前記錄完整 OS、硬體／程序架構、Rosetta、來源與套件／工具版本；更早的 native 啟動錯誤可由 DMG 診斷 command 收集。新版來源另將建置套件清單與 GUI metadata 分開，模型裝置只採實際 worker 回報。隔離初始化保持資料／快取路徑與下載守門，QSettings 在真正使用 Qt 時才接管，避免 MLX 下載 worker 意外匯入打包 App 的部分 PySide6 namespace。新候選 0ba0b48d 已取得同包 14.8.9／15.7.9 的基本與 MLX 回執，15.7.9 的 MPS 全流程也通過；14 的 MPS 記憶體探測失敗另列。[決定](../adr/0146-macos-native-compatibility-contract.md) · [證據與剩餘限制](../deployment/macos-compatibility.zh-TW.md)。
<!-- macos-compatibility-20261023:end -->


## 2026-10-23：回報表單與背景工作

回報表單排版後才排程背景讀取；收集有取消檢查及 30 秒期限，原快照等待仍在工作執行緒。關閉後回呼只回收工作，不寫退役 UI。詳細表格在切入該頁時建立；report.collection 記錄收集、分析及摘要／索引分步耗時。

本機候選第一次可輸入 491 ms，兩次重開 1161／357 ms；慢值主要在 Qt 建構。原十幾秒問題未重現，不能宣稱已完全關閉。正式行為與測量見[本輪計畫](../exec-plans/active/2026-10-23-workbench-audio-global-performance.md)。

2026-10-20：工作台、辨識、AI、播放器與子程序原本各寫各的紀錄，缺乏一致截點與易讀回報。現在標準模式會記錄重要命令、資料提交、畫面狀態和失敗；同一筆事件產生中文對照與 JSONL。回報窗口在背景取快照、檢查 ZIP，由使用者自行傳送。本輪驗收與測試包見[執行計畫](../exec-plans/completed/2026-10-20-unified-support-diagnostics.md)。

## 2026-10-21：與 0.8.1 固定來源合流時的邊界

0.8.1 原有的工程物件、會話、目標語言與 cue revision 守衛仍由業務層判斷；記錄在實際接納／拒絕及提交後產生，`background_result` 保留實際套用數與丟棄原因，使用啟動任務的上下文。觀測不先於守衛宣稱成功。

標準模式的資源採樣約 30 秒一次，限時詳細模式約 2 秒一次；舊開始／停止錄製 API 只控制詳細模式，GUI watchdog 和標準事件持續。時間、session、pid、sequence 等事件信封欄位不可被來源 payload 覆蓋，同名值改存 `reported_*`。

回報窗口歸主窗口所有，工作台／說明／設定共用一個活動實例。close、accept、reject 都停止計時器、清空快照與入口別名；已開始的背景工作完成後才釋放元件，回調不再改動已關閉 UI。連續讀取合併為最新請求，匯出與清理各限一個工作，執行緒無法啟動也會結束作業計數。

HTTP 標頭只保留 request ID、內容類型／長度、日期／重試與 traceparent。一般、連字號、駝峰名稱及 name/key-value 形式都經統一檢查；Authorization、Proxy-Authorization、Cookie、Set-Cookie 的整行值遮蔽。生命週期與假憑據先重現失敗後修正，證據及固定來源見[0.8.1 合流交付](../../releases/diagnostics-081-integrated-20261021/README.zh-TW.md)。

## 使用者如何回報

2026-10-21 起回報窗口改版（分支 `claude/support-dialog-redesign-20261021`，基於本合流提交 `4d319028`，尚未打包；計畫見[回報窗口改版](../exec-plans/active/2026-10-21-support-dialog-redesign.md)）。以前打開後是一整塊純文字摘要，重要錯誤埋在中段；現在先看到「你在 hh:mm:ss 按下回報」、五個數字（需要處理／請核對／卡頓／已自動處理／可忽略）和以按下時刻為中心的時間軸。

1. 在工作台頂部按「回報問題」（說明選單、設定窗口同一入口）。按下時立即留下時間、匿名工程、選取字幕、播放／列表位置與顯示狀態。
2. 看下半部的「操作軌跡」：你做過的每一步（新的在上），標「從這裡開始」的那一步預設選中；右邊逐條寫「可以先試」和給開發者的位置、原因鏈、#序號。點任一步或時間軸上的記號，時間軸就放大到那一步前後。
3. 在底部寫一句描述，按「匯出診斷包…」，完成後按「開啟所在資料夾」自行傳送。

右上角可切換三個視圖：時間軸、詳細記錄（預設只看問題，多一欄「所屬步驟」，可從某一步按「只看這一步的記錄」過來）、摘要（就是 README.txt 的內容）。「詳細記錄 10 分鐘」、查看編輯草稿、清理舊記錄收在「更多」裡；這段時間沒有錯誤或明顯卡頓時，時間軸下方會直接提示開啟詳細記錄再重做一次。「附上選取的字幕」預設關閉，最多 50 條，勾選後先顯示內容。媒體、截圖、提示詞、原始 AI 回覆和完整記憶體 dump 不自動附加。

步驟和問題由 `diagnostics/support_triage.py` 從同一份 `collect()` 結果算出：連續的選取／修改／拖動／Q／W 合成「編輯字幕 ×N」，`open.request…open.finished` 之間的讀取／恢復算一步「開啟工程」，背景 AI 任務單獨一步，沒有界面操作的資料提交（多半是撤銷／重做）也單獨一步並寫明。問題會去重（子程序的 failure／end 只算一次、每次卡頓原本記兩筆只算一次）並分輕重：硬體編碼器探測、程式自己停掉的解碼程序（Windows 退出碼 1）、Qt 內部提示歸「可忽略」；同一任務之後有 `ai.fallback` 的 AI 檢查失敗歸「已自動處理」；有效譯文變少歸「請核對」。問題和步驟的關係只寫記錄證明得了的：同一 `operation_id`、同一 `task_id`，否則只寫「時間接近」，不把先後當因果。

## 事件從哪裡來

| 邊界 | 實際來源 | 能判斷什麼 |
| --- | --- | --- |
| 應用命令 | `studio_events.observed`、工作台快捷鍵分派 | 焦點、選取、命令是否收到、前後狀態與未觀察到變化 |
| 資料提交 | `StateTransaction` | revision、改動字幕／剪輯 ID、時間範圍、驗證與回滾；撤銷／重做也走此處 |
| 畫面套用 | `_consume_state_delta` | 提交後的顯示模式、選取、列表捲動、播放位置與播放器渲染提交狀態；不是實體像素保證 |
| 譯文關聯 | 有上限的 cue 摘要 | 儲存的關聯總數、受影響樣本的原文字數／譯文字數／有效性；刪除後殘留關聯不等同仍有可見譯文 |
| 背景回寫 | 翻譯與分句啟動票據／結果 | 原工程、目前工程、原 revision、目前 revision、取消、丟棄／部分接納原因 |
| 存取工程 | `load_project`、`save_project`、`save_project_revision` | 完成原子寫入、快照 generation、匿名目標、檔案大小與修改版本；重開可對照同一檔案版本 |
| 播放 | canvas 意圖、mpv 命令與狀態事件 | 命令來源與呼叫位置、載入／就緒／pause、source epoch、秒制播放器位置 |
| 辨識與 AI | 既有 run events、provider broker、實際 grouping validators | 階段、批次、模型、回退／重試、供應商提供的 usage、JSON／結構／語義驗證結果 |
| 下載與程序 | repository download、隱藏程序共用入口 | 鏡像網域、進度／大小／校驗分類、父子程序、退出碼、經篩選的 stderr 類型與堆疊 |
| 字幕／影片匯出 | production export/readback、export trace | 產物數、實際回讀驗證、失敗與後續狀態 |

未執行的檢查不寫成通過。沒有供應商欄位時保留 `null`／缺項，不補造 request ID、用量或時間。過去未記錄、已輪替或範圍外資料不能事後還原。操作耗時使用 `duration_ms`；媒體長度另為 `media_duration_ms`。時間欄位名稱標明 `ms`／`seconds`，cue 摘要標明 source media 或 project 座標；映射附版本與最多 8 段參數，不展開整條字級時間軸。

## 新增一個事件

在真正完成／拒絕動作的邊界記錄，不在每次鍵盤字元、滑鼠位置或重繪處記錄。

```python
from twobyteasr.diagnostics.event_log import operation, emit

with operation("subtitle.export", module="exports", project_id=project.project_id):
    artifacts = export_existing_function()
    emit("subtitle.export.receipt", result="completed", artifact_count=len(artifacts))
```

長工作必須配對開始與結果，背景執行要傳遞 `contextvars.copy_context()` 或保存啟動票據；不要在結果回來時重新猜目前工程。事件名稱穩定，中文說明加入 `event_log._LABELS`，有關操作名稱可加入 `_ACTIONS`。不要改變原有例外／退出語義；觀測失敗不能令成功存檔變成失敗。

| 欄位 | 意義 |
| --- | --- |
| `format_version`、`event_name`、`level`、`module` | 格式版本、穩定名稱、INFO/WARN/ERROR/DEBUG、模組 |
| `time`、`monotonic_ms`、`duration_ms` | 含時區毫秒時間、會話內單調時間、單調耗時 |
| `session_id`、`project_id`、`task_id`、`operation_id` | 程序會話、帶密鑰匿名工程、任務、操作；父操作另有 `parent_operation_id` |
| `pid`、`thread_id`、`source` | 執行程序／執行緒／命令來源 |
| `revision_before`、`revision_after` | 記憶體資料版本；持久快照 generation 與重開檔案版本另外記錄 |
| `result` | started/completed/failed/cancelled/skipped/not_run/waiting/observed/unknown；回寫另記接受／丟棄原因 |
| `exception.chain` | 最多 6 層例外類型、errno、每層最多 24 個模組／函式／行號；無 locals、正文或原始碼行 |

`event_bridge.technical` 接既有來源時只保留技術結構與長度。實際 grouping 驗證失敗另有受控規則說明、分類、索引／筆數；任意服務端錯誤正文不直接分享。Python logging 預設收 WARNING 以上的來源位置與類型。Qt 留等級、類別、來源位置與帶密鑰指紋，未知訊息正文不當成安全內容。現有 GUI 沒有統一 asyncio loop；新增 loop 時用 `install_asyncio(loop)`，它保留原 handler。

## 保存、容量與隱私

普通安裝保存於 runtime paths 決定的使用者資料目錄下 `logs/diagnostic-sessions/`。測試全部由 `TWOBYTEASR_TEST_ROOT` 導向 `tmp`。原位置失敗時嘗試系統暫存目錄 `2ByteASR-diagnostic-fallback`，介面提示一次。不要手動把測試指向真實使用者目錄。

- 單筆 16 KiB；佇列 2048 筆、近期記憶體 2048 筆。寫入由單一背景執行緒處理，低頻狀態限頻；錯誤風暴每種事件每秒保留前 20 筆，其餘計數。
- 中文與 JSONL 成對輪替，單檔約 2 MiB，保留當前與 6 段。會話保留 14 天、總量約 200 MiB；不刪仍存活的程序，活躍會話可暫時令整體超限。UI 可清理已結束會話。
- 閒置時約 200 ms flush；結果與錯誤邊界提前 flush。正常關閉等待至多 2 秒。強制終止、斷電或 OS 尚未持久化的資料可能遺失。
- ZIP 非壓縮內容上限 32 MiB、選取內容附件 256 KiB。先寫暫存 ZIP，檢查 CRC 後原子替換；失敗不覆寫原檔。寫入／附件讀取／截斷／佇列丟棄會進入 manifest，必要時標為部分完成。
- 路徑與工程 ID 用本機隨機 32-byte key 的 HMAC 別名，key 本身不匯出。一般內容摘要與渲染快照指紋不使用可猜回短句的普通雜湊；既有渲染指紋先包一層本機 HMAC。密鑰、Authorization、Cookie、代理憑證、簽章 query 等在入口及匯出再次遮蔽。
- 標準例外不記錄任意錯誤正文；既有 native faulthandler 的本機緊急文字檔可能含安裝路徑，分享包只抽取檔名／行號／函式與故障類型。完整 dump 不進 ZIP。既有相容性 trace 檔不當作 ZIP 的第二套事實來源。

## 收到 ZIP 後怎麼看

先讀 `README.txt`（2026-10-21 改版後順序）：【結論】五個數字與最長卡頓 →【從這裡開始】哪一步之後出了什麼錯（含原因鏈、程式位置、#序號）→【操作軌跡】從標記往前、只列有狀況的步驟 → 可忽略／仍在執行 → 記錄完整度與環境。時間用本機時區並寫「標記前幾秒」，UTC 原值仍在 `events.jsonl`；不把媒體長度當操作耗時；「從這裡開始」只是調查起點，不自動判為根因。再以操作 ID 搜尋 `events.jsonl` 或 `readable.log`，比較 `command.received → data.begin/commit → view.applied`。檢查 `exception.chain` 的第一個業務模組與 `task_id` 的上游 AI／辨識資料。

`environment.json` 是白名單設定與實際環境事件；`manifest.json` 列出範圍、截點、大小、丟棄與缺失。當前程序在 writer 屏障處取得一致截點；其他程序只讀完整行，不宣稱跨程序原子快照。摘要區分現象、確認失敗、可能原因與證據不足，不把前後順序直接判為因果。

「非正常結束」只能證明沒有正常結束標記，不能直接判為 native crash。渲染提交不能代替螢幕像素，時間映射不能代替人工聽審。這些限制也直接出現在回報摘要。
