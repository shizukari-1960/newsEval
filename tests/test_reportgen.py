import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import reportgen
from political_opm import analyze_political_framing
from report_topics import TOPIC_SIDES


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
        sides = TOPIC_SIDES["台北市長辯論會"]
        known = {"name": "沈伯洋陣營", "category": "Organization", "opinions": [{"target_sentiment": "positive"}]}
        other = {"name": "台北市", "category": "Location", "opinions": []}
        raw = json.dumps({"entities": [known, other], "unassigned_opinions": []})
        result = reportgen.public_azure(raw, sides)
        self.assertEqual(result["sides"]["shen"]["entities"][0]["sentiments"], ["positive"])
        self.assertEqual(result["sides"]["chiang"]["entities"], [])
        self.assertEqual(result["other"]["entities"][0]["name"], "台北市")
        self.assertEqual(reportgen.public_azure('{"entities":[],"unassigned_opinions":[]}', sides)["status"], "empty")

    def test_framing_evidence_and_score_states(self):
        sides = TOPIC_SIDES["台北市長辯論會"]
        title = "沈伯洋承諾公開政策進度"
        quote = "記者把沈伯洋的進度承諾放在導言作為重點。"
        assessed = {"status": "assessed", "score": 2, "summary": "突出施政承諾", "evidence": [{"source": "body", "quote": quote}]}
        absent = {"status": "not_mentioned", "score": None, "summary": "", "evidence": []}
        result = {"side_a": assessed, "side_b": absent}
        with patch("political_opm._structured_analysis", return_value=result):
            validated = analyze_political_framing(title, quote, sides)
            self.assertEqual(list(validated), ["shen", "chiang"])
            self.assertEqual(validated["shen"]["score"], 2)
            self.assertIsNone(validated["chiang"]["score"])
            for invalid in (
                {**assessed, "evidence": [{"source": "title", "quote": quote}]},
                {**assessed, "evidence": []},
                {**absent, "score": 0},
            ):
                with self.subTest(invalid=invalid):
                    result["side_a"] = invalid
                    with self.assertRaises(RuntimeError):
                        analyze_political_framing(title, quote, sides)

    def test_media_average_counts_zero_and_excludes_unscored_articles(self):
        sides = TOPIC_SIDES["非核家園公投"]
        scores = [
            ("assessed", 2), ("assessed", 0), ("not_mentioned", None), ("insufficient_evidence", None),
        ]
        articles = [
            {"media": "中央社", "llm": {"sides": {"support": {"status": status, "score": score}}}}
            for status, score in scores
        ]
        media, = reportgen.summarize_media(articles, sides)
        self.assertEqual(media["total_count"], 4)
        self.assertEqual(media["sides"]["support"], {"count": 2, "mean": 1.0})
        self.assertEqual(media["sides"]["oppose"], {"count": 0, "mean": None})

    def test_batch_failure_isolation_and_public_output(self):
        expression = "這是一段應該只保留在本機的逐字證據。"
        private_body = expression + "\n另一段正文"
        metrics = {
            "overall": {"score": 10, "risk": "低風險"},
            "emotionality": {"score": 5, "risk": "低風險"},
            "relevance": {"score": 15, "risk": "低風險", "similarity": 0.85},
        }
        frames = {
            "shen": {"status": "assessed", "score": 0, "summary": expression,
                     "evidence": [{"source": "body", "quote": expression}]},
            "chiang": {"status": "insufficient_evidence", "score": None, "summary": "只有受訪者引述", "evidence": []},
        }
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
                patch("political_opm.analyze_political_framing", return_value=frames),
                patch("political_opm.analyze_political_leaning", return_value={"is_political": False}),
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
                self.assertNotIn(expression, asset)
                self.assertNotIn("internal-provider-detail", asset)
            for expected in ("&lt;script&gt;", "Azure 結果不可用", "非政治新聞", "缺少正文", "n=1", "0.00"):
                self.assertIn(expected, page)
            self.assertNotIn("<script>", page)
            fixed_article = next(
                article for topic in report["topics"] if topic["sides"]
                for article in topic["articles"] if article["media"] == "媒體甲"
            )
            self.assertEqual(fixed_article["llm"]["sides"]["shen"]["summary"], "")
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


if __name__ == "__main__":
    unittest.main()
