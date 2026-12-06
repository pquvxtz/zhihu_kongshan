"""提交测试路由（T7）：计分 + 分析 + 阈值判定 + 降级。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request, session

from backend.services.analysis import analyze
from backend.services.encourage import load_encouragements
from backend.services.scoring import NoAnswerError, score_answers, to_dict as score_to_dict

bp = Blueprint("submit", __name__, url_prefix="/api")

RESULT_SESSION_KEY = "last_result"


@bp.post("/submit")
def submit():
    payload = request.get_json(silent=True) or {}
    answers = payload.get("answers") or {}

    try:
        score = score_answers(answers)
    except NoAnswerError as exc:
        return jsonify({"error": str(exc)}), 400

    analysis = analyze(score)
    result = {
        "encouragements": load_encouragements(2),
        "score": score_to_dict(score),
        "analysis": {
            "summary": analysis.summary,
            "special": analysis.special,
            "crisis": analysis.crisis,
            "help_message": analysis.help_message,
            "degraded": analysis.degraded,
            "dimension_highlights": list(analysis.dimension_highlights),
        },
    }

    # C-08：结果仅存会话内存，不落盘
    session[RESULT_SESSION_KEY] = result
    return jsonify(result)
