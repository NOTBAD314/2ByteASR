# START HERE：音影片時間軸精確度實驗室交接（給 Codex）

| 項目 | 內容 |
|---|---|
| 分支 | `claude/media-timing-laboratory`（[NOTBAD314/2ByteASR#37](https://github.com/NOTBAD314/2ByteASR/pull/37)，2026-12-27 已合併） |
| 基準提交 | `0abb160`（main，1.3.3） |
| 範圍 | #37 只新增 `research/media_timing_lab/`，沒有改動正式程式碼。之後 CPU 匯出照 `snap` 改寫，見「CPU 匯出已改」 |
| 驗收結果 | 平台本身 0 錯誤。產品 CPU 匯出 58 個場景：9 通過、30 需要判斷、19 不通過 |
| 優先閱讀 | 本檔 → [`REPORT.md`](REPORT.md) 的「產品發現」→ [`ACCEPTANCE.md`](ACCEPTANCE.md) → [`README.md`](README.md) → [`MODEL.md`](MODEL.md) |
| 已決定 | 取樣規則採用 `snap`（使用者，2026-12-26） |
| 尚未完成 | 發現 1、5、6、7 的 CPU 部分已改進產品；GPU 路徑沒有改。發現 2、3、4 只有改法 |
| 需要 Windows／GPU 複驗 | **兩者都要。** 只在 Linux、CPU 上跑過；NVENC 與 GPU 匯出路徑完全沒測 |

## 先做這件事

在 Windows 上用產品自己的 Python、FFmpeg、mpv 重跑一次，確認發現在正式環境也成立：

```powershell
powershell -ExecutionPolicy Bypass -File research\media_timing_lab\windows\replay.ps1
```

約 10 分鐘。會自動找 `.venv-main`、`tools\ffmpeg`、`tools\mpv`，並測試真的能用的 NVENC、QSV、AMF。只看 NVENC 時加 `-Encoder h264_nvenc -Only product`。結果寫在 `work\replay.json`；沒有執行的項目會標明，不算通過。

## CPU 匯出已改（2026-12-27）

規則集中在 `twobyteasr/exports/cut_frames.py`，CPU 的每一條匯出路線都用它。同樣 58 個場景，從 9 個通過變成 56 個；數字與沒改到的地方見 `REPORT.md` 的「套用到產品」。測試在 `tests/test_cut_frames_20261227.py`。

只在 Linux、CPU 上驗證過。請在 Windows 上跑：

1. 新測試，用產品隨附的 FFmpeg：

   ```powershell
   .venv-main\Scripts\python.exe -m pytest -q tests\test_cut_frames_20261227.py
   ```

2. 產品的 58 個場景，CPU 編碼。預期 56 個通過，只有 `six-sources` 與 `start-1_4s` 不通過：

   ```powershell
   powershell -ExecutionPolicy Bypass -File research\media_timing_lab\windows\replay.ps1 -Only product -Encoder libx264
   ```

3. 同樣場景，NVENC。**有 NVIDIA 顯示卡時，許多剪接匯出會先走 GPU 路徑，那裡沒有改，預期仍會不通過**。要確認的是結果沒有比改之前差：

   ```powershell
   powershell -ExecutionPolicy Bypass -File research\media_timing_lab\windows\replay.ps1 -Only product -Encoder h264_nvenc
   ```

4. 一部有剪接、特效、隱私遮蔽和字幕的長片，分段平行匯出與單段匯出各一次，逐格比對。Linux 上只用半秒的小片驗證過兩段。

## 待整合（依影響排序）

| 順序 | 改什麼 | 位置 | 改完重跑 |
|---|---|---|---|
| 1（已改） | 取樣時把影格邊緣 0.5 ms 內視為邊緣，不再用 `trim=start` 丟掉入點前正在顯示的那一格 | `exports/cut_frames.py` | `aligned`、`offsets` |
| 2（CPU 已改，GPU 未改） | CPU 直接濾鏡、點陣合成、GPU 三條路徑共用同一個取樣函式 | GPU：`native_frame_windows`、`roughcut_windows`、`transition_cuda`、`static_caption_cuda` 改用 `cut_frames` | `offsets`，每條路徑各一次 |
| 3（已改） | 燒字幕前把影格時間加 0.5 ms，之後換回。沒有剪接、直接燒字幕的匯出還沒改 | `exports/export_filtergraph.py`、`static_caption_export.py`、`studio_render.py` | `captions` |
| 4 | 預覽 EDL 起點對齊影格後提前 2 ms，並加上容器起點 | `timeline/studio_sequence_mapper.py:200` | `aligned`、`start` |
| 5 | TS 素材的入點加回「畫面起點減容器起點」 | `exports/export_filtergraph.py` 的 `clip_input` | `start-1_4s`、`six-sources` |
| 6（已改） | 慢速聲音多讀 0.1 秒真實聲音，不要先補靜音 | `exports/audio_export.py` | `speed` |
| 7（已改） | 總格數先扣半毫秒再 `ceil` | `cut_frames.frame_count` | `aligned` |

[`proposals/cpu-export-snap.patch`](proposals/cpu-export-snap.patch) 是最早的試改，只留作紀錄，**不要再套用**：它只改直接濾鏡這一條路線，會讓調色與隱私遮蔽在剪接點漏掉一格，原因見 `REPORT.md` 的「套用到產品」。

第 1、2、7 項是同一件事：全產品只留一個「輸出第 n 格對應哪個來源時間」的函式。分開修很容易又不一致。

另外，一千兩百刀的匯出花了 21 分鐘，聲音的 1,200 路 `amix` 是最慢的一段，見 `REPORT.md` 發現 8。

## 要先由使用者決定

- **預覽能否接受切在影格中段時約 5% 的格數不同**。mpv EDL 無法完全表達這種切點；要做到零差異，需要自己取格播放。

## 不要直接搬進產品

- `mtlab/` 的模型用有理數逐格計算，是用來核對的，不是為速度寫的。
- `mtlab/oracle.py` 是刻意另寫的一套。不要和模型共用程式碼，否則兩邊會一起錯。

## 維護規則

- 不要為了讓產品通過而修改 `dataset/`、容許值或規則。要改規則，先改 `MODEL.md` 與 `ACCEPTANCE.md`，再重跑全部。
- `mtlab/` 不可以匯入 `twobyteasr`；`tests/test_independence.py` 會擋。
- 產品的專案格式或匯出入口改變時，只改 `bridge/product_worker.py`。改完先看各場景的 `project_reads_back`，再看匯出結果；橋接填錯資料會變成假的產品缺陷。

## 重現

```bash
git fetch origin claude/media-timing-laboratory && git checkout FETCH_HEAD -- research/media_timing_lab
```

```bash
cd research/media_timing_lab && python -m pytest -q tests
```

```bash
python -m mtlab product --python 產品的Python --only aligned
```

第一個指令只會加入這個資料夾。測試預期 88 個全部通過；第三個指令在修好之前預期不通過。
