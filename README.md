# AI 情报日报

从英文一手信源里筛选值得关注的 AI 消息，写成约 5 分钟读完的中文日报，每条都能点回原文。

- 在线阅读：https://hilannes.github.io/ai-daily-digest/
- 参考：筛选与写作规则参考[《AI资讯速览》方法论](https://ai-digests.pages.dev/zh/methodology.html)，工程思路参考 [Horizon](https://github.com/Thysrael/Horizon)

## 想解决的问题

中文 AI 资讯大多由英文消息转述而来。几经转手，标题越写越夸张，推广内容也不容易分辨。一手消息其实都是公开的，只是散在二十多个地方，很难每天逐个去看。

这份日报直接读英文信源，用固定的规则筛选，只转述事实，不加评论。它适合想先知道发生了什么，再自己判断的读者。

## 信源

全部使用英文信源，共 23 个，每个源单独设置抓取间隔、时效和过滤词。

| 类别 | 信源 |
|---|---|
| 公司博客 | OpenAI、Google AI、Google DeepMind、Meta Engineering、NVIDIA、Microsoft Research、Hugging Face、GitHub |
| 科技媒体 | MIT Technology Review、The Verge、TechCrunch、Ars Technica、Wired、404 Media |
| 社区与论文 | Hacker News、Hugging Face Papers |
| Newsletter | Import AI、Ben's Bites、Latent Space、Interconnects、AI as Normal Technology、One Useful Thing |
| 独立博客 | Simon Willison |

## 筛选

每条消息按四个维度计分，满分 100：

| 维度 | 满分 | 怎么算 | 为什么 |
|---|---|---|---|
| 多源交叉验证 | 35 | 有几个独立信源在报道同一件事 | 最可靠的重要性信号，只有一家提到，可能只是那一家看重 |
| 社区热度 | 25 | Hacker News 的点赞和评论，论文的投票 | 反映从业者的关注程度 |
| 来源权威度 | 25 | 官方公告和一线媒体高于汇总类 Newsletter | 离事实更近 |
| 时效性 | 15 | 24 小时内最高，之后逐步下降 | 避免旧闻占位 |

45 分及以上进入“重点关注”，其余进入“值得关注”。两部分都会参加选题，分数只作参考。

## 选题与写作

分数回答哪条更重要，选题回答今天讲什么。大模型从全部候选里选出 3 个主题：

- 三个主题领域不同，写法也错开；
- 每个主题综合至少两个站点的材料，不复述单条新闻；
- 对照近 5 期的内容，避免重复。

没有选上但值得知道的，写成快讯。文章用新闻体，不用情绪化的标题，每篇列出全部原文链接。

成稿后，程序会检查领域、来源、字数、禁用词和数字，不合格就不生成网页。正文太短的消息只列标题，不写摘要。

## 人做什么

人只调整规则，不修改内容。信源、权重和写作要求由人制定，选什么、怎么写由规则和模型决定。某一期出了问题，就回头改规则，再重新生成。日报不接受商业合作内容。

规则与代码的对应见 [docs/methodology.md](docs/methodology.md)。

## 运行

需要 Python 3.11 或更高版本，没有第三方依赖。

使用 OpenAI 兼容接口时，先设置环境变量 `AI_DAILY_API_KEY`、`AI_DAILY_BASE_URL`、`AI_DAILY_MODEL`：

```
python -m ai_daily run
```

不使用接口时，分三步完成：

```
python -m ai_daily prepare
python -m ai_daily draft
python -m ai_daily build --writer 模型名称
```

`prepare` 和 `draft` 会在 `data/runs/日期/` 下生成提示词，交给任意大模型，把返回的 JSON 存为同目录的 `selection.json` 和 `articles.json`，再运行下一步。

运行测试：`python -m unittest`

## 目录

| 位置 | 内容 |
|---|---|
| `ai_daily/` | 抓取、评分、选题写作和网页生成 |
| `config/` | 信源和规则 |
| `data/issues/` | 各期数据 |
| `index.html`、`archive/` | 最新一期和往期 |
| `docs/` | 规则说明 |
| `tests/` | 测试 |

## 局限

- **只看英文信源**：国内公司的重要发布大多能覆盖到，但面向国内市场的产品更新和政策细节会漏掉。
- **由 AI 撰写**：可能误解原文，也不会采访求证，所以每条都附原文链接。
- **评分有偏向**：规则看重热度和机构权威，小团队的好工作和冷门方向容易被低估。
- **不追踪后续**：内容反映发布时的情况，之后有更正或反转，不会回头修改。
- **个人项目**：没有编辑团队，也没有多人交叉审核。

## 许可

代码借助 Claude Code 完成，采用 [MIT 许可](LICENSE)。日报引用的文章版权归原作者。
