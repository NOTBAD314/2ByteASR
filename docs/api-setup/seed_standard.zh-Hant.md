# BytePlus Seed ASR 2.5

最後核對：2026-12-31

**目前請謹慎使用，很難註冊。** 這是海外版。沒有企業認證的帳號點「Activate」會被拒絕，提示「only available of purchase through enterprise certification」。台灣用戶 2026-12-31 實測開通不了。沒有企業帳號的話，建議先用其他模型。

## 在兔白裡做什麼

把錄音轉成文字，帶字詞時間和說話人。海外標準版，需私有 OSS。自動語種不傳送術語。選擇主力轉寫後，兔白會按段傳送音訊。不同請求中的說話人編號不能直接認定為同一人。

## 從零開始

1. 註冊或登入 BytePlus：<https://console.byteplus.com/auth/signup>
2. 在賬號裡繫結信用卡，再開啟新版語音控制台：<https://console.byteplus.com/voice/new/overview?projectName=default> 。點“Service Activation”開通語音識別。可以先看有沒有免費試用額度。
3. 開啟 API Keys 頁：<https://console.byteplus.com/voice/new/setting/apikeys?projectName=default> 。新建一把 Key，複製完整內容。
4. 準備一個私有 OSS。兔白會把每段音訊臨時放進去，讓 BytePlus 用限時地址讀取，識別完就刪除。

標價 0.12 USD/h，實際付費以賬單為準。請先確認有權傳送這段音訊和術語。

## 每一欄

- **API Key**：新版語音控制台 API Keys 頁的 Key。
- **識別上下文**：選填。只傳送這一欄的文字，需要把語言選為中文。
- **App ID（僅舊版控制台）**：在“更多設定”裡，用新版 Key 時留空。舊版控制台（<https://console.byteplus.com/voice/app>）沒有 API Key，只有 App ID 和 Access Token。這時把 App ID 填在這裡，把 Access Token 填到 API Key 欄。官方說明舊版會逐步停用，建議改用新版。

型號 volc.seedasr.auc 和官方地址已預填，不用改。

下面幾種都不能用：ModelArk（大模型平台）的 Key、BytePlus 賬號的 AccessKey、火山引擎中國站的 Key。

## 測試會看到什麼

免費檢查會問 BytePlus 認不認這把 Key，不上傳音訊。沒有被拒絕時會標成通過，但是否開通了識別、能否計費，要以實際短音訊識別為準。

實際短音訊識別會產生用量。成功時顯示返回段數及時間資訊。

## 常見失敗與下一步

- **HTTP 401，45000010，Invalid X-Api-Key**：BytePlus 不認這把 Key。請到新版控制台的 API Keys 頁重新複製。如果填的是舊版控制台的 Access Token，請補上 App ID，或改用新版的 Key。
- **resource not granted**：Key 有效，但賬號沒有開通 Seed ASR。請到控制台點“Service Activation”。
- **only available of purchase through enterprise certification**：帳號沒有通過企業認證，或所在地區不開放。換 Key 沒有用，請改用其他模型。
- **45000006**：BytePlus 讀不到 OSS 裡的臨時音訊。請檢查 OSS 的地域和網路限制。
- **HTTP 429 或 45000131**：任務太多，過幾分鐘再試。
- **上傳後中斷**：先核對控制台用量。兔白會繼續查詢已提交的任務，不會重複提交。

失敗提示會帶上 BytePlus 返回的狀態碼和原因，不會顯示你的 Key。其他狀態碼可以查[官方錯誤碼](https://docs.byteplus.com/en/docs/byteplusvoice/asr-error-code-reference)。

## 來源

- 提交任務：<https://docs.byteplus.com/en/docs/byteplusvoice/asraudiofilesubmittask>
- 控制台操作：<https://docs.byteplus.com/en/docs/byteplusvoice/Speech_Console_Guide>
- 舊版控制台的認證方式：<https://docs.byteplus.com/en/docs/byteplusvoice/legacyconsoleauth>
