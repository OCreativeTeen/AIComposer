"""视频类型、来回演进、MiniMax 的 5/10/15 秒。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config_prompt as cp  # noqa: E402
from utility import sd_image_processor as sdp  # noqa: E402


class KindAndEvolveTest(unittest.TestCase):
    def test_old_audio_mode_and_page_turn(self):
        self.assertEqual(cp.normalize_video_kind("", "talk"), "talk")
        self.assertEqual(cp.normalize_video_kind("", "sing"), "talk")
        self.assertEqual(cp.normalize_video_kind("sing"), "talk")
        self.assertEqual(cp.normalize_video_kind("", "none"), "speak")
        self.assertEqual(cp.migrate_video_kind("speak", "", "still"), "still")
        self.assertEqual(cp.normalize_video_kind("music"), "still")
        self.assertEqual(cp.video_kind_develop("music"), "still")
        self.assertEqual(cp.video_kind_develop("story_chain"), "perform")
        self.assertEqual(
            [label for _key, label in cp.VIDEO_KIND_CHOICES][:4],
            ["说话动作", "配说话唱歌", "配背景 · 基本不动", "配背景 · 讲演报告"],
        )
        self.assertEqual(cp.normalize_video_evolve("to_style_page"), "to_style_return")
        self.assertEqual(cp.normalize_video_evolve("to_style_dissolve"), "to_style_return")
        self.assertEqual(cp.normalize_video_evolve("keep"), "keep")

    def test_roundtrip_weaves_camera_and_returns(self):
        wide = cp.video_style_roundtrip_rule("Pixar", "wide", 15.08)
        self.assertIn("Pixar", wide)
        self.assertIn("locked and static", wide)
        self.assertIn("original style", wide)
        self.assertIn("0.00s", wide)
        both = cp.video_style_roundtrip_rule("Pixar", "push_pull", 15.08)
        self.assertIn("dollies in", both)
        self.assertIn("pulls back", both)
        push = cp.video_style_roundtrip_rule("Pixar", "push", 10)
        self.assertIn("dollies in", push)
        self.assertLess(push.index("dollies in"), push.index("original style"))
        none = cp.video_style_roundtrip_rule("ink", "none", 15.08)
        self.assertIn("circling", none)

    def test_flow_prompt_has_one_roundtrip(self):
        scene = {"visual": "村口", "speak_action": "<1> 走。", "actor": "人物1: man/middle/chinese/甲"}
        text = cp.build_video_flow_prompt(
            frames="one", background="none", evolve="to_style_return", visual_style="Pixar",
            scene_content=[scene], camera="arc", seconds=15.08, use_speaking=True, use_actor=True,
        )
        self.assertEqual(text.count("Style round trip"), 1)
        self.assertIn("circles partway", text)
        self.assertIn("original style", cp.video_first_line("still", "to_style_return"))

    def test_named_seconds_stay_on_the_grid(self):
        five = sdp.minimax_named_seconds("5s", tela=True)
        ten = sdp.minimax_named_seconds("10s", tela=True)
        fifteen = sdp.minimax_named_seconds("15s", tela=True)
        self.assertEqual(sdp.minimax_h3_frames(five), 124)
        self.assertEqual(sdp.minimax_h3_frames(ten), 243)
        self.assertEqual(sdp.minimax_h3_frames(fifteen), 362)
        self.assertEqual(sdp.minimax_h3_frames(sdp.minimax_named_seconds("15s", tela=False)), 277)
        for frames in (124, 243, 362, 277):
            self.assertEqual(frames % 17, 5)

    def test_fit_speed_both_ways(self):
        slow, note = cp.fit_playback_speed(10, 20)
        self.assertAlmostEqual(slow, 0.5)
        self.assertIn("20.00", note)
        fast, note2 = cp.fit_playback_speed(15, 8)
        self.assertGreater(fast, 1)
        self.assertIn("8.00", note2)
        capped, note3 = cp.fit_playback_speed(10, 40)
        self.assertAlmostEqual(capped, 0.5)
        self.assertIn("只放到", note3)

    def test_story_request_is_not_dialogue(self):
        system, user = cp.performed_story_prompts("他们说起大洪水。", visual="客厅", stage="蓝精灵", actors="蓝爸爸")
        self.assertIn("not lines", system)
        self.assertIn("蓝精灵", user)
        self.assertIn("大洪水", user)

    def test_parts_request_is_continuous_and_exact(self):
        system, user = cp.performed_story_parts_prompts(
            "他们说起大洪水。", visual="客厅", stage="蓝精灵", actors="蓝爸爸", parts=3)
        self.assertIn("exactly 3", system)
        self.assertIn("JSON array", system)
        self.assertIn("finishes the event", system)
        self.assertIn("大洪水", user)
        raw = '["The water rises.", "They climb.", "They reach the roof."]'
        self.assertEqual(cp.parse_story_parts(raw, 3)[0], "The water rises.")
        self.assertEqual(cp.parse_story_parts(raw, 3)[2], "They reach the roof.")
        self.assertEqual(cp.parse_story_parts(raw, 2), [])
        self.assertEqual(cp.parse_story_parts("not json", 3), [])
        wrapped = '{"parts": ["Starts.", "Continues.", "Finishes."]}'
        self.assertEqual(len(cp.parse_story_parts(wrapped, 3)), 3)

    def test_split_keeps_speech_and_writes_continuous_story(self):
        from utility import video_segments as vs

        src = {"id": 10000, "speak_action": "<1> 洪水来了。", "visual": "客厅", "actor": "甲", "clip": "old.mp4"}
        scenes = [src, {"id": 10100, "speak_action": "别的场"}]
        made = vs.split_story_scenes(scenes, src, ["The water rises.", "They climb.", "They reach the roof."])
        self.assertEqual(len(made), 3)
        self.assertEqual(len(scenes), 4)
        self.assertIs(scenes[0], src)
        self.assertEqual(scenes[3]["speak_action"], "别的场")
        self.assertEqual([s["speak_action"] for s in made], ["<1> 洪水来了。"] * 3)
        self.assertEqual([s["visual"] for s in made], ["客厅"] * 3)
        self.assertEqual([s["story"] for s in made], ["The water rises.", "They climb.", "They reach the roof."])
        self.assertEqual([s["story_part"] for s in made], [1, 2, 3])
        self.assertTrue(all(s["story_parts"] == 3 for s in made))
        self.assertEqual([s["extension"] for s in made], [0, 0, "2w"])
        self.assertNotIn("clip", src)
        marked = {"id": 20000, "speak_action": "<1> 洪水来了。", "visual": "客厅", "extension": "3"}
        marked_rows = [marked]
        marked_made = vs.split_story_scenes(
            marked_rows, marked, ["Starts.", "Continues.", "Finishes."], clone_images=lambda _a, _b: None)
        self.assertEqual([s["extension"] for s in marked_made], [0, 0, "3"])
        one = {"id": 10000, "speak_action": "<1> 洪水来了。", "visual": "客厅"}
        only = [one]
        self.assertEqual(len(vs.split_story_scenes(only, one, ["The whole event."])), 1)
        self.assertEqual(len(only), 1)
        self.assertEqual(one["story_parts"], 1)
        self.assertEqual(vs.split_story_scenes([{"id": 1}], src, ["x", "y"]), [])

    def test_prompt_performs_this_part_through_action_and_place(self):
        scene = {
            "visual": "村口",
            "speak_action": "<1> 他们在客厅里聊天。",
            "story": "The river rises and the two people climb onto the roof.",
            "story_part": 2,
            "story_parts": 3,
            "actor": "人物1: man/middle/chinese/甲",
        }
        text = cp.build_video_flow_prompt(
            frames="one", background="none", evolve="keep", visual_style="Pixar",
            scene_content=[scene], use_speaking=False, use_actor=True, speaking_as_story=True,
        )
        self.assertIn("The river rises", text)
        self.assertIn("part 2 of 3", text)
        self.assertIn("place around them", text)
        self.assertNotIn("客厅里聊天", text)
        last = dict(scene, story_part=3, story="They reach safety and the water stops rising.")
        end = cp.story_part_line(last)
        self.assertIn("Perform only this last part", end)
        self.assertIn("Do not hold the opening still", end)
        self.assertIn("Start the event", cp.story_part_line(dict(scene, story_part=1)))
        self.assertIn("closing still", cp.story_part_line(scene))

    def test_minimax_story_stays_between_the_two_stills(self):
        scene = {
            "story": "The water rises and they climb.",
            "story_part": 1,
            "story_parts": 3,
            "speak_action": "<1> 洪水来了。",
        }
        text = cp.build_h3_prompt(
            [scene], frames="two", seconds=8, speaking_as_story=True, use_speaking=False,
        )
        self.assertIn(cp.STORY_FRAME_LOCK, text)
        self.assertIn("不要切镜头", text)
        self.assertIn("最后落在尾帧", text)
        self.assertIn("人物不是慢动作", text)
        self.assertIn(cp.H3_NO_VOICE_SPOKEN_RULE, text)
        self.assertNotIn("speaking transcript is spoken", text)
        self.assertNotIn("stays completely still on the view of the first frame", text)
        self.assertIn("Do not cut to any other place", text)

    def test_split_gives_each_scene_its_own_stills(self):
        import tempfile

        from utility import video_segments as vs

        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for name in ("a.png", "b.png", "c.png", "d.png"):
                path = os.path.join(folder, name)
                with open(path, "wb") as fh:
                    fh.write(b"img")
                paths.append(path)
            src = {
                "id": 10000,
                "speak_action": "<1> 洪水来了。",
                "visual": "客厅",
                "clip_image": paths[0],
                "narration_image": paths[1],
                "narration_image_last": paths[2],
                "clip_image_last": paths[3],
            }
            scenes = [src]
            made = vs.split_story_scenes(
                scenes, src, ["The water rises.", "They climb.", "They reach the roof."],
                hop_images=paths, clone_images=lambda _a, _b: None,
            )
            self.assertEqual(len(made), 3)
            self.assertEqual(made[0]["clip_image"], paths[0])
            self.assertEqual(made[0]["clip_image_last"], paths[1])
            self.assertEqual(made[1]["clip_image"], paths[1])
            self.assertEqual(made[1]["clip_image_last"], paths[2])
            self.assertEqual(made[2]["clip_image"], paths[2])
            self.assertEqual(made[2]["clip_image_last"], paths[3])
            for sc in made:
                self.assertTrue(sc.get("story_frames"))
                self.assertNotIn("narration_image", sc)
                self.assertNotIn("narration_image_last", sc)
            token = vs.pop_story_undo(src)
            self.assertTrue(vs.undo_story_split(scenes, token))
            self.assertEqual(src["clip_image"], paths[0])
            self.assertEqual(src["narration_image"], paths[1])
            self.assertEqual(src["clip_image_last"], paths[3])
            self.assertNotIn("story_frames", src)

    def test_dialog_splits_only_the_chain_kind(self):
        from pathlib import Path

        src = Path(ROOT, "gui", "video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn("performed_story_parts_prompts", src)
        self.assertIn('episode.get("split_story")', src)
        self.assertIn('if _parts and _kind == "story_chain" and len(_parts) > 1:', src)
        self.assertNotIn('["speak_action"] = _extracted', src)
        self.assertIn('"story_group": True', src)
        self.assertIn("original_scene_rows", src)

    def test_original_rows_keep_children_with_the_first_part(self):
        from utility.video_segments import original_scene_rows, story_group_of

        first = {"id": 10000, "story": "The water rises.", "story_part": 1, "story_parts": 3}
        second = {"id": 10200, "story": "They climb.", "story_part": 2, "story_parts": 3, "story_of": 10000}
        third = {"id": 10300, "story": "They reach the roof.", "story_part": 3, "story_parts": 3, "story_of": 10000}
        nxt = {"id": 10400, "speak_action": "下一场"}
        rows = [first, second, third, nxt]
        self.assertEqual(original_scene_rows(rows), [first, nxt])
        self.assertEqual(story_group_of(rows, first), [first, second, third])
        self.assertEqual(story_group_of(rows, nxt), [nxt])
        self.assertEqual(story_group_of(rows, second), [second])

    def test_split_saves_sliced_video_and_audio_then_undo_restores_full(self):
        from utility import video_segments as vs

        with tempfile.TemporaryDirectory() as folder:
            video = os.path.join(folder, "full.mp4")
            audio = os.path.join(folder, "full.wav")
            with open(video, "wb") as fh:
                fh.write(b"video")
            with open(audio, "wb") as fh:
                fh.write(b"audio")
            cuts = []

            def cut_audio(path, start, length):
                out = os.path.join(folder, f"a_{len(cuts)}.wav")
                with open(out, "wb") as fh:
                    fh.write(b"a")
                cuts.append(("a", round(float(start), 3), round(float(length), 3)))
                return out

            def cut_video(path, start, length):
                out = os.path.join(folder, f"v_{len(cuts)}.mp4")
                with open(out, "wb") as fh:
                    fh.write(b"v")
                cuts.append(("v", round(float(start), 3), round(float(length), 3)))
                return out

            src = {"id": 10000, "speak_action": "<1> 洪水。", "visual": "客厅", "clip": video, "clip_audio": audio}
            scenes = [src]
            bounds = [(0, 15.083), (15.083, 30.166), (30.166, 40.0)]
            made = vs.split_story_scenes(
                scenes, src, ["Water rises.", "They climb.", "They finish."],
                bounds=bounds, cut_audio=cut_audio, cut_video=cut_video,
                store_media=lambda sc, key, ext, path: sc.__setitem__(key, path),
                clone_images=lambda _a, _b: None,
            )
            self.assertEqual(len(made), 3)
            self.assertEqual(cuts, [
                ("a", 0.0, 15.083), ("a", 15.083, 15.083), ("a", 30.166, 9.834),
                ("v", 0.0, 15.083), ("v", 15.083, 15.083), ("v", 30.166, 9.834),
            ])
            self.assertEqual(len({s["clip"] for s in made}), 3)
            self.assertEqual(len({s["clip_audio"] for s in made}), 3)
            self.assertNotEqual(src["clip"], video)
            self.assertNotEqual(src["clip_audio"], audio)
            token = vs.pop_story_undo(src)
            self.assertTrue(vs.undo_story_split(scenes, token))
            self.assertEqual(src["clip"], video)
            self.assertEqual(src["clip_audio"], audio)

    def test_failed_split_restores_the_original_clip_and_audio(self):
        from utility import video_segments as vs

        src = {"id": 10000, "speak_action": "<1> 洪水。", "visual": "客厅", "clip": "old.mp4", "clip_audio": "old.wav"}
        scenes = [src, {"id": 10100, "speak_action": "下一场"}]
        made = vs.split_story_scenes(scenes, src, ["Water rises.", "They climb.", "They finish."],
                                     clone_images=lambda _a, _b: None)
        self.assertEqual(len(made), 3)
        token = vs.pop_story_undo(src)
        src["clip"] = "new-empty.mp4"
        src["clip_audio"] = "slice.wav"
        self.assertTrue(vs.undo_story_split(scenes, token))
        self.assertEqual([s.get("id") for s in scenes], [10000, 10100])
        self.assertEqual(src["clip"], "old.mp4")
        self.assertEqual(src["clip_audio"], "old.wav")
        self.assertNotIn("story", src)
        self.assertNotIn("extension", src)
        self.assertFalse(vs.undo_story_split(scenes, token))

    def test_empty_video_is_not_usable_and_dub_keeps_scene_audio(self):
        import tempfile

        from utility.video_segments import video_file_usable

        self.assertIn("没有视频文件", video_file_usable(""))
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as fh:
            fh.write(b"not a video")
            tiny = fh.name
        try:
            self.assertIn("空的", video_file_usable(tiny))
        finally:
            os.remove(tiny)
        self.assertFalse(cp.video_dub_scene_audio("speak", True))
        self.assertTrue(cp.video_dub_scene_audio("talk", True))
        self.assertTrue(cp.video_dub_scene_audio("sing", True))
        self.assertTrue(cp.video_dub_scene_audio("music", True))
        self.assertNotIn("music", [key for key, _label in cp.VIDEO_KIND_CHOICES])
        self.assertTrue(cp.video_dub_scene_audio("still", True))
        self.assertEqual(cp.normalize_video_kind("desk"), "site")
        self.assertIn("配背景 · 基本不动", [label for _key, label in cp.VIDEO_KIND_CHOICES])
        self.assertNotIn("desk", [key for key, _label in cp.VIDEO_KIND_CHOICES])
        self.assertTrue(cp.video_dub_scene_audio("story_link", True))
        self.assertTrue(cp.video_dub_scene_audio("story_chain", True))
        self.assertTrue(cp.video_dub_scene_audio("story_fit", True))
        self.assertFalse(cp.video_dub_scene_audio("story_link", False))
        self.assertFalse(cp.video_dub_scene_audio("story_chain", False))
        keys = [k for k, _lab in cp.VIDEO_KIND_CHOICES]
        self.assertLess(keys.index("story_link"), keys.index("story_chain"))


if __name__ == "__main__":
    unittest.main()
