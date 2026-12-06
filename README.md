# 知乎开放平台数据获取（热榜 / 个人回答 / 参与话题）

基于 conda 环境 `zhihu_env`（Python 3.12）。HTTP 层一律用标准库 `urllib`，配置解析依赖 PyYAML；不依赖任何浏览器自动化。

```bash
conda activate zhihu_env && pip install -r requirements.txt
```

接口来自本目录下的开放平台文档，已替换掉旧的 Cookie 方案：现在统一走
`https://developer.zhihu.com`，`Authorization: Bearer <access_secret>` + 秒级 `X-Request-Timestamp`。

```
raw_py/
├─ config.py            # 读取 config.yaml，凭据优先级与脱敏
├─ zhihu_api.py         # 开放平台客户端：信封解析、错误码分类、分页、字段归一化
├─ exporter.py          # 导出 JSON / CSV(utf-8-sig) / Markdown
├─ cli.py               # hot / answers / topics / whoami
├─ topics_extract.py    # 问题页话题标签的解析与合并（配合浏览器采集）
├─ topic_counter.py     # 从 JSON 的 href 抓取话题并统计次数
├─ user_content_topics.py  # 我的创作内容 + 每条对应的话题（纯 HTTP，无浏览器）
├─ topic_qa.py          # 话题 → 推荐问题 → 回答，交替展示（额度敏感）
├─ weekly_report.py     # 一周话题汇总：真实数据 + 直答 API 归类
├─ config.example.yaml  # 配置模板
└─ requirements.txt     # PyYAML
```

## 1. 配置

```bash
copy config.example.yaml config.yaml
```

```yaml
zhihu:
  access_secret: "<your_access_secret>"   # 开放平台控制台获取
  oauth_token: ""                         # 可选，查他人已授权数据时发送 X-OAuth-Token
  cookie: "<从 DevTools Network 复制的完整 Cookie 请求头>"  # 站内话题页只读抓取用，敏感
  base_url: "https://developer.zhihu.com"
  timeout: 20
  max_retries: 3
  retry_backoff: 2
  delay: 0.5
export:
  out_dir: "data"
  formats: [json, csv, md]
```

凭据优先级：**`--access-secret` > 环境变量 `ZHIHU_ACCESS_SECRET` > `config.yaml`**。
站内话题页 Cookie 优先级：**`--cookie` > 环境变量 `ZHIHU_COOKIE` > `config.yaml`**。
`config.yaml` 已在 `.gitignore` 里；占位符（`<...>`、`your_access_secret`、`your_cookie`）或空串视为未配置，避免拿模板值发请求。

> 本项目不采集、不读取、不存储用户的浏览/阅读历史。原先的历史记录采集链路已整体下线并归档到 `archive/`（不维护、不被任何模块调用）。

终端里的凭据默认脱敏（`sk_l******3456`），需要看明文加 `--show-secret`。

## 2. 用法

```bash
conda activate zhihu_env

python cli.py whoami              # 校验凭据，打印内容总数
python cli.py hot                 # 热榜，默认 30 条（接口上限 30）
python cli.py answers --max 50    # 我的回答，默认 50 条
python cli.py answers --max 0     # 全部回答（自动翻页）
python cli.py topics              # 参与过的话题汇总 + 统计
python cli.py topics --kind answer
```

通用参数（写在子命令前后都行）：`--config`、`--access-secret`、`--oauth-token`、`--out`、`--format`、`--no-save`、`-q`。

导出默认按 `config.yaml` 的 `export` 段，在 `data/` 下生成 `<命令>_<时间戳>.json/.csv/.md`；`topics` 额外写一份 `_summary.json`。

## 3. 三个命令对应的文档接口

| 命令 | 接口 | 关键参数 |
| --- | --- | --- |
| `hot` | `GET /api/v1/content/hot_list` | `Limit`（默认 30，最大 30，越界服务端回退 30） |
| `answers` | `GET /api/v1/user/contents` | `ContentType=answer`、`Offset`、`Limit`（最大 50）、`SortField`、`SortOrder` |
| `topics` | 同上两次调用 | `ContentType=answer` + `ContentType=question`，按标题合并去重 |

**关于“参与过的话题”**：开放平台返回的 `ContentItem` 没有 topic 字段，能拿到的最细粒度是“问题”——回答过的问题（`ContentType=answer`，`Title` 就是问题标题）和自己提出的问题（`ContentType=question`）。所以 `topics` 做的是这两类合并，`participation` 列出 `answered`/`asked`，并把同一问题的点赞、评论、收藏累加。终端末尾另给一份按内容类型统计的概览。

字段归一化后：`CreatedAt` 时间戳转 `YYYY-MM-DD HH:MM:SS`，`Summary` 去 HTML 标签与实体，CSV 用 `utf-8-sig`（Excel 双击不乱码）。

## 4. 推荐问题与话题（额度敏感）

问题推荐走 `GET /api/v1/user/question_recommendations`，「问题发现」额度每天 100 次（未实名 10 次）。
因此 `recommend_questions()` **只发一次请求**：

- `request(..., retry=False)`：失败直接抛出，不自动重发，避免一次误配置烧掉多次额度；
- 断言本次调用增量 `> max_calls`（默认 1）即报错；
- `Query` 留空表示按账号画像推荐（文档明确：传空串会被判 10001，所以空值不发送该参数）。

```python
rows = zh.recommend_questions(count=5)        # 只调一次
```

同一额度下的回答接口 `question_answers()` 遵循同样的约束。把两者串起来按话题出问答的
命令行工具见 4.3。

话题不在开放平台里：`content_detail` 只返回正文，且**匿名** HTTP 取问题页会 403 与登录墙。
带上登录 Cookie 后站内通道即可用（见 4.2 的纯 HTTP 实现）。下面这条是历史路径：
浏览器渲染后读 DOM（问题标题下方的 `a[href*="/topic/"]`），对应的采集实现
`user_topics.py` 已归档到 `legacy/`，此处只保留 `topics_extract.py` 的离线合并用法：

```bash
python topics_extract.py --merge data/recommendations_browser_raw.json \
                        --rows data/recommendations_<时间戳>.json \
                        --out data/recommendations_with_topics.json \
                        --md  data/recommendations_with_topics.md
```

`topics_extract.py` 只做纯解析与合并：剥离话题卡片的「94% 知友推荐 · 1.1 万人评价」噪声、去零宽字符、按 `topic_id`（无 ID 时按名称）去重、逐问题标记 `ok / empty / missing`。

### 4.1 任意 JSON 的话题统计

`topic_counter.py` 从任意 JSON 中找出含 `href` / `url` / `Url` 的记录，用纯 HTTP
请求对应的问题页 / 回答页 / 文章页，解析 HTML 中 `data-zop-question` 属性里的
`topics` 并统计次数。问题页与回答页归到同一个问题，避免重复计数。

```bash
# JSON 文件（任意含 href/url 的导出结果，例如 data/recommendations_<时间戳>.json）
python topic_counter.py data/recommendations_20261205_090322.json \
  --out data/topics_count.json --md data/topics_count.md

# 标准输入
Get-Content data/recommendations_20261205_090322.json -Raw | python topic_counter.py --stdin

# 直接传 JSON 字符串
python topic_counter.py --json '[{"href":"https://www.zhihu.com/question/1"}]'
```

不使用 Chrome / DrissionPage。Cookie 从 `config.yaml` 的 `zhihu.cookie` 读取，
也可用 `--cookie` 或 `ZHIHU_COOKIE` 覆盖。页面话题缓存在 `data/topic_cache.json`，
重跑不会重复请求同一页面；`--retry-failed` 只重试上次失败的页面。

作为库调用时可直接传 Python 对象：

```python
import topic_counter as tc
report = tc.analyze_data(rows, source="recommendations")
print(report["topic_counts"])
```

### 4.2 我的创作内容 + 对应话题（纯 HTTP）

`user_content_topics.py` 把「内容清单」和「话题标签」两件事串起来，全程 `urllib`，
不启动 Chrome / DrissionPage / Playwright：

```bash
python user_content_topics.py                     # 本人全部内容 + 话题
python user_content_topics.py --types answer --max-items 50
python user_content_topics.py --since 2026-11-01  # 只处理该日期之后的创作
python user_content_topics.py --no-topics         # 只出内容清单
python user_content_topics.py --offline content_topics/content_topics_xxx.json \
       --cache content_topics/topic_cache.json --no-topics   # 用缓存离线重算
python user_content_topics.py --oauth-token <token>          # 已授权用户的公开创作
```

**内容清单**走 `GET /api/v1/user/contents`，默认 `ContentType=all`（一次翻页即覆盖
回答/文章/视频/想法/问题，请求次数最少；显式 `--types` 才逐类拉取），只认
`Paging.IsEnd` / `Paging.NextOffset`。不传 `X-OAuth-Token` 是本人数据，传了就是该
OAuth 凭证对应的已授权用户，开放范围与 `user_content.md` 一致。

**话题**不在开放平台里（`ContentItem` 无 topic 字段，`content_detail` 只返回正文），
因此按内容类型走站内只读 HTTP，逐级回退并记录命中来源：

| 类型 | 取数顺序 |
| --- | --- |
| answer | `api/v4/answers/{id}?include=question.topics` → 回答页 `data-zop-question` → `meta keywords` |
| question | 问题页 `data-zop-question` → `js-initialData` → `meta keywords` |
| article | 文章页 `js-initialData` 的 `topics` → `meta keywords` |
| pin | 想法页 `js-initialData` 的 topics → 正文 `#话题` 标签 |
| zvideo | 视频页 `js-initialData` → `meta keywords` |

回答走 api/v4 一次就能拿到话题（含话题 ID），比抓整页 HTML 省得多；页面只在接口
没给出话题时才请求。站内通道需要登录态，Cookie 同样取自 `zhihu.cookie`（可用
`--cookie` / `ZHIHU_COOKIE` 覆盖），匿名请求会被 403 拦截。

逐条状态分四种：`ok`（取到话题）、`empty`（内容本身没挂话题标签）、`error`
（请求失败或被风控拦截）、`unsupported`（链接无法定位内容页）。话题按内容页缓存在
`<out-dir>/topic_cache.json`，重跑不重复请求，`--fresh` 强制重取。

落盘 `content_topics/content_topics_<时间戳>.{json,csv,md}`：Markdown 含话题分布
（次数、涉及内容类型、话题 ID）与逐条明细（话题、取值来源、状态），CSV 用
`utf-8-sig`。离线用例见 `tests/test_user_content_topics.py`（44 个，全部注入假响应，
不访问网络）。

### 4.3 话题 → 推荐问题 → 回答（交替展示）

`topic_qa.py` 给定话题，取该话题下的推荐问题，再取每个问题的回答摘要，按
「问题 → 回答1 → 回答2 …」交替输出，而不是把问题堆在前面、回答堆在后面。
两个接口都来自开放平台文档：

| 步骤 | 接口 | 文档 |
| --- | --- | --- |
| 取推荐问题 | `GET /api/v1/user/question_recommendations` | `question_recommand.md` |
| 取问题回答 | `GET /api/v1/content/question_answers` | `question_answer.md` |

```bash
python topic_qa.py 人工智能 大模型            # 两个话题，各 4 个问题
python topic_qa.py --topics-file topics.txt  # 每行一个话题（与命令行话题合并）
python topic_qa.py 人工智能 --answers 3 --budget 20
python topic_qa.py --profile                 # 不传话题，按账号画像推荐
python topic_qa.py 人工智能 --out d:/qa      # 指定落盘目录
python topic_qa.py 人工智能 --dry-run        # 只打印计划与额度预算，不调接口
```

**额度是这个模块的核心约束。**两个接口共用「问题发现」额度（默认每租户每日 100 次，
未实名 10 次），与创作类接口的额度相互独立。因此：

- 每个话题只调推荐接口 **1 次**，每个问题只调回答接口 **1 次**（只取第一页，不自动翻页）；
- 一个话题最多消耗 `1 + 问题数` 次，默认即 `1 + 4 = 5` 次；
- 底层 `recommend_questions()` / `question_answers()` 均为 `retry=False`，失败不自动重发，
  并断言单次调用数不超过 `max_calls`，防止被误改成循环；
- `--budget` 是总调用次数兜底，耗尽即停，未处理的话题记入 `skipped_topics` 并在报告里标明；
- `--dry-run` 先算最坏消耗（`plan_budget()`）再决定是否真调，适合试参数。

**失败是局部的，不会中断整批**：推荐失败则该话题标记 `error`（拿不到问题自然无法查回答），
单个问题失败只写进该问题的 `error`，其余问题照常继续。错误按异常类型标注为
鉴权失败 / 参数错误 / 频率额度超限 / 额度耗尽 / 风控拒绝。

话题输入经 `normalize_topics()` 归一化：接受字符串或列表，按中英文逗号和换行拆分、
去重、丢弃空白项——文档明确 `Query` 传空串会被判 10001，所以空话题不会被发出去。
话题列表为空且加了 `--profile` 时不发送 `Query`，即按账号画像推荐。

落盘到 `--out` 指定目录（默认 `topic_to_qa/`）：**每个话题一个 Markdown，文件名即话题名**，
同话题重跑覆盖同名文件；另存一份完整 JSON 便于复用。文件名经 `_safe_name()` 清洗，
替换 `\ / : * ? " < > |` 等非法字符、截到 60 字符、空值兜底为「未命名话题」，
同批话题清洗后撞名时自动加序号避免互相覆盖。

完整参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `topics` | — | 话题关键词，位置参数，可给多个 |
| `--topics-file` | — | 话题文件，每行一个，与命令行话题合并 |
| `--profile` | 关 | 允许在没有话题时按账号画像推荐 |
| `-n` / `--questions` | 4 | 每个话题的问题数，上限 20（`RECOMMEND_COUNT_MAX`） |
| `--answers` | 2 | 每个问题取几条回答，上限 50（`ANSWER_LIMIT_MAX`） |
| `--budget` | 0 | 「问题发现」调用次数上限，0 不限制 |
| `--dry-run` | 关 | 只打印计划与额度预算，不调接口 |
| `--out` | `topic_to_qa` | 落盘目录 |
| `--no-save` | 关 | 只打印，不写文件 |
| `--config` | `config.yaml` | 配置文件路径 |
| `--access-secret` | — | 直接指定 Access Secret，覆盖配置 |

退出码：`0` 成功，`2` 配置或鉴权错误，`4` 参数错误（未给话题又没加 `--profile`、
话题文件不存在），`130` 用户中断。

## 5. 一周话题汇总（直答 API）

`chat_api.md` 的直答接口只接受 `model`/`messages`/`stream` 三个字段，**没有账号浏览日志权限**。
所以「总结我一周关注的话题」不能让模型自己去检索，否则它只能按公开内容反推出近似频次。
正确做法是把真实数据作为素材喂进提示词：

```python
from config import load_config
from zhihu_api import ZhihuOpenClient
import weekly_report as wr

zh = ZhihuOpenClient.from_config(load_config("config.yaml"))
res = wr.run(zh, days=7, model="zhida-thinking-1p5")   # 取数 + 1 次直答
wr.export_result(res, "data")
```

提示词的四条约束（见 `weekly_report.PROMPT_TEMPLATE`）：

1. 明确声明素材是创作与提问记录，不是浏览日志，禁止模型声称掌握浏览行为；
2. 只能使用清单内信息，禁止引入外部检索与编造条数；
3. 每条内容只能归入一个话题，**话题频次之和必须等于内容总数**（代码会复核，不一致就告警）；
4. 只输出约定的 JSON，不要 markdown 围栏与解释文字。

`parse_topics()` 容忍 ```json 围栏与前后夹带的解释；`validate()` 清洗脏条目、降序排序并核对频次总和。
没有数据时直接返回，不调用直答浪费额度。

### 5.1 关于浏览历史

浏览/阅读历史涉及用户隐私，相关采集代码、离线用例、接口响应样本与导出数据已整体剔除，
归档在 `archive/` 下（`history_exact.py`、`legacy/history.py`、`tests/test_history_exact.py`、
`read_history_response.md`、`data/recent_viewed*.json`、`data/sample_browse_log.json`）。
`weekly_report.py` 的 `--history` 注入通道同时下线，周报只统计本人创作与互动。

归档内容不被任何模块导入，也不在运行链路里；Cookie 配置项仅用于站内话题页的只读抓取。

## 6. 鉴权与错误码

响应是统一信封 `{"Code": 0, "Message": "success", "Data": {...}}`，`Code != 0` 时按文档映射：

| Code | 含义 | 异常 | CLI 退出码 |
| --- | --- | --- | --- |
| 0 | 成功 | — | 0 |
| 10001 | 参数错误 / 内容不可用 | `ParamError` | 4 |
| 20001 | 鉴权或授权失败 | `AuthError` | 3 |
| 30001 | 频率、并发或当日额度超限 | `RateLimited` | 5 |
| 30002 | 累计成功次数额度耗尽 | `QuotaExceeded` | 5 |
| 30003 | 请求被风控拒绝 | `RiskRejected` | 5 |
| 90001 | 服务内部错误 | `ServerError` | 6 |

配置缺失也是退出码 2。重试只针对网络错误、HTTP 429/5xx 和 90001；`30001` 频率限制**不重试**，避免放大请求。

## 7. 分页规则

严格按 `user_content.md` 的约定：

- 只看 `Paging.IsEnd` 和 `Paging.NextOffset`，不用 `Items` 条数推算偏移；
- 单页可能被过滤为空（`Items=[]` 但 `IsEnd=false`），仍继续翻页；
- `IsEnd=false` 却缺 `NextOffset`，或 `NextOffset` 没推进时，停止并给出提示，不重复请求；
- 到 `max_pages`（默认 100）上限时提示结果可能不完整。

## 8. 作为库调用

```python
from config import load_config
from zhihu_api import ZhihuOpenClient

cfg = load_config("config.yaml")
zh = ZhihuOpenClient.from_config(cfg)

print(zh.verify())                       # {'ok': True, 'secret': 'sk_l******3456', ...}
hot = zh.hot_list(limit=20)              # list[dict]
rows = zh.answers(max_items=100)         # 我的回答
topics = zh.participated_questions()     # 参与过的问题
print(hot[0]["title"], rows[0]["like_count"], len(topics))
```

`ZhihuOpenClient(secret, transport=...)` 支持注入传输层，测试就是这么打桩的。

## 9. 测试

```bash
python -m unittest discover -s tests -v
```

244 个用例，覆盖：Bearer 与时间戳头、`X-OAuth-Token` 只随用户接口发送、`repr` 与终端输出脱敏、六种错误码映射与重试策略、热榜条数钳制、内容类型/排序参数校验、`NextOffset` 翻页与三种异常分页终止、问题合并去重与统计、CSV 列序与 BOM、CLI 退出码与配置优先级、YAML 语法错误与缺依赖提示、推荐接口单次调用与不重试、话题卡片噪声剥离与合并状态、直答 POST 请求体与错误结构、周报时间窗边界与频次校验。
