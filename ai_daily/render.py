"""生成静态网页，不依赖脚本和外部资源。"""
from datetime import datetime, timedelta, timezone
from html import escape

METHOD = "https://ai-digests.pages.dev/zh/methodology.html"
HORIZON = "https://github.com/Thysrael/Horizon"
CSS = """
:root{--bg:#fff;--ink:#1a1d21;--muted:#5b636d;--line:#d9dde2;--link:#0b4f8a;--mark:#b3261e}
@media(prefers-color-scheme:dark){:root{--bg:#15181c;--ink:#e6e8eb;--muted:#a0a8b2;--line:#343a42;--link:#8ec1f0;--mark:#f0948c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.8 "Segoe UI","Microsoft YaHei","PingFang SC",sans-serif}
.page{width:min(760px,100% - 40px);margin:0 auto;padding:36px 0 56px}h1,h2,h3,p,ul,ol{margin:0;padding:0}ul,ol{list-style:none}
a{color:var(--link);text-underline-offset:3px;overflow-wrap:anywhere}a:focus-visible,summary:focus-visible{outline:2px solid var(--link);outline-offset:3px}
header{border-bottom:3px solid var(--ink);padding-bottom:18px}.brand{display:flex;justify-content:space-between;align-items:baseline;gap:16px;font-size:15px}
h1{font-size:32px;line-height:1.3}.date{margin-top:6px;font-size:18px}.meta{color:var(--muted);font-size:14px;line-height:1.7}header .meta{margin-top:6px}
.toc{margin-top:18px}.toc li{padding:4px 0}.toc a{color:var(--ink);text-decoration:none}.toc a:hover{text-decoration:underline}
article{padding:30px 0;border-bottom:1px solid var(--line)}article h2{font-size:25px;line-height:1.45;margin-top:4px;text-wrap:balance}.domain{color:var(--mark);font-size:14px;font-weight:600}
article p{margin-top:14px}.sources{margin-top:16px}.sources li{padding:2px 0}
section{margin-top:34px}section>h2{font-size:21px}.briefs li{padding:16px 0;border-bottom:1px solid var(--line)}.briefs h3{font-size:18px;line-height:1.5}
details{margin-top:28px}summary{cursor:pointer;font-weight:600}.rest li{padding:9px 0;border-bottom:1px solid var(--line);font-size:15px;line-height:1.6}
footer{margin-top:36px;border-top:3px solid var(--ink);padding-top:14px}footer p+p{margin-top:8px}
@media(max-width:560px){h1{font-size:27px}article h2{font-size:21px}}
"""


def _page(title, body):
    return f'<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title><link rel="icon" href="data:,"><style>{CSS}</style></head>\n<body><main class="page">{body}</main></body></html>\n'


def _link(url, text):
    if not url.startswith(("https://", "http://")):
        return escape(text)
    return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{escape(text)}</a>'


def _date(value):
    day = datetime.strptime(value, "%Y-%m-%d")
    return f"{day.year} 年 {day.month} 月 {day.day} 日"


def _time(value):
    moment = datetime.fromisoformat(value).astimezone(timezone(timedelta(hours=8)))
    return f"{moment.month} 月 {moment.day} 日 {moment:%H:%M}"


def _name(ref):
    """经社区发现的文章，写出原站点，并注明从哪里发现。"""
    return ref["source"] if ref["publisher"] in (ref["source"], "news.ycombinator.com") else f"{ref['publisher']}，见于 {ref['source']}"


def _source(ref):
    return f"<li>{escape(_name(ref))}，{_link(ref['url'], ref['title'])}</li>"


def render_issue(issue, prefix):
    count = issue["counts"]
    toc = "".join(f'<li><a href="#t{n}">{n}. {escape(t["title"])}</a></li>' for n, t in enumerate(issue["themes"], 1))
    themes = "".join(
        f'<article id="t{n}"><p class="domain">{escape(t["domain"])}</p><h2>{escape(t["title"])}</h2>'
        + "".join(f"<p>{escape(p['text'])}</p>" for p in t["paragraphs"])
        + f'<ul class="sources meta">{"".join(_source(s) for s in t["sources"])}</ul></article>'
        for n, t in enumerate(issue["themes"], 1)
    )
    briefs = "".join(f'<li><h3>{escape(b["title"])}</h3><p>{escape(b["text"])}</p><p class="meta">{escape(_name(b["source"]))}，{_link(b["source"]["url"], "阅读原文")}</p></li>' for b in issue["briefs"])
    rest = "".join(f'<li>{_link(o["url"], o["title"])}<br><span class="meta">{escape(_name(o))}，{o["score"]:.0f} 分，{escape(o["pool"])}{"，正文不足" if o["title_only"] else ""}</span></li>' for o in issue["others"])
    short = f'<p class="meta">{escape(issue["shortfall_reason"])}</p>' if issue["shortfall_reason"] else ""
    body = f"""
<header><div class="brand"><h1>AI 情报日报</h1><a href="{prefix}archive/index.html">往期</a></div>
<p class="date">{_date(issue['date'])}</p>
<p class="meta">{count['sources']} 个英文信源，{count['candidates']} 条候选，约 {issue['minutes']} 分钟读完。由 {escape(issue['writer'])} 撰写。{escape(issue["disclosure"])}</p>
<ol class="toc">{toc}</ol>{short}</header>
{themes}
<section><h2>快讯</h2><ul class="briefs">{briefs}</ul></section>
<details><summary>其余 {len(issue['others'])} 条候选</summary><p class="meta">按分数排列，只列原标题，内容未经核实。另有 {issue["omitted"]} 条按内容范围规则没有列出。</p><ul class="rest">{rest}</ul></details>
<footer class="meta"><p>抓取时间为北京时间 {_time(issue['generated_at'])}。分数由程序计算，只表示值得关注的程度。文章由 AI 撰写，可能有理解偏差，请以原文为准。</p>
<p>个人项目，不接受商业合作内容。筛选与写作规则参考{_link(METHOD, '《AI资讯速览》方法论')}，工程思路参考 {_link(HORIZON, 'Horizon')}。</p></footer>"""
    return _page(f"AI 情报日报 {issue['date']}", body)


def render_archive(issues):
    rows = "".join(f'<li><a href="{escape(i["date"])}.html">{_date(i["date"])}</a><br><span class="meta">{escape("；".join(t["title"] for t in i["themes"]))}</span></li>' for i in issues)
    return _page("往期 AI 情报日报", f'<header><div class="brand"><h1>往期</h1><a href="../index.html">最新一期</a></div></header><ul class="rest">{rows}</ul>')
