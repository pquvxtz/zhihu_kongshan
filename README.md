# 看山 × 空山（KAN SHAN × KONG SHAN）

一个面向知乎浏览场景的**低敏感度压力状态反馈 + 正能量问答推荐** Web 应用。用户通过知乎 OAuth 登录后，在一次浏览流里看到热榜与轻量状态题，提交后获得鼓励语与基于兴趣话题的正能量问答推荐，帮助缓解学习、工作与生活中的压力感。

> 知乎黑客松 S3 参赛作品。前端 React + Vite，后端 Flask，二者打包在同一个腾讯云开发 CloudRun 容器中，同源访问 `/api`，无需 CORS。

---

## 1. 项目定位与边界

### 背景

知乎社区中有大量真实经验分享，也夹杂着负能量内容。用户在已有压力的情况下继续接触这类内容，可能进一步放大焦虑与无力感。本项目尝试在浏览路径中插入一个轻量、低自我暴露的状态反馈环节，并用 AI 从候选回答中挑选**来自真实经历、能给出具体方向、语气鼓励**的内容。

### 目标

- 用**低敏感度题目**代替直接询问焦虑、抑郁等敏感状态。
- 不诊断、不下结论，只给状态描述与鼓励语。
- 基于用户创作标签与平台推荐问题推断兴趣，不读取浏览历史。
- 用知乎开放平台能力获取热榜、问题、回答和直答能力。

### 三条红线

| 边界 | 说明 |
| --- | --- |
| 不诊断 | 结果不得表述为“你患有抑郁/焦虑”；危机表达出现时直接展示求助渠道 |
| 不读浏览历史 | 兴趣只来自创作内容标签与平台推荐问题标签 |
| 不持久化 | 无数据库、无落盘答案明细；仅在签名会话 Cookie 中保存最近一次结果摘要 |

---

## 2. 功能与用户流程

| 阶段 | 页面 / 组件 | 后端能力 | 结果 |
| --- | --- | --- | --- |
| 1. 引导登录 | `frontend/src/pages/LoginPage.jsx` | `GET /api/auth/login` | 知乎 OAuth 授权，成功后直接跳首页 |
| 2. 首页浏览 | `frontend/src/pages/HomePage.jsx` | `GET /api/home` | 20 条热榜 + 10 道题（6 文字 + 4 图片），每 2 条热榜插 1 题 |
| 3. 提交作答 | `frontend/src/pages/HomePage.jsx` | `POST /api/submit` | 计分、维度分析、AI 状态描述、2 句鼓励语 |
| 4. 查看推荐 | `frontend/src/pages/ResultPage.jsx` | `POST /api/recommend` | 兴趣话题 → 问题 → 候选回答 → AI 选 1 条真实经历中的方向性回答 + 原文链接 |
| 5. 危机分支 | `ResultPage.jsx` | `analysis.py` 危机词检测 | 命中高风险表达时跳过评分，展示求助渠道 |

### 已实现的 UX 约定

- 品牌：中文「看山 × 空山」，英文副标题 `KAN SHAN × KONG SHAN`。
- 首页与结果页为治愈系主题，引导页无页眉。
- 登录成功后直接进首页；未登录访问首页 / 结果页会被拦回引导页。
- 已登录状态显示「已登录」与「首页」，不再显示「登录」按钮。
- 题目区不显示“测试”“睡眠与恢复”等敏感字样；不显示“已选择 N / M 项”。
- 提交按钮文案为「个性化推荐」，不显示“跳过”，不选择即视为未答。
- 结果页不展示分数，展示「今日一句」鼓励语。
- 推荐回答直接展示正文，并在下方保留知乎原文链接。

---

## 3. 技术栈与架构

| 层 | 技术 |
| --- | --- |
| 前端 | React 18.3.1、ReactDOM 18.3.1、Vite ^5.4.11、@vitejs/plugin-react ^4.3.4 |
| 后端 | Python 3.12、Flask >=3.0、PyYAML >=6.0、gunicorn 22.0.0 |
| 部署 | 腾讯云开发 CloudRun 容器，`python:3.12-slim` 镜像，`0.0.0.0:${PORT}` |
| 知乎能力 | OAuth 登录、热榜、创作内容、问题推荐、问题回答、直答 Chat |
| 会话 | Flask 签名 Session Cookie，`HttpOnly` / `SameSite=Lax` / `Secure` 可开启 |

```text
浏览器
  │  React SPA（同源 /api）
  ↓
CloudRun 网关（HTTPS，ProxyFix 透传 X-Forwarded-*）
  ↓
gunicorn → Flask app
  ↓
backend/routes/* → backend/services/*
  ↓
raw_py/zhihu_api.py → 知乎开放平台 / 知乎站内只读页面
```

`backend/services/zhihu_client.py` 把 `raw_py/` 加入 `sys.path`，复用 `config.py` 与 `zhihu_api.py`，避免重写 HTTP 层。`topics.py` 在兴趣推断时调用 `user_content_topics.py`，后者依赖 `topics_extract.py` 的纯函数完成话题清洗与去重。

---

## 4. 目录结构

```text
.
├── backend/                       # Flask 应用
│   ├── app.py                     # 入口、静态托管、登录守卫、ProxyFix、路由注册
│   ├── settings.py                # 题数、阈值、提示词、文案、额度上限
│   ├── routes/                    # auth / home / submit / recommend / health
│   ├── services/                  # auth / questions / scoring / analysis / topics / recommender / zhihu_client
│   ├── tests/                     # 28 个后端单元测试
│   └── requirements.txt           # Flask + PyYAML
├── frontend/                      # React + Vite
│   ├── src/                       # App.jsx、apiClient.js、pages/*
│   ├── public/pressure_png/       # 16 张图片题资源 g1-1…g4-4
│   └── dist/                      # 构建产物，由 Flask 同源托管
├── raw_py/                        # 仅保留 Web 链路依赖的知乎客户端模块
│   ├── config.py                  # 配置加载、凭据优先级、脱敏
│   ├── config.example.yaml        # 配置模板
│   ├── config.yaml                # 本地配置，已 gitignore
│   ├── zhihu_api.py               # 开放平台 HTTP 客户端与 OAuth 客户端
│   ├── user_content_topics.py     # 创作内容 + 话题标签（纯 HTTP）
│   ├── topics_extract.py          # 话题名称清洗 / 去重纯函数
│   └── requirements.txt           # PyYAML
├── api_md/                        # 知乎开放平台接口文档（参考）
├── cloudrun/                      # 容器运行密钥（flask_secret.txt，已 gitignore）
├── draft/                         # 规格、设计、验收与历史归档
│   ├── speikit_pipeline_web/      # 18 份规格 / 设计 / 验收文档
│   └── stress_model/              # 未接入 Web 的浏览曝光模型（历史探索）
├── promotional/                   # 项目封面与图标素材
├── Dockerfile                     # CloudRun 一体化镜像构建
├── .dockerignore                  # 构建上下文裁剪
├── cloudbaserc.json               # CloudBase 环境与服务配置
├── pyrightconfig.json             # 静态检查路径（extraPaths=raw_py）
├── encourage.md                   # 结果页鼓励语（40 行）
└── README.md                      # 本文档
```

`项目需求.md`、`需求更新.md`、`低敏感度问题.md`、`产品说明计划书.md`、`draft/`、`image*.png` 为本地开发过程与提报材料，已加入 `.gitignore`，不随仓库提交。`project-cover.PNG`、`project-icon.PNG` 与 `promotional/` 为提报素材，不参与运行。

---

## 5. 快速开始

### 5.1 后端

```bash
conda activate zhihu_env
pip install -r backend/requirements.txt
python -m backend.app
```

服务默认监听 `0.0.0.0:5000`（`PORT` 可覆盖），并同源托管 `frontend/dist`。

### 5.2 前端开发

```bash
cd frontend
npm install
npm run dev
```

Vite 开发端口 `5173`，把 `/api` 代理到 `http://127.0.0.1:5000`。

### 5.3 生成前端产物

```bash
cd frontend
npm install
npm run build
```

产物输出到 `frontend/dist/`，由 Flask 的 `/`、`/assets/*`、`/pressure_png/*` 路由托管。任何前端源码改动后都必须重新构建，否则线上仍使用旧产物。

### 5.4 配置模板

```bash
copy raw_py\config.example.yaml raw_py\config.yaml
```

`config.yaml` 已加入 `.gitignore`，不要提交到仓库。凭据优先级为：**环境变量 > `config.yaml` > 默认值**。

---

## 6. 题目体系与计分

### 6.1 题库

- 题库来源：`低敏感度问题.md`，共 30 道低自我暴露状态描述题。
- 8 个维度：睡眠与恢复、负荷与失控、烦躁与紧张、精力与兴趣、注意与效率、躯体信号、支持与连接、恢复行为。
- 5 种选项体系：F 频率、C 次数、I 影响、G 资源频率、R 资源数量。
- 统一 A/B/C/D 四选项，计分 `A=0、B=1、C=2、D=3`，资源题已按“资源多 → 资源少”排列，不需要反向计分。

### 6.2 本次展示的 10 题

- 6 道文字题：由 `backend/services/questions.py` 按 8 维度均匀、确定性抽取。
- 4 道图片题：g1–g4，每题 4 张图对应 A/B/C/D，共 16 张资源。
- 图片题题干：
  - g1：最近的工作情况是？
  - g2：目前正在进行的学习/工作剩余时间是？
  - g3：最近的工作内容是？
  - g4：目前的心境是？
- 首页把 20 条热榜与 10 道题交错：每 2 条热榜后插 1 题。

### 6.3 计分与结果

- 已答题目：`百分比 = 总分 / (已答题数 × 3) × 100`。
- 跳题不进入分母；全部跳过返回“请至少选择一题”。
- 百分比阈值 `PERCENT_THRESHOLD = 50`：达到阈值走专项推荐分支。
- 输出维度分与维度百分比，取前两个较高维度做状态描述。
- AI 使用 `zhida-thinking-1p5`，提示词明确禁止“你患有 / 你确诊”等诊断性表述。
- AI 失败时降级为本地描述；AI 输出命中危机词同样跳转求助渠道。
- 结果页从 `encourage.md` 随机取 2 句鼓励语；文件缺失时有固定兜底。

> 该题库去除了直接危机条目，**不能用于危机筛查**。发现高风险表达时应跳出评分逻辑。

---

## 7. 推荐链路与额度

### 7.1 兴趣话题推断顺序

1. **创作标签**：通过 `raw_py/user_content_topics.py` 读取本人创作内容话题（需要 Cookie）。
2. **推荐问题标签**：无创作标签时调用 `recommend_questions`，从问题标题做轻量关键词提取。
3. **默认话题**：以上都不可用时降级为「压力管理」。

全程不读取用户浏览历史。

### 7.2 推荐调用

- `recommend_questions`：只调 1 次，`count=5`。
- `question_answers`：每个问题各调 1 次，`limit=3`；连续调用之间间隔 `ANSWER_FETCH_DELAY=1.0` 秒，规避短时频率限制（截图显示日额度 45/100 未耗尽，`RateLimited` 属于频率/并发而非日额度）。
- 话题兜底最多再占 1 次，正常路径实际 7 次；安全上限 `MAX_CALLS_PER_REQUEST=15`（2026-12-06 调整，调大上限不改变实际调用次数，也不解决接口 RateLimited）。
- 压力百分比 < 50 时**不调用**直答 `chat`，结果页展示每题 3 条候选回答。
- 压力百分比 ≥ 50 时调用 **1 次批量直答** `chat`，从每题 3 条候选中选 1 条。
- 直答 `chat` 走独立额度池，不计入问题发现额度。
- AI 选答提示词优先真实经历、具体方向与鼓励语气，不选空泛安慰或负能量内容。
- 额度敏感接口统一 `retry=False`，失败不自动重发，不自动翻页。

「问题发现」额度按 API 调用次数计，默认 100 次/日（未实名 10 次），问题推荐与回答接口共用。当前为 5 个问题 × 每个问题 3 条候选回答；单次完整推荐最多消耗 7 次调用（1 次问题推荐 + 5 次回答 + 1 次话题兜底），100 次/日约支持 14 次完整推荐。

接口失败、额度耗尽、空数据均返回已得部分 + 降级文案，不白屏。

---

## 8. API 一览

| 路径 | 方法 | 说明 | 登录 |
| --- | --- | --- | --- |
| `/api/health` | GET | 健康检查，返回 `{"status":"ok","service":"kanshan-kongshan"}` | 否 |
| `/api/health-root` | GET | 运行状态，返回 `{"name":"看山×空山","status":"running"}` | 否 |
| `/api/auth/login` | GET | 返回知乎 OAuth `authorize_url`，凭据不进前端 | 否 |
| `/api/auth/callback` | GET | 换 token、建会话，302 跳回 `/?login=success` | 否 |
| `/api/auth/me` | GET | 当前登录状态与基础信息 | 否 |
| `/api/auth/logout` | POST | 清理会话 | 否 |
| `/api/home` | GET | 20 条热榜 + 10 道题 | 是 |
| `/api/submit` | POST | 提交答案，返回分析摘要与鼓励语 | 是 |
| `/api/recommend` | POST | 生成问题 + 推荐回答 + 链接 | 是 |
| `/` | GET | 前端 `index.html` | 否 |
| `/assets/*` | GET | Vite 构建产物 | 否 |
| `/pressure_png/*` | GET | 图片题资源 | 否 |

`/api/home`、`/api/submit`、`/api/recommend` 由 `before_request` 统一拦截，未登录返回 401。

---

## 9. 部署

### 9.1 线上信息

| 项 | 值 |
| --- | --- |
| CloudBase 环境 | `<YOUR_TCB_ENV_ID>`（本地填写，不入库） |
| 服务 | `<YOUR_CLOUDRUN_SERVICE_NAME>`（容器型，`PUBLIC` 公网访问） |
| 线上版本 | 由 `tcb cloudrun detail` 查询，不在公开 README 中固化 |
| 服务地址 | 以实际部署分配或自定义域名为准，不在公开 README 中固化 |
| 健康检查 | `GET /api/health` → 200 JSON |
| 规格 | 0.5 核 / 1 GB，最小 1 实例（免冷启动），最大 3 实例 |
| 端口 | 容器监听 `5000`，由 `PORT` 注入 |
| 资源 | 仅 CloudRun，无数据库 / 云函数 / 静态托管 |

本地部署前，复制 `cloudbaserc.example.json` 为 `cloudbaserc.json` 并填写真实环境 ID 与服务名；`cloudbaserc.json` 已加入 `.gitignore`，不会提交。控制台链接也只在本机保存，不写入公开 README。

### 9.2 镜像要点

- 基础镜像 `python:3.12-slim`。
- 安装 `backend/requirements.txt` 与 `gunicorn==22.0.0`。
- 复制 `backend/`、`raw_py/`、`encourage.md`、`cloudrun/flask_secret.txt`、`frontend/dist/`。
- 从 GitHub 克隆后，先复制 `raw_py/config.example.yaml` → `raw_py/config.yaml`、`cloudrun/flask_secret.example.txt` → `cloudrun/flask_secret.txt`，并填入真实值；这两个真实文件均不入库。
- 启动命令：`gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 4 --timeout 120 backend.app:app`。
- `.dockerignore` 排除前端源码、接口文档、测试与历史归档，只保留运行所需内容。

会话为客户端签名 Cookie，多实例下只要 `FLASK_SECRET_KEY` 一致即可工作，无需共享会话存储。

### 9.3 环境变量

| 变量 | 用途 |
| --- | --- |
| `PORT` | 容器监听端口，默认 5000 |
| `FLASK_DEBUG` | `1` 开启调试，生产为 `0` |
| `FLASK_SECRET_KEY` | 会话签名密钥，优先于 `cloudrun/flask_secret.txt` |
| `SESSION_COOKIE_SECURE` | `1` 时 Cookie 带 `Secure`，HTTPS 部署必须开启 |
| `FRONTEND_URL` | OAuth 回调后跳回的前端地址，生产设为云端域名 |
| `ZHIHU_REDIRECT_URI` | OAuth 回调地址，必须与知乎开放平台登记值完全一致 |
| `ZHIHU_ACCESS_SECRET` | 知乎开放平台 Access Secret |
| `ZHIHU_COOKIE` | 站内话题只读抓取 Cookie |
| `ZHIHU_APP_ID` | 黑客松 OAuth App ID |
| `ZHIHU_APP_KEY` | 黑客松 OAuth App Key |

当前镜像仍把 `raw_py/config.yaml` 打包进去（文件已 gitignore）；更安全的方式是移除该文件，改由云托管 `EnvParams` 注入上述密钥。

### 9.4 部署后冒烟

本地真实 HTTP 冒烟（端口 5099）已通过：

```text
GET /                          -> 200 text/html
GET /api/health                -> 200 {"service":"kanshan-kongshan","status":"ok"}
GET /pressure_png/g1-1.png     -> 200 image/png
GET /api/home                  -> 401 {"error":"请先登录知乎账号"}
GET /api/auth/login            -> 200 {"authorize_url":"https://openapi.zhihu.com/authorize?..."}
GET /assets/*.js / *.css       -> 200
```

云端验证：`/api/health` 200、`/` 200、`/assets/*` 与 `/pressure_png/*` 200、未登录接口 401、`/api/auth/login` 返回的 `redirect_uri` 已为云端回调地址。

---

## 10. 测试与验收

### 10.1 单元测试

```bash
python -m unittest discover -s backend/tests -v
```

当前 **28 个测试全部通过**：

| 文件 | 数量 | 覆盖 |
| --- | --- | --- |
| `test_scoring.py` | 10 | 满分 / 零分 / 跳题归一 / 全跳过 / 图文等权 / 10 题等权 / 维度分 / 非法答案 / 默认 10 题 / g2–g4 题干 |
| `test_analysis.py` | 6 | 危机词、阈值、AI 输出危机、chat 失败降级、空内容降级 |
| `test_recommend.py` | 12 | 话题推断、非阈值 0 chat、5×3 候选、阈值 1 次批量 chat、批量 prompt、批量解析失败、推荐失败、专项关键词、调用上限、5×3 计数 |

真实输出：`Ran 28 tests in 0.003s ... OK`。

### 10.2 规格验收

`draft/speikit_pipeline_web/checklist.md` 记录了 16 条基线验收，以及 v2–v6 的增量验收项，均附真实输出。当前 dist 产物中 `KAN SHAN × KONG SHAN`、`今日一句` 均已生效；`KAN SHAN STUDIO`、`已选择` 均已清除。

---

## 11. 安全与隐私

- `FLASK_SECRET_KEY` 优先读环境变量，其次读 `cloudrun/flask_secret.txt`，最后才用开发默认值。
- `ZHIHU_ACCESS_SECRET`、`ZHIHU_APP_KEY`、`ZHIHU_COOKIE` 只存在于服务端；前端源码、构建产物、接口响应、日志与演示材料中不得出现明文。
- `raw_py/config.yaml`、`cloudrun/flask_secret.txt`、`.env` 已加入 `.gitignore`。
- OAuth Token 不进入浏览器；浏览器只持有应用自己的 `HttpOnly` / `Secure` Cookie。
- `backend/services/auth.py` 使用随机 `state` 并写入会话；知乎不回显 state 时使用 10 分钟 pending 时间窗做 CSRF 防护。
- 应用使用 `ProxyFix` 处理 `X-Forwarded-*`，保证云端 HTTPS 回调地址正确。
- 不读取浏览/阅读历史；不落盘答案明细；会话中只保存最近一次结果摘要。

---

## 12. 文档索引

### 12.1 根目录文档

| 文件 | 用途 |
| --- | --- |
| `encourage.md` | 结果页鼓励语原文，40 行 |
| `README.md` | 本文档 |

以下文档仅用于本地开发与提报，已加入 `.gitignore`，不随仓库提交：`项目需求.md`、`需求更新.md`、`低敏感度问题.md`、`产品说明计划书.md`、`draft/`、`image*.png`。

### 12.2 `draft/spekit_pipeline_web/`（本地过程文档，不入库）

| 类别 | 文件 |
| --- | --- |
| 宪章与需求 | `constitution.md`、`requirements.md`、`requirements-increment.md`、`user-story-map.md` |
| 设计与交互 | `design.md`、`design-increment.md`、`interaction-spec.md` |
| 任务与流程 | `tasks.md`、`tasks-increment.md`、`workflow.md` |
| 调研与核对 | `spike-report.md`、`impact-analysis.md`、`doc-code-reconcile.md`、`consistency-check.md`、`clarification-log.md` |
| 非功能与验收 | `nfr.md`、`deployment.md`、`checklist.md` |

该目录是规格与历史归档，不是运行时代码。`draft/stress_model/` 是基于浏览话题的曝光模型，**未接入 Web 应用**，问卷计分由 `backend/services/scoring.py` 独立实现。

### 12.3 `api_md/`

| 文件 | 能力 |
| --- | --- |
| `OAuth.md.txt` | 知乎 OAuth 授权与 Token 交换 |
| `hot_search.md` | 热榜 |
| `user_content.md` / `user_content_detail.md` | 创作内容与全文 |
| `question_recommand.md` | 问题推荐 |
| `question_answer.md` | 问题回答 |
| `chat_api.md` | 直答 Chat |
| `zhihu_search.md` / `global_search.md` | 站内 / 全网搜索 |

### 12.4 配置与部署文件

`Dockerfile`、`.dockerignore`、`cloudbaserc.json`、`pyrightconfig.json`、`.gitignore`。

---

## 13. 历史说明与当前口径

历史文档中部分数值已被代码更新，阅读 `draft/` 时请以本表为准：

| 历史表述 | 当前口径 |
| --- | --- |
| 1 个问题 + 2 条回答 | 当前为 5 个问题 × 每个问题 3 条候选回答 |
| 2 个问题 × 2 条回答（v3–v6） | v7 已扩容为 5×3，正常路径 7 次；安全上限当前 15 |
| 23 / 24 / 25 个单元测试 | 28 个单元测试 |
| 1 推荐 + 1 回答 = 2 次调用 | 1 推荐 + 5 回答 + 1 话题兜底 = 7 次，约 14 次/日 |
| `raw_py` 244 个单测 | raw_py 当前测试文件已移除，后端测试为 28 个 |
| 旧题干“剩余事件”“目前的环境是？” | “剩余时间”“目前的心境是？” |
| 按钮「提交测试」 | UI 文案为「个性化推荐」 |
| 「跳过」按钮 | 前端已取消，不选择即未答、不进分母 |
| `KAN SHAN STUDIO` / 「已选择 N / M 项」 | 当前为 `KAN SHAN × KONG SHAN`，无进度提示 |
| `backend/config.py` / `backend/routes.py` | 实际为 `backend/settings.py` 与 `backend/routes/*` |
| `spekit_pipeline_web/` 在根目录 | 实际位于 `draft/speikit_pipeline_web/` |
| `stress_model/` 参与计分 | 不接入；问卷计分是独立纯函数 |
| raw_py CLI 工具链 | 已清理；仅保留 Web 链路依赖模块 |

`raw_py/user_content_topics.py` 内部仍保留 `argparse` 入口，但后端不调用它；不要把它当作独立部署服务。

---

## 14. 黑客松提交

作品载体为上方 CloudRun 公网链接，不需要额外部署到 AI Works 即可作为网页 Demo 提交。

提交材料：

1. **可运行体验链接**：CloudRun 公网地址。
2. **产品说明计划书**：见本地 `产品说明计划书.md`（已加入 `.gitignore`，不随仓库提交），覆盖创作思路、目标用户、核心体验、技术架构、知乎开放能力的使用、社区契合度与用户价值。
3. **测试账号**：提供专用知乎测试账号，说明 OAuth 登录流程；不要使用个人或生产管理账号。
4. **选交加分**：GitHub / Gitee 仓库链接、演示视频链接；不得包含明文密钥。

提交前核对：

- 回调地址与知乎开放平台登记值完全一致。
- 登录、回调、退出、会话失效、Token 失效均已实测。
- App Key、Access Secret、Cookie、OAuth Token 未出现在源码、前端响应、日志、截图或视频中。
- 接口失败、额度耗尽、空数据有真实降级提示。
- 所有材料在 **2026-12-07 10:00** 前完成最终提报。

官方入口：

- S3 开发者手册：<https://pcnsiq9mmnww.feishu.cn/wiki/W1DVwHiJSigXq1k6ys7cHTuOnBe>
- 报名 / 活动页：<https://www.zhihu.com/hackathon/register?activity_code=zhihu_hackathon_2026_p3>
- 知乎开放平台：<https://developer.zhihu.com/>
