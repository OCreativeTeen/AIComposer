"""Unit tests for t504u: MiniMax length caps (最长15秒 / 最长10秒) and prefs migration."""
import unittest

import config_prompt
from gui.video_prompt_dialog import (
    AUTO10_MAX_SECONDS,
    MINIMAX_CAP_CHOICES,
    minimax_cap_seconds,
    normalize_minimax_cap_choice,
)
from utility import sd_image_processor as sdp


class LengthCapChoicesTest(unittest.TestCase):
    def test_choices_are_only_15s_and_10s_caps(self):
        self.assertEqual(MINIMAX_CAP_CHOICES, (("15s", "最长15秒"), ("10s", "最长10秒")))

    def test_saved_prefs_migration(self):
        for old in ("auto", "auto15", "15s", "12s", "13s", "自动", "自动15.1秒", "最长15秒", "", None):
            self.assertEqual(normalize_minimax_cap_choice(old, is_talk=False), "15s", repr(old))
        for old in ("auto10", "10s", "9s", "5s", "6s", "7s", "自动10秒", "最长10秒"):
            self.assertEqual(normalize_minimax_cap_choice(old, is_talk=False), "10s", repr(old))
        self.assertEqual(normalize_minimax_cap_choice("10s", is_talk=True), "auto")
        self.assertEqual(normalize_minimax_cap_choice("15s", is_talk=True), "auto")

    def test_effective_cap_seconds(self):
        self.assertAlmostEqual(minimax_cap_seconds("15s", tela=True), sdp.TELA_MAX_SECONDS, places=4)
        self.assertAlmostEqual(minimax_cap_seconds("15s", tela=False), sdp.MINIMAX_MAX_SECONDS, places=4)
        self.assertAlmostEqual(minimax_cap_seconds("10s", tela=True), 243 / 24, places=4)
        self.assertAlmostEqual(minimax_cap_seconds("10s", tela=False), 243 / 24, places=4)
        self.assertAlmostEqual(AUTO10_MAX_SECONDS, 10.125, places=4)
        # 243 frames is valid 17*14 + 5
        self.assertEqual((243 - 5) % 17, 0)

    def test_speak_action_auto_under_cap_keeps_padding_and_overflow_speedup(self):
        cap15 = minimax_cap_seconds("15s", tela=True)
        cap10 = minimax_cap_seconds("10s", tela=True)
        # Short speech (5s) under 10s cap -> stays short (~6.58s with +1.0s tela pad), NOT stretched to 10s!
        dur_short, spd_short, _, _ = config_prompt.auto_minimax_dynamic_choice(
            "今天天气真好我们一起去河边散步吧", (5.0, "场景音频"), tela=True, max_seconds=cap10
        )
        self.assertLess(float(dur_short.rstrip("s")), 7.5)
        self.assertEqual(spd_short, 1.0)
        # 11.5s speech under 15s cap -> fits without speedup (~12.96s)
        dur15, spd15, _, _ = config_prompt.auto_minimax_dynamic_choice(
            "这是一段中等长度的中文台词用来测试最长十五秒上限下不会触发加速而且字数足够长可以准确对应十一点五秒的正常语速", (11.5, "场景音频"), tela=True, max_seconds=cap15
        )
        self.assertGreater(float(dur15.rstrip("s")), 11.5)
        self.assertLessEqual(float(dur15.rstrip("s")), cap15 + 1e-6)
        self.assertEqual(spd15, 1.0)
        # Same 11.5s speech under 10s cap -> capped at 10.125s (243 frames) and triggers speak-faster (< 1.0)
        dur10, spd10, _, _ = config_prompt.auto_minimax_dynamic_choice(
            "这是一段中等长度的中文台词用来测试最长十秒上限下会触发说快而且字数足够长可以准确对应十一点五秒的正常语速", (11.5, "场景音频"), tela=True, max_seconds=cap10
        )
        self.assertAlmostEqual(float(dur10.rstrip("s")), 10.125, places=3)
        self.assertLess(spd10, 1.0)

    def test_bg_and_story_plan_link_respects_cap(self):
        from utility.story_link import plan_link

        # 3 images (2 hops), 24s audio -> 12s per hop:
        # under 15s cap -> generates 12s (not 15s!), capped=False
        p15 = plan_link(24.0, 3, minimax_cap_seconds("15s", tela=True))
        self.assertEqual(p15["hops"], 2)
        self.assertAlmostEqual(p15["gen_seconds"], 12.0, places=2)
        self.assertFalse(p15["capped"])
        # under 10s cap -> capped at 10.125s, capped=True
        p10 = plan_link(24.0, 3, minimax_cap_seconds("10s", tela=True))
        self.assertEqual(p10["hops"], 2)
        self.assertAlmostEqual(p10["gen_seconds"], 10.125, places=3)
        self.assertTrue(p10["capped"])


if __name__ == "__main__":
    unittest.main()
