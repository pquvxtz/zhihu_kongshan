"""计分纯函数（T6）：文字题 + 图片题统一 0–3 分，跳题按已答题数归一。

- 每题 A=0 / B=1 / C=2 / D=3；跳过（None 或空）不进分母。
- 百分比 = 总分 / (已答题数 × 3) × 100，范围 0–100。
- 文字题与图片题等权；图片题只参与总分（题干为情境题，无维度归属）。
- 全部跳过时抛 NoAnswerError（FR-5 / 验收标准 5）。
- 纯函数：不读写 session、不发请求、不产生副作用。
"""
from __future__ import annotations

from dataclasses import dataclass

from .questions import Question, select_text_questions
from ..settings import IMAGE_QUESTIONS, NO_ANSWER_MSG, SCORE_MAX

OPTION_SCORE = {"A": 0, "B": 1, "C": 2, "D": 3}


class NoAnswerError(ValueError):
    """全部题目被跳过，无法生成压力结果。"""

    def __init__(self, message: str = NO_ANSWER_MSG):
        super().__init__(message)


@dataclass(frozen=True)
class ScoreResult:
    total_score: int
    answered_count: int
    percent: float
    dimension_scores: dict[str, int]          # 已答题的维度得分
    dimension_answered: dict[str, int]        # 各维度已答题数（用于维度归一）
    dimension_percent: dict[str, float]       # 各维度百分比（0–100）


def _default_questions() -> list[Question]:
    """默认题目集合：6 文字题（抽题规则）+ 4 图片题（g1–g4）。"""
    questions = list(select_text_questions())
    for q in IMAGE_QUESTIONS:
        questions.append(Question(
            id=q["key"],
            dimension="图片情境",
            prompt=q["prompt"],
            options=("图1", "图2", "图3", "图4"),
            option_set="IMAGE",
        ))
    return questions


def score_answers(
    answers: dict[str, str | None],
    questions: list[Question] | None = None,
) -> ScoreResult:
    """根据答案计算压力结果。

    :param answers: {题目 id: 'A'/'B'/'C'/'D' 或 None(跳过)}
    :param questions: 题目定义；None 时按默认抽题规则生成
    :raises NoAnswerError: 全部题目跳过
    """
    questions = questions if questions is not None else _default_questions()
    answers = answers or {}

    total = 0
    answered = 0
    dim_scores: dict[str, int] = {}
    dim_answered: dict[str, int] = {}

    for q in questions:
        raw = answers.get(q.id)
        key = str(raw).strip().upper() if raw else ""
        if key not in OPTION_SCORE:
            continue  # 跳过或未答：不进分母
        score = OPTION_SCORE[key]
        total += score
        answered += 1
        dim_scores[q.dimension] = dim_scores.get(q.dimension, 0) + score
        dim_answered[q.dimension] = dim_answered.get(q.dimension, 0) + 1

    if answered == 0:
        raise NoAnswerError()

    percent = round(total / (answered * SCORE_MAX) * 100, 2)
    dim_percent = {
        dim: round(dim_scores[dim] / (cnt * SCORE_MAX) * 100, 2)
        for dim, cnt in dim_answered.items()
    }
    return ScoreResult(
        total_score=total,
        answered_count=answered,
        percent=percent,
        dimension_scores=dim_scores,
        dimension_answered=dim_answered,
        dimension_percent=dim_percent,
    )


def to_dict(result: ScoreResult) -> dict:
    """序列化为 API 响应体。"""
    return {
        "total_score": result.total_score,
        "answered_count": result.answered_count,
        "percent": result.percent,
        "dimension_scores": result.dimension_scores,
        "dimension_answered": result.dimension_answered,
        "dimension_percent": result.dimension_percent,
    }
