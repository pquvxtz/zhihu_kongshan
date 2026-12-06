"""推荐路由（v7）：兴趣话题 → 5 问题 → 每题 3 回答 → 按阈值决定是否批量 AI 筛选。"""
from __future__ import annotations

from flask import Blueprint, jsonify, session

from backend.services.recommender import recommend
from backend.services.topics import infer_topics
from backend.services.zhihu_client import build_open_client, site_cookie
from backend.routes.submit import RESULT_SESSION_KEY
from backend.settings import RECOMMEND_EMPTY_USER_MSG

bp = Blueprint("recommend", __name__, url_prefix="/api")


@bp.post("/recommend")
def recommend_endpoint():
    last = session.get(RESULT_SESSION_KEY) or {}
    analysis = last.get("analysis") or {}
    if not last:
        return jsonify({"error": "请先完成测试"}), 400

    if analysis.get("crisis"):
        # 高风险：跳出推荐逻辑，只返回求助渠道
        return jsonify({
            "items": [], "crisis": True,
            "help_message": analysis.get("help_message", ""),
        })

    try:
        client = build_open_client()  # 单次请求共享一个 client，便于额度计数
        topics = infer_topics(cookie=site_cookie(), client=client)
        result = recommend(
            topics,
            special=bool(analysis.get("special")),
            highlights=tuple(analysis.get("dimension_highlights") or ()),
            client=client,
        )
    except Exception as exc:
        return jsonify({"error": f"推荐失败：{type(exc).__name__}"}), 500

    user_message = "" if result.items else RECOMMEND_EMPTY_USER_MSG
    return jsonify({
        "items": [
            {
                "question": item.question,
                "answer": item.answer,
                "ai_selected": item.ai_selected,
            }
            for item in result.items
        ],
        "topics": list(result.topics.topics),
        "topic_source": result.topics.source,
        "calls_used": result.calls_used,
        "degraded": result.degraded,
        "ai_filtered": result.ai_filtered,
        "user_message": user_message,
        "crisis": False,
    })
