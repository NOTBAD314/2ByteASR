<!-- 由 scripts/make_zh_hant.py 從簡體版自動轉換；請改簡體原文後重新產生。 -->
# Azure Speech（微軟官方）：MAI-Transcribe 2.5

最後核對：2026-12-04。來源見文末。標“待核實”的地方需要登入 Azure 門戶才能確認。

## 先說結論

- 直接呼叫你自己 Azure 語音資源裡的微軟 **MAI-Transcribe 2.5**（2026-12-03 釋出，公開預覽）：返回字級時間，並區分說話人；兔白把已確認的詞庫專名作為“短語列表”交給它。
- 微軟公佈的價格：$0.10 / 小時音訊。2026-12-04 Azure 價格頁的表格還沒列出 2.5（只有 MAI Transcribe-2 與 1.5，金額顯示為“$-”），以 Azure 賬單為準。
- 兔白驗證狀態：按微軟文件接入，用本機模擬服務檢查過請求和回應的整理；**還沒有用真實 Azure Key 試過**。第一次使用請先“試識別一小段…”。
- 和 OpenRouter、Vercel AI Gateway 是同一個模型，只是付款和 Key 在 Azure。三種方式在「申請與設定 API」視窗頂部的通道下拉框切換。
- “Azure OpenAI 部署式轉寫”那一項是另一種介面（whisper 部署），調不了 MAI。

## 它在兔白裡做什麼

語音識別（生成字幕）。用作主力轉寫時，兔白把本次音訊按 3 分鐘一段上傳到你的語音資源，取回文字、字級時間和說話人。每段的說話人編號各自獨立，跨段不按編號合併。

## 官方連結

| 用途 | 地址 | 需要登入 |
| --- | --- | --- |
| 註冊 Azure（免費賬戶） | <https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account> | 否 |
| Azure 門戶（建資源、找 Key 與 Endpoint） | <https://portal.azure.com/> | 是 |
| 建立 Foundry 資源（官方教程） | <https://learn.microsoft.com/en-us/azure/ai-services/multi-service-resource> | 否 |
| MAI-Transcribe 說明（區域、引數、語言） | <https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe> | 否 |
| 快速轉寫介面參考 | <https://learn.microsoft.com/en-us/rest/api/speechtotext/transcriptions/transcribe> | 否 |
| 語音服務價格 | <https://azure.microsoft.com/en-us/pricing/details/speech/> | 否 |

## 從未註冊開始

1. 註冊 Azure 賬號並開通訂閱（免費賬戶也要繫結付款方式，詳見註冊頁）。
2. 在 Azure 門戶建立一個 **Foundry 資源**（官方教程裡 API 種類是 AIServices），區域必須是支援 MAI 的：centralindia、centralus、eastus、northeurope、southeastasia、swedencentral、westeurope、westus、westus2。
3. 開啟資源，在“概覽”記下 **Endpoint**，在“資源管理 → Keys and Endpoint”複製 **KEY1**（或 KEY2）。門戶裡按鈕的確切位置以官方教程為準（待核實）。

## 兔白裡的欄位

在「申請與設定 API」選 MAI-Transcribe（或在模型工坊的 MAI-Transcribe 2.5 卡上按“配置”），視窗頂部通道選“Azure Speech（微軟官方）”。最後一步有這些欄位：

| 欄位 | 用途 | 例子 |
| --- | --- | --- |
| 資源 Endpoint | 你的語音資源地址 | `https://myspeech.cognitiveservices.azure.com/`；只填區域名（如 `eastus`）也可以 |
| API Key | 資源的 KEY1 或 KEY2 | 整串貼上 |
| 模型（進階） | 預填 `MAI-Transcribe-2.5` | 想用上一版填 `MAI-Transcribe-2` |

兔白自己在 Endpoint 後面補 `/speechtotext/transcriptions:transcribe?api-version=2025-10-15`。

## 測試：成功時會看到什麼

1. “免費檢查”只檢查格式；Azure 沒有不花錢就能確認 Key 的介面，認證一項顯示 ?。
2. “試識別一小段…”上傳約 6 秒的自帶測試音訊（或你選的 60 秒以內音訊）。看到“識別出 N 段文字”、有字/詞級時間、有說話人，就說明能用。

## 能拿到什麼

- 字級時間：請求裡寫 `enhancedMode.modelOptions.timestamps = "word"`。
- 說話人：`diarization.enabled = true`，回應裡每個句段帶 `speaker`。微軟文件寫開說話人時支援的錄音比不開時短（具體上限在文件表格下的註釋裡，2026-12-04 未能讀到）；兔白每段 3 分鐘，遠低於常見上限。
- 轉寫風格：跟隨識別設定的“轉寫風格”（預設“清爽”= `clean`，“逐字”= `verbatim`）。
- 語言：預設自動識別並處理混說；你在識別設定裡指定語言時，兔白髮送一個 `locales`（微軟說明這是很強的提示，只在確定時才設）。
- 詞庫：已確認的詞庫專名（排在前面的最多 100 個）作為 `phraseList.phrases`；MAI-Transcribe 2.5 官方上限 10,000 個詞。

## 隱私：會傳送什麼

- 音訊（16 kHz 單聲道 WAV，只有聲音）和詞庫專名 → 你的 Azure 語音資源。不傳送素材檔名或其他提示文字。
- API Key 加密儲存在本機，不寫進工程、日誌或匯出檔案。

## 常見失敗與下一步

| 現象 | 可能原因 | 下一步 |
| --- | --- | --- |
| “Azure Speech 地址應為語音資源的 Endpoint” | 地址沒填或填成了別的服務 | 貼資源概覽頁的 Endpoint |
| HTTP 401 | Key 不對，或 Key 與 Endpoint 不是同一個資源 | 回 Keys and Endpoint 重新複製 |
| HTTP 400 | 資源所在區域不支援 MAI，或引數被拒（兔白會依次去掉短語列表、語言、說話人與風格重試） | 確認區域在支援列表；仍失敗把排查報告發給作者 |
| HTTP 404 | Endpoint 填錯（例如 Azure OpenAI 的地址） | 換成語音 / Foundry 資源的 Endpoint |
| HTTP 429 | 超過配額（S0 預設每分鐘 600 次、每天 100 小時音訊） | 兔白會等待重試；長期不夠需在 Azure 申請提額 |

## 進階（一般使用者可跳過）

- 請求：`POST {Endpoint}/speechtotext/transcriptions:transcribe?api-version=2025-10-15`，頭 `Ocp-Apim-Subscription-Key: <Key>`，multipart 兩部分：`audio`（WAV）與 `definition`（JSON：`enhancedMode.enabled/model/modelOptions`、`diarization`、`phraseList`、可選 `locales`）。
- 回應讀 `phrases[]` 的 `offsetMilliseconds`、`durationMilliseconds`、`text`、`speaker` 和 `words[]`，整理成與 OpenRouter 相同的句段與字級時間。
- 程式位置：`twobyteasr/providers/mai_transcribe.py`（請求與回應整理），`twobyteasr/recognition/asr.py` 的 `call_qwen_asr_api`（傳送與重試）。

## 來源（2026-12-04 核對）

- 微軟 MAI-Transcribe 文件：<https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe>
- 快速轉寫介面參考（2025-10-15）：<https://learn.microsoft.com/en-us/rest/api/speechtotext/transcriptions/transcribe>
- 建立 Foundry 資源：<https://learn.microsoft.com/en-us/azure/ai-services/multi-service-resource>
- 微軟釋出文章（成績、價格）：<https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/mai-transcribe-2-5-1-on-multilingual-accuracy-and-speed-at-0-10-per-hour-of-audi/4578746>
- 語音服務價格：<https://azure.microsoft.com/en-us/pricing/details/speech/>
