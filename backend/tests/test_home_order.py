"""v11 首页题序测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.routes.home import build_home_payload  # noqa: E402


class HomeOrderTests(unittest.TestCase):
    def test_image_questions_come_before_text_questions(self):
        payload = build_home_payload([])
        questions = [
            item["question"]
            for item in payload["items"]
            if item["kind"] == "question"
        ]

        self.assertEqual(len(questions), 10)
        self.assertEqual([q["type"] for q in questions[:4]], ["image"] * 4)
        self.assertEqual([q["type"] for q in questions[4:]], ["text"] * 6)


if __name__ == "__main__":
    unittest.main()
