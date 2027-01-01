# 兔白字幕 2.0 預覽代理原型

本機 Windows x64，獨立於日常。來源與對應檔皆在呼叫端持有。不要把代理路徑寫回工程、媒體池、字幕、音軌或匯出計畫。實測與限制見 [MEASUREMENTS.md](MEASUREMENTS.md)。

## 啟動

在本機檢出根執行。把經確認的套件工具置於 PATH 最前，命令不改永久設定。建置用 Rust 1.100.1，套件用 FFmpeg n9.0.2，無須 Python 即可操作 CLI。若使用已交付 EXE，跳過 cargo。

```powershell
$env:PATH = (Resolve-Path dist/2ByteASR/tools/ffmpeg/bin).Path + ';' + $env:PATH
cargo build --release --locked --manifest-path sources/studio-proxy-worker/rust-proxy/Cargo.toml
$exe = (Resolve-Path sources/studio-proxy-worker/rust-proxy/target/release/tubai-proxy.exe).Path
$cache = 'D:\TubaiPreviewOnly'
$src = 'E:\Recordings\sample.mp4'
$plan = @{op='plan';source=$src;mode='fast'} | ConvertTo-Json | & $exe | ConvertFrom-Json
$job = @{op='build';binding=$plan.binding;cache=$cache;source_us=12000000;edits_us=@(35000000);limit=2;cap_bytes=4294967296}
$job | ConvertTo-Json -Depth 8 | & $exe
@{op='preview';binding=$plan.binding;cache=$cache;row=@{source_us=12000000}} | ConvertTo-Json -Depth 8 | & $exe
@{op='export';binding=$plan.binding} | ConvertTo-Json -Depth 8 | & $exe
```

PowerShell 7 使用 UTF-8。也可傳入一個 UTF-8 無 BOM JSON 檔名。每次標準輸出一個 JSON，錯誤時非零退出，進度走 stderr。GUI 請開背景程序，先以原片進入，切勿在畫面執行緒等待 plan、build、驗證或雜湊。Rust 直接連結本 crate，Python 最小示例見 studio_adapter.py 及 verify.py。

## 呼叫協議

- plan 接受 source、mode、segment_us。off 只保留來源。auto 在未見實測瓶頸時不建。填入播放器量到的 seek_ms、decode_x、gop_ms、slow_storage、free_bytes、cap_bytes。解碼低於 1.2 倍實時或定位達 130 ms 才建，高於 1080p、長 GOP、慢盤、HEVC 或 AV1 的定位門檻為 85 ms。這是初始策略，尚待實機校準。容量低於 512 MiB 或可用空間低於 2 GiB 時採 540p GOP48。一般採 540p 或 720p GOP12。磁碟數值由主程式提供，build 另傳容量限制。
- small 為 540p GOP120 CRF26，fast 為 540p 全幀內 CRF24，quality 為 1080p GOP12 CRF17。custom 傳 profile 物件，欄位 height、gop、crf，例如高度填原高的一半或四分之一，向下取偶數，不放大。Worker 先只輸出 H.264 MOV。試驗其他編碼由 bench.py 執行。
- 返回 decision=original 時不要排工作。background 時將 binding 原樣隨 asset_id 存到工程旁獨立的 .proxy-links.json。每個工程自己保存對應，快取鍵不含工程 ID。旁檔丟失或版本不符請先回原片。媒體重連後重做 plan。正式工程格式不變。
- build 接受 binding、cache、source_us、edits_us、limit、rebuild、cap_bytes。時間為來源微秒。預設 10 秒一段，segment_us=0 為全片，適合短片。先播頭、再編輯點、再按距離擴展。初次建議 limit=1，收到 ready 後重新取當前播放計畫。已完成部分可讀，重送同一工作重用。進度含 done、total、ready 或 reused。容量不足可能 complete=false。長錄影請分段並限制每次工作量。
- preview 傳 binding、cache 與 rust-document playback 回傳的 video 單列 row。常駐版用 --serve，第一行為含 cache、binding 的 JSON，後續每行一個 row，每行回一個決策，EOF 結束。每個素材單獨一條管線。Rust Reader::select 重用最近一段。換素材、重建或移動後重開。背景讀取失敗、回覆過期或解碼錯誤時保留原片。
- 回覆 kind、video、audio、source_us、seek_us。proxy 另有 source_pts_us、until_us、end_us。seek_us 是 MOV 內實際幀時間，僅供解碼。精確命中且原計畫 revision、clip、at、素材仍相符才交畫面。到 end_us 前預取下一段，沒有匹配幀就回原片。不要以代理時鐘驅動音訊或字幕。原始音訊依主線各軌 sample_48k、速率、增益和偏移保持不變。
- export 只接受原始 binding 作來源檢查，忽略預覽路徑，缺失或替換會報錯。正式匯出仍應從工程 canonical_source 重建，不能由預覽決策推導。這個原型沒有改寫現有匯出入口。
- list 傳 cache，列出最近使用、來源、大小、幀數與驗證結果。cancel 傳相同 cache，取消當前寫入。move 追加 to，逐檔驗證複製成功才移除舊代理。trim 明示 cap_bytes，0 表示清掉可驗證的代理。只管理專用子目錄，禁止把原片放進去。原片路徑、大小、修改時間與頭中尾取樣共同辨識來源。無法檢出刻意保持以上各項不變的替換。只信任本機自行產生的旁檔和快取。
- 只有完整發佈的快取才可讀。寫者用系統檔案鎖，強制退出後重跑即可；異常殘留、損壞及外來檔案保留，不做目錄遞迴刪除。上限計入已登記媒體，不含暫存、索引、孤立檔。請預留一段建立及驗證空間。長任務可中斷重送，已完成段保留，未完成段重新編碼。

## 原理與接入位置

1. studio/studio_media_flow.py 已用 generation 管控背景匯入。media/indexed_media.py 的 IndexedMediaCache 有 FLV 連續代理、TS 整理與缺檔恢復。不要把新快取註冊成恢復來源。ffprobe 只於背景計畫讀串流時間基、起點、時長與解析度，產出後再解碼核對每幀。
2. playback/playback_plan.py 按修訂與半開區間取樣。rust-document/src/session.rs 的 playback 取得活動層和 next_seam，playback.rs 的 describe 以速率計算來源微秒。只在選好原始影片列後套一層讀取決策。重複引用同一來源可共用段，每個 clip 各取自己的時間。多層仍由既有合成器處理。
3. playback/studio_mpv.py 的精確定位和解碼預捲受 GOP、磁碟與解碼器重啟影響。mpv_decode_guard.py 已有 D3D11 失敗回退。高解析度解碼表面與多路切換可能增大顯存壓力，本輪沒有量 GPU。保留播放器設定與聲音，先在背景取幀或拖動預覽試接，持續播放切換還需實窗驗收。
4. studio/video_filmstrip.py 的 _decode_source 已把原片身份與解碼路徑分開。縮圖應沿用原始身份，只替換解碼輸入和時間。studio_timeline.py 手勢期間延遲更新圖片，保留其節流。快取放在本機 SSD 才能減少遠端隨機讀取。原音軌仍讀來源，長 GOP 分段重複預捲會增加建立成本。
5. exports/export_media.py 以容器起點和 Fraction 計算最後一個不晚於目標的幀。Worker 以 FFmpeg copyts、原始 showinfo PTS 與有理數時間基取整至第一個有效微秒，對照 MOV 的 1/1000000 實際幀表。分段多保留前 250 ms，不以幀數比例推算。時間倒退、重複、超過 250 ms 的間隔或重編碼改變相對 PTS 均拒用。極低幀率、損壞時間軸、HDR 色彩及旋轉素材尚須專項驗收。

參考 [FFmpeg 定位與時間戳](https://ffmpeg.org/ffmpeg.html)、[編碼參數](https://ffmpeg.org/ffmpeg-codecs.html)、[mpv 精確定位及 IPC](https://mpv.io/manual/stable/)。
