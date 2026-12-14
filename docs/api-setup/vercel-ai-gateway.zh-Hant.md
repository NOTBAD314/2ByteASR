<!-- 由 scripts/make_zh_hant.py 從簡體版自動轉換；請改簡體原文後重新產生。 -->
# Vercel AI Gateway：MAI-Transcribe 2.5

最後核對：2026-12-04。來源見文末。標“待核實”的地方需要登入 Vercel 才能確認。

## 先說結論

- 經 Vercel AI Gateway 呼叫微軟 **MAI-Transcribe 2.5**（2026-12-03 釋出）：返回字級時間並區分說話人，詞庫專名作為短語列表一起傳送。
- 費用：按微軟原價（$0.10 / 小時音訊）扣 AI Gateway 額度，Vercel 不另收平台費。每個 Vercel 團隊有免費額度；官方說明使用免費額度也要先繫結付款方式，免費額度用完要先充值（買額度）才能繼續，買過額度後不再有每月免費額度。
- 兔白驗證狀態：按 Vercel 文件和 AI SDK 的請求格式接入，用本機模擬服務檢查過；**還沒有用真實 Key 試過**。第一次使用請先“試識別一小段…”。
- 和 OpenRouter、Azure Speech 是同一個模型，在「申請與設定 API」視窗頂部的通道下拉框切換。

## 它在兔白裡做什麼

語音識別（生成字幕）。用作主力轉寫時，兔白把本次音訊按 3 分鐘一段上傳到 Vercel，Vercel 再轉給微軟 Azure，取回文字、字級時間和說話人。

## 官方連結

| 用途 | 地址 | 需要登入 |
| --- | --- | --- |
| 註冊 / 登入 | <https://vercel.com/signup> | 否 |
| AI Gateway API Keys 頁面 | <https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai-gateway%2Fapi-keys&title=AI+Gateway+API+Keys> | 是 |
| 建立 API Key（官方說明） | <https://vercel.com/docs/ai-gateway/authentication-and-byok/api-keys> | 否 |
| 額度與價格 | <https://vercel.com/docs/ai-gateway/pricing> | 否 |
| MAI-Transcribe 2.5 模型頁 | <https://vercel.com/ai-gateway/models/microsoft/mai-transcribe-2.5> | 否 |
| 語音轉文字說明 | <https://vercel.com/docs/ai-gateway/modalities/speech-to-text> | 否 |

## 從未註冊開始

1. 註冊 Vercel 賬號並登入。
2. 開啟 AI Gateway 的 API Keys 頁面，點 **Create key**（官方另一頁寫的是“Create API Key”），複製生成的 Key。完整 Key 是否只顯示一次，官方未寫（待核實），建議馬上覆制。
3. 要用免費額度，按官方說明先給團隊繫結付款方式。

## 兔白裡的欄位

在模型工坊的 MAI-Transcribe 2.5 卡上按“配置”，視窗頂部通道選“Vercel AI Gateway”。

| 欄位 | 用途 | 例子 |
| --- | --- | --- |
| API Key | AI Gateway 的 Key | 整串貼上 |
| 模型 ID（進階） | 預填 `microsoft/mai-transcribe-2.5` | 想用上一版填 `microsoft/mai-transcribe-2` |

請求地址兔白內建為 `https://ai-gateway.vercel.sh/v4/ai/transcription-model`，不用填。

## 測試：成功時會看到什麼

1. “免費檢查”只檢查格式；Vercel 沒有不花錢就能確認 Key 的轉寫介面，認證一項顯示 ?。
2. “試識別一小段…”：看到“識別出 N 段文字”、有字/詞級時間、有說話人，就說明能用。

## 能拿到什麼

- 字級時間與說話人：兔白請求 `providerOptions.azure.timestamps = "word"`、`diarization.enabled = true`。Vercel 統一格式裡的 `segments` 不帶說話人，說話人從回應的 `providerMetadata.azure.phrases` 讀取；沒有這一項時只有時間、沒有說話人。
- 轉寫風格跟隨識別設定；指定語言時傳送一個 `locales`；詞庫專名作為 `phraseList.phrases`（最多 100 個）。
- Vercel 說明微軟模型遇到不支援的選項會回 HTTP 400；兔白會依次去掉短語列表、語言、說話人與風格後重試。

## 隱私：會傳送什麼

- 音訊（16 kHz 單聲道 WAV）和詞庫專名 → Vercel（ai-gateway.vercel.sh）→ 微軟 Azure。不傳送素材檔名或其他提示文字。
- API Key 加密儲存在本機，不寫進工程、日誌或匯出檔案。

## 常見失敗與下一步

| 現象 | 可能原因 | 下一步 |
| --- | --- | --- |
| HTTP 401 / 403 | Key 無效或被停用 | 回 API Keys 頁面重新建立並複製 |
| HTTP 402 或額度提示 | 額度用完，或免費額度要求先繫結付款方式 | 到 Vercel 賬單頁處理 |
| HTTP 400 | 選項被拒（兔白已自動退回仍失敗） | 把排查報告發給作者 |
| HTTP 413 | 單次請求太大（Vercel 未公佈上限，未實測） | 把排查報告發給作者；可先改用 OpenRouter 或 Azure Speech |

## 進階（一般使用者可跳過）

- 請求：`POST https://ai-gateway.vercel.sh/v4/ai/transcription-model`，頭 `Authorization: Bearer <Key>`、`ai-gateway-protocol-version: 0.0.1`、`ai-transcription-model-specification-version: 4`、`ai-model-id: microsoft/mai-transcribe-2.5`；JSON 正文 `audio`（WAV 的 base64）、`mediaType: "audio/wav"`、`providerOptions.azure`。這是 Vercel 自己的轉寫介面，不是 OpenAI 相容的 `/v1/audio/transcriptions`。
- 程式位置：`twobyteasr/providers/mai_transcribe.py`，`twobyteasr/recognition/asr.py` 的 `call_qwen_asr_api`。

## 來源（2026-12-04 核對）

- Vercel 更新日誌：<https://vercel.com/changelog/mai-transcribe-2-5-now-available-on-ai-gateway>
- 語音轉文字說明（REST 介面與頭）：<https://vercel.com/docs/ai-gateway/modalities/speech-to-text>
- AI SDK 閘道器轉寫模型原始碼（請求體格式）：<https://github.com/vercel/ai/blob/main/packages/gateway/src/gateway-transcription-model.ts>
- API Key：<https://vercel.com/docs/ai-gateway/authentication-and-byok/api-keys>
- 額度與價格：<https://vercel.com/docs/ai-gateway/pricing>
