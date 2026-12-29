"""抓取英文信源，按每个源自己的频率、时效和过滤规则处理。"""
import gzip
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


class Client:
    """同一站点的两次请求之间留出间隔；被拒绝就放弃，不重试、不绕过。"""

    def __init__(self, http):
        self.http, self.last, self.robots = http, {}, {}
        self.locks = defaultdict(threading.RLock)

    def get(self, url):
        with self.locks[urlsplit(url).netloc]:
            return self._get(url)

    def _get(self, url):
        host = urlsplit(url).netloc
        wait = self.last.get(host, 0) + self.http["same_host_delay_seconds"] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(url, headers={"User-Agent": self.http["user_agent"]})
        try:
            with urllib.request.urlopen(request, timeout=self.http["timeout_seconds"]) as response:
                data = response.read(8_000_000)
                if data[:2] == b"\x1f\x8b":  # 有的站点不经协商就返回压缩内容
                    data = gzip.decompress(data)
                return data.decode("utf-8", errors="replace")
        finally:
            self.last[host] = time.monotonic()

    def allowed(self, url):
        with self.locks[urlsplit(url).netloc]:
            return self._allowed(url)

    def _allowed(self, url):
        parts = urlsplit(url)
        if parts.netloc not in self.robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                parser.parse(self.get(f"{parts.scheme}://{parts.netloc}/robots.txt").splitlines())
            except urllib.error.HTTPError as error:
                # 没有 robots.txt 视为允许，其他拒绝一律视为不允许。
                parser.allow_all = error.code in (404, 410)
                parser.disallow_all = not parser.allow_all
            except Exception:
                parser.disallow_all = True
            self.robots[parts.netloc] = parser
        return self.robots[parts.netloc].can_fetch(self.http["user_agent"], url)


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "footer", "aside", "form", "svg", "figure"}

    def __init__(self, paragraphs_only):
        super().__init__()
        self.only, self.skip, self.para, self.parts, self.links = paragraphs_only, 0, 0, [], []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "p":
            self.para = 1
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            if href.startswith("http"):
                self.links.append(canonical(href))

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "p":
            self.para = 0
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip and (self.para or not self.only):
            self.parts.append(data)


def clean_html(markup, paragraphs_only=False):
    parser = _Text(paragraphs_only)
    parser.feed(markup or "")
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line), sorted(set(parser.links))


def canonical(url):
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_") and k.lower() not in {"ref", "source"}]
    host = parts.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, parts.path.rstrip("/"), urlencode(query), ""))


def parse_time(value):
    if not value:
        return None
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _item(source, title, url, published, text="", links=(), **extra):
    return {
        "source_id": source["id"], "source": source["name"], "publisher": source["name"], "category": source["category"],
        "authority": source["authority"], "title": " ".join(unescape(title or "").split()), "url": url,
        "published_at": published.astimezone(timezone.utc).isoformat() if published else None,
        "text": text, "links": list(links), "heat": {}, **extra,
    }


def parse_rss(source, payload):
    items = []
    for node in ET.fromstring(payload.strip()).iter():
        if node.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        fields, link = {}, ""
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name == "link":
                if child.get("rel", "alternate") == "alternate":
                    link = link or child.get("href") or (child.text or "").strip()
            elif name not in fields:
                fields[name] = "".join(child.itertext())
        bodies = [clean_html(fields.get(key, "")) for key in ("encoded", "content", "description", "summary")]
        text, links = max(bodies, key=lambda body: len(body[0]))
        published = parse_time(fields.get("pubDate") or fields.get("published") or fields.get("updated"))
        if link:
            items.append(_item(source, fields.get("title"), link, published, text, links))
    return items


def parse_hacker_news(source, payload):
    items = []
    for hit in json.loads(payload)["hits"]:
        page = f"https://news.ycombinator.com/item?id={hit['objectID']}"
        item = _item(source, hit["title"], hit.get("url") or page, parse_time(hit["created_at"]), clean_html(hit.get("story_text") or "")[0])
        item["publisher"] = urlsplit(canonical(item["url"])).netloc
        item["heat"] = {"hacker_news": {"points": hit.get("points") or 0, "comments": hit.get("num_comments") or 0, "url": page}}
        items.append(item)
    return items


def parse_hf_papers(source, payload):
    items = []
    for row in json.loads(payload):
        paper = row["paper"]
        if (paper.get("upvotes") or 0) < source.get("min_upvotes", 0):
            continue
        page = f"https://huggingface.co/papers/{paper['id']}"
        item = _item(source, paper["title"], page, parse_time(row.get("publishedAt") or paper.get("publishedAt")), " ".join((paper.get("summary") or "").split()))
        item["heat"] = {"hf_papers": {"points": paper.get("upvotes") or 0, "comments": row.get("numComments") or 0, "url": page}}
        items.append(item)
    return items


PARSERS = {"rss": parse_rss, "hacker_news": parse_hacker_news, "hf_papers": parse_hf_papers}


def has_keyword(text, keywords):
    pattern = "|".join(re.escape(word) for word in keywords)
    return bool(pattern) and re.search(rf"(?<![a-z0-9])(?:{pattern})(?![a-z0-9])", text.lower()) is not None


def keep(item, source, rules, now):
    """返回 None 表示保留，否则返回过滤原因。"""
    published = parse_time(item["published_at"])
    if published is None:
        return "缺少发布时间"
    if published > now + timedelta(hours=1) or now - published > timedelta(hours=source["max_age_hours"]):
        return "超出时间范围"
    if has_keyword(item["title"], rules["filter"]["exclude"] + source.get("exclude", [])):
        return "推广或排除词"
    if not source["ai_only"]:
        # 社区条目往往只有标题，其他源再看正文开头。
        if not has_keyword(item["title"] + " " + item["text"][:300], rules["filter"]["ai_keywords"]):
            return "与 AI 无关"
    return None


def fetch_source(source, rules, client, cache_dir, now):
    row = {"id": source["id"], "name": source["name"], "category": source["category"]}
    if not source["enabled"]:
        return [], {**row, "status": "停用", "note": source.get("note", "")}
    cache = cache_dir / f"{source['id']}.json"
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else None
    if saved and now - parse_time(saved["fetched_at"]) < timedelta(hours=source["interval_hours"]):
        items, row["status"] = saved["items"], "缓存"
        row["fetched"] = saved["fetched"]
    else:
        since = int((now - timedelta(hours=source["max_age_hours"])).timestamp())
        url = source["url"].replace("{since}", str(since)).replace("{min_points}", str(source.get("min_points", 0)))
        try:
            items = PARSERS[source["kind"]](source, client.get(url))
        except Exception as error:  # 单个源失败不影响其他源
            return [], {**row, "status": "失败", "note": f"{type(error).__name__}: {error}"[:160]}
        row.update(status="成功", fetched=len(items))
        recent = [i for i in items if (parse_time(i["published_at"]) or now) > now - timedelta(days=7)]
        cache.write_text(json.dumps({"fetched_at": now.isoformat(), "fetched": len(items), "items": recent}, ensure_ascii=False), encoding="utf-8")
    passed = [item for item in items if keep(item, source, rules, now) is None]
    passed.sort(key=lambda i: (sum(h["points"] for h in i["heat"].values()), i["published_at"]), reverse=True)
    passed = passed[: source["limit"]]
    row["kept"] = len(passed)
    return passed, row


def fetch_all(sources, rules, client, cache_dir, now):
    """不同站点并行抓取，同一站点仍按间隔依次请求。"""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda source: fetch_source(source, rules, client, cache_dir, now), sources))
    return [item for items, _ in results for item in items], [row for _, row in results]


def read_page(item, minimum, client, cache_dir):
    """返回（正文，说明）。读过的页面存进缓存，重跑时不再请求。"""
    cache = Path(cache_dir) / "pages" / (hashlib.sha256(canonical(item["url"]).encode()).hexdigest()[:24] + ".txt")
    if cache.exists():
        return cache.read_text(encoding="utf-8"), ""
    try:
        if not client.allowed(item["url"]):
            return "", "robots.txt 不允许"
        text, _ = clean_html(client.get(item["url"]), paragraphs_only=True)
    except Exception as error:
        return "", f"{type(error).__name__}: {error}"[:120]
    if len(text) < minimum:
        return "", "页面正文过短"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(text, encoding="utf-8")
    return text, ""


def drop_boilerplate(items):
    """同一站点多篇文章里都出现的段落是推广或页脚，不是正文。"""
    groups = defaultdict(list)
    for item in items:
        if item["text_from"] == "page":
            groups[item["publisher"]].append(item)
    for group in groups.values():
        seen = Counter(line for item in group for line in set(item["text"].split("\n")))
        for item in group:
            item["text"] = "\n".join(line for line in item["text"].split("\n") if seen[line] == 1)


def fill_text(items, rules, client, cache_dir):
    """订阅源正文太短时，读取原文页面的段落。不允许或读取失败就保持原样。"""
    minimum = rules["text"]["min_chars"]
    short = [item for item in items if len(item["text"]) < minimum]
    for item in items:
        item["text_from"], item["lead"] = "feed", item["text"][:300]
    with ThreadPoolExecutor(8) as pool:
        batch = short[: rules["http"]["page_fetch_limit"]]
        for item, (text, note) in zip(batch, pool.map(lambda i: read_page(i, minimum, client, cache_dir), batch)):
            if text:
                item.update(text=text, text_from="page")
            else:
                item["text_note"] = note
    drop_boilerplate(items)
    return items
