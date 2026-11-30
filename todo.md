1. 標題聳動/扭曲程度評價
  - 比較標題sentiment與內文sentiment得出聳動程度
  - 生成摘要與原標題cosine simularity比較是否文不對題
  - 這個不用llm 尊重

2. 政治偏頗
  - NER+Opnion Mining對各實體assessment評價，集中eval orginization (A set 做azure純血NER)
  - (B set 用 schema直接打)

3. 比較中立改寫與原標題(DEPRECATED)
  - 展示步驟1中生成的摘要與原標題，extrative內文與abstructive摘要比較
  - 中翻英翻中太醜了棄用

4. 摘要朗讀服務
  - Line bot (需要保護主機 會怕)
  - Discord bot (好寫多了Line就是一坨大便)
  - On website (可以做成靜態資源 應該不至於搓API吧 希望 大概 不要)

5. 做成agentic工具(pending)
  - 感覺跟azure foundry配額戰鬥的心力不如我花0.01usd per analyze用我自己的luna ==