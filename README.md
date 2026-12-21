# newsEval 靜態新聞分析報告

以本機 `news/` 資料產生公開、唯讀的繁體中文報告。LLM 先根據資料夾名稱與新聞標題辨識主題的比較兩方，再逐篇評估報導框架。可辨識到兩方的主題會產生媒體比較圖。逐篇分析會顯示陣營與子實體、證據短引文、理由與證據強度。

## 產生與預覽

請使用 Python 3.12 或更新版本。每個 `news/<主題>/<媒體>.txt` 的第一行為標題，其餘內容為正文。同一媒體有多篇時可用 `媒體__文章名稱.txt`，例如 `中央社__第二場辯論.txt`，在圖表仍按中央社彙整。新增主題時建立同名資料夾即可。`news/` 是本機資料，需要在持有資料的環境執行。依現有模組設定 `AZURE_LANG_SERVICE_ENDPOINT`、`AZURE_LANG_SERVICE_KEY`、`AZURE_TRANS_ENDPOINT`、`AZURE_TRANS_KEY` 和 `OPENAI_KEY`，可從環境變數或本機 `.env` 讀取。Translator 用戶端沿用專案原本的 Japan East 設定。

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python reportgen.py --update incremental
python -m http.server 8000 --bind 127.0.0.1 --directory dist
```

在瀏覽器開啟 [本機預覽](http://127.0.0.1:8000)。首次計算標題相似度會下載專案既有的 MiniLM 句向量模型，已有模型快取時可設定 `HF_HUB_OFFLINE=1`。

- `--update incremental` 是預設模式，重用和目前來源相符的結果。新增或修改標題會重新辨識該主題的兩方。兩方設定變動時，該主題的既有文章也會重評，以維持比較口徑。刪除來源會同步移除其公開結果。
- `--update all` 重新辨識所有主題的兩方、重新計算標題分數並重跑所有 LLM 評價。Azure 實體與觀點分析仍優先沿用可對應到現有正文的資料。舊版 LLM 紀錄不會被新版快取採用。
- 每次執行的完整 Azure／LLM 回應和診斷記錄放在 `.cache/reportgen/`。標題評估或 LLM 任何一項整批沒有成功時，建置會回傳錯誤並保留上一版。

## 本機部署與 Tunnel 來源

本機伺服器只提供 `dist/` 內的 HTML、CSS 與公開 JSON。之後若把 Cloudflare Tunnel 跑在同一台電腦，來源服務位址使用 `http://127.0.0.1:8000`。公開頁面與 JSON 顯示經原文核對的短引文。分析憑證、原始正文及完整證據留在分析環境。

Azure 的情緒針對服務辨識出的觀點。LLM 框架分數衡量本主題收錄文章的措辭、引述和論點呈現。媒體平均採每方的有效分數，並同時顯示有效篇數和總篇數。

## 即時分析的可行性與成本

第二階段可加入標題正文表單、Python API、工作佇列及進度查詢，由 Azure Container Apps 處理並分項回傳分析。需要有伺服器端憑證、輸入長度限制、限流、用量上限與過期清理。先量測現有樣本的延遲與失敗率，確定等待時間和降級方式。Azure 情感與觀點探勘以及摘要功能公告將於 2029 年 3 月 31 日退役，部署即時版時需規劃可替換的服務介面。[Microsoft 退役公告](https://learn.microsoft.com/en-us/azure/foundry/how-to/develop/sdk-overview)

| 項目 | 估算 |
| --- | --- |
| 靜態網站 | 靜態檔案儲存及請求為 US$0。[Cloudflare 計費](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/) |
| OpenAI 政治分析 | GPT-6 Luna 每篇假設為 4,000 輸入與 1,000 計費輸出 token。首批 33 篇約 US$0.03，每月 1,000 篇約 US$0.90，重試另計。[GPT-6 Luna 定價](https://developers.openai.com/api/docs/models/gpt-6-luna) |
| Azure 語言與翻譯 | 以每篇 12 筆文字記錄及 2,000 字元估算，首批約 396 筆、6.6 萬字元。每月 1,000 篇約 12,000 筆、200 萬字元，Language 超過 F0 額度，翻譯達到 F0 額度。[Azure Language 定價](https://azure.microsoft.com/en-us/pricing/details/language/) · [Azure Translator 定價](https://azure.microsoft.com/en-us/pricing/details/translator/) |
| 即時版主機與工程 | Container Apps Consumption 依運算時間、記憶體及請求計費，狀態儲存和記錄另計。原規劃粗估靜態版 3–5 個工程日，即時版另需 4–8 個工程日。[Container Apps 計費](https://learn.microsoft.com/azure/container-apps/billing) |
