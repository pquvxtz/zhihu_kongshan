"""进程内 TTL 缓存与 singleflight 工具（v8）。

仅用于公共数据；禁止缓存 session、OAuth、测试结果与用户 Cookie。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class _Entry:
    value: Any
    expires: float


class TTLCache:
    """线程安全 TTL 缓存；同 key 并发只加载一次，失败时可回退过期值。"""

    def __init__(self) -> None:
        self._data: dict[Any, _Entry] = {}
        self._inflight: dict[Any, threading.Event] = {}
        self._lock = threading.RLock()

    def get_or_load(
        self,
        key: Any,
        loader: Callable[[], Any],
        *,
        ttl: float,
        stale_on_error: bool = True,
    ) -> tuple[Any, bool]:
        """返回 (value, hit)；hit=True 表示命中缓存或过期兜底。"""
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry and entry.expires > now:
                return entry.value, True
            event = self._inflight.get(key)
            owner = event is None
            if owner:
                event = threading.Event()
                self._inflight[key] = event

        if not owner:
            assert event is not None
            event.wait()
            with self._lock:
                entry = self._data.get(key)
            if entry:
                return entry.value, True
            return loader(), False

        try:
            value = loader()
            with self._lock:
                self._data[key] = _Entry(value, time.monotonic() + ttl)
            return value, False
        except Exception:
            with self._lock:
                entry = self._data.get(key)
            if entry and stale_on_error:
                return entry.value, True
            raise
        finally:
            with self._lock:
                self._inflight.pop(key, None)
                event.set()

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
