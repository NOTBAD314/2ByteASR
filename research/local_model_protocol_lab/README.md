# 本機模型協議實驗室

用一個只在本機迴路（127.0.0.1）上的假服務，重現 LM Studio、Ollama、vLLM 類服務和 Qwen3.5 的各種不正常回應，再從產品自己的入口送請求，核對送了幾次、送到哪裡、採用了什麼。不連任何真實模型或第三方服務，字幕全是合成的。

- 發現、相容表、修正建議：[REPORT.md](REPORT.md)
- 逐例數據：[evidence/before.md](evidence/before.md)、[evidence/after.md](evidence/after.md)、[evidence/comparison.md](evidence/comparison.md)
- 最小失敗紀錄（每次 POST 與服務回了什麼）：[evidence/minimal_failures.md](evidence/minimal_failures.md)
- 每份補丁修好哪些例子：[evidence/patch_to_tests.md](evidence/patch_to_tests.md)
- 進度：[PROGRESS.md](PROGRESS.md)

## 走的入口

| 入口 | 產品函式 |
|---|---|
| 一般呼叫 | `provider_for_stage(...).structured_complete` |
| 工作台斷句 | `sentence_refine.refine_cues_with_llm`，參數和 `SentenceRefineWorker.run` 相同 |
| 校對 | `polishing.polish_subtitles` |
| 識別流程的斷句 | `grouping.group_subtitles` |

每次執行都另開一個「誘餌」服務，設定成另一個文字角色。請求只要落到那裡，就是誤換了供應商。

## 在 Windows 重播

以下都在倉庫根目錄、用主開發平常跑測試的 Python 執行。測試會把設定、快取和工程導到暫存資料夾，不會碰到真正的使用者資料。

全部反例（基線預期 44 失敗、81 通過；失敗的就是 REPORT 裡的發現。單一程序約 5 分鐘）：

```powershell
python scripts\run_isolated_tests.py research/local_model_protocol_lab/tests -q
```

逐情境結果表，約 1 分鐘：

```powershell
python research\local_model_protocol_lab\replay.py --out tmp\lab\before --jobs 6
```

改完程式後再跑一次，然後比對：

```powershell
python research\local_model_protocol_lab\replay.py --out tmp\lab\after --jobs 6
```

```powershell
python research\local_model_protocol_lab\replay.py --compare tmp\lab\before.json tmp\lab\after.json
```

只看一個失敗的完整過程：

```powershell
python research\local_model_protocol_lab\replay.py --trace one_batch_model_missing:grouping
```

手動開假服務，讓正式介面連過來（只用 Python 標準庫）。`--list` 列出所有情境：

```powershell
python research\local_model_protocol_lab\loopback_service.py --list
```

```powershell
python research\local_model_protocol_lab\loopback_service.py --scenario think_tag_empty_then_answer --port 18080
```

在 AI 設定裡新增自訂服務，位址填 `http://127.0.0.1:18080/v1`，模型填 `qwen3.5-9b`，不填金鑰。每個 POST 會即時印在視窗裡。

## 套用選修補丁

`patches/` 是給主開發參考的差異，**倉庫裡的產品檔沒有改**。先檢查再套用：

```powershell
git apply --check research/local_model_protocol_lab/patches/01-one-refusal-is-not-a-cancel.patch
```

```powershell
git apply --3way research/local_model_protocol_lab/patches/01-one-refusal-is-not-a-cancel.patch
```

02 要先套 01，08 要先套 05；其餘可以單獨套用。產品檔是 CRLF，請不要讓編輯器改掉補丁檔的換行。

## 檔案

| 檔案 | 內容 |
|---|---|
| `loopback_service.py` | 假服務，記錄每個 POST；可單獨執行 |
| `scenarios.py` | 情境目錄，一個函式一種回應 |
| `harness.py` | 從四個入口送請求並記錄結果 |
| `replay.py` | 逐情境結果表、修前修後比對、最小失敗紀錄 |
| `tests/` | 參數化回歸 |
| `patches/` | 選修補丁 |
| `evidence/` | 本輪在 Linux 跑出的結果 |
