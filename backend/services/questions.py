"""题库服务（T4）：30 题结构化 + 8 维度均匀抽题 + 图片题映射。

题目文本来自 `低敏感度问题.md`；所有选项统一 A/B/C/D，计分 0/1/2/3。
抽题规则（C-01）：按 8 个维度尽量均匀抽取 6 题——每轮从尚未覆盖的维度取一题，
循环直到取满；保证 6 题覆盖尽可能多的不同维度。
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

# 选项体系（低敏感度问题.md §选项体系）
OPTION_SETS: dict[str, tuple[str, ...]] = {
    "F": ("完全没有", "偶尔一两次", "一周几天", "几乎每天"),
    "C": ("0 次", "1–2 次", "3–4 次", "5 次及以上"),
    "I": ("没有影响", "有点影响但能恢复", "明显影响效率", "难以继续手头事"),
    "G": ("几乎每天", "一周几天", "偶尔一两次", "几乎没有"),
    "R": ("3 个及以上", "2 个", "1 个", "没有"),
}


@dataclass(frozen=True)
class Question:
    id: str
    dimension: str
    prompt: str
    options: tuple[str, ...]
    option_set: str


# (编号, 维度, 题干, 选项代号)
_RAW: tuple[tuple[int, str, str, str], ...] = (
    (1, "睡眠与恢复", "最近两周，躺下后脑子停不下来的夜晚有多少？", "F"),
    (2, "睡眠与恢复", "最近两周，夜里醒来后难以再次入睡的情况有多少？", "F"),
    (3, "睡眠与恢复", "最近两周，早上醒来仍觉得没休息过来的情况有多少？", "F"),
    (4, "睡眠与恢复", "最近两周，白天需要靠咖啡、浓茶或刷手机才能提神的情况有多少？", "F"),
    (5, "负荷与失控", "最近一个月，你原定计划被迫改动的次数是？", "C"),
    (6, "负荷与失控", "最近一个月，一天里需要同时处理多件事的情况有多少？", "F"),
    (7, "负荷与失控", "最近一个月，事情多到你不得不推迟原本安排的情况有多少？", "F"),
    (8, "负荷与失控", "最近一个月，面对手头任务时，你觉得自己可用的办法和资源够用吗？", "I"),
    (9, "烦躁与紧张", "最近两周，排队、等回复或被打断时，你反复看手机或催促别人的情况有多少？", "F"),
    (10, "烦躁与紧张", "最近两周，消息连着进来时，你需要先缓一下再回应的情况有多少？", "F"),
    (11, "烦躁与紧张", "最近两周，做完一件小事之后身体仍然放松不下来的情况有多少？", "F"),
    (12, "烦躁与紧张", "最近一个月，你发现自己把日程排得很满、很难留出空白时间的情况有多少？", "F"),
    (13, "精力与兴趣", "最近两周，开始一件原本喜欢的事之前，你需要先“酝酿”很久的情况有多少？", "F"),
    (14, "精力与兴趣", "最近两周，做完日常事务后觉得“能量被用完”的情况有多少？", "F"),
    (15, "精力与兴趣", "最近两周，你主动和朋友聊近况的次数是？", "G"),
    (16, "精力与兴趣", "最近两周，你对接下来几天有具体期待的事情有多少？", "G"),
    (17, "注意与效率", "最近两周，读一段文字或看一页材料需要重读的情况有多少？", "F"),
    (18, "注意与效率", "最近两周，因为注意力不在当前任务上而重新开工的情况有多少？", "F"),
    (19, "注意与效率", "最近两周，打开工作或学习页面后先刷一会儿别的再开始的情况有多少？", "F"),
    (20, "注意与效率", "最近两周，任务完成时间比自己预期明显更长的情况有多少？", "F"),
    (21, "躯体信号", "最近两周，出现头痛、肩颈紧或胃部不适，但检查没有明显问题的情况有多少？", "F"),
    (22, "躯体信号", "最近两周，心跳明显或呼吸变浅，但并没有剧烈运动的情况有多少？", "F"),
    (23, "躯体信号", "最近两周，食欲明显变化，比如吃不下或吃得比平时多的情况有多少？", "F"),
    (24, "支持与连接", "最近一个月，遇到麻烦时你首先想到可以找的人有几个？", "R"),
    (25, "支持与连接", "最近一个月，你把真实想法告诉别人的次数是？", "G"),
    (26, "支持与连接", "最近一个月，你觉得自己的付出被看见的情况有多少？", "G"),
    (27, "恢复行为", "最近两周，你专门留出时间做让自己恢复精力的事，比如散步、运动、洗澡、听歌，有多少？", "G"),
    (28, "恢复行为", "最近两周，你通过刷短视频、玩游戏或吃东西来“缓一缓”的次数是？", "C"),
    (29, "恢复行为", "最近两周，你把任务拆成小步骤后再开始的情况有多少？", "G"),
    (30, "恢复行为", "最近两周，你能在一件事结束后明确“今天到此为止”的情况有多少？", "G"),
)

QUESTION_BANK: tuple[Question, ...] = tuple(
    Question(
        id=f"t{n:02d}",
        dimension=dim,
        prompt=prompt,
        options=OPTION_SETS[opt_set],
        option_set=opt_set,
    )
    for n, dim, prompt, opt_set in _RAW
)


@lru_cache(maxsize=8)
def select_text_questions(count: int = 6) -> tuple[Question, ...]:
    """按 8 维度尽量均匀抽 count 题：每轮从尚未覆盖的维度各取 1 题。

    第一轮覆盖前 6 个维度，第二轮从剩余维度补，直到取满 count。
    对固定的 count 和题库，结果是确定性的（便于测试与复现）。
    """
    if count <= 0:
        return ()
    dimensions = list(dict.fromkeys(q.dimension for q in QUESTION_BANK))  # 保持文档顺序
    by_dim: dict[str, list[Question]] = {d: [] for d in dimensions}
    for q in QUESTION_BANK:
        by_dim[q.dimension].append(q)

    picked: list[Question] = []
    used_per_dim: dict[str, int] = {d: 0 for d in dimensions}
    while len(picked) < count:
        progressed = False
        for dim in dimensions:
            if len(picked) >= count:
                break
            idx = used_per_dim[dim]
            if idx < len(by_dim[dim]):
                picked.append(by_dim[dim][idx])
                used_per_dim[dim] += 1
                progressed = True
        if not progressed:
            break
    return tuple(picked)


def to_dict(q: Question) -> dict:
    return {
        "id": q.id,
        "type": "text",
        "dimension": q.dimension,
        "prompt": q.prompt,
        "options": [
            {"key": key, "label": label}
            for key, label in zip("ABCD", q.options)
        ],
    }
