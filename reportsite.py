"""Render the public report as a standalone, script-free HTML page."""

from datetime import datetime, timedelta, timezone
from html import escape


STATUS = {
    "missing_body": "缺少正文",
    "missing_title": "缺少標題",
    "non_political": "非政治新聞",
    "not_mentioned": "未提及",
    "insufficient_evidence": "框架證據不足",
}
RISK = {"低風險": "low", "中風險": "mid", "高風險": "high"}
SENTIMENT = {"positive": "正向", "neutral": "中性", "negative": "負向", "mixed": "混合"}
CATEGORY = {
    "Organization": "組織", "Product": "產品", "Location": "地點", "Person": "人物",
    "Event": "事件", "policy": "政策", "political_position": "政治觀點", "political_figure": "政治人物",
}
FRAME = {-2: "明顯不利", -1: "略不利", 0: "整體平衡", 1: "略有利", 2: "明顯有利"}


def _status(result, unavailable):
    return f'<p class="status">{escape(STATUS.get(result["status"], unavailable))}</p>'


def _article_title(article):
    return escape(article["headline"] or "缺少標題")


def _metrics(result):
    if result["status"] != "ok":
        return _status(result, "標題評估暫不可用")
    metrics = result["metrics"]
    rows = []
    for key, label in (
        ("overall", "整體聳動性"), ("emotionality", "情緒落差"), ("relevance", "關聯性風險"),
    ):
        metric = metrics[key]
        score = float(metric["score"])
        risk = metric["risk"]
        similarity = f'<small>文字相似度 {float(metric["similarity"]):.4f}</small>' if key == "relevance" else ""
        rows.append(
            f'<div class="metric"><dt>{label}</dt><dd><strong>{score:.2f}</strong>'
            f'<span class="tag {RISK.get(risk, "")}">{escape(risk)}</span>'
            f'<meter min="0" max="100" value="{score:.2f}" aria-label="{label}"></meter>{similarity}</dd></div>'
        )
    return '<dl class="metrics">' + "".join(rows) + "</dl>"


def _sentiments(values):
    labels = [f"{label} {values.count(value)}" for value, label in SENTIMENT.items() if value in values]
    return " · ".join(labels) or "無關聯觀點"


def _azure_group(group):
    entities = [
        f'<li><strong>{escape(entity["name"])}</strong> '
        f'<span class="tag">{escape(CATEGORY.get(entity["category"], entity["category"]))}</span>'
        f'<small>{_sentiments(entity["sentiments"])}</small></li>'
        for entity in group["entities"]
    ]
    result = '<ul class="entities">' + "".join(entities) + "</ul>" if entities else ""
    if group["unassigned_sentiments"]:
        result += f'<p class="muted">未連結至實體的觀點 · {_sentiments(group["unassigned_sentiments"])}</p>'
    return result or '<p class="muted">未辨識到實體</p>'


def _azure(result, sides):
    if result["status"] not in {"ok", "empty"}:
        return _status(result, "Azure 結果不可用")
    blocks = ['<p class="status">Azure 未辨識到實體</p>'] if result["status"] == "empty" else []
    if sides:
        blocks.extend(
            f'<div class="side"><h5>{escape(side["name"])}</h5>{_azure_group(result["sides"][side["id"]])}</div>'
            for side in sides
        )
        blocks.append('<div class="side"><h5>其他實體</h5>' + _azure_group(result["other"]) + "</div>")
    elif result["status"] == "ok" or result["other"]["unassigned_sentiments"]:
        blocks.append(_azure_group(result["other"]))
    return "".join(blocks)


def _assessment_list(assessments):
    return "".join(f'<p>{escape(item["summary"])}</p>' for item in assessments)


def _llm(result, sides):
    if result["status"] != "ok":
        return _status(result, "LLM 結果不可用")
    if sides:
        blocks = []
        for side in sides:
            value = result["sides"][side["id"]]
            score = value["score"]
            label = STATUS[value["status"]] if score is None else f"{score:+d} · {FRAME[score]}"
            if score == 0:
                label = f"0 · {FRAME[0]}"
            summary = f'<p>{escape(value["summary"])}</p>' if value["summary"] else ""
            blocks.append(
                f'<div class="side"><h5>{escape(side["name"])}</h5><span class="tag">{label}</span>{summary}</div>'
            )
        return "".join(blocks)
    blocks = [
        f'<p><strong>{escape(item["topic"])}</strong> {escape(item["summary"])}</p>'
        for item in result["context"]
    ]
    for camp in result["camps"]:
        entities = "".join(
            f'<li><strong>{escape(item["name"])}</strong> '
            f'<span class="tag">{escape(CATEGORY.get(item["category"], item["category"]))}</span>'
            f'<small>評價分數 {item["score"]:+.2f}</small>{_assessment_list(item["assessments"])}</li>'
            for item in camp["entities"]
        )
        blocks.append(
            f'<div class="side"><h5>{escape(camp["name"])}</h5>'
            f'<span class="tag">評價分數 {camp["score"]:+.2f}</span>'
            f'{_assessment_list(camp["assessments"])}<ul class="entities">{entities}</ul></div>'
        )
    return "".join(blocks)


def _frame_mark(mean):
    if mean is None:
        return ""
    if mean == 0:
        return '<span class="frame-zero"></span>'
    direction = "negative" if mean < 0 else "positive"
    return f'<span class="frame-bar {direction}" style="--bar-width:{abs(mean) * 25:g}%"></span>'


def _media_chart(topic):
    sides = topic["sides"]
    if not sides or not topic["media_summary"]:
        return ""
    note = topic.get("frame_note")
    description = f'<p class="section-note">{escape(note)}</p>' if note else ""
    legend = "".join(
        f'<li class="frame-series-{index}"><span class="frame-swatch" aria-hidden="true"></span>{escape(side["name"])}</li>'
        for index, side in enumerate(sides, start=1)
    )
    groups = []
    for media in topic["media_summary"]:
        rows = []
        for index, side in enumerate(sides, start=1):
            stats = media["sides"][side["id"]]
            mean = stats["mean"]
            score = "無有效分數" if mean is None else f"{mean:+.2f}" if mean else "0.00"
            rows.append(
                f'<div class="frame-row frame-series-{index}">'
                f'<div class="frame-track" aria-hidden="true">{_frame_mark(mean)}</div>'
                f'<div class="frame-stats"><span class="visually-hidden">{escape(side["name"])}：</span>'
                f'<strong>{score}</strong><small>有效 n={stats["count"]}／共 {media["total_count"]} 篇</small></div></div>'
            )
        groups.append(
            f'<div class="frame-group"><strong class="frame-media">{escape(media["media"])}</strong>'
            f'<div class="frame-rows">{"".join(rows)}</div></div>'
        )
    return (
        '<figure class="frame-chart"><figcaption>各媒體的報導框架傾向</figcaption>'
        f'{description}'
        f'<ul class="frame-legend" aria-label="圖例">{legend}</ul>'
        '<div class="frame-scale" aria-hidden="true"><div class="frame-ticks">'
        '<span>−2</span><span>−1</span><span>0</span><span>+1</span><span>+2</span>'
        f'</div></div>{"".join(groups)}</figure>'
    )


def _topic_page(topic, index, topic_names):
    score_cards, comparisons = [], []
    for article in topic["articles"]:
        title = _article_title(article)
        media = escape(article["media"])
        article_id = escape(article["id"])
        score_cards.append(
            f'<article class="score-card"><p class="source">{media}</p><h4>{title}</h4>'
            f'{_metrics(article["title"])}<a class="article-link" href="#article-{article_id}">查看同篇政治分析 <span aria-hidden="true">↘</span></a></article>'
        )
        comparisons.append(
            '<details class="comparison"><summary>'
            f'<span class="source">{media}</span><span class="comparison-title">{title}</span></summary>'
            f'<div class="comparison-grid" id="article-{article_id}"><div class="panel"><h4><span>A</span> Azure 實體與觀點</h4>'
            f'{_azure(article["azure"], topic["sides"])}</div>'
            '<div class="panel"><h4><span>B</span> LLM 政治分析</h4>'
            f'{_llm(article["llm"], topic["sides"])}</div></div></details>'
        )

    links = []
    for position, name in enumerate(topic_names, start=1):
        current = ' aria-current="page"' if position == index else ""
        links.append(f'<a href="#topic-{position}"{current}>{escape(name)}</a>')
    return f"""
  <section class="topic-page" id="topic-{index}" aria-labelledby="topic-title-{index}" tabindex="-1">
    <a class="skip" href="#scores-{index}">跳至主題分析</a>
    <nav class="topic-nav" aria-label="新聞主題">{"".join(links)}</nav>
    <h2 id="topic-title-{index}">{escape(topic["name"])}</h2>
    <section class="report-section" id="scores-{index}" tabindex="-1">
      <h3>標題聳動性</h3>
      <p class="section-note">整體分數為情緒落差和關聯性風險的平均。分數愈高，代表標題與正文的落差愈大。</p>
      <div class="score-grid">{"".join(score_cards)}</div>
    </section>
    <section class="report-section">
      <h3>政治實體與報導框架</h3>
      <p class="section-note">Azure 顯示辨識出的實體與相關觀點情緒。LLM 的框架分數衡量樣本如何呈現指定的兩方，範圍從 −2（明顯不利）到 +2（明顯有利），0 表示整體平衡。有效樣本以 n 表示。</p>
      {_media_chart(topic)}
      {"".join(comparisons)}
    </section>
  </section>"""


def render_report(report):
    topic_names = [topic["name"] for topic in report["topics"]]
    topic_pages = "".join(
        _topic_page(topic, index, topic_names)
        for index, topic in enumerate(report["topics"], start=1)
    )
    generated = datetime.fromisoformat(report["generated_at"]).astimezone(timezone(timedelta(hours=8)))
    return f"""<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="newsEval 新聞標題聳動性與政治報導框架分析">
  <title>newsEval · 新聞分析報告</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
<main id="main" class="container">
  <div class="intro">
    <h1>新聞分析報告</h1>
    <p>並列同主題新聞的標題聳動性、政治實體與報導框架。</p>
    <div class="issue"><span>{len(report["topics"])} 個主題</span><span>{report["article_count"]} 篇新聞</span>
      <time datetime="{generated.isoformat()}">產出於 {generated:%Y-%m-%d %H:%M}（台灣時間）</time></div>
  </div>
  <div class="topic-pages">{topic_pages}</div>
</main>
<footer class="container"><a href="report.json">下載公開分析資料（JSON）</a></footer>
</body>
</html>
"""
