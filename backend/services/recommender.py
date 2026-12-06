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
import re
import time
from dataclasses import dataclass

from .topics import TopicInference
from .zhihu_client import build_open_client
from ..settings import (
    AI_SELECT_PROMPT,
    ANSWER_FETCH_DELAY,
    CHAT_MODEL,
    MAX_CALLS_PER_REQUEST,
    RECOMMEND_ANSWER_COUNT,
    RECOMMEND_QUESTION_COUNT,
)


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
    expected = "、".join(
        f"{i}:{'/'.join(chr(65 + j) for j in range(len(cands)))}"
        for i, (_, cands) in enumerate(entries, start=1)
    )
    return (
        f"{AI_SELECT_PROMPT}\n"
        f"以下是待分析的内容（JSON）：\n"
        f"{json.dumps({'problems': problems}, ensure_ascii=False)}\n"
        f"只输出 {expected} 形式的编号与字母。"
    )


def _parse_batch_choices(content: str, counts: dict[int, int]) -> dict[int, int]:
    """解析 `1:A` / `2：C` 形式的批量选择 -> {题号索引: 候选索引}。"""
    choices: dict[int, int] = {}
    for line in (content or "").splitlines():
        match = re.search(r"(?:^|[^\d])(\d+)\s*[:：.、]\s*([A-Z])\b", line.strip().upper())
        if not match:
            continue
        index = int(match.group(1)) - 1
        answer = ord(match.group(2)) - ord("A")
        if index in counts and 0 <= answer < counts[index] and index not in choices:
            choices[index] = answer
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

    # 1) 话题 → 问题（v7：目标 5 个）
    try:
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
        if answer_attempted and spacing > 0:
            time.sleep(spacing)
        answer_attempted = True
        # 2) 问题 → 候选回答（v7：每题 3 条，同一接口调用）
        try:
            answer_data = client.question_answers(
                url, limit=RECOMMEND_ANSWER_COUNT, max_calls=1,
            )
            calls_used += 1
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
    if special:
        ai_filtered = True
        try:
            response = client.chat(
                _build_batch_select_prompt(collected), model=CHAT_MODEL, retry=False
            )
            selections = _parse_batch_choices(
                response.get("content") or "",
                {i: len(cands) for i, (_, cands) in enumerate(collected)},
            )
        except Exception:
            degraded = True
            messages.append("AI 筛选失败，已取第 1 条")

    items: list[RecommendItem] = []
    for index, (question, candidates) in enumerate(collected):
        if special:
            choice = selections.get(index, 0)
            if index not in selections:
                degraded = True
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
