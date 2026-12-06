"""读取用户公开范围内的创作内容，并提取每条内容对应的话题（纯 HTTP，不用浏览器）。

两段数据，各自只做一件事：

1. 内容清单 —— 开放平台 `GET /api/v1/user/contents`（见 user_content.md）
   Header：`Authorization: Bearer <access_secret>` + `X-Request-Timestamp`，
   可选 `X-OAuth-Token`（不传=本人，传入=该 OAuth 凭证对应的已授权用户）。
   按 ContentType 逐类翻页，只认 `Paging.IsEnd` / `Paging.NextOffset`。

2. 话题标签 —— ContentItem 没有 topic 字段，开放平台也没有话题接口，
   因此按内容类型走知乎站内的只读 HTTP 通道，逐级回退，全程 urllib，
   不启动 Chrome / DrissionPage / Playwright：

   | 类型     | 取数顺序                                                      |
   | answer   | api/v4/answers/{id}?include=question.topics → 回答页 HTML → meta |
   | question | 问题页 HTML 的 data-zop-question → meta keywords                 |
   | article  | 文章页 HTML 的 js-initialData → meta keywords                    |
   | pin      | 想法页 js-initialData 的话题 / 正文 #话题标签                     |
   | zvideo   | 视频页 js-initialData → meta keywords                            |

   站内页面与 api/v4 需要登录态：Cookie 取自 config.yaml 的 `zhihu.cookie`
   （也可 --cookie / 环境变量 ZHIHU_COOKIE）。匿名请求会被 403 拦截。

用法：
    python user_content_topics.py                      # 本人全部内容 + 话题
    python user_content_topics.py --types answer --max-items 50
    python user_content_topics.py --since 2026-11-01
    python user_content_topics.py --no-topics          # 只出内容清单
    python user_content_topics.py --offline data/contents.json   # 用缓存重算
    python user_content_topics.py --oauth-token <token>          # 已授权用户

落盘：content_topics/content_topics_<时间戳>.{json,csv,md} + topic_cache.json
"""
from __future__ import annotations

import argparse
import csv
import gzip
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime
from pathlib import Path

from config import ConfigError, load_config
from topics_extract import clean_page_title, dedupe_topics, normalize_topic
from zhihu_api import (
    CONTENT_TYPES,
    AuthError,
    ParamError,
    QuotaExceeded,
    RateLimited,
    RiskRejected,
    ZhihuError,
    ZhihuOpenClient,
)

OUT_DIR = "content_topics"
CACHE_NAME = "topic_cache.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)

ANSWER_RE = re.compile(r"zhihu\.com/(?:question/\d+/)?answer/(\d+)")
QUESTION_RE = re.compile(r"zhihu\.com/question/(\d+)")
ARTICLE_RE = re.compile(r"zhihu\.com/p/(\d+)")
PIN_RE = re.compile(r"zhihu\.com/pin/(\d+)")
ZVIDEO_RE = re.compile(r"zhihu\.com/zvideo/(\d+)")

# data-zop-question="{&quot;title&quot;:…,&quot;topics&quot;:[…]}"
ZOP_RE = re.compile(r"""data-zop-question\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.I)
INITIAL_DATA_RE = re.compile(
    r"""<script[^>]+id=["']js-initialData["'][^>]*>(.*?)</script>""", re.I | re.S
)
META_KEYWORDS_RE = re.compile(
    r"""<meta\s+[^>]*?name\s*=\s*["']keywords["'][^>]*?content\s*=\s*["']([^"']*)["']""",
    re.I | re.S,
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
HASH_TAG_RE = re.compile(r"""<a[^>]*class=["'][^"']*hash_tag[^"']*["'][^>]*>(.*?)</a>""", re.I | re.S)
BLOCK_HINTS = ("您当前请求存在异常", "安全验证", "__zse_ck")

STATUS_LABEL = {
    "ok": "已取到话题",
    "empty": "内容本身没有话题标签",
    "error": "请求失败或被拦截",
    "missing": "未采集",
    "unsupported": "链接无法定位内容页",
}

SOURCE_LABEL = {
    "answer_api": "回答接口 question.topics",
    "zop": "页面 data-zop-question",
    "initial_data": "页面 js-initialData",
    "meta_keywords": "页面 meta keywords",
    "hash_tag": "想法正文 #话题",
    "": "—",
}


# --------------------------------------------------------------------------- #
# 链接解析
# --------------------------------------------------------------------------- #
def content_target(url: str) -> tuple[str, str]:
    """内容链接 → (kind, content_id)；无法定位时 ("skip", "")。

    顺序要紧：/question/{qid}/answer/{aid} 必须判成 answer，而不是 question。
    """
    url = str(url or "").strip()
    if not url:
        return "skip", ""
    if url.startswith("//"):
        url = "https:" + url
    for kind, pattern in (
        ("answer", ANSWER_RE),
        ("question", QUESTION_RE),
        ("article", ARTICLE_RE),
        ("pin", PIN_RE),
        ("zvideo", ZVIDEO_RE),
    ):
        m = pattern.search(url)
        if m:
            return kind, m.group(1)
    return "skip", ""


def page_url(kind: str, cid: str) -> str:
    return {
        "answer": f"https://www.zhihu.com/answer/{cid}",
        "question": f"https://www.zhihu.com/question/{cid}",
        "article": f"https://zhuanlan.zhihu.com/p/{cid}",
        "pin": f"https://www.zhihu.com/pin/{cid}",
        "zvideo": f"https://www.zhihu.com/zvideo/{cid}",
    }.get(kind, "")


def cache_key(kind: str, cid: str) -> str:
    return f"{kind}:{cid}"


# --------------------------------------------------------------------------- #
# HTML / JSON 解析（纯函数，便于离线测试）
# --------------------------------------------------------------------------- #
def topic_entries(items) -> list[dict]:
    """知乎各处的 topic 结构 → topics_extract 的标准话题。"""
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        tid = str(item.get("id") or item.get("topic_id") or "").strip()
        href = str(item.get("url") or item.get("href") or "").strip()
        if tid:
            href = f"//www.zhihu.com/topic/{tid}"
        if name:
            out.append(normalize_topic(name, href))
    return dedupe_topics(out)


def parse_zop(page: str) -> dict:
    m = ZOP_RE.search(page or "")
    if not m:
        return {}
    try:
        data = json.loads(html.unescape(m.group(1) or m.group(2) or ""))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def parse_initial_data(page: str) -> dict:
    m = INITIAL_DATA_RE.search(page or "")
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    entities = (data.get("initialState") or {}).get("entities")
    return entities if isinstance(entities, dict) else {}


def entity_topics(entities: dict, bucket: str, cid: str) -> list[dict]:
    """从 js-initialData 的实体表里取某条内容挂的话题。"""
    rows = (entities or {}).get(bucket) or {}
    if not isinstance(rows, dict):
        return []
    item = rows.get(str(cid))
    if not isinstance(item, dict) and len(rows) == 1:
        item = next(iter(rows.values()))
    if not isinstance(item, dict):
        return []
    return topic_entries(item.get("topics"))


def _strings_in(node) -> list[str]:
    """递归收集结构里的字符串，保持出现顺序（想法正文是嵌套列表）。"""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _strings_in(v)]
    if isinstance(node, list):
        return [s for v in node for s in _strings_in(v)]
    return []


def pin_hash_tags(entities: dict, cid: str) -> list[dict]:
    """想法没有话题实体时，退回正文里的 #话题 标签（无话题 ID）。"""
    pins = (entities or {}).get("pins") or {}
    item = pins.get(str(cid)) if isinstance(pins, dict) else None
    if not isinstance(item, dict) and isinstance(pins, dict) and len(pins) == 1:
        item = next(iter(pins.values()))
    if not isinstance(item, dict):
        return []
    names = []
    for text in _strings_in(item.get("content")) + _strings_in(item.get("excerptTitle")):
        for raw in HASH_TAG_RE.findall(text):
            name = html.unescape(re.sub(r"<[^>]+>", "", raw)).replace("\u200b", "").strip()
            name = name.lstrip("#").strip()
            if name:
                names.append(name)
    return dedupe_topics([normalize_topic(n) for n in names])


def parse_meta_keywords(page: str) -> list[dict]:
    m = META_KEYWORDS_RE.search(page or "")
    if not m:
        return []
    raw = html.unescape(m.group(1))
    return dedupe_topics([normalize_topic(n) for n in raw.split(",") if n.strip()])


def page_title_of(page: str, entities: dict | None = None, zop: dict | None = None) -> str:
    title = str((zop or {}).get("title") or "").strip()
    if not title:
        m = TITLE_RE.search(page or "")
        title = html.unescape(m.group(1)).strip() if m else ""
    return clean_page_title(title)


def looks_blocked(page: str) -> bool:
    head = (page or "")[:3000]
    return any(hint in head for hint in BLOCK_HINTS)


# --------------------------------------------------------------------------- #
# HTTP 取数
# --------------------------------------------------------------------------- #
def _inflate(raw: bytes, encoding: str) -> bytes:
    encoding = (encoding or "").lower()
    if encoding == "gzip":
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    if encoding == "deflate":
        try:
            return zlib.decompress(raw)
        except zlib.error:
            return zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw


class TopicFetcher:
    """站内只读取数：api/v4 的 JSON 与内容页 HTML，全部走 urllib。

    不渲染页面、不执行 JS。每条内容按类型逐级回退，记录命中的 source。
    """

    def __init__(self, *, cookie: str = "", timeout: float = 20.0, delay: float = 0.5,
                 opener=None):
        self.cookie = (cookie or "").strip()
        self.timeout = timeout
        self.delay = delay
        self.opener = opener or self._urlopen
        self.requests = 0

    # ----- 传输 ----- #
    def _headers(self, accept: str) -> dict:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "gzip, deflate",
            "Referer": "https://www.zhihu.com/",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        return headers

    def _urlopen(self, url: str, headers: dict) -> tuple[int, bytes]:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.getcode(), _inflate(resp.read(), resp.headers.get("Content-Encoding"))

    def _get(self, url: str, *, accept: str) -> tuple[str, str]:
        """返回 (正文, 错误信息)；HTTP 错误与网络错误都转成错误信息，不抛出。"""
        self.requests += 1
        try:
            status, body = self.opener(url, self._headers(accept))
        except urllib.error.HTTPError as exc:
            hint = "（登录态缺失或已过期，请更新 config.yaml 的 zhihu.cookie）" if exc.code in (401, 403) else ""
            return "", f"HTTP {exc.code}{hint}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return "", f"请求失败：{exc}"
        if status >= 400:
            return "", f"HTTP {status}"
        return (body or b"").decode("utf-8", errors="replace"), ""

    def _sleep(self) -> None:
        if self.delay:
            time.sleep(self.delay)

    # ----- 取数策略 ----- #
    def answer_api(self, cid: str) -> dict:
        """回答挂在问题上，api/v4 直接给出 question.topics，最省流量。"""
        url = f"https://www.zhihu.com/api/v4/answers/{cid}?include=question.topics"
        text, err = self._get(url, accept="application/json")
        if err:
            return {"topics": [], "page_title": "", "error": err, "source": "answer_api"}
        try:
            data = json.loads(text)
        except ValueError:
            return {"topics": [], "page_title": "", "error": "回答接口返回非 JSON", "source": "answer_api"}
        question = data.get("question") if isinstance(data, dict) else {}
        question = question if isinstance(question, dict) else {}
        return {
            "topics": topic_entries(question.get("topics")),
            "page_title": clean_page_title(str(question.get("title") or "")),
            "error": "",
            "source": "answer_api",
        }

    def page(self, kind: str, cid: str) -> dict:
        """抓内容页 HTML，按 zop → js-initialData → meta keywords 逐级回退。"""
        url = page_url(kind, cid)
        if not url:
            return {"topics": [], "page_title": "", "error": "无法定位内容页", "source": ""}
        text, err = self._get(url, accept="text/html,application/xhtml+xml")
        if err:
            return {"topics": [], "page_title": "", "error": err, "source": ""}
        if looks_blocked(text):
            return {"topics": [], "page_title": "", "error": "页面被风控拦截", "source": ""}

        zop = parse_zop(text)
        entities = parse_initial_data(text)
        title = page_title_of(text, entities, zop)

        bucket = {"answer": "questions", "question": "questions", "article": "articles",
                  "zvideo": "zvideos", "pin": "pins"}.get(kind, "")
        candidates = [
            ("zop", topic_entries(zop.get("topics"))),
            ("initial_data", entity_topics(entities, bucket, cid) if bucket else []),
            ("hash_tag", pin_hash_tags(entities, cid) if kind == "pin" else []),
            ("meta_keywords", parse_meta_keywords(text)),
        ]
        for source, topics in candidates:
            if topics:
                return {"topics": topics, "page_title": title, "error": "", "source": source}
        return {"topics": [], "page_title": title, "error": "", "source": ""}

    def topics_for(self, kind: str, cid: str) -> dict:
        """按内容类型取话题，返回 {topics, page_title, status, error, source}。"""
        if kind == "skip" or not cid:
            return {"topics": [], "page_title": "", "status": "unsupported",
                    "error": "", "source": ""}

        attempts: list[dict] = []
        if kind == "answer":
            res = self.answer_api(cid)
            attempts.append(res)
            if not res["topics"]:
                self._sleep()
                attempts.append(self.page(kind, cid))
        else:
            attempts.append(self.page(kind, cid))

        hit = next((a for a in attempts if a["topics"]), None)
        if hit:
            return {**hit, "status": "ok"}
        last = attempts[-1]
        title = next((a["page_title"] for a in attempts if a.get("page_title")), "")
        errors = [a["error"] for a in attempts if a.get("error")]
        return {
            "topics": [],
            "page_title": title,
            "status": "error" if len(errors) == len(attempts) and errors else "empty",
            "error": "；".join(dict.fromkeys(errors)),
            "source": last.get("source") or "",
        }

# --------------------------------------------------------------------------- #
# 缓存
# --------------------------------------------------------------------------- #
def load_cache(path) -> dict:
    if not path:
        return {}
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(path, cache: dict) -> None:
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------- #
# 采集与归并
# --------------------------------------------------------------------------- #
def collect(client: ZhihuOpenClient, *, types: tuple[str, ...], limit: int,
            max_items: int | None, since: str = "", log=None) -> list[dict]:
    """拉内容清单，按 URL 去重，按创建时间倒序。

    types 默认 ("all",)：ContentType=all 已包含回答/文章/视频/想法/问题，
    一次翻页就能覆盖全部内容，请求次数最少；显式指定类型时才逐类拉取。
    """
    rows: list[dict] = []
    seen: set[str] = set()
    for ct in types:
        if log:
            log(f"拉取 {ct} …")
        try:
            batch = client.user_contents(ct, limit=limit, max_items=max_items)
        except RateLimited:
            if not rows:
                raise
            client.warnings.append(f"{ct} 触发频率限制，已保留此前取到的 {len(rows)} 条")
            batch = []
        for row in batch:
            key = row.get("url") or f"{row.get('content_type')}:{row.get('title')}"
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
    if since:
        rows = [r for r in rows if (r.get("created_at") or "")[:10] >= since]
    rows.sort(key=lambda r: r.get("created_ts") or 0, reverse=True)
    return rows


def fetch_topics(rows: list[dict], *, fetcher: TopicFetcher | None = None,
                 cache: dict | None = None, fresh: bool = False, log=None) -> dict:
    """逐条取话题并写缓存。fetcher=None 时只用缓存（离线模式）。"""
    cache = dict(cache or {})
    todo: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for row in rows:
        kind, cid = content_target(row.get("url"))
        key = cache_key(kind, cid) if kind != "skip" else ""
        if not key or key in seen:
            continue
        seen.add(key)
        if not fresh and cache.get(key, {}).get("topics"):
            continue
        todo.append((key, kind, cid))

    if fetcher is None:
        return cache

    total = len(todo)
    for i, (key, kind, cid) in enumerate(todo, start=1):
        if log:
            log(f"[{i}/{total}] {kind} {cid}")
        try:
            res = fetcher.topics_for(kind, cid)
        except Exception as exc:  # 单条失败不打断整批
            res = {"topics": [], "page_title": "", "status": "error",
                   "error": f"{exc}", "source": ""}
        cache[key] = {**res, "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        if i < total:
            fetcher._sleep()
    return cache


def resolve(rows: list[dict], pages: dict) -> list[dict]:
    """把话题合并回内容行，顺序不变，逐条标出取值状态。"""
    out = []
    for row in rows:
        kind, cid = content_target(row.get("url"))
        if kind == "skip":
            out.append({**row, "page_title": "", "topics": [], "topic_names": [],
                        "topic_status": "unsupported", "topic_source": "", "error": ""})
            continue
        hit = pages.get(cache_key(kind, cid)) or {}
        topics = topic_entries([
            {"name": t.get("topic_name") or t.get("name"),
             "id": t.get("topic_id"),
             "url": t.get("topic_url") or t.get("href")}
            for t in (hit.get("topics") or [])
        ])
        if topics:
            status = "ok"
        elif hit:
            status = hit.get("status") or "empty"
        else:
            status = "missing"
        out.append({
            **row,
            "content_id": cid,
            "page_title": hit.get("page_title") or "",
            "topics": topics,
            "topic_names": [t["topic_name"] for t in topics],
            "topic_status": status,
            "topic_source": hit.get("source") or "",
            "error": hit.get("error") or "",
        })
    return out


def aggregate(rows: list[dict]) -> dict:
    """话题维度汇总：出现次数、涉及内容类型、样例标题。"""
    stats: dict[str, dict] = {}
    for row in rows:
        for t in row.get("topics") or []:
            name = t.get("topic_name") or ""
            if not name:
                continue
            entry = stats.setdefault(name, {
                "topic_name": name,
                "topic_id": t.get("topic_id") or "",
                "topic_url": t.get("topic_url") or "",
                "count": 0,
                "content_types": {},
                "titles": [],
            })
            if not entry["topic_id"] and t.get("topic_id"):
                entry["topic_id"] = t["topic_id"]
                entry["topic_url"] = t.get("topic_url") or ""
            entry["count"] += 1
            ct = row.get("content_type") or ""
            entry["content_types"][ct] = entry["content_types"].get(ct, 0) + 1
            if len(entry["titles"]) < 5:
                entry["titles"].append(row.get("title") or row.get("url") or "")

    topics = sorted(stats.values(), key=lambda e: (-e["count"], e["topic_name"]))
    return {
        "contents": len(rows),
        "with_topics": sum(1 for r in rows if r.get("topics")),
        "topic_total": sum(e["count"] for e in topics),
        "unique_topics": len(topics),
        **{k: sum(1 for r in rows if r.get("topic_status") == k) for k in STATUS_LABEL},
        "topics": topics,
    }


# --------------------------------------------------------------------------- #
# 输出
# --------------------------------------------------------------------------- #
def _md(text) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def render_markdown(rows: list[dict], summary: dict, meta: dict | None = None) -> str:
    meta = meta or {}
    stamp = meta.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 创作内容与话题",
        "",
        f"> 生成时间：{stamp}　内容 {summary['contents']} 条　"
        f"取到话题 {summary['with_topics']} 条　"
        f"话题实例 {summary['topic_total']} 个　独立话题 {summary['unique_topics']} 个",
        "",
        f"> 内容来源：开放平台 user/contents（接口调用 {meta.get('api_calls', '—')} 次，"
        f"{'已授权用户' if meta.get('oauth') else '本人'}）　"
        f"话题来源：站内只读 HTTP（answer api / data-zop-question / js-initialData / meta keywords）",
        "",
    ]
    bad = {k: summary.get(k, 0) for k in ("empty", "error", "missing", "unsupported")}
    if any(bad.values()):
        lines += [
            "> 未取到话题：" + "　".join(f"{STATUS_LABEL[k]} {v} 条" for k, v in bad.items() if v),
            "",
        ]

    lines += ["## 话题分布", "", "| # | 话题 | 次数 | 内容类型 | 话题 ID |", "| --- | --- | --- | --- | --- |"]
    if summary["topics"]:
        for i, t in enumerate(summary["topics"], start=1):
            types = "、".join(f"{k}×{v}" for k, v in sorted(t["content_types"].items()))
            label = f"[{_md(t['topic_name'])}]({t['topic_url']})" if t["topic_url"] else _md(t["topic_name"])
            lines.append(f"| {i} | {label} | {t['count']} | {types} | {t['topic_id'] or '—'} |")
    else:
        lines.append("| — | 无 | 0 | — | — |")
    lines.append("")

    lines += ["## 逐条内容", "",
              "| 创建时间 | 类型 | 标题 | 话题 | 取值来源 | 状态 |",
              "| --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        title = _md(row.get("title") or row.get("url"))
        link = f"[{title}]({row.get('url')})" if row.get("url") else title
        names = _md("、".join(row.get("topic_names") or [])) or "—"
        lines.append(
            f"| {(row.get('created_at') or '')[:10]} | {row.get('content_type') or ''} | {link} "
            f"| {names} | {SOURCE_LABEL.get(row.get('topic_source'), row.get('topic_source') or '—')} "
            f"| {STATUS_LABEL.get(row.get('topic_status'), row.get('topic_status') or '')} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_json(payload, path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def write_csv(rows: list[dict], path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    cols = ["created_at", "content_type", "title", "topic_names", "topic_ids",
            "topic_status", "topic_source", "like_count", "comment_count", "url"]
    with p.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                **{c: row.get(c, "") for c in cols if c not in ("topic_names", "topic_ids")},
                "topic_names": "、".join(row.get("topic_names") or []),
                "topic_ids": "、".join(t.get("topic_id") for t in (row.get("topics") or []) if t.get("topic_id")),
            })
    return p


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def run(args) -> dict:
    cfg = load_config(args.config, access_secret=args.access_secret, oauth_token=args.oauth_token,
                      cookie=args.cookie or None)
    log = (lambda m: None) if args.quiet else (lambda m: print(m, file=sys.stderr))

    out_dir = Path(args.out_dir)
    cache_path = Path(args.cache) if args.cache else out_dir / CACHE_NAME
    cache = load_cache(cache_path)

    api_calls = 0
    if args.offline:
        payload = json.loads(Path(args.offline).read_text(encoding="utf-8"))
        rows = payload.get("items") if isinstance(payload, dict) else payload
        rows = list(rows or [])
        note = f"离线复用 {args.offline}"
    else:
        client = ZhihuOpenClient.from_config(cfg)
        types = tuple(args.types) if args.types else ("all",)
        rows = collect(client, types=types, limit=args.limit, max_items=args.max_items,
                       since=args.since, log=log)
        api_calls = client.call_count
        for w in client.warnings:
            log(f"警告：{w}")
        note = ""

    if not args.no_topics:
        if not cfg.cookie:
            log("未配置 zhihu.cookie：站内页面会 403。请在 config.yaml 填写 zhihu.cookie 后重试。")
        fetcher = TopicFetcher(cookie=cfg.cookie, timeout=cfg.timeout, delay=args.delay)
        cache = fetch_topics(rows, fetcher=fetcher, cache=cache, fresh=args.fresh, log=log)
        save_cache(cache_path, cache)
        log(f"站内请求 {fetcher.requests} 次")

    resolved = resolve(rows, cache)
    summary = aggregate(resolved)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"items": resolved, "summary": summary,
               "meta": {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "api_calls": api_calls, "oauth": bool(cfg.oauth_token), "note": note}}
    json_path = write_json(payload, out_dir / f"content_topics_{stamp}.json")
    csv_path = write_csv(resolved, out_dir / f"content_topics_{stamp}.csv")
    md_path = out_dir / f"content_topics_{stamp}.md"
    md_path.write_text(render_markdown(resolved, summary, meta=payload["meta"]), encoding="utf-8")

    return {
        "files": {"json": json_path, "csv": csv_path, "md": md_path, "cache": cache_path},
        "summary": summary, "api_calls": api_calls, "rows": resolved,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="读取用户公开创作内容并提取话题（纯 HTTP）")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--access-secret", default=None)
    p.add_argument("--oauth-token", default=None, help="查询已授权用户时提供")
    p.add_argument("--cookie", default="", help="覆盖 config.yaml 的 zhihu.cookie")
    p.add_argument("--types", nargs="+", default=None, choices=list(CONTENT_TYPES),
                   help="内容类型，默认 all（一次翻页覆盖全部类型）")
    p.add_argument("--limit", type=int, default=50, help="每页条数（最大 50）")
    p.add_argument("--max-items", type=int, default=None, help="每种类型的条数上限")
    p.add_argument("--since", default="", help="只处理该日期之后的内容，如 2026-11-01")
    p.add_argument("--out-dir", default=OUT_DIR)
    p.add_argument("--cache", default=None, help=f"话题缓存，默认 <out-dir>/{CACHE_NAME}")
    p.add_argument("--offline", default=None, help="用已保存的内容 JSON 重算，不调开放平台")
    p.add_argument("--no-topics", action="store_true", help="只出内容清单，不取话题")
    p.add_argument("--fresh", action="store_true", help="忽略缓存重新取")
    p.add_argument("--delay", type=float, default=1.0, help="站内请求间隔（秒），太低会被风控")
    p.add_argument("--quiet", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run(args)
    except (ConfigError, AuthError) as exc:
        print(f"配置/鉴权失败：{exc}", file=sys.stderr)
        return 2
    except (RateLimited, QuotaExceeded, RiskRejected) as exc:
        print(f"接口受限：{exc}", file=sys.stderr)
        return 3
    except (ParamError, ZhihuError, OSError, ValueError) as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1

    for fmt, path in result["files"].items():
        print(f"{fmt}: {path}")
    s = result["summary"]
    print(json.dumps({
        "contents": s["contents"],
        "with_topics": s["with_topics"],
        "topic_total": s["topic_total"],
        "unique_topics": s["unique_topics"],
        "status": {k: s[k] for k in STATUS_LABEL},
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
