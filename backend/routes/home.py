"""首页数据路由（T4）：热榜 20 条 + 10 题按 2:1 交错。"""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify

from backend.services.cache import TTLCache
from backend.services.questions import select_text_questions, to_dict
from backend.services.zhihu_client import build_open_client
from backend.settings import (
    DEGRADED_MSG,
    HOT_LIST_CACHE_TTL,
    HOT_LIST_COUNT,
    IMAGE_OPTIONS,
    IMAGE_QUESTIONS,
    INTERLEAVE_AFTER,
    TEXT_QUESTION_COUNT,
    get_settings,
)

bp = Blueprint("home", __name__, url_prefix="/api")
hot_cache = TTLCache()


def _image_questions() -> list[dict]:
    result = []
    for q in IMAGE_QUESTIONS:
        key = q["key"]
        result.append({
            "id": key,
            "type": "image",
            "prompt": q["prompt"],
            "options": [
                {"key": opt, "image": f"/pressure_png/{key}-{i}.png"}
                for i, opt in enumerate(IMAGE_OPTIONS, start=1)
            ],
        })
    return result


def _build_items(hot: list[dict], questions: list[dict]) -> list[dict]:
    """每 INTERLEAVE_AFTER 条热榜后插 1 题。"""
    items: list[dict] = []
    q_index = 0
    for i, row in enumerate(hot, start=1):
        items.append({"kind": "hot", **row})
        if i % INTERLEAVE_AFTER == 0 and q_index < len(questions):
            items.append({"kind": "question", "question": questions[q_index]})
            q_index += 1
    # 热榜不足导致题目剩余时，追加到末尾保证题目总数
    while q_index < len(questions):
        items.append({"kind": "question", "question": questions[q_index]})
        q_index += 1
    return items


def build_home_payload(hot: list[dict], *, degraded: bool = False) -> dict:
    settings = get_settings()
    questions = _image_questions()
    questions.extend(to_dict(q) for q in select_text_questions(TEXT_QUESTION_COUNT))

    # 热榜不足时以占位填满，保持首页条数稳定
    padded = list(hot)
    while len(padded) < HOT_LIST_COUNT:
        rank = len(padded) + 1
        padded.append({
            "rank": rank,
            "title": "热榜内容暂时不可用",
            "url": "",
            "summary": "",
            "thumbnail_url": "",
            "placeholder": True,
        })

    return {
        "items": _build_items(padded[:HOT_LIST_COUNT], questions),
        "hot_count": min(len(hot), HOT_LIST_COUNT),
        "question_count": len(questions),
        "degraded": degraded or len(hot) < HOT_LIST_COUNT,
        "message": DEGRADED_MSG if (degraded or len(hot) < HOT_LIST_COUNT) else "",
        "threshold": settings.percent_threshold,
    }


@bp.get("/home")
def home():
    degraded = False
    try:
        hot, hit = hot_cache.get_or_load(
            "hot_list",
            lambda: build_open_client().hot_list(limit=HOT_LIST_COUNT),
            ttl=HOT_LIST_CACHE_TTL,
        )
        current_app.logger.info("hot_list cache hit=%s", hit)
    except Exception as exc:  # 接口失败/超时：返回占位数据，不阻塞答题
        hot = []
        degraded = True
        current_app.logger.warning("hot_list failed: %s", type(exc).__name__)
    return jsonify(build_home_payload(hot, degraded=degraded))
