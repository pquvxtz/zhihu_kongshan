"""鼓励语服务（v2 fix #4）：从 encourage.md 随机取 2 句，失败时兜底。

纯服务函数，不读写 session、不发请求。
"""
from __future__ import annotations

import random
import threading
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_ENCOURAGE_FILE = _PROJECT_ROOT / "encourage.md"

FALLBACK = (
    "每一小步都算数。",
    "今天比昨天好一点，就已经很了不起了。",
)

_lines_cache: dict[Path, tuple[float | None, list[str]]] = {}
_lines_lock = threading.Lock()


def load_encouragements(count: int = 2, *, path: Path | None = None) -> list[str]:
    """读取鼓励语文件，随机返回 count 句。

    - 文件不存在/读取失败/有效行不足 count：返回固定兜底语句（补足到 count）。
    - 每次调用重新随机（允许与上次重复，C-12）。
    """
    source = path or _ENCOURAGE_FILE
    try:
        mtime = source.stat().st_mtime
    except OSError:
        mtime = None
    with _lines_lock:
        cached = _lines_cache.get(source)
        if cached and cached[0] == mtime:
            lines = cached[1]
        else:
            try:
                lines = [line.strip() for line in source.read_text(encoding="utf-8").splitlines()]
                lines = [line for line in lines if line]
            except (OSError, UnicodeDecodeError):
                lines = []
            _lines_cache[source] = (mtime, lines)

    if len(lines) >= count:
        return random.sample(lines, count)

    picked = list(lines[:count])
    for fallback in FALLBACK:
        if len(picked) >= count:
            break
        if fallback not in picked:
            picked.append(fallback)
    return picked[:count] or list(FALLBACK[:count])
