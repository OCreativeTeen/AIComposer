# -*- coding: utf-8 -*-
"""音频转录拆分：句子对回词时间，再按生成场景秒数的 60% 收成一场。"""
import unittest

from utility.transcript_split import detail_limits, pack_pieces, sentences_from_words


class DetailLimits(unittest.TestCase):
    def test_sixty_percent_and_the_existing_speaking_rate(self):
        lo_s, hi_s, lo_u, hi_u = detail_limits(10, 30)
        self.assertEqual((lo_s, hi_s), (6.0, 18.0))
        self.assertEqual(lo_u, round(6 * 115 / 25))
        self.assertEqual(hi_u, round(18 * 115 / 25))


class Sentences(unittest.TestCase):
    def test_period_splits_two_sentences(self):
        words = [
            {"word": "你", "start": 0.0, "end": 0.3},
            {"word": "好", "start": 0.3, "end": 0.6},
            {"word": "世", "start": 1.0, "end": 1.2},
            {"word": "界", "start": 1.2, "end": 1.5},
        ]
        got = sentences_from_words(words, "你好。世界！")
        self.assertEqual([item["text"] for item in got], ["你好", "世界"])
        self.assertEqual(got[0]["end"], 0.6)
        self.assertEqual(got[1]["start"], 1.0)


class Pack(unittest.TestCase):
    def test_joins_until_the_next_sentence_would_pass_the_max(self):
        pieces = [
            {"text": "甲" * 20, "start": i * 5.0, "end": (i + 1) * 5.0, "units": 20}
            for i in range(4)
        ]
        got = pack_pieces(pieces, 6, 18, 28, 83)
        self.assertEqual(len(got), 2)
        self.assertLessEqual(got[0]["end"] - got[0]["start"], 18)
        self.assertEqual(got[0]["text"], "甲" * 60)

    def test_long_sentence_breaks_at_a_comma(self):
        sentence = {"text": "甲" * 40 + "，" + "乙" * 40 + "。", "start": 0.0, "end": 30.0, "units": 81}
        got = pack_pieces([sentence], 6, 18, 28, 40)
        self.assertGreaterEqual(len(got), 2)
        self.assertTrue(all("，" not in item["text"] or item["text"].endswith("，") for item in got))
        self.assertIn("甲", got[0]["text"])
        self.assertIn("乙", got[-1]["text"])


if __name__ == "__main__":
    unittest.main()
