"""推荐链路（v7）：话题 → 5 问题 → 每题 3 候选 → 按阈值决定是否批量直答筛选。

- 额度保护：正常路径 7 次（安全上限当前 15）；`recommend_questions` /
  `question_answers` 均 max_calls=1，不自动重试/翻页；回答调用间按 ANSWER_FETCH_DELAY 节流。
- 阈值门控：非阈值用户（special=False）0 次 chat，展示全部 3 条候选；
  阈值用户（special=True）1 次批量 chat，按编号选择每题 1 条回答。
- AI 筛选：优先选择真实经历中能给出方向与鼓励的回答；失败逐题回退第 1 条。
- 不读取浏览历史；不落盘答案明细。
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass

from .cache import TTLCache
from .chat_utils import normalize_chat_text
from .rate_limit import TokenBucket
from .topics import TopicInference
from .zhihu_client import build_open_client
from ..settings import (
    AI_SELECT_PROMPT,
    ANSWER_CACHE_TTL,
    ANSWER_FETCH_DELAY,
    CHAT_MODEL,
    DISCOVERY_BURST,
    DISCOVERY_RATE,
    MAX_CALLS_PER_REQUEST,
    RECOMMEND_ANSWER_COUNT,
    RECOMMEND_QUESTION_COUNT,
)

logger = logging.getLogger(__name__)
answer_cache = TTLCache()
discovery_bucket = TokenBucket(DISCOVERY_RATE, DISCOVERY_BURST)


@dataclass(frozen=True)
class RecommendItem:
    question: dict
    answer: dict
    ai_selected: bool = False


@dataclass(frozen=True)
class RecommendResult:
    items: tuple[RecommendItem, ...]
    topics: TopicInference
    calls_used: int
    degraded: bool = False
    message: str = ""
    ai_filtered: bool = False


def _special_query(topics: TopicInference, highlights: tuple[str, ...]) -> str:
    """专项推荐：优先用高分维度对应的话题关键词。"""
    dimension_keywords = {
        "睡眠与恢复": "睡眠", "负荷与失控": "工作压力", "烦躁与紧张": "情绪管理",
        "精力与兴趣": "精力管理", "注意与效率": "专注力", "躯体信号": "健康",
        "支持与连接": "人际关系", "恢复行为": "休息调整",
    }
    for dim in highlights:
        if dim in dimension_keywords:
            return dimension_keywords[dim]
    return topics.topics[0] if topics.topics else ""


def _build_batch_select_prompt(entries: list[tuple[dict, list[dict]]]) -> str:
    """把 5 个问题与每题 3 条候选封装为一次 chat 输入。"""
    problems = []
    for index, (question, candidates) in enumerate(entries, start=1):
        labels = [chr(65 + i) for i in range(len(candidates))]
        problems.append({
            "编号": index,
            "问题": question.get("title") or "",
            "回答": {
                label: (cand.get("summary") or "")
                for label, cand in zip(labels, candidates)
            },
        })
    expected = "；".join(
        f"{i}:{chr(65 + len(cands) - 1)}"
        for i, (_, cands) in enumerate(entries, start=1)
    )
    return (
        f"{AI_SELECT_PROMPT}\n"
        f"以下是待分析的内容（JSON）：\n"
        f"{json.dumps({'problems': problems}, ensure_ascii=False)}\n"
        f"必须逐行输出，每行一个「编号:字母」，例如 {expected}；"
        f"不要输出解释、JSON、题号汉字或额外文字。"
    )


def _parse_batch_choices(content: str, counts: dict[int, int]) -> dict[int, int]:
    """兼容多种模型输出格式，返回 {题号索引: 候选索引}。"""
    text = unicodedata.normalize("NFKC", normalize_chat_text(content)).upper()
    choices: dict[int, int] = {}

    def put(number: int, letter: str) -> None:
        index = number - 1
        answer = ord(letter) - ord("A")
        if index in counts and 0 <= answer < counts[index] and index not in choices:
            choices[index] = answer

    # JSON / 伪 JSON：{"1":"A", "2":"B"} 或 '1': 'C'
    for match in re.finditer(r"[\"']?(\d+)[\"']?\s*:\s*[\"']?([A-Z])[\"']?", text):
        put(int(match.group(1)), match.group(2))

    # 编号行：1:A / 1. A / 1) A / 第1题：A / 问题1：A
    for match in re.finditer(r"(?:第|问题)?\s*(\d+)\s*(?:题)?\s*[:.、)\-]\s*([A-Z])\b", text):
        put(int(match.group(1)), match.group(2))

    # 纯字母序列：A B C D E（仅在数量完全匹配时采用，避免误判解释文本）
    if not choices:
        letters = re.findall(r"\b[A-Z]\b", text)
        if len(letters) == len(counts):
            for index, letter in enumerate(letters):
                put(index + 1, letter)

    return choices


def recommend(
    topics: TopicInference,
    *,
    special: bool = False,
    highlights: tuple[str, ...] = (),
    client=None,
    spacing: float | None = None,
) -> RecommendResult:
    """执行推荐链路；任何失败返回已得部分 + 降级说明，不抛异常。"""
    client = client or build_open_client()
    spacing = ANSWER_FETCH_DELAY if spacing is None else spacing
    query = _special_query(topics, highlights) if special else (
        topics.topics[0] if topics.topics else ""
    )
    # 继承 T9 已消耗的「问题发现」调用，确保单请求总额度受控
    calls_used = topics.calls_used
    degraded = False
    messages: list[str] = []
    ai_filtered = False

    if calls_used >= MAX_CALLS_PER_REQUEST:
        return RecommendResult(
            (), topics, calls_used, True, "调用上限不足，未执行推荐", False
        )

    # 1) 话题 → 问题（v8：优先复用 topics 阶段已取的问题）
    if topics.recommended_rows:
        questions = list(topics.recommended_rows)
    else:
        try:
            discovery_bucket.acquire()
            questions = client.recommend_questions(
                query=query, count=RECOMMEND_QUESTION_COUNT, max_calls=1,
            )
            calls_used += 1
        except Exception as exc:
            return RecommendResult(
                (), topics, calls_used, True, f"问题推荐失败：{type(exc).__name__}", False
            )

    collected: list[tuple[dict, list[dict]]] = []
    answer_attempted = False
    for question in questions[:RECOMMEND_QUESTION_COUNT]:
        url = question.get("url") or ""
        if not url:
            continue

        def load_answers(_url=url):
            discovery_bucket.acquire()
            return client.question_answers(
                _url, limit=RECOMMEND_ANSWER_COUNT, max_calls=1,
            )

        try:
            answer_data, hit = answer_cache.get_or_load(
                ("answers", url, RECOMMEND_ANSWER_COUNT),
                load_answers,
                ttl=ANSWER_CACHE_TTL,
            )
            if not hit:
                calls_used += 1
                if answer_attempted and spacing > 0:
                    time.sleep(spacing)
                answer_attempted = True
        except Exception as exc:
            degraded = True
            messages.append(f"回答获取失败：{type(exc).__name__}")
            continue

        answers = answer_data.get("items") or []
        candidates = [
            {"summary": ans.get("summary") or "", "url": ans.get("url") or ""}
            for ans in answers[:RECOMMEND_ANSWER_COUNT]
        ]
        if not candidates:
            degraded = True
            messages.append("问题暂无回答")
            continue

        qdict = {
            "title": question.get("title") or "",
            "url": url,
            "question_id": question.get("question_id") or "",
        }
        collected.append((qdict, candidates))
        if calls_used >= MAX_CALLS_PER_REQUEST:
            break

    if not collected:
        return RecommendResult(
            (), topics, calls_used, degraded, "；".join(messages) or "暂无可用推荐", ai_filtered
        )

    # 3) 阈值门控：非阈值 0 chat；阈值 1 次批量 chat
    selections: dict[int, int] = {}
    ai_failed = False
    if special:
        ai_filtered = True
        try:
            response = client.chat(
                _build_batch_select_prompt(collected), model=CHAT_MODEL, retry=False
            )
            if not isinstance(response, dict):
                raise TypeError(f"chat response type={type(response).__name__}")
            counts = {i: len(cands) for i, (_, cands) in enumerate(collected)}
            content = normalize_chat_text(response.get("content"))
            reasoning_raw = response.get("reasoning") or response.get("reasoning_content")
            reasoning = normalize_chat_text(reasoning_raw)
            logger.info(
                "batch select response content_type=%s reasoning_type=%s finish_reason=%s keys=%s",
                type(response.get("content")).__name__,
                type(reasoning_raw).__name__,
                response.get("finish_reason") or "",
                sorted(response.keys()),
            )
            selections = _parse_batch_choices(content, counts)
            if len(selections) < len(counts) and reasoning:
                for index, answer in _parse_batch_choices(reasoning, counts).items():
                    selections.setdefault(index, answer)
            logger.info("batch select parsed=%s", selections)
        except Exception:
            ai_failed = True
            degraded = True
            logger.exception("batch select failed")
            messages.append("AI 服务暂不可用，已取第 1 条")

    if special and not selections and not ai_failed:
        degraded = True
        messages.append("AI 输出格式无法解析，已全部取第 1 条")

    items: list[RecommendItem] = []
    for index, (question, candidates) in enumerate(collected):
        if special:
            choice = selections.get(index, 0)
            if index not in selections and selections:
                messages.append(f"第 {index + 1} 题 AI 选择无效，已取第 1 条")
            answer = {
                "summary": candidates[choice]["summary"],
                "url": candidates[choice]["url"],
            }
            ai_selected = index in selections
        else:
            answer = {
                "summary": candidates[0]["summary"],
                "url": candidates[0]["url"],
                "candidates": candidates,
            }
            ai_selected = False
        items.append(RecommendItem(question=question, answer=answer, ai_selected=ai_selected))

    return RecommendResult(
        items=tuple(items), topics=topics, calls_used=calls_used,
        degraded=degraded, message="；".join(messages), ai_filtered=ai_filtered,
    )
