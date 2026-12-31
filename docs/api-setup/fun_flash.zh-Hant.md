# Fun-ASR-Flash

最後核對：2026-12-31

## 在兔白裡做什麼

把錄音轉成文字，帶字詞時間。百鍊北京，分段直傳，無原生說話人分離，不需要 OSS。選擇主力轉寫後，兔白會按段傳送音訊。

## 從零開始

1. 註冊阿里雲賬號，已有賬號直接登入：<https://account.aliyun.com/register/qr_register.htm>
2. 開啟百鍊的 API Key 頁面（北京）：<https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key> 。第一次進入時按提示開通百鍊服務，再新建一把 Key，複製完整內容。

標價 0.792 CNY/h，實際付費以賬單為準。請先確認有權傳送這段音訊和術語。

## 每一欄

- **API Key**：百鍊北京地域的按量付費 Key。sk-sp- 開頭的 Token Plan Key 不能用。
- **識別上下文**：選填，只傳送這一欄的文字。

型號 fun-asr-flash-2026-06-15 和官方地址已預填，不用改。

## 測試會看到什麼

實際短音訊識別會產生用量。成功時顯示返回段數及時間資訊。只有格式檢查通過，不能說明 Key 有效。

## 常見失敗與下一步

- **HTTP 401，InvalidApiKey**：百鍊不認這把 Key。請確認是北京地域建立的，而且複製完整。千問AI平台和 Qwen Cloud 的 Key 不能用在這裡。
- **欠費或餘額不足**：到百鍊的賬單頁結清後再試。
- **HTTP 429**：請求太多，過幾分鐘再試。
- **上傳後中斷**：先核對控制台用量，避免重複付費。

失敗提示會帶上百鍊返回的錯誤程式碼和原因，不會顯示你的 Key。

## 來源

- 介面文件：<https://help.aliyun.com/zh/model-studio/fun-asr-flash>
- 獲取 API Key：<https://help.aliyun.com/zh/model-studio/get-api-key>
