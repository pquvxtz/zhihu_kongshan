"""结果分析服务（T7）：chat 状态描述 + 高风险检测 + 阈值判定。

- 调用看山 API 生成状态描述性文案（非诊断）。
- 高风险表达检测：命中则跳出评分逻辑，返回求助渠道（FR-6 / 题库 §六）。
- 50% 阈值判定：超过走专项推荐，未超走常规（FR-7）。
- chat 失败：回退到本地维度描述 + 重试入口（FR-6 降级）。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from .chat_utils import normalize_chat_text
from .scoring import ScoreResult
from .zhihu_client import build_open_client
from ..settings import (
    AI_ANALYZE_PROMPT,
    CHAT_MODEL,
    CRISIS_HELP_MSG,
    PERCENT_THRESHOLD,
)

logger = logging.getLogger(__name__)

# 高风险表达关键词（命中即跳出评分，展示求助渠道）
CRISIS_PATTERNS = (
    "自伤", "自残", "自杀", "结束生命", "不想活", "活不下去", "不想活了",
    "伤害自己", "一了百了", "没有活下去的意义", "生不如死",
)


@dataclass(frozen=True)
class AnalysisResult:
    summary: str
    special: bool                 # 是否走专项推荐
    crisis: bool = False          # 是否命中高风险
    help_message: str = ""
    degraded: bool = False        # 是否走了本地降级描述
    dimension_highlights: tuple[str, ...] = ()


def detect_crisis(text: str) -> bool:
    """检测文本中的高风险表达。"""
    if not text:
        return False
    normalized = re.sub(r"\s+", "", text)
    return any(pattern in normalized for pattern in CRISIS_PATTERNS)


def analyze(result: ScoreResult) -> AnalysisResult:
    """基于计分结果生成分析。纯业务函数，不读写 session。"""
    special = result.percent >= PERCENT_THRESHOLD
    # 按维度百分比排序，取前 2 个偏高维度
    ranked = sorted(
        result.dimension_percent.items(), key=lambda kv: kv[1], reverse=True
    )
    highlights = tuple(dim for dim, pct in ranked[:2] if pct > 0)

    prompt = _build_prompt(result, highlights)
    try:
        response = build_open_client().chat(prompt, model=CHAT_MODEL, retry=False)
        if not isinstance(response, dict):
            raise TypeError(f"chat response type={type(response).__name__}")
        content = normalize_chat_text(response.get("content")).strip()
        if not content:
            raise ValueError("chat 返回空内容")

        # AI 输出中若出现高风险表达，同样跳出评分逻辑
        if detect_crisis(content):
            return AnalysisResult(
                summary="", special=False, crisis=True,
                help_message=CRISIS_HELP_MSG,
            )

        return AnalysisResult(summary=content, special=special, dimension_highlights=highlights)
    except Exception:
        logger.exception("analysis chat failed")
        # 降级：本地维度描述 + 重试入口提示
        summary = _local_summary(result, highlights)
        return AnalysisResult(
            summary=summary, special=special, degraded=True,
            dimension_highlights=highlights,
        )


def _build_prompt(result: ScoreResult, highlights: tuple[str, ...]) -> str:
    dims_line = "、".join(highlights) if highlights else "各维度"
    return (
        f"{AI_ANALYZE_PROMPT}\n"
        f"压力百分比：{result.percent}%\n"
        f"得分较高的维度：{dims_line}\n"
        f"维度百分比：{result.dimension_percent}\n"
        "请用两到三句话给出状态描述性分析。"
    )


def _local_summary(result: ScoreResult, highlights: tuple[str, ...]) -> str:
    dims = "、".join(highlights) if highlights else "各维度"
    return (
        f"你的最近状态在{dims}方面相对明显。"
        "建议关注睡眠、休息与任务节奏，必要时做一次更完整的评估。"
        "（AI 分析暂不可用，以上为本地描述）"
    )
