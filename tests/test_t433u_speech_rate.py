"""生成视频的讲话语速估算：中文 4.876 字/秒，英文 2.65 词/秒（在 4.6 / 2.5 上再加快 6%）。"""
import unittest

from tests.test_video_speaker_semantics import _install_stubs

_install_stubs()

import config_prompt as cp  # noqa: E402


class SpeechRateTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(cp.MINIMAX_CJK_PER_SEC, 4.876)
        self.assertEqual(cp.MINIMAX_WORDS_PER_SEC, 2.65)

    def test_seconds(self):
        self.assertEqual(cp.minimax_speech_seconds("天" * 46), 9.4)
        self.assertEqual(cp.minimax_speech_seconds("天" * 50), 10.3)
        self.assertEqual(cp.minimax_speech_seconds(" ".join(["word"] * 25)), 9.4)
        self.assertEqual(cp.minimax_speech_seconds(" ".join(["word"] * 30)), 11.3)
        self.assertEqual(cp.minimax_speech_seconds("<1> " + "天" * 46 + "……"), 9.8)

    def test_minimax_frames(self):
        L, s, secs, _ = cp.auto_length_for_backend("天" * 50, True)
        self.assertEqual((L, s, secs), ("10.83333333s", 1.0, 10.3))  # 讲话 10.3 秒，不加头尾 → 260 帧
        L, s, secs, _ = cp.auto_length_for_backend(" ".join(["word"] * 30), True)
        self.assertEqual((L, s, secs), ("11.54166667s", 1.0, 11.3))  # 讲话 11.3 秒 → 277 帧

    def test_parens_and_action_beats_and_edge_pad(self):
        speech = "<1> (微笑着抬手)你好\n<2> (转身看向门外)"
        self.assertEqual(cp.minimax_speech_seconds(speech), cp.minimax_speech_seconds("你好"))
        # t475u: 纯动作按复杂度：「转身看向门外」一句 6 个字（几个动词）1.5 秒；「只是点头」简单 1 秒
        self.assertEqual(cp.scene_clip_seconds(speech), round(cp.minimax_speech_seconds("你好") + 1.5, 2))
        self.assertEqual(cp.scene_clip_seconds("<1> (只是点头)"), 1.0)
        self.assertEqual(cp.scene_clip_seconds(""), 0.0)

    def test_grok_gemini_choice(self):
        L, s, _, _ = cp.auto_length_for_backend("天" * 50, False)
        self.assertEqual((L, s), ("10s", 0.971))  # 10.3 秒，10 秒档压进去
        L, s, _, _ = cp.auto_length_for_backend(" ".join(["word"] * 30), False)
        self.assertEqual((L, s), ("10s", 0.885))  # 11.3 秒，10 秒档压进去


if __name__ == "__main__":
    unittest.main()
