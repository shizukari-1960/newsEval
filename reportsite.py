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
    "organization": "組織",
}
FRAME = {-2: "明顯不利", -1: "略不利", 0: "整體平衡", 1: "略有利", 2: "明顯有利"}
STRENGTH_LABEL = {"weak": "弱", "moderate": "中", "strong": "強"}
DIRECTION_LABEL = {"unfavorable": "不利", "balanced": "平衡", "favorable": "有利"}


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


def _evidence_list(evidence):
    items = []
    for item in evidence:
        source = "標題" if item["source"] == "title" else "正文"
        strength = STRENGTH_LABEL[item["strength"]]
        direction = DIRECTION_LABEL[item["direction"]]
        text = escape(item["excerpt"])
        if item["shortened"]:
            text += "…"
        quote = f"<blockquote>{text}</blockquote>" if text else ""
        reason = f'<p>{escape(item["reason"])}</p>' if item["reason"] else ""
        items.append(f'<li><small>{source} · {direction} · 證據{strength}</small>{quote}{reason}</li>')
    if not items:
        return ""
    return f'<ul class="evidence">{"".join(items)}</ul>'


def _assessment(value):
    score = value["score"]
    label = STATUS[value["status"]] if score is None else f'{score:+d} · {FRAME[score]}' if score else f'0 · {FRAME[0]}'
    strength = value["strength"]
    marker = f'<span class="tag">最強證據 · {STRENGTH_LABEL[strength]}</span>' if strength else ""
    summary = f'<p>{escape(value["summary"])}</p>' if value["summary"] else ""
    return f'<div class="assessment-tags"><span class="tag">{label}</span>{marker}</div>{summary}{_evidence_list(value["evidence"])}'


def _camp(name, value):
    entities = "".join(
        f'<li><strong>{escape(item["name"])}</strong> '
        f'<small>{escape(CATEGORY[item["category"]])}</small>{_assessment(item)}</li>'
        for item in value["entities"]
    )
    children = f'<details class="entity-assessments"><summary>子實體評價（{len(value["entities"])}）</summary><ul>{entities}</ul></details>' if entities else ""
    return f'<div class="side"><h5>{escape(name)}</h5>{_assessment(value)}{children}</div>'


def _llm(result, sides):
    if result["status"] != "ok":
        return _status(result, "LLM 結果不可用")
    blocks = [
        _camp(side["name"], result["sides"][side["id"]]) for side in sides
    ]
    others = "".join(_camp(camp["name"], camp) for camp in result["other_camps"])
    if others and sides:
        others = '<details class="entity-assessments"><summary>其他政治對象</summary>' + others + '</details>'
    return "".join(blocks) + others or '<p class="muted">本文沒有可評分的政治對象。</p>'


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
        note = topic.get("frame_note") or (
            "主題兩方辨識暫不可用。" if topic.get("frame_status") == "unavailable" else
            "此主題未辨識到適合跨篇比較的兩方。"
        )
        return f'<p class="section-note">{escape(note)}</p>'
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


def _topic_page(topic, index, topics):
    topic_id = escape(topic["id"])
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
    for position, target in enumerate(topics, start=1):
        current = ' aria-current="page"' if position == index else ""
        links.append(f'<a href="#topic-{escape(target["id"])}"{current}>{escape(target["name"])}</a>')
    return f"""
  <section class="topic-page" id="topic-{topic_id}" aria-labelledby="topic-title-{topic_id}" tabindex="-1">
    <span id="topic-{index}"></span>
    <a class="skip" href="#scores-{topic_id}">跳至主題分析</a>
    <nav class="topic-nav" aria-label="新聞主題">{"".join(links)}</nav>
    <h2 id="topic-title-{topic_id}">{escape(topic["name"])}</h2>
    <section class="report-section" id="scores-{topic_id}" tabindex="-1">
      <span id="scores-{index}"></span>
      <h3>標題聳動性</h3>
      <p class="section-note">整體分數為情緒落差和關聯性風險的平均。分數愈高，代表標題與正文的落差愈大。</p>
      <div class="score-grid">{"".join(score_cards)}</div>
    </section>
    <section class="report-section">
      <h3>政治實體與報導框架</h3>
      <p class="section-note">Azure 顯示實體與觀點情緒。LLM 依引文評估報導如何呈現各方，−2 至 +2 表示不利到有利。證據強度表示線索的明確程度，有效樣本以 n 表示。</p>
      {_media_chart(topic)}
      {"".join(comparisons)}
    </section>
  </section>"""


def render_report(report):
    topic_pages = "".join(
        _topic_page(topic, index, report["topics"])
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
