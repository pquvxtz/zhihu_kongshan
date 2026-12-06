"""v8 缓存与限流工具单元测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.services.cache import TTLCache  # noqa: E402
from backend.services.rate_limit import TokenBucket  # noqa: E402


class PerfTests(unittest.TestCase):
    def test_ttl_cache_singleflight(self):
        cache = TTLCache()
        calls = []

        def loader():
            calls.append(1)
            return "value"

        first, hit1 = cache.get_or_load("k", loader, ttl=60)
        second, hit2 = cache.get_or_load("k", loader, ttl=60)
        self.assertEqual((first, second), ("value", "value"))
        self.assertFalse(hit1)
        self.assertTrue(hit2)
        self.assertEqual(len(calls), 1)

    def test_token_bucket(self):
        bucket = TokenBucket(rate=1000, burst=1)
        self.assertGreaterEqual(bucket.acquire(), 0)
        self.assertGreater(bucket.acquire(), 0)


if __name__ == "__main__":
    unittest.main()
