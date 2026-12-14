# newsEval 專案功能與模組整理

本文只整理現行程式流程會產生在靜態報告網站，或會由 Discord 機器人提供的功能。

## 系統概觀

- **靜態報告網站**：讀取本機 `news/<主題>/<媒體>.txt` 新聞，執行標題、實體／觀點及政治框架分析，輸出 `dist/index.html`、`dist/style.css` 和 `dist/report.json`。網頁本身是 HTML/CSS 靜態檔，不在瀏覽器執行分析或呼叫 API。
- **Discord 機器人**：接收以句點開頭的文字指令，透過非同步的 Azure 用戶端呼叫翻譯、摘要或語音服務，再把文字或 MP3 回覆到原頻道。

## 靜態報告網站

### 網頁呈現的功能

1. **標題聳動性**：每篇文章呈現整體分數、情緒落差、關聯性風險與文字相似度，並以低／中／高風險標示。
2. **Azure 實體與觀點**：逐篇列出辨識出的實體、實體類別，以及與實體相關的正向／中性／負向／混合觀點；無法唯一歸屬到實體的觀點另外顯示。
3. **LLM 政治分析**：逐篇呈現陣營與子實體的框架分數、短引文、理由、方向及證據強度，並與 Azure 結果並列。
4. **媒體框架圖**：自動辨識到兩方的主題會彙整各媒體對兩方的有效框架分數平均，並顯示有效篇數和該媒體文章總數。沒有有效分數時會明確標示。
5. **主題及逐篇瀏覽**：頁首顯示主題數、文章數和產出時間；主題以頁內導覽切換，逐篇分析可展開檢視，頁尾可下載公開 JSON。

### 分析與產生方式

| 功能 | 實作方式 | 主要檔案 |
| --- | --- | --- |
| 資料讀取、排程與報告建置 | 讀取每個文字檔的第一行作標題，其餘作正文；依主題／媒體分組，為標題、Azure、LLM 分別建立執行緒池並行分析。遇到可重試的暫時錯誤時重試一次，各分析階段設有時間上限。 | `reportgen.py`、`news/<主題>/<媒體>.txt` |
| 標題聳動性 | 中文標題和正文先經 Azure Translator 翻為英文，再由 Azure 情緒分析比較標題與正文的情緒分布；另將正文摘要為三句，以 `sentence-transformers/all-MiniLM-L6-v2` 向量及 cosine similarity 比較標題和摘要。關聯性風險由相似度換算，整體分數是情緒落差與關聯性風險的平均。 | `title_eval.py`、`az_cnt.py` |
| 實體與觀點 | Azure Text Analytics 同時執行實體辨識和含 opinion mining 的情緒分析；依來源文字區間重疊，把觀點配對到實體。報告產生器依自動辨識的兩方名稱與別名歸組，別名須唯一符合才會歸入該方。 | `azopm_test.py`、`reportgen.py`、`az_cnt.py` |
| LLM 主題辨識與逐篇評估 | 先將主題名與標題送到 OpenAI Responses API，以 JSON Schema 辨識兩方及別名。逐篇評估沿用同一主題的比較對象，也可列其他政治對象。分數範圍為 −2 至 +2，程式核對引文原樣出現在所標示的來源，並檢查分數與證據方向、強度是否一致。 | `political_opm.py`、`reportgen.py` |
| HTML、導覽與樣式 | `reportsite.py` 將報告資料轉成繁體中文 HTML，並對輸出文字做 HTML escaping。導覽以頁內錨點配合 CSS `:target` 切換主題；逐篇分析使用原生 `<details>` 展開。頁面不需要 JavaScript。樣式包含窄螢幕版面。 | `reportsite.py`、`site_assets/style.css` |
| 公開資料輸出 | 建置時產生 HTML、CSS 和 JSON，公開經驗證的短引文和評分理由。原始 Azure／LLM 結果、完整引文及診斷記錄另存於 `.cache/reportgen/`。 | `reportgen.py`、`dist/index.html`、`dist/style.css`、`dist/report.json` |

### 建置與預覽

- 新聞資料以 `news/<主題>/<媒體>.txt` 存放，第一行為標題，後續為正文。同一媒體多篇可用 `媒體__文章名.txt`。
- 建置可用 `python reportgen.py --update incremental` 增量更新，或以 `--update all` 全量更新。
- 預覽：`python -m http.server 8000 --bind 127.0.0.1 --directory dist`
- 網站分析使用環境變數：`AZURE_LANG_SERVICE_ENDPOINT`、`AZURE_LANG_SERVICE_KEY`、`AZURE_TRANS_ENDPOINT`、`AZURE_TRANS_KEY`、`OPENAI_KEY`。

## Discord 機器人

### 使用者指令

| 指令 | 回覆功能 | 實作流程 |
| --- | --- | --- |
| `.help` | 顯示指令說明。 | Discord 訊息事件檢查句點前綴；機器人上線後也會把狀態設為 `.help`。 |
| `.toen 文字` | 翻譯成英文。 | 呼叫 Azure Translator `translate_to_en`，把譯文回傳頻道。 |
| `.toch 文字` | 翻譯成繁體中文。 | 呼叫 Azure Translator，目標語言為 `zh-Hant`。 |
| `.summary 文字` | 產生繁體中文摘要。 | 先翻為英文，再用 Azure abstractive summarization 產生五句摘要，最後翻回繁體中文；摘要遇到 `InvalidDocument` 時改用抽取式摘要，兩種結果的句子都會組合後翻譯。 |
| `.tts 文字` | 產生並回傳 MP3 語音。 | 依文字是否含中文字選擇 Azure 語音；中文使用 `zh-TW-HsiaoChenNeural`，英文使用 `en-US-JaneNeural`。合成在工作緒執行，輸出至 `vocal_output/output.mp3` 後作為 Discord 附件傳送；失敗時回覆 `Fail:` 加失敗原因。 |

機器人使用 `discord.py` 的訊息事件處理前綴指令，會忽略自己及其他機器人發出的訊息。所有 Azure 呼叫都走 `az_cnt_aio.py` 的非同步用戶端：翻譯與摘要每次呼叫建立用戶端並設有連線、讀取逾時，長篇分析最多等候 30 秒；語音合成放到工作緒執行，不會阻塞事件迴圈。摘要服務遇到 `InvalidDocument` 錯誤時有抽取式摘要備援。

### 啟動與設定

- `bot.bat` 以 `.venv\Scripts\python.exe discord_bot.py` 啟動機器人。
- `.env` 或環境變數需提供 `DISCORD_TOKEN`、`AZURE_LANG_SERVICE_ENDPOINT`、`AZURE_LANG_SERVICE_KEY`、`AZURE_TRANS_ENDPOINT`、`AZURE_TRANS_KEY`、`AZURE_VOCAL_KEY`、`AZURE_VOCAL_ENDPOINT`。憑證值不應放入公開文件或網站產物。
- 相關檔案：`discord_bot.py`（Discord 事件與指令）、`az_cnt_aio.py`（非同步 Azure 翻譯、摘要與語音服務）、`bot.bat`（啟動器）。

## 主要檔案索引

| 檔案 | 在成品中的角色 |
| --- | --- |
| `reportgen.py` | 網站分析流程、公開資料整理與靜態檔案輸出。 |
| `reportsite.py` | 將報告資料渲染成網頁。 |
| `site_assets/style.css` | 網頁視覺樣式、主題切換和響應式排版。 |
| `title_eval.py` | 標題情緒落差、摘要語意相似度及風險分數。 |
| `azopm_test.py` | 網站使用的 Azure 實體與觀點分析。 |
| `political_opm.py` | 主題兩方辨識，以及逐篇的陣營、子實體與框架證據評估。 |
| `az_cnt.py` | 網站流程使用的 Azure 情緒分析、翻譯與摘要服務（快取用戶端）。 |
| `az_cnt_aio.py` | 非同步版本的 Azure 翻譯、摘要與語音服務，供 Discord 機器人使用。 |
| `discord_bot.py`、`bot.bat` | Discord 指令處理和啟動方式。 |
| `dist/index.html`、`dist/style.css`、`dist/report.json` | 建置後供靜態伺服器提供的網頁、樣式及公開分析資料。 |
