"""T6 计分纯函数单元测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.services.questions import Question, select_text_questions  # noqa: E402
from backend.services.scoring import NoAnswerError, score_answers  # noqa: E402
from backend.settings import IMAGE_QUESTIONS  # noqa: E402


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.questions = list(select_text_questions())  # 6 文字题

    def test_full_score_text_only(self):
        answers = {q.id: "D" for q in self.questions}
        r = score_answers(answers, self.questions)
        self.assertEqual(r.total_score, len(self.questions) * 3)
        self.assertEqual(r.answered_count, len(self.questions))
        self.assertEqual(r.percent, 100.0)

    def test_zero_score_text_only(self):
        answers = {q.id: "A" for q in self.questions}
        r = score_answers(answers, self.questions)
        self.assertEqual(r.total_score, 0)
        self.assertEqual(r.percent, 0.0)

    def test_skip_normalizes_denominator(self):
        # 答 2 题：A(0) + D(3)，跳过 1 题 → 3/(2*3)=50%
        answers = {self.questions[0].id: "A", self.questions[1].id: "D"}
        r = score_answers(answers, self.questions)
        self.assertEqual(r.answered_count, 2)
        self.assertEqual(r.total_score, 3)
        self.assertEqual(r.percent, 50.0)

    def test_all_skipped_raises(self):
        with self.assertRaises(NoAnswerError):
            score_answers({}, self.questions)
        with self.assertRaises(NoAnswerError):
            score_answers({q.id: None for q in self.questions}, self.questions)

    def test_text_and_image_equal_weight(self):
        # 1 文字 D + 1 图片 D = 6/(2*3)=100%
        image = [Question(id="g1", dimension="图片情境", prompt="", options=("1", "2", "3", "4"), option_set="IMAGE")]
        questions = [self.questions[0]] + image
        answers = {questions[0].id: "D", "g1": "D"}
        r = score_answers(answers, questions)
        self.assertEqual(r.answered_count, 2)
        self.assertEqual(r.total_score, 6)
        self.assertEqual(r.percent, 100.0)

    def test_all_ten_questions_equal_weight(self):
        questions = list(self.questions) + [
            Question(id=f"g{i}", dimension="图片情境", prompt="", options=("1", "2", "3", "4"), option_set="IMAGE")
            for i in range(1, 5)
        ]
        answers = {q.id: "C" for q in questions}  # C=2
        r = score_answers(answers, questions)
        self.assertEqual(r.answered_count, 10)
        self.assertEqual(r.total_score, 20)
        self.assertEqual(r.percent, round(20 / 30 * 100, 2))

    def test_dimension_scores(self):
        answers = {q.id: ("D" if i == 0 else "A") for i, q in enumerate(self.questions)}
        r = score_answers(answers, self.questions)
        first_dim = self.questions[0].dimension
        self.assertEqual(r.dimension_scores[first_dim], 3)
        self.assertEqual(r.dimension_percent[first_dim], 100.0)
        self.assertEqual(r.dimension_answered[first_dim], 1)

    def test_invalid_answer_treated_as_skipped(self):
        answers = {self.questions[0].id: "X", self.questions[1].id: "b"}
        r = score_answers(answers, self.questions)
        self.assertEqual(r.answered_count, 1)
        self.assertEqual(r.total_score, 1)

    def test_default_questions_are_ten(self):
        r = score_answers({q: "A" for q in ["t01", "t05", "t09", "t13", "t17", "t21", "g1", "g2", "g3", "g4"]})
        self.assertEqual(r.answered_count, 10)
        self.assertEqual(r.percent, 0.0)

    def test_image_question_prompts_v3(self):
        prompts = {q["key"]: q["prompt"] for q in IMAGE_QUESTIONS}
        self.assertEqual(prompts["g2"], "目前正在进行的学习/工作剩余时间是？")
        self.assertEqual(prompts["g4"], "目前的心境是？")
        self.assertNotIn("剩余事件", prompts["g2"])
        self.assertNotIn("目前的环境是？", prompts["g4"])


if __name__ == "__main__":
    unittest.main()
