"""AI chat 响应文本归一化工具。"""
from __future__ import annotations


def normalize_chat_text(value: object) -> str:
    """把 chat 响应字段安全转成字符串；list/tuple 按行拼接。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(str(item) for item in value)
    return str(value)
