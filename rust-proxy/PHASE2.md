# Studio 分段代理試用

這個獨立原型加速暫停定位與時間軸拖曳。Studio 持續使用原有 mpv、Rust Document、音訊引擎、時間線及匯出。這裡沒有解決播放中 W 的原生顯示佇列問題。不可直接發行。

## 開啟

在 Windows 檢出根執行。首次從源碼啟動需要 Cargo 和 MSVC，會建置此樹的 Rust Document 及 Proxy。已編譯的本機交付版可加 --binaries artifacts/rust-proxy-phase2-20261226/bin 略過建置。需要本機 .venv-main、現有 dist 的 FFmpeg 和 mpv、r2daily2b 試用候選的 GPU 及 render worker。全程使用 scripts/unified_sandbox.py，預設在 tmp/rust7/runs 建立新資料目錄和新工程。選取影片只作來源，請勿把正式工程當輸入。

~~~powershell
$py = ".\.venv-main\Scripts\python.exe"
$trial = ".\sources\proxy-phase2\scripts\proxy_trial.py"
& $py -B -X utf8 $trial --multi --mode fast
& $py -B -X utf8 $trial "D:\recording.mp4" --mode auto --gib 8
~~~

工具列「代理」選單有智慧、禁止、優先建立、重建目前區段、背景補全開關、檢查和清除。滑鼠停在按鈕可看進度。清除會停用所有使用這個目錄的共用代理資料中的可驗證快取，其他工程日後需重新生成。用 --cache 指定專用本機目錄。預設在本機 NVMe 檢出根的 tmp/proxy-phase2/preview，沒有改動正式設定。--portable 要在移動前、後都使用，會在背景讀完整來源，再開始跨路徑重用。64 MiB 以下預設也用完整雜湊。

## 時鐘、建立與取消

- navigation_preview(int ms, str kind) 只表達 seek、drag、cut 或 cancel。每個請求以工程物件、播放計畫修訂、mpv 實例、clip ID、來源與來源區間再次比對。由 playback_plan.video_source_ms 取實際來源時間。圖層、特效、變換、裁切、影片關鍵幀、轉場、正顯示的字幕、離線或播放中均保留既有顯示路徑。一次只替代無合成需求的單層主畫面。逐幀前後仍等待原解碼器確認，不把顯示用 PTS 寫回時間線。
- 主畫布上方用不接收輸入的 Qt 視窗暫時顯示原片目標格的代理。T5 回報可能比像素早數百毫秒，所以另等 T6 且原時鐘精確定位完成才撤下，超過 1.2 秒或來源、選擇、播放狀態變化則放棄。拖曳只留最新請求，短時間內有代理圖片才略過一次粗定位，鬆開一定回原片精確定位。不得用此層的可見狀態當成播放器已就緒。
- 來源 PTS 以容器起點為零，按有理數向上取整到第一個有效微秒。匹配 source_pts_us ≤ source_us < until_us，且實際幀不得早於片段 source_in 或超過 source_out。解碼還必須命中 MOV 的 seek_us。FFmpeg -copyts，向前保留 250 ms，對照編碼後每一格時間，跳號超過 250 ms、重複、倒退或區間不完整均回原片。不使用固定補償。MOV 不含音訊。匯出只能從原始工程取源。
- 每段 2 秒。低優先序 CPU 生成，一次一段。播放頭停下 650 ms 後按目前、最近六處、後一段、前一段取用；啟用補全才繼續其餘部分。智慧模式最近 8 次有兩次達到 130 ms 才啟動，高解析度、HEVC、AV1、UNC 或已提供長 GOP 提示時為 85 ms。進入後保持，避免頻繁切換。已有快取可先顯示。使用 GLOBAL_RESOURCE_GOVERNOR 的 PROXY 租約，拖動、播放、匯出、ASR、記憶體或 CPU 壓力延後新段，播放、拖曳或匯出期間已啟動的編碼程序調入 idle。此處沒有直接統計連續播放的掉幀率來選編碼。
- 4 GiB 以上預設 540p 全幀內 H.264，較低配額改 GOP120。Writer 沿用快取鎖與最近使用淘汰。預留 2 GiB 空間；上限計已登記影片，不含暫存、殘留或索引。Worker 在 Windows Job 內產生 FFmpeg，強殺 Worker 會收回子程序。意外退出未發布的檔案不自動刪除。讀取器每來源最多 8 個容器、16 份校驗圖及 48 MiB 已解碼 RGB，每個 Studio 最多四個讀取器，獨立 8 MiB 共享記憶體通道。上限不包含 codec 私有緩衝。限本機可信快取。
- Engine.register_index(media, gop_ms) 在接受請求前由 Media Index 所在執行緒呼叫，經 media.check 前後核對，直接重用 SHA-256、origin_us、串流時間基和長度，避免第二次雜湊與 ffprobe。分塊服務必須已取得 blocks.verified，尚未驗證的 session ID 不可用。live_index 僅接受宿主的已驗證資料，不能來自工程或網路。隔離入口單獨運行時沒有 Media Index 服務，改以背景探測及檔案變更時間和三段取樣保護。重連或無可靠變更時間的儲存須由宿主放棄舊 Reader 並核驗，尤其是 SMB。
- 自訂設定在啟動參數，沒有改使用者的偏好格式。手動重新生成後若舊檔仍受租約保護，需重新開啟讀取器。旋轉、HDR、非方形像素及時間戳異常直播不應預設開啟。Qt 視窗移動、螢幕縮放與切換顯示器尚需主線測試。

## 驗證入口

大型任務先用本機 devq 排程。此樹用 scripts/proxy_trial.py --test --visible --mode fast 驗條碼，另加 --multi 驗兩來源兩音軌。長片使用 phase2_refs.py 先取 16 個獨立參考畫面，phase2_bench.py long 在專用暫存生成 8 段，再用相同影片與 --cache 指向 realcache 交替測 off、fast。需要設定絕對路徑 PROXY_SOURCE、PROXY_OUT、PROXY_EXE、CARGO_TARGET_DIR，PYTHONPATH 指向本樹；使用配套 FFmpeg。長片腳本的秒數固定對應本輪素材。phase2_bench.py cost 只在全新資料夾測；phase2_bench.py fixture 產生 game.mp4，供 verify.py、phase2_faults.py 及 scripts/proxy_policy_check.py 使用。step_latency.py 需本機 mpv 的 IPC。詳見同目錄 PHASE2_RESULTS.md。
