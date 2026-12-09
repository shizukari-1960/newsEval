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
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic, sleep
import unicodedata

from reportsite import render_report
from political_opm import ANALYSIS_VERSION, POLITICAL_MODEL, UnverifiableEvidenceError

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger(__name__)
STAGE_LIMITS = {"title": 120, "azure": 75, "llm": 105}
BATCH_SIZE = 3
SENTIMENTS = {"positive", "neutral", "negative", "mixed"}
REPORT_VERSION = 2


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def load_articles(news_dir):
    articles = []
    for path in sorted(news_dir.glob("*/*.txt")):
        topic = path.parent.name
        media = path.stem.partition("__")[0] or path.stem
        title, _, body = path.read_text(encoding="utf-8-sig").partition("\n")
        identifier = hashlib.sha256(f"{topic}/{path.name}".encode("utf-8")).hexdigest()[:16]
        articles.append({"id": identifier, "topic": topic, "media": media,
                         "title": title.strip(), "body": body, "path": path})
    return articles


def public_summary(text, sources, quotes=()):
    """Keep the explanation while avoiding duplicate source quotations."""
    if not isinstance(text, str):
        return ""
    clean = re.sub(r"\s+", " ", text).strip()
    for quote in sorted(set(quotes), key=len, reverse=True):
        if len(quote) >= 8:
            if clean == quote:
                return ""
            clean = clean.replace(quote, "該處措辭")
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


def public_politics(result, article):
    if not result["is_political"]:
        return {"status": "non_political"}
    sources = (article["title"], article["body"])
    budget = min(120, len(article["body"].strip()) // 4)
    excerpts = {}

    def assessment(value):
        nonlocal budget
        quotes = tuple(item["quote"] for item in value["evidence"])
        items = []
        for item in value["evidence"]:
            quote = item["quote"].strip()
            if item["source"] == "title":
                excerpt = quote[:28]
            elif quote in excerpts:
                excerpt = excerpts[quote]
            else:
                excerpt = quote[:min(28, budget)] if budget >= 8 else ""
                excerpts[quote] = excerpt
                budget -= len(excerpt)
            items.append({
                "source": item["source"], "excerpt": excerpt,
                "shortened": bool(excerpt) and len(excerpt) < len(quote),
                "reason": public_summary(item["reason"], sources, quotes),
                "direction": item["direction"], "strength": item["strength"],
            })
        return {
            "status": value["status"], "score": value["score"], "strength": value["strength"],
            "summary": public_summary(value["summary"], sources, quotes), "evidence": items,
        }

    def entities(value):
        return [
            {"name": entity["name"][:48], "category": entity["category"], **assessment(entity)}
            for entity in value["entities"]
        ]

    def camp(value):
        return {"name": value["name"][:48], **assessment(value), "entities": entities(value)}

    sides = {side_id: assessment(value) for side_id, value in result["sides"].items()}
    for side_id, value in result["sides"].items():
        sides[side_id]["entities"] = entities(value)
    return {
        "status": "ok", "sides": sides,
        "other_camps": [camp(value) for value in result["other_camps"]],
    }


def _title_analysis(article):
    from title_eval import title_sensationality

    return {"status": "ok", "metrics": title_sensationality(article["title"], article["body"])}


def _save_private_result(private_dir, article, stage, result):
    if private_dir is not None:
        path = private_dir / f"{article['id']}-{stage}.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class AnalysisCache:
    def __init__(self, root):
        self.root = root
        self.legacy_runs = sorted((path for path in root.iterdir() if path.is_dir()), reverse=True)

    def read(self, stage, key):
        try:
            return json.loads((self.root / "cache-v2" / stage / f"{key}.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def write(self, stage, key, result):
        directory = self.root / "cache-v2" / stage
        directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as file:
            json.dump(result, file, ensure_ascii=False)
        Path(file.name).replace(directory / f"{key}.json")

    def legacy_azure(self, article):
        # Older run files have no source digest. Reuse only when the source predates the analysis.
        timestamp = article["path"].stat().st_mtime_ns
        for run in self.legacy_runs:
            path = run / f"{article['id']}-azure.json"
            if path.is_file() and timestamp <= path.stat().st_mtime_ns:
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except ValueError:
                    continue
        return None


def _cached_title(article, cache, refresh):
    key = _digest([article["title"], article["body"]])
    result = None if refresh or cache is None else cache.read("title", key)
    if result is None:
        result = _title_analysis(article)
        if cache is not None:
            cache.write("title", key, result)
    return result


def _azure_analysis(article, sides, private_dir=None, cache=None):
    key = _digest(["zh-Hant", article["body"]])
    result = cache.read("azure", key) if cache is not None else None
    if result is None and cache is not None:
        result = cache.legacy_azure(article)
    if result is None:
        from azopm_test import analyze_text

        result = json.loads(analyze_text(article["body"]))
    projected = public_azure(json.dumps(result), sides)
    if cache is not None:
        cache.write("azure", key, result)
    _save_private_result(private_dir, article, "azure", result)
    return projected


def _llm_analysis(article, sides, private_dir=None, cache=None, refresh=False):
    from political_opm import analyze_political_leaning

    key = _digest([ANALYSIS_VERSION, POLITICAL_MODEL, article["topic"], article["title"], article["body"], sides])
    result = None if refresh or cache is None else cache.read("llm", key)
    if result is None:
        result = analyze_political_leaning(
            article["body"], title=article["title"], topic=article["topic"], sides=sides
        )
        if cache is not None:
            cache.write("llm", key, result)
    _save_private_result(private_dir, article, "llm", result)
    return public_politics(result, article)


def _transient(error):
    status = getattr(error, "status_code", None)
    return (
        isinstance(error, (TimeoutError, ConnectionError, UnverifiableEvidenceError))
        or type(error).__name__ in {
            "APITimeoutError", "APIConnectionError", "ServiceRequestError", "ServiceResponseError",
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
            if isinstance(error, UnverifiableEvidenceError):
                LOG.info("%s %s evidence check: %s", article_id, stage, error)
            if attempt or not _transient(error):
                return {"status": "unavailable"}
            sleep(1)


def _submit_article(article, pools, private_dir, cache, refresh, sides):
    public = {key: article[key] for key in ("id", "topic", "media")}
    public["headline"] = article["title"]
    if not article["title"] or not article["body"].strip():
        status = "missing_title" if not article["title"] else "missing_body"
        return {**public, **{stage: {"status": status} for stage in STAGE_LIMITS}}, {}
    stages = {
        "title": (_cached_title, article, cache, refresh),
        "azure": (_azure_analysis, article, sides, private_dir, cache),
        "llm": (_llm_analysis, article, sides, private_dir, cache, refresh),
    }
    return public, {
        name: pools[name].submit(_run_analysis, name, public["id"], *args)
        for name, args in stages.items()
    }


def _run_articles(articles, private_dir=None, *, plans=None, cache=None, refresh=False):
    # Separate pools keep a slow provider from occupying another provider's workers.
    pools = {name: ThreadPoolExecutor(max_workers=BATCH_SIZE) for name in STAGE_LIMITS}
    plans = plans or {}
    try:
        for offset in range(0, len(articles), BATCH_SIZE):
            start = monotonic()
            batch = [
                _submit_article(article, pools, private_dir, cache, refresh,
                                plans.get(article["topic"], {}).get("sides", ()))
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


def _topic_plan(name, articles, cache, refresh):
    from political_opm import discover_political_sides

    titles = sorted({article["title"] for article in articles if article["title"]})
    if not titles:
        return {"status": "ok", "sides": [], "rationale": ""}
    key = _digest([ANALYSIS_VERSION, POLITICAL_MODEL, name, titles])
    previous_key = _digest([ANALYSIS_VERSION, POLITICAL_MODEL, name])
    prior = cache.read("topic-latest", previous_key) if cache is not None else None
    result = None if refresh or cache is None else cache.read("topic", key)
    if result is None:
        def discover():
            previous_sides = prior["sides"] if prior else ()
            return {"status": "ok", **discover_political_sides(name, titles, previous_sides)}

        result = _run_analysis("topic", previous_key[:16], discover)
        if result["status"] != "ok":
            return prior or {"status": "unavailable", "sides": [], "rationale": ""}
        if cache is not None:
            cache.write("topic", key, result)
    if cache is not None:
        cache.write("topic-latest", previous_key, result)
    return result


def build_topic(name, articles, plan):
    sides = plan["sides"]
    return {
        "id": _digest(name)[:12],
        "name": name,
        "sides": [{"id": side["id"], "name": side["name"]} for side in sides],
        "articles": articles,
        "media_summary": summarize_media(articles, sides) if sides else [],
        "frame_note": plan["rationale"][:160],
        "frame_status": plan["status"],
    }


def build_report(news_dir, private_dir=None, *, cache=None, refresh=False):
    if private_dir is not None:
        private_dir.mkdir(parents=True, exist_ok=True)
    sources = load_articles(news_dir)
    by_topic = defaultdict(list)
    for article in sources:
        by_topic[article["topic"]].append(article)
    with ThreadPoolExecutor(max_workers=BATCH_SIZE) as pool:
        futures = {
            name: pool.submit(_topic_plan, name, group, cache, refresh)
            for name, group in by_topic.items()
        }
        plans = {name: future.result() for name, future in futures.items()}
    articles = list(_run_articles(sources, private_dir, plans=plans, cache=cache, refresh=refresh))
    grouped = defaultdict(list)
    for article in articles:
        grouped[article["topic"]].append(article)
    return {
        "schema_version": REPORT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "article_count": len(articles),
        "topics": [build_topic(name, group, plans[name]) for name, group in grouped.items()],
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
    parser.add_argument("--update", choices=("all", "incremental"), default="incremental",
                        help="all reruns topic discovery and LLM/title analyses; incremental reuses matching results.")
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
        report = build_report(args.news_dir, run_dir, cache=AnalysisCache(private_dir),
                              refresh=args.update == "all")
        write_site(report, output_dir)
    except (RuntimeError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Built {report['article_count']} articles across {len(report['topics'])} topics.")


if __name__ == "__main__":
    main()
