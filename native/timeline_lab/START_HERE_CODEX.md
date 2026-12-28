# START HERE：時間軸驗證平台交接（給 Codex）

| 項目 | 內容 |
|---|---|
| 分支 | `claude/rust-property-testing`（草稿 PR [NOTBAD314/2ByteASR#29](https://github.com/NOTBAD314/2ByteASR/pull/29)，未合併） |
| HEAD | 固定交接提交就是加入本檔的提交：`git log -1 --format=%H -- native/timeline_lab/START_HERE_CODEX.md`。成果本體到它的前一個提交 `3a87d5178e8e71f2ea6ed110a8599f4d179d7d25` |
| 基準提交 | `4d3ca87839e1d08a73f39a6164ac48eba1b99f5c`（main，1.3.3） |
| Bundle | `2byteasr-rust-property-testing.bundle`，已交給使用者；內容等於 GitHub 上的這個分支，前提是已有基準提交 |
| 主要修正 | `patches/` 內 20 個補丁，修 24 個缺陷。**都沒有套進正式程式碼** |
| 驗收結果 | 2,165,644 次有效變更；最後一輪在 20 個補丁上跑 297,000 次，0 失敗；133 份原始失敗序列重播全部通過；專案原有 2,117 個測試檔套補丁前後結果相同 |
| 優先閱讀 | 本檔 → [`REPORT.md`](REPORT.md) 的「缺陷」與「給 Codex」→ [`patches/`](patches) → [`README.md`](README.md)（怎麼跑、怎麼接上 Rust）→ [`CONTRACT.md`](CONTRACT.md)（規則與可疑行為） |
| 尚未完成 | 沒有接上 Rust 核心與 2BYTES01；缺陷 9、21、22、25 未修 |
| 需要 Windows／GPU 複驗 | **Windows：要。** 補丁只在 Linux、無視窗環境測過。**GPU：不用**，這裡沒有渲染、播放或匯出的修改 |

這個分支只新增 `native/timeline_lab/`，沒有改動任何正式程式碼，也沒有合併過其他分支。交接後凍結，不再推送。

## 待整合

這些補丁對 `4d3ca87` 可以依編號全部套用。其他分支可能已改過同一處，請先逐個 `git apply --check`；衝突時不要硬套，照回歸測試描述的行為重做。

| 優先 | 補丁 | 原因 |
|---|---|---|
| 1 | 11、12 | 復原失敗並留下切口；刪除最後一段聲音時中途崩潰 |
| 2 | 01、02、03、17 | 歷史打不開、跳轉漏掉已採用的修改 |
| 3 | 06、07 | 會改動已鎖定的軌 |
| 4 | 09、16、19 | 譯文配錯句、重複，或清空後又被填回 |
| 5 | 04、05、08、13、14、15、18、20 | 其餘已修復的缺陷 |

## 要先由使用者決定

- **補丁 10**：晚到的翻譯與聽校結果是否不得寫入已鎖定的字幕。可以略過，其餘 19 個仍能套用。
- **缺陷 9**：手動改過的字幕拆分、合併、複製或波紋切斷後，是否保留「手動文字」保護，合併時算誰的。目前沒有補丁，4 個回歸測試刻意保持失敗。
- `CONTRACT.md` 第 7 節：19 項看起來可疑、目前照正式版處理的行為。

## 需要改寫，不要直接搬用

- `bridge/python_core.py`：只適用 1.3.3 的介面。換一棵樹測試時，要配合那棵樹的命令入口與存檔方式。
- `crates/tl-model` 的 Q／W 目標規則、逐字分組、軌道去留：照 1.3.3 的行為寫成。規則若已改，要先改模型再比較，否則會誤報。
- 補丁 20（變速片段的累積漂移）：在 Python 裡反覆捨入後的補救。新核心應直接保留精確來源時間。

## 僅供研究

- `crates/tl-store` 是**暫定**存檔格式，不是 2BYTES01；它只證明故障注入平台有效。
- `crates/tl-standin` 的回聲核心與 56 種故意放入的錯誤，只用來檢查平台本身。

## 重現

```bash
git fetch origin claude/rust-property-testing && git checkout FETCH_HEAD -- native/timeline_lab
```

```bash
git apply --index native/timeline_lab/patches/*.patch
```

```bash
python3 -m pytest native/timeline_lab/regressions -q
```

套用補丁後預期 118 個測試中 11 個失敗，全部屬於未修復的缺陷：9（4 個）、25（1 個）、21 與 22（6 個）。不套補丁時預期 70 個失敗。

重播反例、長測與續跑的指令在 `REPORT.md`「給 Codex」與 `README.md`。

| 證據 | 位置 |
|---|---|
| 50 個反例：原始與縮短後 | `evidence/counterexamples/` |
| 全部完整保存的失敗序列 133 份 | `evidence/all_failures.tar.xz` |
| 失敗過的 192 個種子 | `evidence/failed_seeds.csv` |
| 15 個長測的每批結果 | `evidence/campaigns.md`、`evidence/campaigns/` |
| 原有測試逐檔結果 | `evidence/repo_tests.csv` |

## 測試環境與已知限制

- 雲端 Linux 容器，4 核心，無 GPU，Python 3.13、PySide6 offscreen、Rust 1.100.1。沒有在 Windows 或真正的視窗上跑過。
- 原有測試在這個環境有 1,980 個失敗，兩邊相同，沒有逐一查明；196 個檔案兩邊都無法完整執行，沒有比較到。
- 超大型工程只跑了 700 次有效變更，沒有達到一萬次的目標。
- 行覆蓋率約 45%；`studio_commands.py`、`studio_project.py` 約 48%。沒有執行到的行沒有被驗證。
- GitHub CI 的 `unit` 是紅的，不是這個分支造成：`ci.yml` 沒有安裝 `psutil`、`Pillow`、`av`，`main` 也停在同一處。版本可照 `requirements-main.txt`：`psutil==7.2.2 Pillow==12.3.0 av==17.1.0`。在 Linux 補上這三個後，該步驟的 8 個檔案只剩 `test_bilingual_integrity.py::test_group_eye_never_hides_members_and_locate_exposes_actual_row` 失敗，`main` 也一樣。

這個分支的長測、編譯與測試程序都已結束；沒有占用 GPU 或視窗。
