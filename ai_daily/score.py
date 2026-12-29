"""合并重复条目，并按四个维度评分。"""
import hashlib
import math
import re
from collections import Counter

from .fetch import canonical, parse_time

STOP = set("a an the and or of to in on for with from by at as is are was were be it its this that how why what when who will can into about over after new now more than your you we i our their his her not no has have says said".split())


def tokens(text):
    words = re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", text.lower().replace("’s", "").replace("'s", ""))
    # 去掉词尾的 s，让单复数算同一个词。
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words if w not in STOP}


def vectors(items, lead_chars):
    """标题里的词权重为 2，导语里的词权重为 1，再乘以在当天候选里的稀有程度。"""
    titles = [tokens(item["title"]) for item in items]
    leads = [tokens(item["text"][:lead_chars]) for item in items]
    seen = Counter(word for title, lead in zip(titles, leads) for word in title | lead)
    result = []
    for title, lead in zip(titles, leads):
        vector = {w: (2 if w in title else 1) * math.log((1 + len(items)) / seen[w]) for w in title | lead}
        size = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        result.append({w: v / size for w, v in vector.items()})
    return titles, result


def dedupe(items):
    """同一网址只留一条：正文归属取权威度最高的源，热度合并。"""
    merged = {}
    for item in items:
        key = canonical(item["url"])
        old = merged.get(key)
        if old is None:
            merged[key] = item
            continue
        best, other = (item, old) if item["authority"] > old["authority"] else (old, item)
        best["heat"] = {**other["heat"], **best["heat"]}
        best["links"] = sorted(set(best["links"]) | set(other["links"]))
        if len(other["text"]) > len(best["text"]):
            best["text"] = other["text"]
        merged[key] = best
    return list(merged.values())


def related(items, rule):
    """找出报道同一事件的条目：标题和导语相近，或正文直接链接到对方。"""
    links = [set(item["links"]) for item in items]
    keys = [canonical(item["url"]) for item in items]
    titles, weights = vectors(items, rule["lead_chars"])
    found = [set() for _ in items]
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            close = sum(v * weights[j].get(w, 0.0) for w, v in weights[i].items())
            alike = close >= rule["similarity"] and len(titles[i] & titles[j]) >= rule["min_shared_title_words"]
            if keys[i] in links[j] or keys[j] in links[i] or alike:
                found[i].add(j)
                found[j].add(i)
    return found


def cross_source(count, steps):
    return steps[min(count, len(steps) - 1)]


def heat(item, rule):
    best = 0.0
    for channel, value in item["heat"].items():
        amount = value["points"] + rule["comment_weight"] * value["comments"]
        best = max(best, math.log1p(amount) / math.log1p(rule["heat_full"][channel]))
    return min(1.0, best)


def recency(item, now, rule, max_age=72):
    age = (now - parse_time(item["published_at"])).total_seconds() / 3600
    full = rule["recency_full_hours"]
    return 1.0 if age <= full else max(0.0, 1 - (age - full) / (max_age - full)) * 0.5


def score_all(items, rules, now):
    rule = rules["score"]
    weights = rule["weights"]
    neighbours = related(items, rule)
    for index, item in enumerate(items):
        # 社区转发算热度，不算独立报道。
        others = {items[j]["source"] for j in neighbours[index] if items[j]["category"] != "community"} - {item["source"]}
        parts = {
            "cross_source": weights["cross_source"] * cross_source(len(others), rule["cross_source_steps"]),
            "heat": weights["heat"] * heat(item, rule),
            "authority": weights["authority"] * item["authority"],
            "recency": weights["recency"] * recency(item, now, rule),
        }
        item["also_reported_by"] = sorted(others)
        item["score_parts"] = {name: round(value, 1) for name, value in parts.items()}
        item["score"] = round(sum(parts.values()), 1)
        item["pool"] = "重点关注" if item["score"] >= rule["threshold"] else "值得关注"
    items.sort(key=lambda item: (-item["score"], item["title"]))
    for item in items:  # 编号由网址决定，重跑时不变
        item["id"] = "c" + hashlib.sha256(canonical(item["url"]).encode()).hexdigest()[:6]
    return items
