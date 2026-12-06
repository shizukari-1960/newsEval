"""Build a public static report from the local news corpus."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unicodedata

from reportsite import render_report
from report_topics import TOPIC_FRAME_NOTES, TOPIC_SIDES

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger(__name__)
STAGE_LIMITS = {"title": 120, "azure": 75, "llm": 105}
BATCH_SIZE = 3
SENTIMENTS = {"positive", "neutral", "negative", "mixed"}


def load_articles(news_dir):
    articles = []
    for path in sorted(news_dir.glob("*/*.txt")):
        topic, media = path.parent.name, path.stem
        title, _, body = path.read_text(encoding="utf-8-sig").partition("\n")
        identifier = hashlib.sha256(f"{topic}/{path.name}".encode("utf-8")).hexdigest()[:16]
        articles.append({"id": identifier, "topic": topic, "media": media,
                         "title": title.strip(), "body": body})
    return articles


def public_summary(text, sources):
    """Drop summaries that repeat a substantial verbatim span from the input."""
    if not isinstance(text, str):
        return ""
    clean = re.sub(r"\s+", " ", text).strip()
    compact = re.sub(r"\s+", "", clean)
    if any(source and source in clean for source in sources if len(source) >= 8):
        return ""
    for source in sources:
        source = re.sub(r"\s+", "", source)
        if any(compact[index:index + 16] in source for index in range(len(compact) - 15)):
            return ""
    return clean[:160]


def _side_for(name, sides):
    def normalize(value):
        return "".join(unicodedata.normalize("NFKC", value).casefold().split())

    normalized = normalize(name)
    candidates = [
        side["id"] for side in sides
        if any(normalized == normalize(label) for label in (side["name"], *side["aliases"]))
    ]
    return candidates[0] if len(candidates) == 1 else None


def _sentiments(opinions):
    return [opinion["target_sentiment"] for opinion in opinions
            if opinion.get("target_sentiment") in SENTIMENTS]


def public_azure(raw, sides):
    result = json.loads(raw)
    groups = {side["id"]: {"entities": [], "unassigned_sentiments": []} for side in sides}
    other = {"entities": [], "unassigned_sentiments": []}
    for entity in result["entities"]:
        name = entity["name"].strip()
        if not name or len(name) > 48 or "\n" in name:
            continue
        group = groups.get(_side_for(name, sides), other)
        group["entities"].append({
            "name": name,
            "category": entity["category"],
            "sentiments": _sentiments(entity["opinions"]),
        })
    for opinion in result["unassigned_opinions"]:
        group = groups.get(_side_for(opinion["aspect_target"], sides), other)
        group["unassigned_sentiments"].extend(_sentiments([opinion]))
    has_entities = any(group["entities"] for group in (*groups.values(), other))
    return {"status": "ok" if has_entities else "empty", "sides": groups, "other": other}


def _assessment_summaries(assessments, sources):
    summaries = []
    for item in assessments:
        summary = public_summary(item["assessment"], (*sources, item["evidence_sentence"]))
        if summary:
            summaries.append({"summary": summary, "score": item["sentiment_score"]})
    return summaries


def public_legacy_llm(result, article):
    if not result["is_political"]:
        return {"status": "non_political"}
    sources = (article["title"], article["body"])
    return {
        "status": "ok",
        "context": [
            {"topic": item["topic"], "summary": summary}
            for item in result["social_context"]
            if (summary := public_summary(item["description"], (*sources, item["evidence_sentence"])))
        ],
        "camps": [
            {
                "name": camp["name"],
                "score": camp["overall_sentiment_score"],
                "assessments": _assessment_summaries(camp["assessments"], sources),
                "entities": [
                    {
                        "name": entity["name"],
                        "category": entity["category"],
                        "score": entity["overall_sentiment_score"],
                        "assessments": _assessment_summaries(entity["assessments"], sources),
                    }
                    for entity in camp["sub_entities"]
                ],
            }
            for camp in result["political_camps"]
        ],
    }


def public_framing(result, article):
    sources = (article["title"], article["body"])
    return {
        "status": "ok",
        "sides": {
            side_id: {
                "status": value["status"],
                "score": value["score"],
                "summary": public_summary(
                    value["summary"], (*sources, *(item["quote"] for item in value["evidence"]))
                ),
            }
            for side_id, value in result.items()
        },
    }


def _title_analysis(article):
    from title_eval import title_sensationality

    return {"status": "ok", "metrics": title_sensationality(article["title"], article["body"])}


def _save_private_result(private_dir, article, stage, result):
    if private_dir is not None:
        path = private_dir / f"{article['id']}-{stage}.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _azure_analysis(article, sides, private_dir=None):
    from azopm_test import analyze_text

    raw = analyze_text(article["body"])
    _save_private_result(private_dir, article, "azure", json.loads(raw))
    return public_azure(raw, sides)


def _llm_analysis(article, sides, private_dir=None):
    from political_opm import analyze_political_framing, analyze_political_leaning

    if sides:
        result = analyze_political_framing(article["title"], article["body"], sides)
        _save_private_result(private_dir, article, "llm", result)
        return public_framing(result, article)
    result = analyze_political_leaning(article["body"])
    _save_private_result(private_dir, article, "llm", result)
    return public_legacy_llm(result, article)


def _transient(error):
    status = getattr(error, "status_code", None)
    return (
        isinstance(error, (TimeoutError, ConnectionError))
        or type(error).__name__ in {
            "APITimeoutError", "APIConnectionError", "ServiceRequestError", "ServiceResponseError",
            "UnverifiableEvidenceError",
        }
        or status in {408, 429, 500, 502, 503, 504}
    )


def _run_analysis(stage, article_id, analyze, *args):
    start = monotonic()
    for attempt in range(2):
        try:
            result = analyze(*args)
            LOG.info("%s %s: %s (%.1fs)", article_id, stage, result["status"], monotonic() - start)
            return result
        except Exception as error:
            LOG.warning("%s %s attempt %s: %s (HTTP %s)", article_id, stage, attempt + 1,
                        type(error).__name__, getattr(error, "status_code", None))
            if attempt or not _transient(error):
                return {"status": "unavailable"}
            sleep(1)


def _submit_article(article, pools, private_dir):
    sides = TOPIC_SIDES.get(article["topic"], ())
    public = {key: article[key] for key in ("id", "topic", "media")}
    public["headline"] = article["title"]
    if not article["title"] or not article["body"].strip():
        status = "missing_title" if not article["title"] else "missing_body"
        return {**public, **{stage: {"status": status} for stage in STAGE_LIMITS}}, {}
    stages = {
        "title": (_title_analysis, article),
        "azure": (_azure_analysis, article, sides, private_dir),
        "llm": (_llm_analysis, article, sides, private_dir),
    }
    return public, {
        name: pools[name].submit(_run_analysis, name, public["id"], *args)
        for name, args in stages.items()
    }


def _run_articles(articles, private_dir=None):
    # Separate pools keep a slow provider from occupying another provider's workers.
    pools = {name: ThreadPoolExecutor(max_workers=BATCH_SIZE) for name in STAGE_LIMITS}
    try:
        for offset in range(0, len(articles), BATCH_SIZE):
            start = monotonic()
            batch = [
                _submit_article(article, pools, private_dir)
                for article in articles[offset:offset + BATCH_SIZE]
            ]
            for name, limit in sorted(STAGE_LIMITS.items(), key=lambda entry: entry[1]):
                done, pending = wait(
                    [futures[name] for _, futures in batch if name in futures],
                    timeout=max(0, start + limit - monotonic()),
                )
                for future in pending:
                    future.cancel()
                for public, futures in batch:
                    if name not in futures:
                        continue
                    if futures[name] in done:
                        public[name] = futures[name].result()
                    else:
                        LOG.warning("%s %s: stage deadline exceeded", public["id"], name)
                        public[name] = {"status": "unavailable"}
            yield from (public for public, _ in batch)
    finally:
        for pool in pools.values():
            pool.shutdown(wait=False, cancel_futures=True)


def summarize_media(articles, sides):
    by_media = defaultdict(list)
    for article in articles:
        by_media[article["media"]].append(article)
    return [
        {
            "media": media,
            "total_count": len(group),
            "sides": {side["id"]: _summarize_side(group, side["id"]) for side in sides},
        }
        for media, group in by_media.items()
    ]


def _summarize_side(articles, side_id):
    scores = []
    for article in articles:
        side = article["llm"].get("sides", {}).get(side_id, {})
        if side.get("status") == "assessed":
            scores.append(side["score"])
    return {"count": len(scores), "mean": round(sum(scores) / len(scores), 2) if scores else None}


def build_topic(name, articles):
    sides = TOPIC_SIDES.get(name, ())
    topic = {
        "name": name,
        "sides": [{"id": side["id"], "name": side["name"]} for side in sides],
        "articles": articles,
        "media_summary": summarize_media(articles, sides) if sides else [],
    }
    if name in TOPIC_FRAME_NOTES:
        topic["frame_note"] = TOPIC_FRAME_NOTES[name]
    return topic


def build_report(news_dir, private_dir=None):
    if private_dir is not None:
        private_dir.mkdir(parents=True, exist_ok=True)
    articles = list(_run_articles(load_articles(news_dir), private_dir))
    grouped = defaultdict(list)
    for article in articles:
        grouped[article["topic"]].append(article)
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "article_count": len(articles),
        "topics": [build_topic(name, group) for name, group in grouped.items()],
    }


def write_site(report, output_dir):
    articles = [article for topic in report["topics"] for article in topic["articles"]]
    if (
        not any(article["title"]["status"] == "ok" for article in articles)
        or not any(article["llm"]["status"] in {"ok", "non_political"} for article in articles)
    ):
        raise RuntimeError("至少需要一筆標題結果與一筆 LLM 結果，已保留上一版。")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir.parent) as directory:
        stage = Path(directory)
        (stage / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        (stage / "index.html").write_text(render_report(report), encoding="utf-8")
        (stage / "style.css").write_bytes((ROOT / "site_assets" / "style.css").read_bytes())
        output_dir.mkdir(exist_ok=True)
        for name in ("report.json", "style.css", "index.html"):
            (stage / name).replace(output_dir / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--news-dir", type=Path, default=ROOT / "news")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--private-dir", type=Path, default=ROOT / ".cache" / "reportgen")
    args = parser.parse_args()
    if not args.news_dir.is_dir():
        parser.error(f"News directory does not exist: {args.news_dir}")
    private_dir, output_dir = args.private_dir.resolve(), args.output_dir.resolve()
    if private_dir == output_dir or private_dir in output_dir.parents or output_dir in private_dir.parents:
        parser.error("Private evidence and public assets must use separate directories.")
    try:
        run_dir = private_dir / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        run_dir.mkdir(parents=True)
        logging.basicConfig(
            level=logging.INFO, format="%(levelname)s %(message)s",
            handlers=[logging.StreamHandler(), logging.FileHandler(run_dir / "analysis.log", encoding="utf-8")],
        )
        for provider in ("azure", "httpx", "httpx2", "openai"):
            logging.getLogger(provider).setLevel(logging.WARNING)
        report = build_report(args.news_dir, run_dir)
        write_site(report, output_dir)
    except (RuntimeError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Built {report['article_count']} articles across {len(report['topics'])} topics.")


if __name__ == "__main__":
    main()
