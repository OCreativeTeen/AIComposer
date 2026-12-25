# -*- coding: utf-8 -*-
"""音视频生成场景：一场最短、最长，对上 MiniMax 帧长。最短不超过最长的一半。"""
import unittest

from gui.dl.prompts_notebooklm import (
    SCENE_SPAN_DEFAULT,
    clamp_scene_span,
    media_scene_length_note,
)


class SceneSpanTest(unittest.TestCase):
    def test_default_is_three_minimax_clips(self):
        self.assertEqual(SCENE_SPAN_DEFAULT, (15.08, 45.25))
        self.assertEqual(clamp_scene_span(None, None), (15.08, 45.25))
        self.assertIn("15.08 to 45.25 seconds", media_scene_length_note())

    def test_min_cannot_pass_half_the_max(self):
        self.assertEqual(clamp_scene_span(20.04, 30.17), (15.08, 30.17))
        self.assertEqual(clamp_scene_span(20, 30), (15.08, 30.17))
        self.assertEqual(clamp_scene_span(10, 60), (10.12, 45.25))
        self.assertEqual(clamp_scene_span(15, 40), (15.08, 40.58))
        self.assertEqual(clamp_scene_span(15, 45), (15.08, 45.25))
        self.assertEqual(clamp_scene_span(20.04, 40.58), (20.04, 40.58))

    def test_note_uses_the_chosen_pair(self):
        note = media_scene_length_note(15.08, 30.17)
        self.assertIn("15.08 to 30.17 seconds", note)
        self.assertIn("shorter than 15.08 seconds", note)
        self.assertIn("longer than 30.17 seconds", note)
        self.assertNotIn("15.08 to 45.25 seconds", note)


if __name__ == "__main__":
    unittest.main()
