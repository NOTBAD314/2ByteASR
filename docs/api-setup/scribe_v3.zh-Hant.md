# ElevenLabs Scribe v3

最後核對：2026-12-31

## 在兔白裡做什麼

把錄音轉成文字，帶字詞時間和說話人。音訊事件（笑聲、音樂等）單獨儲存，不混進字幕。選擇主力轉寫後，兔白會按段傳送音訊，不需要 OSS。不同請求中的說話人編號不能直接認定為同一人。

## 從零開始

1. 註冊或登入 ElevenLabs：<https://elevenlabs.io/app/sign-up>
2. 開啟 API Keys 頁：<https://elevenlabs.io/app/developers/api-keys> 。新建一把 Key。如果限制了許可權，請開啟 Speech to Text。複製完整內容。

標價 0.20 USD/h，術語加收 20%，實際付費以賬單為準。請先確認有權傳送這段音訊和術語。

## 每一欄

- **API Key**：ElevenLabs 的 API Key。
- **輔助語言**：選填。需要先指定主語言，再用逗號分隔其他語種程式碼。
- **數字格式**：選填。讓服務商用阿拉伯數字或拼寫數字。

型號 scribe_v3 和官方地址已預填，不用改。

## 測試會看到什麼

實際短音訊識別會產生用量。成功時顯示返回段數及時間資訊。只有格式檢查通過，不能說明 Key 有效。

## 常見失敗與下一步

- **HTTP 401，invalid_api_key**：ElevenLabs 不認這把 Key，請重新複製或新建。
- **HTTP 401，missing_permissions**：Key 沒有 Speech to Text 許可權，請在 API Keys 頁開啟。
- **HTTP 401，quota_exceeded**：額度不夠，請補充後重試。
- **HTTP 429**：請求太多，過幾分鐘再試。
- **上傳後中斷**：先核對控制台用量，避免重複付費。

失敗提示會帶上 ElevenLabs 返回的狀態和原因，不會顯示你的 Key。

## 來源

- 介面文件：<https://elevenlabs.io/docs/api-reference/speech-to-text/convert>
