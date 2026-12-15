"""表演故事 · 连接：按已有的图分段，音频等分，一段不超过最长。"""

import os
import tempfile
import unittest
from unittest import mock

from utility.story_link import existing_link_images, plan_link, run_story_link, segment_prompt


class PlanLinkTest(unittest.TestCase):
    def test_two_middle_frames_and_ends_make_three_parts(self):
        # 首帧 + 两个 Frame + 尾帧 = 4 张 = 3 段
        plan = plan_link(30, 4, 15.08)
        self.assertEqual(plan["hops"], 3)
        self.assertAlmostEqual(plan["share_seconds"], 10)
        self.assertAlmostEqual(plan["gen_seconds"], 10)
        self.assertFalse(plan["capped"])

    def test_three_middle_frames_make_four_parts(self):
        plan = plan_link(40, 5, 15.08)
        self.assertEqual(plan["hops"], 4)
        self.assertAlmostEqual(plan["gen_seconds"], 10)

    def test_equal_share_over_the_cap_generates_at_the_cap(self):
        plan = plan_link(60, 4, 15.08)
        self.assertEqual(plan["hops"], 3)
        self.assertAlmostEqual(plan["share_seconds"], 20)
        self.assertAlmostEqual(plan["gen_seconds"], 15.08)
        self.assertTrue(plan["capped"])

    def test_one_gap_is_one_part(self):
        plan = plan_link(8, 2, 15.08)
        self.assertEqual(plan["hops"], 1)
        self.assertAlmostEqual(plan["gen_seconds"], 8)

    def test_one_picture_cannot_connect(self):
        with self.assertRaises(ValueError):
            plan_link(10, 1, 15.08)

    def test_no_audio_uses_the_cap_and_does_not_mark_capped(self):
        plan = plan_link(0, 3, 11.54)
        self.assertEqual(plan["hops"], 2)
        self.assertAlmostEqual(plan["gen_seconds"], 11.54)
        self.assertEqual(plan["audio_seconds"], 0)
        self.assertFalse(plan["capped"])


class ExistingImagesTest(unittest.TestCase):
    def test_skips_empty_frames_and_keeps_order(self):
        with tempfile.TemporaryDirectory() as folder:
            def touch(name):
                path = os.path.join(folder, name)
                with open(path, "wb") as fh:
                    fh.write(b"x")
                return path

            scene = {
                "clip_image": touch("a.png"),
                "narration_image": "",
                "narration_image_last": touch("b.png"),
                "zero_image": touch("c.png"),
                "clip_image_last": touch("d.png"),
            }
            got = existing_link_images(scene)
            self.assertEqual([item["label"] for item in got], ["首帧", "Frame 2", "Frame 3", "尾帧"])
            self.assertEqual(plan_link(20, len(got), 15.08)["hops"], 3)


class RunLinkTest(unittest.TestCase):
    def test_each_hop_is_two_frames_and_drops_the_scene_audio(self):
        calls = []

        def generate(prompt, images, extra, status):
            calls.append((prompt, list(images), dict(extra)))
            return f"hop{len(calls)}.mp4"

        with tempfile.TemporaryDirectory() as folder:
            face = os.path.join(folder, "face.png")
            with open(face, "wb") as fh:
                fh.write(b"x")
            extra = {
                "story_link_chain": ["a.png", "b.png", "c.png"],
                "story_link_labels": ["首帧", "Frame 1", "尾帧"],
                "story_link_gen_seconds": 8,
                "story_link_audio_seconds": 16,
                "story_link_stories": ["The water rises.", "They climb."],
                "story_link_story": "The water rises. They climb.",
                "scene_audio": "full.wav",
                "h3_workflow": "r2v_fast8",
            }
            with mock.patch("utility.video_segments.video_file_usable", return_value=""), \
                    mock.patch("utility.story_link.join_silent", return_value="joined.mp4") as joined:
                out = run_story_link(
                    "Story content: The water rises. They climb.",
                    ["a.png", "b.png", face], extra, generate)
        self.assertEqual(out, "joined.mp4")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1][:2], ["a.png", "b.png"])
        self.assertEqual(calls[1][1][:2], ["b.png", "c.png"])
        self.assertTrue(calls[0][1][2].endswith("face.png"))
        self.assertEqual(calls[0][1][2], calls[1][1][2])
        self.assertEqual(calls[0][2]["frames"], "two")
        self.assertNotIn("scene_audio", calls[0][2])
        self.assertTrue(calls[0][2]["duration"].startswith("8"))
        self.assertIn("Segment 1 of 2", calls[0][0])
        self.assertIn("The water rises.", calls[0][0])
        self.assertNotIn("They climb.", calls[0][0])
        self.assertIn("Segment 2 of 2", calls[1][0])
        self.assertIn("They climb.", calls[1][0])
        self.assertNotIn("The water rises.", calls[1][0])
        joined.assert_called_once()

    def test_segment_prompt_names_the_two_stills(self):
        text = segment_prompt("story", 2, 4, "Frame 1", "Frame 2", 7.5)
        self.assertIn("Segment 2 of 4", text)
        self.assertIn("Frame 1", text)
        self.assertIn("Frame 2", text)
        self.assertIn("7.50", text)
        self.assertTrue(text.endswith("story"))

    def test_each_section_keeps_only_its_own_story(self):
        full = "The water rises. They climb. They reach the roof."
        base = "Open on the picture.\nStory content: " + full + "\nNobody speaks."
        first = segment_prompt(base, 1, 3, "首帧", "Frame 1", 8, "The water rises.", full)
        mid = segment_prompt(base, 2, 3, "Frame 1", "Frame 2", 8, "They climb.", full)
        last = segment_prompt(base, 3, 3, "Frame 2", "尾帧", 8, "They reach the roof.", full)
        self.assertIn("Story content: The water rises.", first)
        self.assertNotIn("They climb", first)
        self.assertIn("part 1 of 3", first)
        self.assertIn("Story content: They climb.", mid)
        self.assertNotIn("The water rises", mid)
        self.assertIn("Continue", mid)
        self.assertIn("Story content: They reach the roof.", last)
        self.assertIn("end", last)
        self.assertNotIn("They climb", last)


if __name__ == "__main__":
    unittest.main()
