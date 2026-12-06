"""集中配置（T1）：阈值、题数、调用上限、提示词、文案、模型名。

所有可调参数只在本文件定义一处；业务模块从这里读取，不在代码里散落常量。
命名说明：本文件叫 settings.py 而非 config.py，是为了避免与 raw_py/config.py
（zhihu_api.py 以 `from config import Config` 平铺导入）冲突。
"""
from __future__ import annotations

from dataclasses import dataclass, field


# ---- 首页与题目 ----
HOT_LIST_COUNT = 20                 # 首页热榜条数
QUESTION_TOTAL = 10                 # 测试题总数
TEXT_QUESTION_COUNT = 6             # 文字题数（按 8 维度均匀抽取）
IMAGE_QUESTION_COUNT = 4            # 图片题数（g1–g4）
INTERLEAVE_AFTER = 2                # 每 N 条热榜后插 1 题

# 文字题 8 维度（来自 低敏感度问题.md），抽题时尽量均匀覆盖
QUESTION_DIMENSIONS = (
    "睡眠与恢复", "负荷与失控", "烦躁与紧张", "精力与兴趣",
    "注意与效率", "躯体信号", "支持与连接", "恢复行为",
)
# 30 题题库按维度分组的题号（1-based，来自 低敏感度问题.md）
QUESTION_BANK_BY_DIMENSION: dict[str, tuple[int, ...]] = {
    "睡眠与恢复": (1, 2, 3, 4),
    "负荷与失控": (5, 6, 7, 8),
    "烦躁与紧张": (9, 10, 11, 12),
    "精力与兴趣": (13, 14, 15, 16),
    "注意与效率": (17, 18, 19, 20),
    "躯体信号": (21, 22, 23),
    "支持与连接": (24, 25, 26),
    "恢复行为": (27, 28, 29, 30),
}

# 图片题 g1–g4 题干（用户 C-02 确认；gN-1~4 对应 A/B/C/D）
IMAGE_QUESTIONS: tuple[dict[str, str], ...] = (
    {"key": "g1", "prompt": "最近的工作情况是？"},
    {"key": "g2", "prompt": "目前正在进行的学习/工作剩余时间是？"},
    {"key": "g3", "prompt": "最近的工作内容是？"},
    {"key": "g4", "prompt": "目前的心境是？"},
)
IMAGE_OPTIONS = ("A", "B", "C", "D")  # g{N}-1..4 依次对应

# ---- 计分与阈值 ----
SCORE_MIN = 0
SCORE_MAX = 3                       # 每题 A=0/B=1/C=2/D=3
PERCENT_THRESHOLD = 50              # 压力百分比阈值（C-04/C-05：统一设置阈值，不分位）

# ---- 推荐链路 ----
# 「问题发现」额度按 API 调用次数计（100 次/日），不按返回条目数计。
# 当前配置：5 个问题 × 每个问题 3 条候选回答（v7）。
# recommend_questions 只调 1 次（count=问题数），每个问题再调 1 次 question_answers；
# 无创作标签时话题兜底另占 1 次，正常路径实际最多 7 次。
# 注意：外部 RateLimited 是知乎接口频率限制，调大本上限不会增加重试，也不改变实际调用次数。
RECOMMEND_QUESTION_COUNT = 5        # 每次推荐目标问题数（v7）
RECOMMEND_ANSWER_COUNT = 3          # 每个问题的候选回答数（同一接口调用，不额外增加额度；v7）
MAX_CALLS_PER_REQUEST = 15          # 单次请求安全上限（用户调整；正常路径仍为 1+5+1=7）
ANSWER_FETCH_DELAY = 1.0            # 连续获取问题回答时的间隔（秒），规避接口短时频率限制
RECOMMEND_QUERY_TOPIC = "压力管理"   # 兜底话题（创作标签与推荐标签均不可用时）
PROFILE_FALLBACK_ENABLED = False    # 画像推荐为后期计划（C-09）

# ---- v8 性能与限流 ----
HOT_LIST_CACHE_TTL = 60             # 公共热榜缓存（秒）
ANSWER_CACHE_TTL = 300              # 公共回答摘要缓存（秒）
TOPIC_FETCH_LIMIT = 8               # 创作话题抓取条数上限（v8 从 20 降低）
TOPIC_FETCH_DELAY = 0.5             # 创作话题站内抓取间隔（秒）
DISCOVERY_RATE = 3.0                # 问题发现令牌桶：tokens/s
DISCOVERY_BURST = 6
SITE_RATE = 2.0                     # 站内抓取令牌桶：tokens/s
SITE_BURST = 4
FETCH_JITTER = 0.25                 # 抓取间隔抖动上限（秒）

# ---- AI 提示词（C-10：统一在配置文件设置）----
AI_SELECT_PROMPT = (
    "分析下列问题及其候选回答。每题优先选择来自真实经历、给出具体方向或可操作建议、"
    "语气鼓励且没有负面情绪的回答；不要选择空泛安慰、说教或负能量内容。"
    "按编号逐行输出选择，格式为 1:A、2:C、3:B，每行一个编号，只输出选择结果。"
)
AI_ANALYZE_PROMPT = (
    "根据以下状态描述各维度得分，用状态描述性语言给出简短分析。"
    "不要使用诊断性表述，不要给出‘你患有’‘你确诊’等结论。"
)
CHAT_MODEL = "zhida-thinking-1p5"

# ---- 文案 ----
TEXT_SELECT_HINT = "请选择最接近你最近真实状态的选项"
SUBMIT_LABEL = "个性化推荐"          # 前端实际文案（前端硬编码，此常量仅留参考）
SKIP_LABEL = ""                      # 无跳过按钮——不选择即视为未答，降低心理敏感度
LOGIN_REQUIRED_MSG = "请先登录知乎账号"
NO_ANSWER_MSG = "未完成足够题目，请至少选择一题"
DEGRADED_MSG = "部分内容加载失败，已展示可用结果"
RECOMMEND_EMPTY_USER_MSG = "暂时没有可用推荐，请稍后再试"
CRISIS_HELP_MSG = "如果你正在经历难以承受的情绪，建议联系专业人士或拨打心理援助热线"

# ---- 会话（C-08：不持久化，仅内存）----
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"


@dataclass(frozen=True)
class Settings:
    """配置快照，便于测试注入。"""
    hot_list_count: int = HOT_LIST_COUNT
    question_total: int = QUESTION_TOTAL
    text_question_count: int = TEXT_QUESTION_COUNT
    image_question_count: int = IMAGE_QUESTION_COUNT
    interleave_after: int = INTERLEAVE_AFTER
    score_max: int = SCORE_MAX
    percent_threshold: int = PERCENT_THRESHOLD
    recommend_question_count: int = RECOMMEND_QUESTION_COUNT
    recommend_answer_count: int = RECOMMEND_ANSWER_COUNT
    max_calls_per_request: int = MAX_CALLS_PER_REQUEST
    ai_select_prompt: str = AI_SELECT_PROMPT
    ai_analyze_prompt: str = AI_ANALYZE_PROMPT
    chat_model: str = CHAT_MODEL
    recommend_query_topic: str = RECOMMEND_QUERY_TOPIC
    profile_fallback_enabled: bool = PROFILE_FALLBACK_ENABLED
    dimensions: tuple[str, ...] = QUESTION_DIMENSIONS
    image_questions: tuple[dict[str, str], ...] = field(
        default_factory=lambda: IMAGE_QUESTIONS
    )


def get_settings() -> Settings:
    return Settings()
