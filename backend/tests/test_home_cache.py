"""v8 热榜缓存单元测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.app import create_app  # noqa: E402
from backend.routes import home as home_mod  # noqa: E402


class FakeOpenClient:
    def __init__(self):
        self.calls = 0

    def hot_list(self, limit):
        self.calls += 1
        return [{"rank": i, "title": f"hot{i}", "url": f"u{i}"} for i in range(1, limit + 1)]


class HomeCacheTests(unittest.TestCase):
    def test_hot_list_cached(self):
        home_mod.hot_cache.clear()
        fake = FakeOpenClient()
        app = create_app()
        with patch.object(home_mod, "build_open_client", return_value=fake):
            with app.test_request_context("/api/home"):
                home_mod.home()
            with app.test_request_context("/api/home"):
                home_mod.home()
        self.assertEqual(fake.calls, 1)


if __name__ == "__main__":
    unittest.main()
