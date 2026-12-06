"""话题名称清洗与去重工具。

开放平台不返回话题标签；`user_content_topics.py` 通过站内只读 HTTP 获取话题后，
使用本模块的纯函数做名称清洗、ID 归一和去重。本模块不发起网络请求。
"""
from __future__ import annotations

import re

TOPIC_HREF = re.compile(r"(?:https?:)?//(?:www\.)?zhihu\.com/topic/(\d+)")
# 话题卡片会拼上「94% 知友推荐 · 1.1 万人评价 + 简介」
NOISE_RE = re.compile(r"\s*\d+%\s*知友推荐.*$|\s*\d+(?:\.\d+)?\s*万人评价.*$", re.S)


def normalize_topic(name: str, href: str = "") -> dict:
    text = NOISE_RE.sub("", (name or "").replace("\u200b", ""))
    text = re.split(r"\n", text)[0]
    text = re.sub(r"\s+", " ", text).strip()
    m = TOPIC_HREF.search(href or "")
    tid = m.group(1) if m else ""
    return {
        "topic_id": tid,
        "topic_name": text,
        "topic_url": f"https://www.zhihu.com/topic/{tid}" if tid else "",
    }


def dedupe_topics(topics: list[dict]) -> list[dict]:
    seen, out = set(), []
    for t in topics or []:
        key = t.get("topic_id") or t.get("topic_name")
        if not key or key in seen or not (t.get("topic_name") or "").strip():
            continue
        seen.add(key)
        out.append(t)
    return out


def clean_page_title(title: str) -> str:
    return re.sub(r"\s*-\s*知乎\s*$", "", (title or "").replace("\u200b", "")).strip()
