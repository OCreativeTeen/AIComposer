# -*- coding: utf-8 -*-
"""音视频生成场景：一场最短、最长。最短不超过最长的一半。"""
import unittest

from gui.dl.prompts_notebooklm import (
    SCENE_SPAN_DEFAULT,
    clamp_scene_span,
    media_scene_length_note,
)


class SceneSpanTest(unittest.TestCase):
    def test_default_is_10_to_30(self):
        self.assertEqual(SCENE_SPAN_DEFAULT, (10, 30))
        self.assertEqual(clamp_scene_span(None, None), (10, 30))
        self.assertIn("10 to 30 seconds", media_scene_length_note())

    def test_min_cannot_pass_half_the_max(self):
        self.assertEqual(clamp_scene_span(20, 30), (15, 30))
        self.assertEqual(clamp_scene_span(30, 40), (20, 40))
        self.assertEqual(clamp_scene_span(30, 50), (20, 50))
        self.assertEqual(clamp_scene_span(30, 60), (30, 60))
        self.assertEqual(clamp_scene_span(10, 60), (10, 60))

    def test_note_uses_the_chosen_pair(self):
        note = media_scene_length_note(15, 40)
        self.assertIn("15 to 40 seconds", note)
        self.assertIn("shorter than 15 seconds", note)
        self.assertIn("longer than 40 seconds", note)
        self.assertNotIn("10 to 30 seconds", note)


if __name__ == "__main__":
    unittest.main()
