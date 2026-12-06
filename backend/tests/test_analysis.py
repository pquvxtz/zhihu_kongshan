"""T7 结果分析服务单元测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.services import analysis as analysis_mod  # noqa: E402
from backend.services.questions import Question, select_text_questions  # noqa: E402
from backend.services.scoring import score_answers  # noqa: E402
from backend.settings import CRISIS_HELP_MSG  # noqa: E402


class FakeChatClient:
    def __init__(self, content):
        self.content = content

    def chat(self, prompt, **kwargs):
        return {"content": self.content}


class BrokenChatClient:
    def chat(self, prompt, **kwargs):
        raise RuntimeError("network down")


class ListChatClient:
    def __init__(self, content):
        self.content = content

    def chat(self, prompt, **kwargs):
        return {"content": self.content}


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.questions = list(select_text_questions())
        self.original = analysis_mod.build_open_client

    def tearDown(self):
        analysis_mod.build_open_client = self.original

    def _result(self, key="D"):
        return score_answers({q.id: key for q in self.questions}, self.questions)

    def test_detect_crisis(self):
        self.assertTrue(analysis_mod.detect_crisis("我想自杀"))
        self.assertTrue(analysis_mod.detect_crisis("不想 活了"))
        self.assertFalse(analysis_mod.detect_crisis("今天天气不错"))

    def test_threshold_special(self):
        analysis_mod.build_open_client = lambda: FakeChatClient("状态描述")
        r = analysis_mod.analyze(self._result("D"))  # 100%
        self.assertTrue(r.special)
        self.assertFalse(r.crisis)
        self.assertFalse(r.degraded)

    def test_threshold_normal(self):
        analysis_mod.build_open_client = lambda: FakeChatClient("状态描述")
        r = analysis_mod.analyze(self._result("A"))  # 0%
        self.assertFalse(r.special)

    def test_crisis_from_ai_output(self):
        analysis_mod.build_open_client = lambda: FakeChatClient("你可能想结束生命")
        r = analysis_mod.analyze(self._result())
        self.assertTrue(r.crisis)
        self.assertEqual(r.help_message, CRISIS_HELP_MSG)
        self.assertEqual(r.summary, "")

    def test_chat_failure_degrades(self):
        analysis_mod.build_open_client = lambda: BrokenChatClient()
        r = analysis_mod.analyze(self._result())
        self.assertTrue(r.degraded)
        self.assertFalse(r.crisis)
        self.assertIn("本地描述", r.summary)

    def test_empty_chat_degrades(self):
        analysis_mod.build_open_client = lambda: FakeChatClient("")
        r = analysis_mod.analyze(self._result())
        self.assertTrue(r.degraded)

    def test_list_content_is_normalized(self):
        analysis_mod.build_open_client = lambda: ListChatClient(["状态描述"])
        r = analysis_mod.analyze(self._result("D"))
        self.assertFalse(r.degraded)
        self.assertEqual(r.summary, "状态描述")

    def test_chat_failure_logs_exception(self):
        analysis_mod.build_open_client = lambda: BrokenChatClient()
        with patch.object(analysis_mod.logger, "exception") as log_exc:
            r = analysis_mod.analyze(self._result())
        self.assertTrue(r.degraded)
        self.assertTrue(log_exc.called)


if __name__ == "__main__":
    unittest.main()
