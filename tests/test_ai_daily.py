"""运行：python -m unittest"""
import copy
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ai_daily import cli, edit, fetch, llm, render, score
from ai_daily.config import load

SOURCES, RULES = load()
NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
TEXT = "Researchers published a report about the system and its results. " * 12


def item(title="Alpha model ships", url="https://a.com/1", source="A", category="media", authority=0.9, hours=1, text=TEXT, heat=None, links=()):
    return {"source": source, "publisher": source, "category": category, "authority": authority, "title": title, "url": url,
            "published_at": (NOW - timedelta(hours=hours)).isoformat(), "text": text, "links": list(links), "heat": heat or {}, "text_from": "feed"}


def scored(*items):
    return {i["title"]: i for i in score.score_all(list(items), RULES, NOW)}


class Sources(unittest.TestCase):
    def test_at_least_twenty_enabled_in_five_categories(self):
        enabled = [s for s in SOURCES if s["enabled"]]
        self.assertGreaterEqual(len(enabled), 20)
        self.assertEqual({s["category"] for s in enabled}, {"company", "media", "community", "newsletter", "blog"})
        self.assertTrue(all({"interval_hours", "max_age_hours", "limit", "authority"} <= set(s) for s in enabled))

    def test_disabled_source_says_why(self):
        self.assertTrue(all(s.get("note") for s in SOURCES if not s["enabled"]))


class Fetching(unittest.TestCase):
    source = {**SOURCES[0], "ai_only": True}

    def test_rss_and_atom(self):
        rss = '<rss><channel><item><title>A &amp;amp; B</title><link>https://a.com/x</link><pubDate>Tue, 29 Dec 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;Hi &lt;a href="https://b.com/y?utm_source=q"&gt;b&lt;/a&gt;&lt;/p&gt;</description></item></channel></rss>'
        got = fetch.parse_rss(self.source, rss)[0]
        self.assertEqual((got["title"], got["text"], got["links"]), ("A & B", "Hi b", ["https://b.com/y"]))
        atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title><link rel="alternate" href="https://a.com/z"/><published>2026-12-29T01:00:00Z</published><summary>S</summary></entry></feed>'
        self.assertEqual(fetch.parse_rss(self.source, atom)[0]["url"], "https://a.com/z")

    def test_filters(self):
        keep = lambda i, **k: fetch.keep(i, {**self.source, **k}, RULES, NOW)
        self.assertIsNone(keep(item()))
        self.assertEqual(keep(item(hours=100)), "超出时间范围")
        self.assertEqual(keep(item(title="Sponsored: buy this AI")), "推广或排除词")
        self.assertEqual(keep(item(title="Gardening", text="plants"), ai_only=False), "与 AI 无关")
        self.assertEqual(keep({**item(), "published_at": None}), "缺少发布时间")

    def test_keyword_needs_whole_word(self):
        self.assertFalse(fetch.has_keyword("she said the rain", ["ai"]))
        self.assertTrue(fetch.has_keyword("New AI tool", ["ai"]))

    def test_one_failure_does_not_stop_others_and_interval_uses_cache(self):
        feed = '<rss><item><title>AI</title><link>https://a.com/x</link><pubDate>Tue, 29 Dec 2026 10:00:00 GMT</pubDate></item></rss>'
        client = mock.Mock()
        client.get.side_effect = lambda url: feed if "good" in url else 1 / 0
        sources = [{**self.source, "id": n, "url": f"https://{n}.com"} for n in ("good", "bad")]
        with tempfile.TemporaryDirectory() as folder:
            items, report = fetch.fetch_all(sources, RULES, client, folder, NOW)
            self.assertEqual((len(items), [r["status"] for r in report]), (1, ["成功", "失败"]))
            _, report = fetch.fetch_all(sources[:1], RULES, client, folder, NOW + timedelta(hours=1))
            self.assertEqual(report[0]["status"], "缓存")

    def test_page_text_respects_robots_and_failures(self):
        client = mock.Mock()
        client.allowed.side_effect = lambda url: "no" not in url
        client.get.return_value = f"<nav><p>menu</p></nav><p>{TEXT}</p>"
        items = [item(text="", url="https://yes.com/1"), item(text="", url="https://no.com/1")]
        with tempfile.TemporaryDirectory() as folder:
            fetch.fill_text(items, RULES, client, folder)
        self.assertEqual(items[0]["text"], TEXT.strip())
        self.assertEqual((items[1]["text"], items[1]["text_note"]), ("", "robots.txt 不允许"))

    def test_repeated_paragraph_is_dropped(self):
        pair = [{**item(text=f"Subscribe now\nBody {n}"), "text_from": "page"} for n in (1, 2)]
        fetch.drop_boilerplate(pair)
        self.assertEqual([i["text"] for i in pair], ["Body 1", "Body 2"])


class Scoring(unittest.TestCase):
    def test_dedupe_merges_same_url_and_heat(self):
        heat = {"hacker_news": {"points": 9, "comments": 1, "url": ""}}
        got = score.dedupe([item(url="https://www.a.com/1/?utm_source=x"), item(source="Hacker News", authority=0.4, heat=heat)])
        self.assertEqual((len(got), got[0]["source"], got[0]["heat"]), (1, "A", heat))

    def test_cross_source_by_topic_and_by_link(self):
        filler = [item(title=f"Unrelated topic {n} zebra{n}", url=f"https://f.com/{n}", source="F", text=f"word{n} thing{n}") for n in range(6)]
        got = scored(item("Senate passes chip export bill", text="x"), item("Chip export bill clears Senate", "https://b.com/1", "B", text="y"),
                     item("Weekly notes", "https://c.com/1", "C", "newsletter", text="z", links=["https://d.com/1"]), item("Robot demo", "https://d.com/1", "D", text="q"), *filler)
        self.assertEqual(got["Senate passes chip export bill"]["also_reported_by"], ["B"])
        self.assertEqual(got["Robot demo"]["also_reported_by"], ["C"])
        self.assertEqual(got["Unrelated topic 0 zebra0"]["score_parts"]["cross_source"], 0)

    def test_community_repost_is_not_independent_report(self):
        got = scored(item("Senate passes chip export bill", text="x"), item("Senate passes chip export bill today", "https://b.com/1", "Hacker News", "community", text="y"))
        self.assertEqual(got["Senate passes chip export bill"]["also_reported_by"], [])

    def test_heat_grows_and_is_capped(self):
        value = lambda n: score.heat(item(heat={"hacker_news": {"points": n, "comments": 0}}), RULES["score"])
        self.assertLess(value(10), value(100))
        self.assertEqual((value(0), value(99999)), (0, 1))

    def test_authority_and_recency(self):
        got = scored(item("Official", "https://a.com/o", authority=1.0), item("Digest", "https://a.com/d", authority=0.4), item("Older", "https://a.com/e", authority=1.0, hours=40))
        self.assertGreater(got["Official"]["score"], got["Digest"]["score"])
        self.assertGreater(got["Official"]["score_parts"]["recency"], got["Older"]["score_parts"]["recency"])

    def test_threshold_splits_pools(self):
        hot = {"hacker_news": {"points": 900, "comments": 300}}
        got = scored(item("Hot", "https://a.com/h", heat=hot), item("Quiet", "https://a.com/q", authority=0.4))
        self.assertEqual((got["Hot"]["pool"], got["Quiet"]["pool"]), ("重点关注", "值得关注"))


class Editing(unittest.TestCase):
    def setUp(self):
        self.items = [{**item(f"Story {n}", f"https://s.com/{n}", f"S{n}"), "id": f"c{n}", "score": 50, "pool": "重点关注", "also_reported_by": [], "score_parts": {}} for n in range(8)]
        self.items[7]["text"] = "short"
        rule = RULES["select"]
        self.selection = {"themes": [{"domain": rule["domains"][n], "angle": rule["angles"][n], "focus": "f", "item_ids": [f"c{2*n}", f"c{2*n+1}"]} for n in range(2)], "briefs": ["c6"], "shortfall_reason": "候选不足"}
        self.articles = {"themes": [{"title": "标题", "paragraphs": [{"text": "事" * 300, "refs": t["item_ids"]}]} for t in self.selection["themes"]], "briefs": [{"id": "c6", "title": "快讯", "text": "事" * 40}]}

    def reject(self, message, history=()):
        with self.assertRaisesRegex(edit.RuleError, message):
            edit.check_selection(self.selection, self.items, list(history), RULES)

    def reject_article(self, message):
        with self.assertRaisesRegex(edit.RuleError, message):
            edit.check_articles(self.articles, self.selection, self.items, RULES)

    def test_valid_result_passes(self):
        edit.check_selection(self.selection, self.items, [], RULES)
        self.assertEqual(edit.check_articles(self.articles, self.selection, self.items, RULES), [])

    def test_domain_must_differ(self):
        self.selection["themes"][1]["domain"] = self.selection["themes"][0]["domain"]
        self.reject("domain 重复")

    def test_theme_needs_two_publishers(self):
        self.items[1]["publisher"] = self.items[0]["publisher"]
        self.reject("来源不足")

    def test_short_text_cannot_be_written(self):
        self.selection["briefs"] = ["c7"]
        self.reject("正文太短")

    def test_recent_theme_cannot_repeat(self):
        self.reject("近几期已用过", [{"date": "2026-12-28", "themes": [{"sources": [{"url": "https://s.com/0"}]}]}])

    def test_fewer_themes_need_reason(self):
        self.selection["shortfall_reason"] = ""
        self.reject("说明原因")

    def test_article_rules(self):
        base = copy.deepcopy(self.articles)
        for text, message in (("事" * 299 + "炸裂", "禁用词"), ("事" * 299 + "网友", "未抓取的反应"), ("事" * 20, "字数"), ("事" * 300 + "one two three four five six seven eight nine ten eleven twelve thirteen", "搬运")):
            self.articles = copy.deepcopy(base)
            self.articles["themes"][0]["paragraphs"][0]["text"] = text
            self.reject_article(message)

    def test_out_of_scope_item_is_rejected_and_hidden(self):
        self.items[0]["title"] = "Trump comments on chips"
        self.reject("超出内容范围")
        self.assertNotIn("Trump", edit.select_prompt(self.items, [], RULES))
        self.assertFalse(edit.listable(self.items[0], RULES))

    def test_out_of_scope_words_block_title_body_and_brief(self):
        base = copy.deepcopy(self.articles)
        for place in ("title", "body", "brief"):
            self.articles = copy.deepcopy(base)
            if place == "title":
                self.articles["themes"][0]["title"] = "特朗普表态"
            elif place == "body":
                self.articles["themes"][0]["paragraphs"][0]["text"] += "涉及台海"
            else:
                self.articles["briefs"][0]["text"] += "军事冲突"
            self.reject_article("超出内容范围")

    def test_personal_claim_is_not_listed(self):
        self.assertFalse(edit.listable(item("Anthropic engineer: something"), RULES))
        self.assertTrue(edit.listable(item("The Mind of a DeepSeek Engineer"), RULES))

    def test_every_paragraph_needs_source(self):
        self.articles["themes"][0]["paragraphs"].append({"text": "事", "refs": []})
        self.reject_article("没有来源")

    def test_unknown_number_is_reported(self):
        self.articles["briefs"][0]["text"] += "共 777 个"
        self.assertIn("777", edit.check_articles(self.articles, self.selection, self.items, RULES)[0])

    def test_disclosure(self):
        self.assertIn("Anthropic", edit.disclosure("Claude X", {"t": "Anthropic 发布"}, RULES))
        self.assertEqual(edit.disclosure("Claude X", {"t": "别的"}, RULES), "")

    def test_build_without_key(self):
        with tempfile.TemporaryDirectory() as root:
            cli.save(Path(root, "config/rules.json"), RULES)
            cli.save(Path(root, "config/sources.json"), {"sources": SOURCES})
            run = Path(root, "data/runs/2026-12-29")
            self.items[0]["title"] = "<script>alert(1)</script>"
            cli.save(run / "candidates.json", {"generated_at": NOW.isoformat(), "fetched": 9, "sources": [{"status": "成功"}], "items": self.items})
            cli.save(run / "selection.json", self.selection)
            cli.save(run / "articles.json", self.articles)
            with mock.patch.dict(os.environ, {}, clear=True), mock.patch("builtins.print"):
                cli.draft(root, "2026-12-29")
                cli.build(root, "2026-12-29", "某模型")
            page = Path(root, "index.html").read_text(encoding="utf-8")
            self.assertIn("由 某模型 撰写", page)
            self.assertNotIn("<script", page)
            self.assertIn("https://s.com/6", page)
            self.assertTrue(Path(root, "archive/2026-12-29.html").exists())


class Model(unittest.TestCase):
    ENV = {"AI_DAILY_API_KEY": "test-value", "AI_DAILY_BASE_URL": "https://api.example.com/v1/", "AI_DAILY_MODEL": "m"}

    def test_missing_key(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(RuntimeError, "AI_DAILY_API_KEY"):
            llm.ask("x")

    def test_compatible_request(self):
        reply = json.dumps({"choices": [{"message": {"content": '```json\n{"a": 1}\n```'}}]}).encode()
        opener = mock.Mock(return_value=io.BytesIO(reply))
        with mock.patch.dict(os.environ, self.ENV, clear=True):
            self.assertEqual(llm.ask("x", opener=opener), {"a": 1})
        self.assertEqual(opener.call_args[0][0].full_url, "https://api.example.com/v1/chat/completions")


class Page(unittest.TestCase):
    def test_unsafe_link_is_not_clickable(self):
        self.assertNotIn("href", render._link("javascript:alert(1)", "x"))


if __name__ == "__main__":
    unittest.main()
