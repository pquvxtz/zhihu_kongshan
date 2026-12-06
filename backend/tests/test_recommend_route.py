"""v11 推荐接口降级文案脱敏测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.app import create_app  # noqa: E402
from backend.routes import recommend as recommend_route  # noqa: E402
from backend.routes.submit import RESULT_SESSION_KEY  # noqa: E402
from backend.services.auth import TOKEN_SESSION_KEY  # noqa: E402
from backend.services.recommender import RecommendItem, RecommendResult  # noqa: E402
from backend.services.topics import TopicInference  # noqa: E402
from backend.settings import RECOMMEND_EMPTY_USER_MSG  # noqa: E402


class RecommendRouteTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config["TESTING"] = True

    def _login(self, client):
        with client.session_transaction() as sess:
            sess[TOKEN_SESSION_KEY] = {"access_token": "test-token"}
            sess[RESULT_SESSION_KEY] = {
                "analysis": {"special": False},
                "encouragements": [],
            }

    def _post(self, result):
        client = self.app.test_client()
        self._login(client)
        with patch.object(recommend_route, "build_open_client", return_value=object()), \
             patch.object(recommend_route, "site_cookie", return_value=""), \
             patch.object(recommend_route, "infer_topics", return_value=result.topics), \
             patch.object(recommend_route, "recommend", return_value=result):
            return client.post("/api/recommend")

    def test_internal_message_hidden_when_items_exist(self):
        result = RecommendResult(
            items=(RecommendItem(
                question={"title": "示例问题"},
                answer={"summary": "可用回答", "url": "u"},
            ),),
            topics=TopicInference(topics=("职场",), source="creation"),
            calls_used=1,
            degraded=True,
            message="AI 筛选失败，已取第 1 条",
        )

        response = self._post(result)
        data = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("message", data)
        self.assertEqual(data["user_message"], "")
        self.assertNotIn("AI 筛选失败", str(data))

    def test_generic_message_when_no_items(self):
        result = RecommendResult(
            items=(),
            topics=TopicInference(topics=("职场",), source="creation"),
            calls_used=1,
            degraded=True,
            message="AI 输出格式无法解析，已全部取第 1 条",
        )

        response = self._post(result)
        data = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("message", data)
        self.assertEqual(data["user_message"], RECOMMEND_EMPTY_USER_MSG)
        self.assertNotIn("AI 输出格式无法解析", str(data))


if __name__ == "__main__":
    unittest.main()
