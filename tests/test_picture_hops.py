"""生场视频自己看预览里的图。说话动作不拆。配说话唱歌和配背景按图分段。"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from utility.story_link import (
    fit_hop_audio,
    hop_timeline,
    link_parts,
    picture_frames_error,
    picture_segment_prompt,
)

ROOT = Path(__file__).resolve().parents[1]


def _touch(folder, name):
    path = os.path.join(folder, name)
    with open(path, "wb") as fh:
        fh.write(b"x")
    return path


class PictureFrameTest(unittest.TestCase):
    def test_clip_alone_is_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            scene = {"clip_image": _touch(folder, "clip.png")}
            self.assertEqual(picture_frames_error(scene), "")

    def test_clip_last_is_used_when_present(self):
        with tempfile.TemporaryDirectory() as folder:
            scene = {
                "clip_image": _touch(folder, "clip.png"),
                "clip_image_last": _touch(folder, "last.png"),
            }
            self.assertEqual(picture_frames_error(scene), "")

    def test_frame_two_without_frame_one_is_used_as_frame_one(self):
        from utility.story_link import existing_link_images

        with tempfile.TemporaryDirectory() as folder:
            frame2 = _touch(folder, "f2.png")
            scene = {
                "clip_image": _touch(folder, "clip.png"),
                "narration_image_last": frame2,
                "clip_image_last": _touch(folder, "last.png"),
            }
            self.assertEqual(picture_frames_error(scene), "")
            got = existing_link_images(scene)
            self.assertEqual([item["label"] for item in got], ["首帧", "Frame 1", "尾帧"])
            self.assertEqual(got[1]["path"], frame2)

    def test_middle_frame_without_last_uses_the_first_frame_as_last(self):
        from utility.story_link import existing_link_images

        with tempfile.TemporaryDirectory() as folder:
            clip = _touch(folder, "clip.png")
            scene = {
                "clip_image": clip,
                "narration_image": _touch(folder, "f1.png"),
            }
            self.assertEqual(picture_frames_error(scene), "")
            got = existing_link_images(scene)
            self.assertEqual([item["label"] for item in got], ["首帧", "Frame 1", "尾帧"])
            self.assertEqual(got[-1]["path"], clip)


class HopAudioTest(unittest.TestCase):
    def test_talk_speeds_a_long_share_and_background_trims_it(self):
        calls = []

        def cut(src, start, end, out):
            calls.append(("cut", round(start, 2), round(end, 2), out))
            with open(out, "wb") as fh:
                fh.write(b"a")
            return out

        def speed(src, factor, out):
            calls.append(("speed", round(factor, 3), out))
            with open(out, "wb") as fh:
                fh.write(b"b")
            return out

        with tempfile.TemporaryDirectory() as folder:
            src = _touch(folder, "scene.wav")
            with mock.patch("utility.minimax_segments.cut_audio", side_effect=cut), \
                    mock.patch("utility.minimax_segments.speed_audio", side_effect=speed):
                talk, talk_speed = fit_hop_audio(src, 0, 20, 15.08, True, folder, "talk")
                bg, bg_speed = fit_hop_audio(src, 0, 20, 15.08, False, folder, "bg")
        self.assertTrue(talk.endswith("talk_fit.wav"))
        self.assertAlmostEqual(talk_speed, 20 / 15.08, places=3)
        self.assertTrue(bg.endswith("bg_fit.wav"))
        self.assertEqual(bg_speed, 1.0)
        self.assertTrue(any(item[0] == "speed" for item in calls))
        self.assertTrue(any(item[0] == "cut" and item[2] == 15.08 for item in calls))

    def test_timeline_moves_into_the_hop(self):
        got = hop_timeline([(2, 4, 1), (12, 14, 2)], 10, 20, 2)
        self.assertEqual(got, [(1.0, 2.0, 2)])


class PictureHopPartsTest(unittest.TestCase):
    def test_each_hop_keeps_its_own_audio_and_two_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            face = _touch(folder, "face.png")
            audio = _touch(folder, "scene.wav")
            extra = {
                "story_link_chain": ["a.png", "b.png", "c.png"],
                "story_link_labels": ["首帧", "Frame 1", "尾帧"],
                "story_link_gen_seconds": 8,
                "story_link_audio_seconds": 16,
                "picture_hops": True,
                "hop_speed_up": False,
                "audio_mode": "talk",
                "scene_audio": audio,
                "hop_audio_dir": folder,
                "speaker_timeline": [(1, 3, 1), (9, 11, 1)],
            }

            def fake_fit(src, start, end, gen, speed_up, hop_dir, tag):
                path = os.path.join(hop_dir, tag + ".wav")
                with open(path, "wb") as fh:
                    fh.write(b"h")
                return path, 1.0

            with mock.patch("utility.story_link.fit_hop_audio", side_effect=fake_fit):
                parts = link_parts("base prompt", ["a.png", "b.png", face], extra)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["images"][:2], ["a.png", "b.png"])
        self.assertEqual(parts[1]["images"][:2], ["b.png", "c.png"])
        self.assertTrue(parts[0]["extra"]["scene_audio"].endswith("hop1.wav"))
        self.assertEqual(parts[0]["extra"]["audio_mode"], "talk")
        self.assertTrue(parts[0]["extra"]["no_audio_split"])
        self.assertIn("Mouths follow the given voice for the whole segment.", parts[0]["prompt"])
        self.assertIn("feet may slowly walk", parts[0]["prompt"])
        self.assertIn("rise and fall of the speech or song", parts[0]["prompt"])
        self.assertIn("The last frame of this segment matches Picture 2", parts[0]["prompt"])
        self.assertIn("settle into Picture 2", parts[0]["prompt"])
        self.assertIn("Do not push in. Do not zoom. Do not turn this into a close-up of the face, the chest, the vest, or a hand.", parts[0]["prompt"])
        self.assertIn("KEEP THE PERSON IN FRAME", parts[0]["prompt"])
        self.assertIn("The face stays visible while the hands move.", parts[0]["prompt"])
        self.assertIn("The whole head stays inside the picture.", parts[0]["prompt"])
        self.assertIn("Do not push in to the hand, the chest, or the face.", parts[0]["prompt"])
        self.assertIn("Stay in the place shown by Picture 1 and Picture 2.", parts[0]["prompt"])
        self.assertIn("come back gradually and exactly to Picture 2.", parts[0]["prompt"])
        self.assertIn("The last frame matches Picture 2 exactly.", parts[0]["prompt"])
        self.assertIn("Start on Picture 1. Leave Picture 1 gradually and develop.", parts[0]["prompt"])
        self.assertIn("In the last 1 second, come back gradually and exactly to Picture 2.", parts[0]["prompt"])
        self.assertNotIn("The last 0.5 seconds hold Picture 2.", parts[0]["prompt"])
        self.assertIn("The dialog chose no transition", parts[0]["prompt"])
        self.assertIn("No dissolve, no crossfade", parts[0]["prompt"])
        self.assertTrue(parts[0]["prompt"].endswith("No dissolve, no crossfade, no cut, no new angle, no transition."))
        turned = picture_segment_prompt("base", 1, 2, "首帧", "尾帧", 8, True, "once")
        self.assertIn("goes to the scene and the situation that Picture 2 needs", turned)
        self.assertNotIn("The dialog chose no transition", turned)
        self.assertIn("Frame 1", parts[0]["prompt"])
        self.assertIn("尾帧", parts[1]["prompt"])
        self.assertEqual(parts[0]["extra"]["speaker_timeline"], [(1.0, 3.0, 1)])
        self.assertEqual(parts[1]["extra"]["speaker_timeline"], [(1.0, 3.0, 1)])

    def test_background_hop_says_mouths_stay_closed(self):
        text = picture_segment_prompt("base", 1, 2, "首帧", "尾帧", 8, False)
        self.assertIn("Mouths stay closed", text)
        self.assertNotIn("Mouths follow", text)


class DialogContractTest(unittest.TestCase):
    def test_last_frame_is_not_a_manual_choice(self):
        src = (ROOT / "gui" / "video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertNotIn("交给 LLM 的尾帧", src)
        self.assertNotIn("交给 LLM 的首帧", src)
        self.assertNotIn("_first_box", src)
        self.assertNotIn("_last_box", src)
        self.assertIn("有 Clip Last 就用它当尾帧", src)
        self.assertIn("没有尾帧时，尾帧用首帧", src)
        self.assertIn("plan_talk", src)
        self.assertIn("talk_continue", src)
        self.assertIn("说话动作只生成一节，不拆开", src)
        self.assertIn("picture_hops", src)
        self.assertIn("no_audio_split", src)
        dual = (ROOT / "utility" / "minimax_dual.py").read_text(encoding="utf-8")
        self.assertIn("no_audio_split", dual)


if __name__ == "__main__":
    unittest.main()
