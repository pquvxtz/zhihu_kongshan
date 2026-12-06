"""T9-T11 / v7 话题推断与推荐链路单元测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.services import recommender as rec_mod  # noqa: E402
from backend.services import topics as topics_mod  # noqa: E402
from backend.services.topics import TopicInference  # noqa: E402
from backend.settings import RECOMMEND_ANSWER_COUNT, RECOMMEND_QUESTION_COUNT  # noqa: E402


class FakeClient:
    def __init__(self, *, rec_rows=None, answers=None, chat_content=None):
        self.rec_rows = rec_rows if rec_rows is not None else [
            {"title": f"工作压力问题{i}", "url": f"https://zhihu.com/q/{i}", "question_id": str(i)}
            for i in range(1, RECOMMEND_QUESTION_COUNT + 1)
        ]
        self.answers = answers if answers is not None else {
            "items": [
                {"summary": "负面回答", "url": "u1"},
                {"summary": "中性回答", "url": "u2"},
                {"summary": "正能量回答", "url": "u3"},
            ][:RECOMMEND_ANSWER_COUNT],
            "paging": {},
        }
        self.chat_content = chat_content or "\n".join(
            f"{i}:{chr(65 + RECOMMEND_ANSWER_COUNT - 1)}"
            for i in range(1, RECOMMEND_QUESTION_COUNT + 1)
        )
        self.calls = []

    def recommend_questions(self, **kwargs):
        self.calls.append("recommend")
        return self.rec_rows

    def question_answers(self, *args, **kwargs):
        self.calls.append("answers")
        return self.answers

    def chat(self, prompt, **kwargs):
        self.calls.append("chat")
        self.last_prompt = prompt
        return {"content": self.chat_content}


class BrokenClient(FakeClient):
    def recommend_questions(self, **kwargs):
        self.calls.append("recommend-fail")
        raise RuntimeError("quota")


class TopicTests(unittest.TestCase):
    def test_keyword_topics(self):
        self.assertIn("睡眠", topics_mod._keywords_to_topics("失眠怎么办"))
        self.assertEqual(topics_mod._keywords_to_topics("无关内容"), [])

    def test_no_cookie_goes_to_recommended(self):
        client = FakeClient(rec_rows=[{"title": "职场压力", "url": "u", "question_id": "1"}])
        result = topics_mod.infer_topics(cookie="", client=client)
        self.assertEqual(result.source, "recommended")
        self.assertIn("职场", result.topics)

    def test_default_fallback(self):
        client = FakeClient(rec_rows=[])
        result = topics_mod.infer_topics(cookie="", client=client)
        self.assertEqual(result.source, "default")
        self.assertTrue(result.degraded)


class RecommenderTests(unittest.TestCase):
    def setUp(self):
        rec_mod.answer_cache.clear()
        topics_mod._topic_cache.clear()
        rec_mod.discovery_bucket.tokens = rec_mod.discovery_bucket.capacity
        rec_mod.discovery_bucket.updated = rec_mod.time.monotonic()
        self.topics = TopicInference(topics=("职场",), source="creation")
        sleep_patcher = patch.object(rec_mod.time, "sleep")
        sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)

    def test_non_special_skips_chat_and_returns_candidates(self):
        client = FakeClient()
        r = rec_mod.recommend(self.topics, client=client)
        self.assertEqual(len(r.items), RECOMMEND_QUESTION_COUNT)
        self.assertNotIn("chat", client.calls)
        self.assertFalse(r.ai_filtered)
        for item in r.items:
            self.assertFalse(item.ai_selected)
            self.assertEqual(len(item.answer["candidates"]), RECOMMEND_ANSWER_COUNT)
            self.assertEqual(item.answer["summary"], "负面回答")
        self.assertEqual(r.calls_used, 1 + RECOMMEND_QUESTION_COUNT)
        self.assertFalse(r.degraded)

    def test_special_uses_single_batch_chat(self):
        client = FakeClient()
        r = rec_mod.recommend(self.topics, special=True, client=client)
        self.assertEqual(len(r.items), RECOMMEND_QUESTION_COUNT)
        self.assertEqual(client.calls.count("chat"), 1)
        self.assertTrue(r.ai_filtered)
        for item in r.items:
            self.assertTrue(item.ai_selected)
            self.assertEqual(item.answer["summary"], "正能量回答")
            self.assertNotIn("candidates", item.answer)
        self.assertEqual(r.calls_used, 1 + RECOMMEND_QUESTION_COUNT)
        self.assertFalse(r.degraded)

    def test_batch_prompt_contains_all_questions(self):
        client = FakeClient()
        rec_mod.recommend(self.topics, special=True, client=client)
        prompt = client.last_prompt
        self.assertIn('"编号": 5', prompt)
        self.assertIn('"编号": 1', prompt)
        self.assertIn("1:C；2:C；3:C；4:C；5:C", prompt)

    def test_ai_failure_falls_back_to_first(self):
        class NoChat(FakeClient):
            def chat(self, prompt, **kwargs):
                self.calls.append("chat")
                raise RuntimeError("down")

        r = rec_mod.recommend(self.topics, special=True, client=NoChat())
        self.assertEqual(len(r.items), RECOMMEND_QUESTION_COUNT)
        self.assertTrue(r.ai_filtered)
        self.assertTrue(r.degraded)
        self.assertFalse(r.items[0].ai_selected)
        self.assertEqual(r.items[0].answer["summary"], "负面回答")

    def test_batch_parse_failure_falls_back(self):
        counts = {i: RECOMMEND_ANSWER_COUNT for i in range(RECOMMEND_QUESTION_COUNT)}
        variants = [
            "1：A\n2) B\n3、C\n4. A\n5 - B",
            '第1题：A\n问题2：B\n3：C\n4：A\n5：B',
            '{"1":"B", "2":"C", "3":"A", "4":"B", "5":"C"}',
            "A B C A B",
        ]
        for text in variants:
            self.assertEqual(len(rec_mod._parse_batch_choices(text, counts)), RECOMMEND_QUESTION_COUNT)

        client = FakeClient(chat_content="无法解析")
        r = rec_mod.recommend(self.topics, special=True, client=client)
        self.assertEqual(len(r.items), RECOMMEND_QUESTION_COUNT)
        self.assertTrue(r.degraded)
        self.assertFalse(r.items[0].ai_selected)
        self.assertEqual(r.items[0].answer["summary"], "负面回答")
        self.assertIn("AI 输出格式无法解析", r.message)

        class ReasoningOnly(FakeClient):
            def chat(self, prompt, **kwargs):
                self.calls.append("chat")
                return {"content": "", "reasoning": "1:C\n2:C\n3:C\n4:C\n5:C"}

        r2 = rec_mod.recommend(self.topics, special=True, client=ReasoningOnly())
        self.assertTrue(r2.items[0].ai_selected)
        self.assertEqual(r2.items[0].answer["summary"], "正能量回答")

    def test_batch_chat_exception_message_and_log(self):
        class ChatError(FakeClient):
            def chat(self, prompt, **kwargs):
                self.calls.append("chat")
                raise RuntimeError("transport down")

        with patch.object(rec_mod.logger, "exception") as log_exc:
            r = rec_mod.recommend(self.topics, special=True, client=ChatError())
        self.assertEqual(r.message, "AI 服务暂不可用，已取第 1 条")
        self.assertNotIn("AI 输出格式无法解析", r.message)
        self.assertTrue(log_exc.called)

    def test_batch_accepts_list_content(self):
        class ListContent(FakeClient):
            def chat(self, prompt, **kwargs):
                self.calls.append("chat")
                return {"content": ["1:C", "2:C", "3:C", "4:C", "5:C"]}

        r = rec_mod.recommend(self.topics, special=True, client=ListContent())
        self.assertTrue(r.items[0].ai_selected)
        self.assertFalse(r.degraded)

    def test_batch_accepts_reasoning_content(self):
        class ReasoningContent(FakeClient):
            def chat(self, prompt, **kwargs):
                self.calls.append("chat")
                return {"content": "", "reasoning_content": "1:C\n2:C\n3:C\n4:C\n5:C"}

        r = rec_mod.recommend(self.topics, special=True, client=ReasoningContent())
        self.assertTrue(r.items[0].ai_selected)
        self.assertFalse(r.degraded)

    def test_recommend_failure_degrades(self):
        r = rec_mod.recommend(self.topics, client=BrokenClient())
        self.assertEqual(len(r.items), 0)
        self.assertTrue(r.degraded)
        self.assertIn("问题推荐失败", r.message)

    def test_special_uses_dimension_keyword(self):
        class Spy(FakeClient):
            def recommend_questions(self, **kwargs):
                self.query = kwargs.get("query")
                return super().recommend_questions(**kwargs)

        c = Spy()
        rec_mod.recommend(self.topics, special=True, highlights=("睡眠与恢复",), client=c)
        self.assertEqual(c.query, "睡眠")

    def test_max_calls_respected(self):
        r = rec_mod.recommend(self.topics, client=FakeClient())
        self.assertLessEqual(r.calls_used, rec_mod.MAX_CALLS_PER_REQUEST)

    def test_answer_cache_hit(self):
        client = FakeClient()
        first = rec_mod.recommend(self.topics, client=client)
        self.assertEqual(client.calls.count("answers"), RECOMMEND_QUESTION_COUNT)
        self.assertEqual(first.calls_used, 1 + RECOMMEND_QUESTION_COUNT)

        second = rec_mod.recommend(self.topics, client=client)
        self.assertEqual(client.calls.count("answers"), RECOMMEND_QUESTION_COUNT)
        self.assertEqual(second.calls_used, 1)

    def test_answer_count_and_topic_fallback(self):
        class Spy(FakeClient):
            def question_answers(self, *args, **kwargs):
                self.limit = kwargs.get("limit")
                return super().question_answers(*args, **kwargs)

        # 模拟无创作标签：话题兜底已消耗 1 次，并把结果传给主推荐复用
        client = Spy()
        topics = TopicInference(
            topics=("职场",), source="recommended", calls_used=1,
            recommended_rows=tuple(client.rec_rows),
        )
        r = rec_mod.recommend(topics, client=client)
        self.assertEqual(client.limit, RECOMMEND_ANSWER_COUNT)
        self.assertEqual(len(r.items), RECOMMEND_QUESTION_COUNT)
        self.assertEqual(r.calls_used, 6)  # v8：1 话题兜底（复用问题）+ 5 回答；与可调上限解耦
        self.assertEqual(len(r.items[0].answer["candidates"]), RECOMMEND_ANSWER_COUNT)
        self.assertNotIn("chat", client.calls)


if __name__ == "__main__":
    unittest.main()
