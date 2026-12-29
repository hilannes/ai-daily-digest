"""命令行入口。

有密钥：run
无密钥：prepare -> 外部模型写 selection.json -> draft -> 外部模型写 articles.json -> build
"""
import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import edit, llm
from .config import ROOT, load
from .fetch import Client, fetch_all, fill_text
from .render import render_archive, render_issue
from .score import dedupe, score_all

BEIJING = timezone(timedelta(hours=8))


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
    Path(path).write_text(text, encoding="utf-8")


def history(root, date, count):
    files = sorted(p for p in (Path(root) / "data" / "issues").glob("*.json") if p.stem < date)
    return [read(p) for p in files[-count:]]


def prepare(root, date, now):
    sources, rules = load(root)
    client = Client(rules["http"])
    cache = Path(root) / "data" / "cache"
    raw, report = fetch_all(sources, rules, client, cache, now)
    # 先评分，再按分数从高到低补正文，把有限的页面请求留给更重要的条目。
    items = fill_text(score_all(dedupe(raw), rules, now), rules, client, cache)
    # 正文补齐后重新评分，只有一句导语的条目这时才能判断是否与别家报道同一件事。
    items = score_all(items, rules, now)
    folder = Path(root) / "data" / "runs" / date
    fetched = sum(row.get("fetched", 0) for row in report)
    save(folder / "candidates.json", {"date": date, "generated_at": now.isoformat(), "fetched": fetched, "kept": len(raw), "sources": report, "items": items})
    save(folder / "select_prompt.md", edit.select_prompt(items, history(root, date, rules["select"]["history_issues"]), rules))
    for row in report:
        print(f"{row['status']}  {row['name']}  {row.get('kept', '-')}/{row.get('fetched', '-')}  {row.get('note', '')}")
    print(f"候选 {len(items)} 条，重点关注 {sum(i['pool'] == '重点关注' for i in items)} 条，正文够用 {sum(edit.usable(i, rules) for i in items)} 条")
    return folder


def draft(root, date):
    _, rules = load(root)
    folder = Path(root) / "data" / "runs" / date
    items = read(folder / "candidates.json")["items"]
    selection = edit.check_selection(read(folder / "selection.json"), items, history(root, date, rules["select"]["history_issues"]), rules)
    save(folder / "write_prompt.md", edit.write_prompt(selection, items, rules))
    return folder


def build(root, date, writer):
    _, rules = load(root)
    folder = Path(root) / "data" / "runs" / date
    run, selection, articles = (read(folder / f"{name}.json") for name in ("candidates", "selection", "articles"))
    items = run["items"]
    edit.check_selection(selection, items, history(root, date, rules["select"]["history_issues"]), rules)
    notes = edit.check_articles(articles, selection, items, rules)
    by_id = {i["id"]: i for i in items}
    ref = lambda x: {"id": x, **{k: by_id[x][k] for k in ("title", "url", "source", "publisher", "published_at", "score", "score_parts", "pool")}}
    used = {x for t in selection["themes"] for x in t["item_ids"]} | set(selection["briefs"])
    issue = {
        "date": date, "disclosure": edit.disclosure(writer, articles, rules), "generated_at": run["generated_at"], "writer": writer, "minutes": edit.minutes(articles, rules),
        "counts": {"sources": sum(r["status"] in ("成功", "缓存") for r in run["sources"]), "fetched": run["fetched"], "candidates": len(items), "focus": sum(i["pool"] == "重点关注" for i in items)},
        "themes": [{"domain": t["domain"], "angle": t["angle"], **a, "sources": [ref(x) for x in t["item_ids"]]} for t, a in zip(selection["themes"], articles["themes"])],
        "briefs": [{**b, "source": ref(b["id"])} for b in articles["briefs"]],
        "others": [{**ref(i["id"]), "title_only": not edit.usable(i, rules)} for i in items if i["id"] not in used and edit.listable(i, rules)],
        "omitted": sum(i["id"] not in used and not edit.listable(i, rules) for i in items),
        "shortfall_reason": selection.get("shortfall_reason", ""),
    }
    save(Path(root) / "data" / "issues" / f"{date}.json", issue)
    issues = [read(p) for p in sorted((Path(root) / "data" / "issues").glob("*.json"), reverse=True)]
    save(Path(root) / "archive" / f"{date}.html", render_issue(issue, "../"))
    save(Path(root) / "archive" / "index.html", render_archive(issues))
    save(Path(root) / "index.html", render_issue(issues[0], ""))
    for note in notes:
        print("待核对：" + note)
    print(f"已生成 {date} 一期，约 {issue['minutes']} 分钟读完")
    return issue


def run(root, date, now):
    _, _, model = llm.settings()
    folder = prepare(root, date, now)
    save(folder / "selection.json", llm.ask((folder / "select_prompt.md").read_text(encoding="utf-8")))
    draft(root, date)
    save(folder / "articles.json", llm.ask((folder / "write_prompt.md").read_text(encoding="utf-8")))
    return build(root, date, model)


def main(argv=None):
    now = datetime.now(timezone.utc)
    parser = argparse.ArgumentParser(prog="ai_daily", description="AI 情报日报")
    parser.add_argument("step", choices=["run", "prepare", "draft", "build"])
    parser.add_argument("--date", default=now.astimezone(BEIJING).strftime("%Y-%m-%d"), help="期号，默认北京时间今天")
    parser.add_argument("--writer", default=os.environ.get("AI_DAILY_MODEL", ""), help="build 时注明由哪个模型撰写")
    args = parser.parse_args(argv)
    try:
        datetime.strptime(args.date, "%Y-%m-%d")
        if args.step == "run":
            run(ROOT, args.date, now)
        elif args.step == "prepare":
            print(f"请让模型按 {prepare(ROOT, args.date, now) / 'select_prompt.md'} 写回同目录的 selection.json")
        elif args.step == "draft":
            print(f"请让模型按 {draft(ROOT, args.date) / 'write_prompt.md'} 写回同目录的 articles.json")
        elif not args.writer:
            parser.error("build 需要用 --writer 注明撰写模型")
        else:
            build(ROOT, args.date, args.writer)
    except (edit.RuleError, RuntimeError, ValueError, FileNotFoundError) as error:
        print(f"未完成：{error}")
        return 1
    return 0
