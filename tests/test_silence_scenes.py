# -*- coding: utf-8 -*-
"""音视频按长停顿分场：短的合并，超长的强制拆开，讲话来自文字稿。"""
import unittest

from utility.silence_scenes import (
    build_silence_scenes,
    default_actor_text,
    scene_time_spans,
    speaker_count_from_transcript,
)


class SilenceSceneTest(unittest.TestCase):
    def test_long_silence_starts_a_new_scene(self):
        spans = scene_time_spans(
            40.0,
            [(18.0, 20.0)],
            10.13,
            45.25,
        )
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0][0], 0.0)
        self.assertAlmostEqual(spans[0][1], 19.0, places=2)
        self.assertEqual(spans[-1][1], 40.0)

    def test_short_piece_joins_neighbor(self):
        spans = scene_time_spans(
            30.0,
            [(4.0, 5.2)],
            10.13,
            45.25,
        )
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0], (0.0, 30.0))

    def test_over_max_is_split(self):
        spans = scene_time_spans(100.0, [], 15.08, 45.25, [20.0, 44.0, 70.0])
        self.assertGreaterEqual(len(spans), 3)
        for start, end in spans:
            self.assertLessEqual(end - start, 45.25 + 0.06)
        self.assertEqual(spans[0][0], 0.0)
        self.assertEqual(spans[-1][1], 100.0)
        for left, right in zip(spans, spans[1:]):
            self.assertEqual(left[1], right[0])

    def test_transcript_words_and_default_actors(self):
        text = (
            "[00:00:01.0] <1> 先说这一句。\n"
            "[00:00:12.0] <2> 换一个人说。\n"
            "[00:00:22.0] 还是第二个人。\n"
        )
        scenes, actors = build_silence_scenes(
            "",
            text,
            10.13,
            45.25,
            silences=[(16.0, 18.0)],
            duration=30.0,
        )
        self.assertEqual(speaker_count_from_transcript(text), 2)
        self.assertEqual(actors, default_actor_text(2))
        self.assertEqual(len(scenes), 2)
        self.assertIn("先说这一句", scenes[0]["speak_action"])
        self.assertIn("换一个人说", scenes[0]["speak_action"])
        self.assertIn("换一个人说", scenes[1]["speak_action"])
        self.assertIn("还是第二个人", scenes[1]["speak_action"])
        self.assertIn("<2>", scenes[0]["speak_action"])
        self.assertEqual(scenes[0]["actor"], actors)

    def test_region_sets_actor_look_not_speech(self):
        self.assertIn("/chinese/", default_actor_text(1, "中国"))
        self.assertIn("/english/", default_actor_text(1, "美国"))

    def test_crossing_sentence_is_kept_whole_in_both_scenes(self):
        text = (
            "[00:00:01.0] <1> First line stays here.\n"
            "[00:00:12.0] This sentence crosses the cut.\n"
            "[00:00:24.0] Later line.\n"
        )
        scenes, _actors = build_silence_scenes(
            "",
            text,
            10.12,
            45.25,
            silences=[(16.0, 18.0)],
            duration=30.0,
        )
        self.assertEqual(len(scenes), 2)
        self.assertIn("This sentence crosses the cut.", scenes[0]["speak_action"])
        self.assertIn("This sentence crosses the cut.", scenes[1]["speak_action"])
        self.assertIn("First line stays here.", scenes[0]["speak_action"])
        self.assertNotIn("First line stays here.", scenes[1]["speak_action"])
        self.assertEqual(scenes[0]["start"], 0.0)
        self.assertEqual(scenes[0]["end"], scenes[1]["start"])
        self.assertEqual(scenes[1]["end"], 30.0)

    def test_next_scene_starts_where_the_previous_ends(self):
        text = (
            "[00:00:03.6] <1> And, march!\n"
            "[00:00:26.7] The End.\n"
            "[00:00:41.7] You.\n"
            "[00:00:56.7] You.\n"
            "[00:01:09.4] You see that?\n"
        )
        scenes, _actors = build_silence_scenes(
            "",
            text,
            15.08,
            45.25,
            silences=[(12.0, 21.0), (62.0, 69.4)],
            duration=80.0,
        )
        self.assertGreaterEqual(len(scenes), 2)
        for left, right in zip(scenes, scenes[1:]):
            self.assertEqual(left["end"], right["start"])
        self.assertEqual(scenes[0]["start"], 0.0)


if __name__ == "__main__":
    unittest.main()
