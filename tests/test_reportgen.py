import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import reportgen
from political_opm import analyze_political_leaning, discover_political_sides


SIDES = [
    {"id": "side_a", "name": "沈伯洋", "aliases": ["沈伯洋陣營"]},
    {"id": "side_b", "name": "蔣萬安", "aliases": ["蔣萬安陣營"]},
]


class ReportTests(unittest.TestCase):
    def test_first_physical_line_and_missing_body(self):
        with tempfile.TemporaryDirectory() as folder:
            topic = Path(folder, "主題")
            topic.mkdir()
            (topic / "甲.txt").write_text("標題\n\n第一段。\n\n第二段。\n", encoding="utf-8-sig")
            (topic / "乙.txt").write_text("\n正文內容\n", encoding="utf-8")
            (topic / "丙.txt").write_text("只有標題", encoding="utf-8")
            articles = {article["media"]: article for article in reportgen.load_articles(Path(folder))}
            self.assertEqual(articles["甲"]["title"], "標題")
            self.assertEqual(articles["甲"]["body"], "\n第一段。\n\n第二段。\n")
            self.assertEqual(articles["乙"]["title"], "")
            with patch.object(reportgen, "_title_analysis") as analyzer:
                missing = list(reportgen._run_articles([articles["乙"], articles["丙"]]))
            self.assertEqual([entry["title"]["status"] for entry in missing], ["missing_title", "missing_body"])
            analyzer.assert_not_called()

    def test_azure_maps_only_unique_aliases_and_preserves_empty_state(self):
        sides = SIDES
        known = {"name": "沈伯洋陣營", "category": "Organization", "opinions": [{"target_sentiment": "positive"}]}
        other = {"name": "台北市", "category": "Location", "opinions": []}
        raw = json.dumps({"entities": [known, other], "unassigned_opinions": []})
        result = reportgen.public_azure(raw, sides)
        self.assertEqual(result["sides"]["side_a"]["entities"][0]["sentiments"], ["positive"])
        self.assertEqual(result["sides"]["side_b"]["entities"], [])
        self.assertEqual(result["other"]["entities"][0]["name"], "台北市")
        self.assertEqual(reportgen.public_azure('{"entities":[],"unassigned_opinions":[]}', sides)["status"], "empty")

    def test_framing_evidence_and_score_states(self):
        sides = SIDES
        title = "沈伯洋承諾公開政策進度"
        quote = "記者把沈伯洋的進度承諾放在導言作為重點。"
        evidence = {"source": "body", "quote": quote, "reason": "編輯突出施政承諾",
                    "direction": "favorable", "strength": "moderate"}
        assessed = {"status": "assessed", "score": 2, "summary": "突出施政承諾", "evidence": [evidence], "entities": []}
        absent = {"status": "not_mentioned", "score": None, "summary": "", "evidence": [], "entities": []}
        result = {"is_political": True, "side_a": assessed, "side_b": absent, "other_camps": []}
        with patch("political_opm._structured_analysis", return_value=result):
            validated = analyze_political_leaning(quote, title=title, sides=sides)["sides"]
            self.assertEqual(list(validated), ["side_a", "side_b"])
            self.assertEqual(validated["side_a"]["score"], 2)
            self.assertEqual(validated["side_a"]["strength"], "moderate")
            self.assertIsNone(validated["side_b"]["score"])
            for invalid in (
                {**assessed, "evidence": [{**evidence, "source": "title"}]},
                {**assessed, "evidence": [{**evidence, "strength": "weak"}]},
                {**assessed, "evidence": []},
                {**absent, "score": 0},
            ):
                with self.subTest(invalid=invalid):
                    result["side_a"] = invalid
                    with self.assertRaises(RuntimeError):
                        analyze_political_leaning(quote, title=title, sides=sides)

    def test_discovery_uses_only_topic_and_titles_and_rejects_duplicate_sides(self):
        raw = {"sides": [{"name": "甲方", "aliases": ["甲方", "甲組"]},
                         {"name": "乙方", "aliases": []}], "rationale": "比較同一爭點"}
        with patch("political_opm._structured_analysis", return_value=raw) as analyze:
            result = discover_political_sides("新主題", ["過往政策", "另一方回應"])
            self.assertEqual(result["sides"][0], {"id": "side_a", "name": "甲方", "aliases": ["甲組"]})
            self.assertEqual(analyze.call_args.args[1]["headlines"], ["過往政策", "另一方回應"])
            raw["sides"][1]["name"] = " 甲方 "
            with self.assertRaises(RuntimeError):
                discover_political_sides("新主題", [])

    def test_media_average_counts_zero_and_excludes_unscored_articles(self):
        sides = SIDES
        scores = [
            ("assessed", 2), ("assessed", 0), ("not_mentioned", None), ("insufficient_evidence", None),
        ]
        articles = [
            {"media": "中央社", "llm": {"sides": {"side_a": {"status": status, "score": score}}}}
            for status, score in scores
        ]
        media, = reportgen.summarize_media(articles, sides)
        self.assertEqual(media["total_count"], 4)
        self.assertEqual(media["sides"]["side_a"], {"count": 2, "mean": 1.0})
        self.assertEqual(media["sides"]["side_b"], {"count": 0, "mean": None})

    def test_batch_failure_isolation_and_public_output(self):
        expression = "這是一段應該只保留在本機的逐字證據。"
        private_body = expression + "\n" + "另一段正文有許多不相關的句子。" * 3
        metrics = {
            "overall": {"score": 10, "risk": "低風險"},
            "emotionality": {"score": 5, "risk": "低風險"},
            "relevance": {"score": 15, "risk": "低風險", "similarity": 0.85},
        }
        evidence = {"source": "body", "quote": expression, "direction": "balanced",
                    "reason": "此處同等呈現雙方", "strength": "moderate"}
        assessed = {"status": "assessed", "score": 0, "summary": expression, "strength": "moderate",
                    "evidence": [evidence], "entities": []}
        frames = {"side_a": {**assessed, "entities": [{**assessed, "name": "測試政策", "category": "policy"}]},
                  "side_b": {"status": "insufficient_evidence", "score": None, "summary": "只有受訪者引述",
                             "strength": None, "evidence": [], "entities": []}}
        discovery = {"sides": SIDES, "rationale": "測試理由"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixed = root / "news" / "台北市長辯論會"
            other = root / "news" / "日本流感"
            fixed.mkdir(parents=True)
            other.mkdir()
            (fixed / "媒體甲.txt").write_text(f"<script>標題</script>\n{private_body}", encoding="utf-8")
            (fixed / "媒體乙.txt").write_text("只有標題", encoding="utf-8")
            (other / "媒體甲.txt").write_text("疫情新聞\n正文。", encoding="utf-8")
            with (
                patch.object(reportgen, "_title_analysis", return_value={"status": "ok", "metrics": metrics}),
                patch.object(reportgen, "_azure_analysis", side_effect=ValueError("internal-provider-detail")),
                patch("political_opm.discover_political_sides",
                      side_effect=lambda topic, *_: discovery if topic == fixed.name else {"sides": [], "rationale": ""}),
                patch("political_opm.analyze_political_leaning",
                      side_effect=lambda text, **kw: {"is_political": True, "sides": frames, "other_camps": []}
                      if kw["sides"] else {"is_political": False}),
                self.assertLogs("reportgen", level="WARNING"),
            ):
                private = root / "private"
                report = reportgen.build_report(root / "news", private)
            self.assertTrue(any(expression in path.read_text(encoding="utf-8") for path in private.glob("*-llm.json")))
            dist = root / "dist"
            reportgen.write_site(report, dist)
            self.assertEqual({path.name for path in dist.iterdir()}, {"index.html", "report.json", "style.css"})
            page = (dist / "index.html").read_text(encoding="utf-8")
            data = (dist / "report.json").read_text(encoding="utf-8")
            for asset in (page, data):
                self.assertNotIn(private_body, asset)
                self.assertNotIn("internal-provider-detail", asset)
            for expected in ("&lt;script&gt;", "Azure 結果不可用", "非政治新聞", "缺少正文",
                             "n=1", "0.00", "此處同等呈現雙方", "子實體評價", "證據中"):
                self.assertIn(expected, page)
            self.assertNotIn("<script>", page)
            fixed_article = next(
                article for topic in report["topics"] if topic["sides"]
                for article in topic["articles"] if article["media"] == "媒體甲"
            )
            value = fixed_article["llm"]["sides"]["side_a"]
            self.assertEqual(value["summary"], "")
            self.assertTrue(value["evidence"][0]["excerpt"])
            self.assertEqual(value["entities"][0]["name"], "測試政策")
            with self.assertRaises(RuntimeError):
                reportgen.write_site({"topics": []}, dist)
            self.assertEqual(page, (dist / "index.html").read_text(encoding="utf-8"))

    def test_transient_error_retries_once(self):
        with (
            patch.object(reportgen, "sleep"),
            patch.object(reportgen, "_title_analysis", side_effect=TimeoutError) as analyze,
            self.assertLogs("reportgen", level="WARNING"),
        ):
            self.assertEqual(reportgen._run_analysis("title", "id", analyze, {}), {"status": "unavailable"})
        self.assertEqual(analyze.call_count, 2)

    def test_llm_failure_uses_its_own_status(self):
        article = {"id": "id", "title": "標題", "body": "內文", "topic": "台北市長辯論會", "media": "測試媒體"}
        with (
            patch.object(reportgen, "_title_analysis", return_value={"status": "ok"}),
            patch.object(reportgen, "_azure_analysis", return_value={"status": "empty"}),
            patch.object(reportgen, "_llm_analysis", side_effect=ValueError),
            self.assertLogs("reportgen", level="WARNING"),
        ):
            result, = reportgen._run_articles([article])
        self.assertEqual(result["headline"], "標題")
        self.assertEqual([result[key]["status"] for key in ("title", "azure", "llm")],
                         ["ok", "empty", "unavailable"])

    def test_incremental_reuses_matching_analyses_and_full_refreshes_llm(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            topic = root / "news" / "新主題"
            topic.mkdir(parents=True)
            (topic / "媒體甲.txt").write_text("最初標題\n最初正文", encoding="utf-8")
            cache_dir = root / "private"
            cache_dir.mkdir()
            cache = reportgen.AnalysisCache(cache_dir)
            with (
                patch("political_opm.discover_political_sides", return_value={"sides": SIDES, "rationale": ""}) as discovery,
                patch("political_opm.analyze_political_leaning", return_value={"is_political": False}) as llm,
                patch("azopm_test.analyze_text", return_value='{"entities":[],"unassigned_opinions":[]}') as azure,
                patch.object(reportgen, "_title_analysis", return_value={"status": "ok"}) as title,
            ):
                original = reportgen.build_report(topic.parent, cache=cache)
                reportgen.build_report(topic.parent, cache=cache)
                self.assertEqual((discovery.call_count, llm.call_count, azure.call_count, title.call_count), (1, 1, 1, 1))
                (topic / "媒體甲__後續報導.txt").write_text("新增標題\n新增正文", encoding="utf-8")
                updated = reportgen.build_report(topic.parent, cache=cache)
                self.assertEqual((discovery.call_count, llm.call_count, azure.call_count, title.call_count), (2, 2, 2, 2))
                self.assertEqual(updated["topics"][0]["id"], original["topics"][0]["id"])
                self.assertEqual(updated["topics"][0]["media_summary"][0]["total_count"], 2)
                reportgen.build_report(topic.parent, cache=cache, refresh=True)
                self.assertEqual((discovery.call_count, llm.call_count, azure.call_count, title.call_count), (3, 4, 2, 4))
                discovery.return_value = {
                    "sides": [SIDES[0], {**SIDES[1], "name": "另一方"}], "rationale": "新報導改變比較範圍",
                }
                (topic / "媒體甲__後續報導.txt").write_text("修正標題\n新增正文", encoding="utf-8")
                reclassified = reportgen.build_report(topic.parent, cache=cache)
                self.assertEqual((discovery.call_count, llm.call_count, azure.call_count, title.call_count), (4, 6, 2, 5))
                self.assertEqual(reclassified["topics"][0]["sides"][1]["name"], "另一方")


if __name__ == "__main__":
    unittest.main()
