# 音影片時間軸精確度實驗室

獨立於正式播放器與渲染引擎的時間參考平台。它自己產生素材、自己算出每一格與每一個聲音取樣的正確答案，再拿任何匯出檔來比。

- 接手請先看 [START_HERE_CODEX.md](START_HERE_CODEX.md)
- 這一輪的發現在 [REPORT.md](REPORT.md)，驗收門檻在 [ACCEPTANCE.md](ACCEPTANCE.md)，時間定義在 [MODEL.md](MODEL.md)

## 需要什麼

Python 3.10 以上、numpy、FFmpeg 與 FFprobe。預覽檢查另外需要 mpv；測試需要 pytest。不需要 NVENC。

請使用和產品隨附相同主版本的 FFmpeg（目前是 9.x）。用環境變數指定：

```bash
export MTLAB_FFMPEG=/path/to/ffmpeg MTLAB_FFPROBE=/path/to/ffprobe MTLAB_MPV=/path/to/mpv
```

以下指令都在 `research/media_timing_lab` 裡執行。

## 判定一個匯出檔

用標準場景：

```bash
python -m mtlab analyse 匯出.mp4 --scene aligned-30
```

用兔白字幕的專案檔（素材是本平台產生的，就能查到每一格、聲音與字幕；一般影片只比畫面）：

```bash
python -m mtlab analyse 匯出.mp4 --project 專案.2byteproj --fps 60000/1001
```

結束代碼：0 通過、1 不通過、2 需要判斷。加上 `--rule start` 或 `--rule trim` 可以改用另一種規則，`--subtitles 檔案.ass` 可一併檢查字幕檔，`--out 結果.json` 存下完整結果。

查某一格為什麼是那個畫面：

```bash
python -m mtlab explain --scene aligned-30 --frame 6
```

## 所有指令

| 指令 | 做什麼 | 本輪時間 |
|---|---|---|
| `doctor` | 工具版本、哪些編碼器真的能用 | 數秒 |
| `scenes` | 列出標準場景 | 立即 |
| `analyse`、`explain` | 見上 | 數秒 |
| `sweep` | 只計算不編碼：兩套實作互相核對、切點、換算、漂移 | 1 分 |
| `selfcheck` | 故意弄壞檔案，確認抓得到也不誤報 | 25 秒 |
| `matrix` | 實際編解碼組合 | 1 分 |
| `cuts` | 四種剪法實際匯出標準場景 | 3 分；加 `--quick` 略過一千兩百刀，1.5 分 |
| `preview` | 用真正的 mpv 播放與跳轉 EDL | 1 分 |
| `product` | 用真正的產品匯出並播放它的 EDL | 1 分 |
| `dataset verify` | 重建素材，核對存檔的答案 | 30 秒 |
| `repro` | 最小重現案例 | 20 秒 |
| `replay` | 以上全部，加上真的能用的硬體編碼器 | 約 10 分 |

素材只有 320×180、數秒長，用完即刪；全部放在 `work/`，不進版本控制。

## 目錄

| 位置 | 內容 |
|---|---|
| `mtlab/timebase` `domains` `video` `audio` `timeline` | 時間參考模型 |
| `mtlab/oracle` | 另寫的一套，只用來核對模型 |
| `mtlab/identity` `sound` `synth` `scenes` | 影格身分、聲音標記、素材產生器、59 個標準場景 |
| `mtlab/probe` `analyze` `footage` `findings` | 讀檔、判定、一般影片比對、錯誤名稱與原因 |
| `mtlab/engines` `cuts` `matrix` `mpv` `preview` `repros` `sweep` `faults` `selfcheck` | 各項實驗 |
| `mtlab/product` `bridge/product_worker.py` | 產品比對。只有 `product_worker.py` 會載入產品 |
| `dataset/` | 標準測試資料集：素材配方與正確答案（素材本身由配方重建） |
| `evidence/` | 本輪結果 |
| `proposals/` | 最早的試改補丁，只留作紀錄；產品後來的改法在 `twobyteasr/exports/cut_frames.py` |
| `windows/replay.ps1` | Windows／NVENC／mpv 重播入口 |
| `tests/` | 平台自己的測試 |

## 平台自己的測試

```bash
python -m pytest -q tests
```

## 影格與聲音怎麼辨認

每一格畫面有來源編號與格號，寫成大方塊並附檢查碼，另有給人看的數字、色塊與移動標記。縮放、有損編碼和燒錄字幕之後仍讀得出來；讀不出來時會說讀不出來，不會猜。聲音是每個來源、每條音軌各自不同的限頻雜訊，沒有旋律；用相關運算可以找出它來自哪個來源的第幾個取樣。
