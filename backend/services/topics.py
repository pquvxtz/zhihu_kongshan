"""兴趣话题推断（T9）：创作标签优先，推荐问题标签兜底。

- 创作标签：通过 `user_content_topics` 读取用户创作内容的话题（需 Cookie）。
- 兜底：通过 `recommend_questions` 获取平台推荐问题，再用 `topics_extract` 的话题字段
  （推荐结果本身不含标签，故从推荐问题的标题中做轻量关键词提取）。
- **不读取用户浏览历史**；画像推荐（Query 为空）为后期计划（C-09）。
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field

from .rate_limit import TokenBucket
from .zhihu_client import RAW_PY_DIR, build_open_client
from ..settings import (
    FETCH_JITTER,
    RECOMMEND_QUESTION_COUNT,
    RECOMMEND_QUERY_TOPIC,
    SITE_BURST,
    SITE_RATE,
    TOPIC_FETCH_DELAY,
    TOPIC_FETCH_LIMIT,
)

# 轻量关键词 -> 话题标签（兜底用；从问题标题中提取兴趣方向）
_KEYWORD_TOPICS = (
    ("睡眠", "睡眠"), ("失眠", "睡眠"), ("熬夜", "睡眠"), ("早起", "睡眠"),
    ("工作", "职场"), ("职场", "职场"), ("加班", "职场"), ("领导", "职场"),
    ("学习", "学习"), ("考研", "学习"), ("考试", "学习"), ("大学", "教育"),
    ("压力", "压力管理"), ("焦虑", "压力管理"), ("情绪", "心理"),
    ("恋爱", "情感"), ("婚姻", "情感"), ("家庭", "家庭"), ("父母", "家庭"),
    ("健康", "健康"), ("运动", "运动"), ("健身", "运动"), ("饮食", "健康"),
    ("钱", "财务"), ("收入", "财务"), ("理财", "财务"), ("买房", "财务"),
)


@dataclass(frozen=True)
class TopicInference:
    topics: tuple[str, ...]
    source: str              # "creation" | "recommended" | "default"
    degraded: bool = False
    calls_used: int = 0      # 本阶段消耗的「问题发现」调用数（纳入单请求额度）
    recommended_rows: tuple[dict, ...] = field(default_factory=tuple)  # v8：复用推荐问题


_topic_cache: dict = {}
_site_bucket = TokenBucket(SITE_RATE, SITE_BURST)


def _keywords_to_topics(text: str) -> list[str]:
    found = []
    for kw, topic in _KEYWORD_TOPICS:
        if kw in text and topic not in found:
            found.append(topic)
    return found


def _creation_topics(client, cookie: str, limit: int = TOPIC_FETCH_LIMIT) -> list[str]:
    """读取创作内容话题（需 Cookie）；v8 限 8 条、加站点令牌桶与抖动。"""
    global _topic_cache
    if not cookie or not cookie.strip():
        return []
    try:
        import sys
        if str(RAW_PY_DIR) not in sys.path:
            sys.path.insert(0, str(RAW_PY_DIR))
        from user_content_topics import TopicFetcher, aggregate, collect, fetch_topics, resolve  # type: ignore

        rows = collect(client, types=("all",), limit=min(limit, TOPIC_FETCH_LIMIT),
                       max_items=min(limit, TOPIC_FETCH_LIMIT))
        if not rows:
            return []
        fetcher = TopicFetcher(cookie=cookie, delay=TOPIC_FETCH_DELAY)
        original_for = fetcher.topics_for
        original_sleep = fetcher._sleep

        def limited_for(kind: str, cid: str):
            _site_bucket.acquire()
            return original_for(kind, cid)

        def jitter_sleep():
            original_sleep()
            if FETCH_JITTER > 0:
                time.sleep(random.uniform(0, FETCH_JITTER))

        fetcher.topics_for = limited_for
        fetcher._sleep = jitter_sleep
        cache = fetch_topics(rows, fetcher=fetcher, cache=_topic_cache)
        _topic_cache = cache
        resolved = resolve(rows, cache)
        summary = aggregate(resolved)
        return [t["topic_name"] for t in summary["topics"] if t.get("topic_name")]
    except Exception:
        return []


def _recommended_topics(client, query: str, count: int = RECOMMEND_QUESTION_COUNT):
    """从平台推荐问题标题提取标签；返回 (标签列表, 调用次数, 原始行)。"""
    topics: list[str] = []
    calls = 0
    rows: list[dict] = []
    try:
        rows = list(client.recommend_questions(query=query, count=count, max_calls=1) or [])
        calls = 1
        for row in rows:
            for topic in _keywords_to_topics(row.get("title") or ""):
                if topic not in topics:
                    topics.append(topic)
    except Exception:
        pass
    return topics, calls, rows


def infer_topics(*, cookie: str = "", max_topics: int = 3, client=None) -> TopicInference:
    """推断兴趣话题：创作标签 → 推荐问题标签 → 默认话题。"""
    client = client or build_open_client()

    creation = _creation_topics(client, cookie)
    if creation:
        return TopicInference(topics=tuple(creation[:max_topics]), source="creation")

    recommended, calls, rows = _recommended_topics(
        client, RECOMMEND_QUERY_TOPIC, count=RECOMMEND_QUESTION_COUNT
    )
    if recommended:
        return TopicInference(
            topics=tuple(recommended[:max_topics]), source="recommended", calls_used=calls,
            recommended_rows=tuple(rows[:RECOMMEND_QUESTION_COUNT]),
        )

    return TopicInference(
        topics=(RECOMMEND_QUERY_TOPIC,), source="default", degraded=True, calls_used=calls,
        recommended_rows=tuple(rows[:RECOMMEND_QUESTION_COUNT]),
    )
