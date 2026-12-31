# 兔白獨立匯出（Windows 原始碼試用）

使用既有 .venv-main、PySide6、orjson，並在 PATH 放入可信的 ffmpeg 和 ffprobe。需支援 -/filter_complex、concatf、libass 及選用的編碼器。本機實測 FFmpeg 2026-03-09 gyan full、Windows x64、Rust 1.100.1。本機已有編譯成品。若需自行編譯，在本目錄執行 cargo build --locked --release。以下命令從檢出根目錄執行，將兩個路徑換成工程副本及新的成品路徑。

~~~powershell
$worker = "$PWD\artifacts\rust-core-next-1224\twobyte-render-worker.exe"
# 開啟獨立視窗（下方另外提供 CLI 用法）
.\.venv-main\Scripts\python.exe -X utf8 sources\rust-core-next\rust-render\rescue_window.py $worker
$project = 'D:\副本\project.2byteproj'
$output = 'D:\副本\新成品.mp4'
.\.venv-main\Scripts\python.exe -X utf8 sources\rust-core-next\quick_start.py --rust-rescue $project $output --worker $worker --inspect
~~~

核對素材與輸出後，移除 --inspect 才會編碼。獨立入口可將 quick_start.py --rust-rescue 換成 rust-render\rescue.py。若使用自己編譯的 Worker 可移除 --worker 參數，預設查找本目錄 target/release。--inspect 只檢查 Python 快照，實際匯出才探測串流。僅使用可信的本機工程及素材。

- 全時間軸，依工程媒體尺寸與幀率。預設 h264_nvenc P4 VBR、10000/12000 kbps、AAC 48k 192k。可明示 --encoder libx264、--bitrate-k、--maxrate-k。不繼承 Studio 匯出面板選項。
- 若提示柔化字影，只有接受救援 ASS 的陰影差異才加 --rescue-ass。這個選項不放行其他已知的進階效果。無法通過時，返回原 Studio 匯出。移除 --rust-rescue 即回到原啟動流程。
- 直接使用 Worker 時執行 twobyte-render-worker.exe snapshot.json new.mp4。strip project.2byteproj 只輸出剔除大歷史的中間工程 JSON，不能當成快照或編輯器存檔。schema.example.json 示意格式，並無附帶素材。
- snapshot.load(path, worker) 讀檔。snapshot.build(data) 從目前有效資料取值，沿用 export_project_snapshot、capture_video_graph、compile_ass。呼叫端在一致的讀取點建立資料，序列化為不可變 UTF-8 bytes 才交給 rescue.launch。該函式回傳 Popen 及暫存快照路徑，呼叫端須持續讀 stdout、寫入 cancel 加換行取消、wait 後刪除快照。GUI 應從非 UI 執行緒讀事件，不能阻塞管線。
- 輸出為逐行 JSON。frames 是累計編碼幀，平行組可能不連續，out_time_us 和 speed 屬單個程序，eta_s 估計剩餘編碼時間，不含封裝和驗證。stderr 包含錯誤。判定成功需 done 和退出碼 0。強殺後下次在相同輸出資料夾匯出時，只回收路徑標記相符、未鎖定、全為已知檔名的暫存資料夾。未完成的工作從頭重跑。
- 所有區間為毫秒半開區間，source 是來源起點，終點由等速片長推算。全域幀邊界向上取整，音訊每毫秒 48 個樣本。只接受 v1，未知快照欄位拒絕。素材以絕對路徑、大小、mtime_ns 和首中尾各至多 4096 bytes 的連續 FNV-1a 64 位摘要核對，Windows 匯出期間只允許共用讀取。這不是全檔驗證。每次任務逐素材探測，不重用舊索引。
- 單軌連續同尺寸整數 CFR、固定裁切縮放、可轉 ASS 的靜態字幕、多軌等功率淡入淡出與增益可用。最後畫面比時間軸短至多 100 ms 時按救援規則定格補齊。音訊不足處補靜音。VFR、複合圖層、轉場、變速、動畫、非整幀 PTS 等未通過快路驗收。快照檢查僅涵蓋已知結構。
- 驗證使用 cargo fmt --check、cargo clippy --locked --release --all-targets -- -D warnings、cargo test --locked --release、python test_snapshot.py、python tests/check_worker.py WORKER.exe SCRATCH。最後一個腳本另需 psutil，會保留合成驗收資料。
- 部署時應將 Worker 與匹配的 Python 介面一起固定版本，鎖定可信 FFmpeg 路徑、核對編碼器和字型。保留原生路徑。Cargo.lock 固定版本，本機 Windows 依賴可選 MIT，unicode-ident 另含 Unicode-3.0。發佈前另備授權原文、FFmpeg 組態和對應原始碼，並完成依賴漏洞掃描。本次僅本機開發使用。
