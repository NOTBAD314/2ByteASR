# START HERE：音影片時間軸精確度實驗室交接（給 Codex）

| 項目 | 內容 |
|---|---|
| 分支 | `claude/media-timing-laboratory`（草稿 PR [NOTBAD314/2ByteASR#37](https://github.com/NOTBAD314/2ByteASR/pull/37)，未合併） |
| 基準提交 | `0abb160`（main，1.3.3） |
| 範圍 | 只新增 `research/media_timing_lab/`。沒有改動任何正式程式碼 |
| 驗收結果 | 平台本身 0 錯誤。產品 CPU 匯出 58 個場景：9 通過、30 需要判斷、19 不通過 |
| 優先閱讀 | 本檔 → [`REPORT.md`](REPORT.md) 的「產品發現」→ [`ACCEPTANCE.md`](ACCEPTANCE.md) → [`README.md`](README.md) → [`MODEL.md`](MODEL.md) |
| 已決定 | 取樣規則採用 `snap`（使用者，2026-12-26） |
| 尚未完成 | 發現 1、5、6、7 有補丁，尚未套用；發現 2、3、4 只有改法 |
| 需要 Windows／GPU 複驗 | **兩者都要。** 只在 Linux、CPU 上跑過；NVENC 與 GPU 匯出路徑完全沒測 |

## 先做這件事

在 Windows 上用產品自己的 Python、FFmpeg、mpv 重跑一次，確認發現在正式環境也成立：

```powershell
powershell -ExecutionPolicy Bypass -File research\media_timing_lab\windows\replay.ps1
```

約 10 分鐘。會自動找 `.venv-main`、`tools\ffmpeg`、`tools\mpv`，並測試真的能用的 NVENC、QSV、AMF。只看 NVENC 時加 `-Encoder h264_nvenc -Only product`。結果寫在 `work\replay.json`；沒有執行的項目會標明，不算通過。

## 待整合（依影響排序）

| 順序 | 改什麼 | 位置 | 改完重跑 |
|---|---|---|---|
| 1 | 取樣時把影格邊緣 0.5 ms 內視為邊緣，不再用 `trim=start` 丟掉入點前正在顯示的那一格 | `exports/export_filtergraph.py:372`、`:270-271` | `aligned`、`offsets` |
| 2 | CPU 直接濾鏡、點陣合成、GPU 三條路徑共用同一個取樣函式 | 同上，加 `transition_cuda` 的取樣時鐘 | `offsets`，每條路徑各一次 |
| 3 | 燒字幕前把影格時間加 0.5 ms，之後換回 | `exports/export_filtergraph.py:443`；`native_frame_windows._caption_clock` | `captions` |
| 4 | 預覽 EDL 起點對齊影格後提前 2 ms，並加上容器起點 | `timeline/studio_sequence_mapper.py:200` | `aligned`、`start` |
| 5 | TS 素材的入點加回「畫面起點減容器起點」 | `exports/export_filtergraph.py` 的 `clip_input` | `start-1_4s`、`six-sources` |
| 6 | 慢速聲音多讀 0.1 秒真實聲音，不要先補靜音 | `exports/audio_export.py:68`、`:83` | `speed` |
| 7 | 總格數先扣半毫秒再 `ceil` | `exports/export_filtergraph.py:244` | `aligned` |

第 1、3、6、7 項的補丁在 [`proposals/cpu-export-snap.patch`](proposals/cpu-export-snap.patch)，照 `snap` 寫成，套用後 58 個場景從 9 個通過變成 55 個，一千兩百刀從 1,272 格錯變成 0。只在 Linux、CPU 上驗證過；套用後請在 Windows 重跑，並補上分段平行匯出。剩下的項目見 `REPORT.md` 的「試改結果」。

第 1、2、7 項是同一件事：全產品只留一個「輸出第 n 格對應哪個來源時間」的函式。分開修很容易又不一致。

另外，一千兩百刀的匯出花了 21 分鐘，聲音的 1,200 路 `amix` 是最慢的一段，見 `REPORT.md` 發現 8。

## 要先由使用者決定

- **MKV、WebM、FLV 的參考答案**：這些格式的影格時間只到毫秒，`start-opus-mkv` 的答案因此要求畫面重複（第 0、1、1、3、4、4 格）。建議改成容許半個容器刻度，答案就會是第 0、1、2、3、4、5 格。這會更動標準資料集，所以沒有自行修改。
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

第一個指令只會加入這個資料夾。測試預期 68 個全部通過；第三個指令在修好之前預期不通過。
