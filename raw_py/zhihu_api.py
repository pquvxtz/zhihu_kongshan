"""知乎开放平台客户端（developer.zhihu.com）。

依据当前目录下的接口文档实现：
    hot_search.md    GET /api/v1/content/hot_list    热榜
    user_content.md  GET /api/v1/user/contents       个人创作内容（回答/问题/文章…）

鉴权：Authorization: Bearer <access_secret> + X-Request-Timestamp（秒级）。
Access Secret 从 config.yaml 读取，见 config.py。

响应统一信封：{"Code": 0, "Message": "success", "Data": {...}}，
Code != 0 时按文档错误码映射为具体异常类型。
"""
from __future__ import annotations

import gzip
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime
from html import unescape
from typing import Iterator, Sequence

from config import Config, mask_secret

DEFAULT_BASE_URL = "https://developer.zhihu.com"
DEFAULT_OAUTH_BASE_URL = "https://openapi.zhihu.com"

HOT_LIST_LIMIT_MAX = 30       # hot_search.md：最大 30，越界服务端回退为 30
RECOMMEND_COUNT_MAX = 20      # question_recommand.md：Count 范围 1-20，默认 5
ANSWER_LIMIT_MAX = 50         # question_answer.md：Limit 范围 1-50，默认 20
CHAT_PATH = "/v1/chat/completions"                    # chat_api.md
CHAT_MODELS = ("zhida-fast-1p5", "zhida-thinking-1p5", "zhida-agent")
CONTENT_LIMIT_MAX = 50        # user_content.md：最大 50
CONTENT_TYPES = ("all", "answer", "article", "zvideo", "pin", "question")
SORT_FIELDS = ("like_count", "ts")
SORT_ORDERS = ("asc", "desc")


# --------------------------------------------------------------------------- #
# 异常：按文档错误码分类
# --------------------------------------------------------------------------- #
class ZhihuError(Exception):
    """所有开放平台异常的基类。"""

    code: int | None = None


class AuthError(ZhihuError):
    """20001 鉴权或授权失败。"""


class ParamError(ZhihuError):
    """10001 参数错误或内容不可用。"""


class RateLimited(ZhihuError):
    """30001 频率、并发或当日额度超限。"""


class QuotaExceeded(ZhihuError):
    """30002 额外配置的成功次数额度耗尽。"""


class RiskRejected(ZhihuError):
    """30003 请求被风控拒绝。"""


class ServerError(ZhihuError):
    """90001 服务内部错误。"""


class TransportError(ZhihuError):
    """网络层失败（超时、连接错误、非 JSON 响应）。"""


ERROR_MAP = {
    10001: ParamError,
    20001: AuthError,
    30001: RateLimited,
    30002: QuotaExceeded,
    30003: RiskRejected,
    90001: ServerError,
}

ERROR_HINT = {
    20001: "请检查 config.yaml 中的 zhihu.access_secret 是否正确、是否已过期。",
    30001: "触发频率或当日额度限制，调大 zhihu.delay 后稍后重试，不要持续重试。",
    30002: "累计成功次数额度已耗尽，需在开放平台扩充额度。",
    30003: "请求被风控拒绝，请降低频率并核对调用方身份。",
}

RETRYABLE_HTTP = (429, 500, 502, 503, 504)


# --------------------------------------------------------------------------- #
# 传输层（可注入，便于离线测试）
# --------------------------------------------------------------------------- #
class UrllibTransport:
    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout

    def get(self, url: str, headers: dict):
        return self._send(url, headers, None, "GET")

    def post(self, url: str, headers: dict, body: bytes):
        return self._send(url, headers, body, "POST")

    def _send(self, url: str, headers: dict, body: bytes | None, method: str):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.getcode(), self._decode(resp)
        except urllib.error.HTTPError as exc:
            return exc.code, self._decode(exc)

    @staticmethod
    def _decode(resp) -> bytes:
        data = resp.read()
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip":
            try:
                return gzip.decompress(data)
            except OSError:
                return data
        if encoding == "deflate":
            try:
                return zlib.decompress(data)
            except zlib.error:
                return zlib.decompress(data, -zlib.MAX_WBITS)
        return data


# --------------------------------------------------------------------------- #
# 字段归一化
# --------------------------------------------------------------------------- #
_TAG_RE = re.compile(r"<[^>]+>")


def clean_text(text) -> str:
    """去 HTML 标签（含搜索结果的 <em> 高亮）与实体转义。"""
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", str(text))
    text = _TAG_RE.sub("", text)
    return re.sub(r"[ \t]*\n[ \t]*", "\n", unescape(text)).strip()


def fmt_ts(ts) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError, OSError, OverflowError):
        return ""


def normalize_hot_item(item: dict, rank: int) -> dict:
    """hot_search.md 的 Item：Title / Url / ThumbnailUrl / Summary。"""
    item = item or {}
    return {
        "rank": rank,
        "title": clean_text(item.get("Title")),
        "url": item.get("Url", ""),
        "summary": clean_text(item.get("Summary")),
        "thumbnail_url": item.get("ThumbnailUrl", ""),
    }


def normalize_content_item(item: dict) -> dict:
    """user_content.md 的 ContentItem。"""
    item = item or {}
    return {
        "content_type": item.get("ContentType", ""),
        "title": clean_text(item.get("Title")),
        "created_at": fmt_ts(item.get("CreatedAt")),
        "created_ts": int(item.get("CreatedAt") or 0),
        "like_count": int(item.get("LikeCount") or 0),
        "comment_count": int(item.get("CommentCount") or 0),
        "favorite_count": int(item.get("FavoriteCount") or 0),
        "url": item.get("Url", ""),
        "summary": clean_text(item.get("Summary")),
    }


def normalize_question(item: dict) -> dict:
    """question_recommand.md 的推荐项：仅 Title / Url。"""
    item = item or {}
    url = str(item.get("Url") or "").strip()
    qid = ""
    m = re.search(r"/question/(\d+)", url)
    if m:
        qid = m.group(1)
    return {
        "order": 0,
        "question_id": qid,
        "title": clean_text(item.get("Title")),
        "url": url,
    }


def normalize_answer_item(item: dict) -> dict:
    """question_answer.md 的回答项：ContentType / ContentToken / Url / Summary。"""
    item = item or {}
    token = str(item.get("ContentToken") or "").strip()
    return {
        "content_type": item.get("ContentType") or "answer",
        "content_token": token,
        "url": str(item.get("Url") or "").strip(),
        "summary": clean_text(item.get("Summary")),
    }


# --------------------------------------------------------------------------- #
# 客户端
# --------------------------------------------------------------------------- #

class ZhihuOpenClient:
    def __init__(
        self,
        access_secret: str,
        *,
        oauth_token: str = "",
        base_url: str = DEFAULT_BASE_URL,
        transport=None,
        timeout: float = 20.0,
        delay: float = 0.5,
        max_retries: int = 3,
        retry_backoff: float = 2.0,
        max_pages: int = 100,
    ):
        if not access_secret:
            raise AuthError("缺少 Access Secret：请在 config.yaml 配置 zhihu.access_secret")
        self.access_secret = access_secret
        self.oauth_token = oauth_token or ""
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.transport = transport or UrllibTransport(timeout=timeout)
        self.delay = delay
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        self.max_pages = max_pages
        self.warnings: list[str] = []
        self.call_count = 0  # 实际发出的 HTTP 请求数，用于额度核对

    @classmethod
    def from_config(cls, cfg: Config, *, transport=None) -> "ZhihuOpenClient":
        return cls(
            cfg.require_secret(),
            oauth_token=cfg.oauth_token,
            base_url=cfg.base_url,
            transport=transport,
            timeout=cfg.timeout,
            delay=cfg.delay,
            max_retries=cfg.max_retries,
            retry_backoff=cfg.retry_backoff,
        )

    def __repr__(self) -> str:  # 避免 repr 泄露凭据
        return f"<ZhihuOpenClient base_url={self.base_url} secret={mask_secret(self.access_secret)}>"

    # ---------------- HTTP ---------------- #
    def _headers(self, *, with_oauth: bool = True) -> dict:
        headers = {
            "Authorization": f"Bearer {self.access_secret}",
            "X-Request-Timestamp": str(int(time.time())),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
            "User-Agent": "zhihu-openapi-client/1.0 (+python-stdlib)",
        }
        if with_oauth and self.oauth_token:
            headers["X-OAuth-Token"] = self.oauth_token
        return headers

    def _url(self, path: str, params: dict | None = None) -> str:
        query = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        url = f"{self.base_url}{path}"
        return f"{url}?{urllib.parse.urlencode(query)}" if query else url

    def request(
        self,
        path: str,
        params: dict | None = None,
        *,
        with_oauth: bool = True,
        retry: bool = True,
    ) -> dict:
        """发请求并拆信封，返回 Data。失败按错误码抛出对应异常。

        retry=False 用于额度敏感接口：单次调用，失败直接抛出，绝不自动重发。
        """
        url = self._url(path, params)
        self.call_count += 1
        attempt = 0
        while True:
            attempt += 1
            try:
                status, body = self.transport.get(url, self._headers(with_oauth=with_oauth))
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if not retry or attempt > self.max_retries:
                    raise TransportError(f"请求失败：{path} —— {exc}") from exc
                time.sleep(self.retry_backoff * attempt + random.uniform(0, 0.5))
                continue

            try:
                return self._unwrap(status, body, path)
            except (RateLimited, ServerError, TransportError) as exc:
                # v8：频率/并发/额度限制一律不重试，避免放大 30001
                if not retry or isinstance(exc, RateLimited):
                    raise
                retryable = status in RETRYABLE_HTTP or isinstance(exc, ServerError)
                if not retryable or attempt > self.max_retries:
                    raise
                time.sleep(self.retry_backoff * attempt + random.uniform(0, 0.5))

    def _unwrap(self, status: int, body: bytes, path: str) -> dict:
        try:
            payload = json.loads((body or b"").decode("utf-8", errors="replace"))
        except ValueError:
            raise TransportError(f"响应不是合法 JSON（HTTP {status}）：{path}") from None
        if not isinstance(payload, dict):
            raise TransportError(f"响应结构异常（HTTP {status}）：{path}")

        code = payload.get("Code")
        message = payload.get("Message") or ""
        if code in (0, None) and status < 400:
            data = payload.get("Data")
            return data if isinstance(data, dict) else {}

        exc_cls = ERROR_MAP.get(code)
        if exc_cls is None:
            exc_cls = AuthError if status in (401, 403) else TransportError
        hint = ERROR_HINT.get(code, "")
        exc = exc_cls(f"[Code={code}] {message or f'HTTP {status}'}（{path}）" + (f"\n{hint}" if hint else ""))
        exc.code = code
        raise exc

    # ---------------- 分页 ---------------- #
    def _paginate(self, path: str, params: dict, *, limit: int, max_items: int | None) -> Iterator[dict]:
        """按文档规则翻页：只认 Paging.IsEnd / Paging.NextOffset，不按 Items 条数推算。"""
        offset = params.get("Offset", 0)
        emitted = 0
        for page in range(self.max_pages):
            data = self.request(path, {**params, "Offset": offset, "Limit": limit})
            for item in data.get("Items") or []:
                yield item
                emitted += 1
                if max_items and emitted >= max_items:
                    return

            paging = data.get("Paging") or {}
            if paging.get("IsEnd", True):
                return
            next_offset = paging.get("NextOffset")
            if next_offset in (None, ""):
                # 文档要求：IsEnd=false 但缺 NextOffset 时停止，避免重复请求
                self.warnings.append(f"{path} 分页信息不完整（IsEnd=false 但无 NextOffset），已停止翻页")
                return
            if str(next_offset) == str(offset):
                self.warnings.append(f"{path} NextOffset 未推进（{next_offset}），已停止翻页")
                return
            offset = next_offset
            if self.delay:
                time.sleep(self.delay)
        self.warnings.append(f"{path} 达到最大翻页数 {self.max_pages}，结果可能不完整")

    # ---------------- 1. 热榜 ---------------- #
    def hot_list(self, limit: int = HOT_LIST_LIMIT_MAX) -> list[dict]:
        """GET /api/v1/content/hot_list —— 热榜。单次最多 30 条，无分页。"""
        limit = max(1, min(int(limit), HOT_LIST_LIMIT_MAX))
        data = self.request("/api/v1/content/hot_list", {"Limit": limit}, with_oauth=False)
        items = data.get("Items") or []
        return [normalize_hot_item(item, i) for i, item in enumerate(items[:limit], start=1)]

    # ---------------- 2. 个人创作内容 ---------------- #
    def user_contents(
        self,
        content_type: str = "all",
        *,
        limit: int = 20,
        offset: int = 0,
        sort_field: str = "ts",
        sort_order: str = "desc",
        max_items: int | None = None,
    ) -> list[dict]:
        """GET /api/v1/user/contents —— 个人创作内容，自动翻页。"""
        if content_type not in CONTENT_TYPES:
            raise ParamError(f"ContentType 非法：{content_type}，可选 {', '.join(CONTENT_TYPES)}")
        if sort_field not in SORT_FIELDS:
            raise ParamError(f"SortField 非法：{sort_field}，可选 {', '.join(SORT_FIELDS)}")
        if sort_order not in SORT_ORDERS:
            raise ParamError(f"SortOrder 非法：{sort_order}，可选 {', '.join(SORT_ORDERS)}")

        params = {
            "ContentType": content_type,
            "SortField": sort_field,
            "SortOrder": sort_order,
            "Offset": offset,
        }
        page_size = max(1, min(int(limit), CONTENT_LIMIT_MAX))
        rows = self._paginate("/api/v1/user/contents", params, limit=page_size, max_items=max_items)
        return [normalize_content_item(item) for item in rows]

    def answers(self, *, limit: int = 20, max_items: int | None = None, **kwargs) -> list[dict]:
        """个人发布的回答。"""
        return self.user_contents("answer", limit=limit, max_items=max_items, **kwargs)

    # ---------------- 3. 参与过的话题（问题维度） ---------------- #
    def participated_questions(
        self,
        *,
        kinds: Sequence[str] = ("answer", "question"),
        limit: int = 50,
        max_items: int | None = None,
    ) -> list[dict]:
        """参与过的话题汇总。

        开放平台 ContentItem 没有 topic 字段，能拿到的最细粒度是“问题”：
        回答过的问题（ContentType=answer，Title 即问题标题）+ 自己提出的问题
        （ContentType=question）。按标题去重，participation 标出参与方式。
        """
        unknown = set(kinds) - {"answer", "question"}
        if unknown:
            raise ParamError(f"未知参与方式：{sorted(unknown)}，可选 answer / question")

        role = {"answer": "answered", "question": "asked"}
        merged: dict[str, dict] = {}
        order: list[str] = []
        for kind in kinds:
            for row in self.user_contents(kind, limit=limit, max_items=max_items):
                key = row["title"] or row["url"]
                if not key:
                    continue
                if key in merged:
                    entry = merged[key]
                    if role[kind] not in entry["participation"]:
                        entry["participation"].append(role[kind])
                    entry["like_count"] += row["like_count"]
                    entry["comment_count"] += row["comment_count"]
                    entry["content_count"] += 1
                    continue
                merged[key] = {
                    "title": row["title"],
                    "participation": [role[kind]],
                    "content_count": 1,
                    "like_count": row["like_count"],
                    "comment_count": row["comment_count"],
                    "favorite_count": row["favorite_count"],
                    "created_at": row["created_at"],
                    "url": row["url"],
                }
                order.append(key)

        rows = [merged[k] for k in order]
        return rows[:max_items] if max_items else rows

    def participation_summary(self, rows: Sequence[dict] | None = None, **kwargs) -> dict:
        """对全部创作内容做统计，用于 topics 命令的概览区。"""
        contents = list(rows) if rows is not None else self.user_contents("all", **kwargs)
        by_type: dict[str, int] = {}
        likes = comments = favorites = 0
        stamps = []
        for row in contents:
            by_type[row["content_type"]] = by_type.get(row["content_type"], 0) + 1
            likes += row["like_count"]
            comments += row["comment_count"]
            favorites += row["favorite_count"]
            if row["created_ts"]:
                stamps.append(row["created_ts"])
        return {
            "total": len(contents),
            "by_type": by_type,
            "like_count": likes,
            "comment_count": comments,
            "favorite_count": favorites,
            "earliest": fmt_ts(min(stamps)) if stamps else "",
            "latest": fmt_ts(max(stamps)) if stamps else "",
        }

    # ---------------- 4. 问题推荐（额度敏感，单次调用） ---------------- #
    def recommend_questions(
        self,
        *,
        query: str = "",
        count: int = 5,
        max_calls: int = 1,
    ) -> list[dict]:
        """GET /api/v1/user/question_recommendations —— 推荐适合回答的问题。

        「问题发现」额度每天仅 100 次（未实名 10 次），因此此方法：
          * 只发一次请求，retry=False，失败直接抛出，不自动重发；
          * 断言实际请求数不超过 max_calls，超出即抛错，防止误改成循环。
        query 为空表示按当前账号画像推荐（文档：不传 Query 与传空串语义不同，
        空串会被服务端判为 10001，因此这里不传该参数）。
        """
        if query is not None and str(query).strip() == "":
            query = ""
        elif query:
            query = str(query).strip()

        count = max(1, min(int(count), RECOMMEND_COUNT_MAX))
        before = self.call_count
        params = {"Count": count}
        if query:
            params["Query"] = query

        data = self.request("/api/v1/user/question_recommendations", params, retry=False)

        used = self.call_count - before
        if used > max_calls:
            raise ZhihuError(f"推荐接口被调用了 {used} 次，超过额度上限 {max_calls} 次")

        items = data.get("Items") or []
        rows = []
        for i, item in enumerate(items[:count], start=1):
            row = normalize_question(item)
            row["order"] = i
            rows.append(row)
        if len(rows) < count:
            self.warnings.append(f"推荐返回 {len(rows)} 条，少于请求的 {count} 条（文档：可能不足 Count 或为空）")
        return rows

    # ---------------- 4.1 问题回答（额度敏感，单次调用） ---------------- #
    def question_answers(
        self,
        question_url: str,
        *,
        offset: int = 0,
        limit: int = 20,
        max_calls: int = 1,
    ) -> dict:
        """GET /api/v1/content/question_answers —— 一个问题下的回答摘要。

        与问题推荐共用「问题发现」额度，因此同样单次调用、失败不自动重发。
        返回 {"question_id", "items", "paging"}；items 已被过滤，可能为空。
        """
        url = str(question_url or "").strip()
        if not url:
            raise ParamError("QuestionUrl 不能为空")
        qid = re.search(r"/question/(\d+)", url)
        if not qid:
            raise ParamError(f"QuestionUrl 非法：{url}（需要完整的知乎问题 URL）")
        offset = int(offset)
        if offset < 0:
            raise ParamError(f"Offset 不能为负数：{offset}")
        limit = max(1, min(int(limit), ANSWER_LIMIT_MAX))

        before = self.call_count
        data = self.request(
            "/api/v1/content/question_answers",
            {"QuestionUrl": url, "Offset": offset, "Limit": limit},
            retry=False,
        )
        used = self.call_count - before
        if used > max_calls:
            raise ZhihuError(f"回答接口被调用了 {used} 次，超过额度上限 {max_calls} 次")

        items = [normalize_answer_item(i) for i in (data.get("Items") or [])]
        paging = data.get("Paging") or {}
        if not paging.get("IsEnd", True):
            # 只取一页，不自动翻页；把分页状态原样交回调用方
            if paging.get("NextOffset") in (None, ""):
                self.warnings.append(f"{url} 分页信息不完整（IsEnd=false 但无 NextOffset）")
        return {
            "question_id": qid.group(1),
            "items": items,
            "paging": {
                "is_end": bool(paging.get("IsEnd", True)),
                "next_offset": paging.get("NextOffset"),
                "totals": paging.get("Totals"),
            },
        }

    # ---------------- 5. 直答（chat_api.md） ---------------- #
    def chat(
        self,
        prompt: str,
        *,
        model: str = "zhida-thinking-1p5",
        retry: bool = True,
        max_tokens_hint: int | None = None,
    ) -> dict:
        """POST /v1/chat/completions —— 直答非流式。

        文档只保证 model/messages/stream 三个字段有效，因此不额外传参。
        返回 {"content": ..., "reasoning": ..., "model": ..., "finish_reason": ...}
        """
        if model not in CHAT_MODELS:
            raise ParamError(f"model 非法：{model}，可选 {', '.join(CHAT_MODELS)}")
        if not (prompt or "").strip():
            raise ParamError("prompt 不能为空")

        body = json.dumps(
            {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False},
            ensure_ascii=False,
        ).encode("utf-8")
        url = f"{self.base_url}{CHAT_PATH}"

        attempt = 0
        while True:
            attempt += 1
            self.call_count += 1
            try:
                status, raw = self.transport.post(url, self._headers(), body)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if not retry or attempt > self.max_retries:
                    raise TransportError(f"直答请求失败：{exc}") from exc
                time.sleep(self.retry_backoff * attempt + random.uniform(0, 0.5))
                continue

            payload = self._loads_json(raw)
            # 直答的错误结构与内容接口不同：{"error": {...}}
            if isinstance(payload, dict) and payload.get("error"):
                err = payload["error"] or {}
                msg = err.get("message") or ""
                code = str(err.get("code") or "")
                if status in (401, 403) or code in ("invalid_api_key", "unauthorized"):
                    raise AuthError(f"[{code or status}] {msg}\n请检查 Access Secret。")
                if status >= 500 and retry and attempt <= self.max_retries:
                    time.sleep(self.retry_backoff * attempt + random.uniform(0, 0.5))
                    continue
                raise TransportError(f"[{code or status}] 直答失败：{msg}")
            if status >= 400:
                raise TransportError(f"HTTP {status}：直答请求失败")
            return self._parse_chat(payload, model)

    @staticmethod
    def _loads_json(raw: bytes) -> dict:
        try:
            data = json.loads((raw or b"").decode("utf-8", errors="replace"))
        except ValueError:
            raise TransportError("直答响应不是合法 JSON") from None
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _parse_chat(payload: dict, model: str) -> dict:
        choices = payload.get("choices") or []
        if not choices:
            raise TransportError("直答响应缺少 choices")
        message = (choices[0] or {}).get("message") or {}
        return {
            "content": message.get("content") or "",
            "reasoning": message.get("reasoning_content") or message.get("reasoning") or "",
            "model": payload.get("model") or model,
            "finish_reason": (choices[0] or {}).get("finish_reason") or "",
        }

    # ---------------- 凭据自检 ---------------- #
    def verify(self) -> dict:
        """用最小代价的请求验证 Access Secret 是否可用。"""
        data = self.request("/api/v1/user/contents", {"ContentType": "all", "Limit": 1, "Offset": 0})
        paging = data.get("Paging") or {}
        return {
            "ok": True,
            "secret": mask_secret(self.access_secret),
            "base_url": self.base_url,
            "oauth_token": mask_secret(self.oauth_token) if self.oauth_token else "(未配置，查询本人)",
            "totals": paging.get("Totals"),
        }


# --------------------------------------------------------------------------- #
# OAuth 2.0（OAuth.md：Authorization Code Flow）
# --------------------------------------------------------------------------- #
class ZhihuOAuthClient:
    """知乎 OAuth 授权码流程客户端。

    流程（见 OAuth.md 第二节）：
      1) authorize_url() 生成授权页链接，用户在浏览器完成登录并确认授权；
      2) 知乎重定向到 redirect_uri 并携带 ?authorization_code=...；
      3) exchange_token() 用授权码换取 access_token（POST /access_token，表单编码）；
      4) 拿到 access_token 后按需调用获取用户信息等接口。

    app_key 与 access_token 只在后端使用，禁止出现在前端或日志。
    """

    AUTHORIZE_PATH = "/authorize"
    TOKEN_PATH = "/access_token"

    def __init__(
        self,
        app_id: str,
        app_key: str,
        *,
        redirect_uri: str = "",
        base_url: str = DEFAULT_OAUTH_BASE_URL,
        transport=None,
        timeout: float = 20.0,
        max_retries: int = 3,
        retry_backoff: float = 2.0,
    ):
        if not app_id or not app_key:
            raise AuthError("缺少 OAuth 应用凭证：请在 config.yaml 配置 zhihu.oauth.app_id / app_key")
        self.app_id = app_id
        self.app_key = app_key
        self.redirect_uri = redirect_uri or ""
        self.base_url = (base_url or DEFAULT_OAUTH_BASE_URL).rstrip("/")
        self.transport = transport or UrllibTransport(timeout=timeout)
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff

    @classmethod
    def from_config(cls, cfg, *, transport=None) -> "ZhihuOAuthClient":
        app_id, app_key = cfg.require_app_credentials()
        return cls(
            app_id,
            app_key,
            redirect_uri=cfg.redirect_uri,
            base_url=cfg.oauth_base_url,
            transport=transport,
            timeout=cfg.timeout,
            max_retries=cfg.max_retries,
            retry_backoff=cfg.retry_backoff,
        )

    def __repr__(self) -> str:  # 避免 repr 泄露 app_key
        return f"<ZhihuOAuthClient app_id={self.app_id} app_key={mask_secret(self.app_key)} base_url={self.base_url}>"

    # ---------------- 1. 授权页链接 ---------------- #
    def authorize_url(self, *, redirect_uri: str = "", state: str = "") -> str:
        """生成引导用户授权的链接（GET {base_url}/authorize）。"""
        redirect = redirect_uri or self.redirect_uri
        if not redirect:
            raise ParamError("缺少 redirect_uri：请配置 zhihu.oauth.redirect_uri 或显式传入")
        params = {
            "redirect_uri": redirect,
            "app_id": self.app_id,
            "response_type": "code",
        }
        if state:
            params["state"] = state
        return f"{self.base_url}{self.AUTHORIZE_PATH}?{urllib.parse.urlencode(params)}"

    @staticmethod
    def parse_callback(query: str) -> str:
        """从回调 URL/查询串中提取 authorization_code。

        回调形如 {redirect_uri}?authorization_code={code}；
        也兼容常见的 code / error / error_description 参数，出错时抛 AuthError。
        """
        q = query.split("?", 1)[-1]
        fields = dict(urllib.parse.parse_qsl(q))
        if fields.get("error"):
            raise AuthError(
                f"授权失败：{fields.get('error')}"
                + (f" —— {fields.get('error_description')}" if fields.get("error_description") else "")
            )
        code = (fields.get("authorization_code") or fields.get("code") or "").strip()
        if not code:
            raise ParamError(f"回调 URL 中没有 authorization_code：{query}")
        return code

    # ---------------- 2. 换取 access_token ---------------- #
    def exchange_token(self, code: str, *, redirect_uri: str = "") -> dict:
        """POST {base_url}/access_token —— 用授权码换取 access_token。

        请求为 application/x-www-form-urlencoded（OAuth.md cURL 示例），
        成功返回 {"access_token", "token_type", "expires_in"}；过期秒数换算为本地时间戳。
        授权码一次性使用，失败不自动重试。
        """
        code = str(code or "").strip()
        if not code:
            raise ParamError("authorization_code 不能为空")
        redirect = redirect_uri or self.redirect_uri
        if not redirect:
            raise ParamError("缺少 redirect_uri：请配置 zhihu.oauth.redirect_uri 或显式传入")

        form = urllib.parse.urlencode({
            "app_id": self.app_id,
            "app_key": self.app_key,
            "grant_type": "authorization_code",
            "redirect_uri": redirect,
            "code": code,
        }).encode("utf-8")
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "zhihu-oauth-client/1.0 (+python-stdlib)",
        }
        url = f"{self.base_url}{self.TOKEN_PATH}"
        try:
            status, body = self.transport.post(url, headers, form)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # 授权码一次性且短时效，网络层失败也不重放，直接抛出
            raise TransportError(f"换取 access_token 失败：{exc}") from exc

        try:
            payload = json.loads((body or b"").decode("utf-8", errors="replace"))
        except ValueError:
            raise TransportError(f"响应不是合法 JSON（HTTP {status}）：{self.TOKEN_PATH}") from None
        if not isinstance(payload, dict):
            raise TransportError(f"响应结构异常（HTTP {status}）：{self.TOKEN_PATH}")

        token = str(payload.get("access_token") or "").strip()
        if status >= 400 or not token:
            message = payload.get("error_description") or payload.get("message") or payload.get("error") or ""
            exc = AuthError(f"换取 access_token 失败（HTTP {status}）{('：' + message) if message else ''}")
            if status in (401, 403):
                exc.code = 20001
            raise exc

        expires_in = int(payload.get("expires_in") or 0)
        return {
            "access_token": token,
            "token_type": payload.get("token_type") or "Bearer",
            "expires_in": expires_in,
            "expires_at": int(time.time()) + expires_in if expires_in else 0,
        }

    # ---------------- 3. 获取用户信息 ---------------- #
    def user_info(self, access_token: str) -> dict:
        """GET {base_url}/user —— 获取当前授权用户的基本信息。"""
        token = str(access_token or "").strip()
        if not token:
            raise ParamError("access_token 不能为空")
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Request-Timestamp": str(int(time.time())),
            "Accept": "application/json",
            "User-Agent": "zhihu-oauth-client/1.0 (+python-stdlib)",
        }
        try:
            status, body = self.transport.get(f"{self.base_url}/user", headers)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TransportError(f"获取用户信息失败：{exc}") from exc

        try:
            payload = json.loads((body or b"").decode("utf-8", errors="replace"))
        except ValueError:
            raise TransportError(f"响应不是合法 JSON（HTTP {status}）：/user") from None
        if not isinstance(payload, dict) or status >= 400:
            message = payload.get("message") or payload.get("error_description") or "" if isinstance(payload, dict) else ""
            exc = AuthError(f"获取用户信息失败（HTTP {status}）{('：' + message) if message else ''}")
            if status in (401, 403):
                exc.code = 20001
            raise exc
        return payload
