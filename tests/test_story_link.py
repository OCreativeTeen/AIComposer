"""表演故事 · 连接：按已有的图分段，音频等分，一段不超过最长。"""

import os
import tempfile
import unittest
from unittest import mock

import config_prompt
from utility.story_link import (
    existing_link_images, hop_stories, plan_link, plan_talk, run_story_link, segment_prompt, story_frames_error,
)


class PlanLinkTest(unittest.TestCase):
    def test_two_middle_frames_and_ends_make_three_parts(self):
        # 首帧 + 两个 Frame + 尾帧 = 4 张 = 3 段
        plan = plan_link(30, 4, 15.08)
        self.assertEqual(plan["hops"], 3)
        self.assertAlmostEqual(plan["share_seconds"], 10)
        self.assertAlmostEqual(plan["gen_seconds"], 10)
        self.assertFalse(plan["capped"])

    def test_more_than_four_pictures_still_stops_at_three_parts(self):
        plan = plan_link(40, 5, 15.08)
        self.assertEqual(plan["hops"], 3)
        self.assertAlmostEqual(plan["share_seconds"], 40 / 3)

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
            self.assertEqual([item["label"] for item in got], ["首帧", "Frame 1", "尾帧"])
            self.assertEqual(got[1]["path"], scene["narration_image_last"])
            self.assertEqual(plan_link(20, len(got), 15.08)["hops"], 2)
            parts = ["The water rises.", "They climb.", "They reach the roof."]
            full = "1. The water rises. 2. They climb. 3. They reach the roof."
            got_stories = hop_stories(parts, got)
            self.assertEqual(got_stories, [full, full])
            four = [
                {"slot": "clip_image"},
                {"slot": "narration_image"},
                {"slot": "narration_image_last"},
                {"slot": "clip_image_last"},
            ]
            self.assertEqual(hop_stories(parts, four), parts)
            ends = [{"slot": "clip_image"}, {"slot": "clip_image_last"}]
            self.assertEqual(hop_stories(parts, ends), [full])
            mid = [
                {"slot": "clip_image"},
                {"slot": "narration_image"},
                {"slot": "clip_image_last"},
            ]
            self.assertEqual(hop_stories(parts, mid), [full, full])
            self.assertEqual(hop_stories(["只有一节。"], four), ["1. 只有一节。"] * 3)
            two = ["The water rises.", "They climb."]
            self.assertEqual(hop_stories(two, mid), two)

    def test_video_sections_follow_the_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            def touch(name):
                path = os.path.join(folder, name)
                with open(path, "wb") as fh:
                    fh.write(b"x")
                return path

            start = touch("a.png")
            frame1 = touch("b.png")
            frame2 = touch("c.png")
            end = touch("d.png")
            frame3 = touch("e.png")
            two = {"story": "1. 第一点。\n2. 第二点。", "clip_image": start, "clip_image_last": end}
            self.assertEqual(story_frames_error(two), "")
            matched = dict(two, narration_image=frame1)
            self.assertEqual(story_frames_error(matched), "")
            self.assertEqual(
                [item["label"] for item in existing_link_images(matched)],
                ["首帧", "Frame 1", "尾帧"],
            )
            extra = dict(matched, narration_image_last=frame2)
            self.assertEqual(story_frames_error(extra), "")
            one = {"story": "1. 只有一节。", "clip_image": start, "clip_image_last": end}
            self.assertEqual(story_frames_error(one), "")
            self.assertEqual(story_frames_error(dict(one, narration_image=frame1)), "")
            gap = {"clip_image": start, "narration_image_last": frame2, "clip_image_last": end}
            self.assertEqual(story_frames_error(gap), "")
            self.assertEqual(
                [item["label"] for item in existing_link_images(gap)],
                ["首帧", "Frame 1", "尾帧"],
            )
            self.assertEqual(story_frames_error({"clip_image": start}), "")
            self.assertEqual(
                [item["path"] for item in existing_link_images({"clip_image": start})],
                [start, start],
            )
            three = {
                "story": "1. 甲。\n2. 乙。\n3. 丙。",
                "clip_image": start,
                "narration_image": frame1,
                "narration_image_last": frame2,
                "clip_image_last": end,
                "zero_image": frame3,
            }
            self.assertEqual(story_frames_error(three), "")
            self.assertEqual(
                [item["label"] for item in existing_link_images(three)],
                ["首帧", "Frame 1", "Frame 2", "尾帧"],
            )

    def test_only_talk_and_sing_follow_the_audio_length(self):
        self.assertTrue(config_prompt.duration_follows_audio("talk"))
        self.assertTrue(config_prompt.duration_follows_audio("sing"))
        self.assertTrue(config_prompt.duration_follows_audio("music"))
        self.assertTrue(config_prompt.duration_follows_audio("still"))
        for kind in ("speak", "story_link", "story_chain", "story_fit"):
            self.assertFalse(config_prompt.duration_follows_audio(kind))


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
        self.assertIn("Land on Picture 2 as the shot ends", text)
        self.assertIn("The last frame of this segment matches Picture 2", text)
        self.assertIn("Do not reach Picture 2 early and then hold still.", text)
        self.assertNotIn("By the middle, the picture is already partway to Picture 2", text)
        self.assertIn("almost the same background", text)
        self.assertIn("background stays essentially still", text)
        self.assertIn("Do not hold a different opening background", text)
        self.assertIn("about 1.5 times normal speed", text)
        self.assertIn("The camera stays locked and static", text)
        self.assertIn("Do not push in. Do not zoom. Do not turn this into a close-up of the face, the chest, the vest, or a hand.", text)
        self.assertIn("KEEP THE PERSON IN FRAME", text)
        self.assertIn("Do not crop the head.", text)
        self.assertIn("The whole head stays inside the picture for every second", text)
        self.assertIn("Do not cut the picture at the neck, the chin, or the chest.", text)
        self.assertIn("If Picture 1 and Picture 2 show the same framing, that framing stays for every second.", text)
        self.assertIn("Stay in the place shown by Picture 1 and Picture 2.", text)
        self.assertIn("come back gradually and exactly to Picture 2.", text)
        self.assertIn("The last frame matches Picture 2 exactly.", text)
        self.assertIn("Start on Picture 1. Leave Picture 1 gradually and develop.", text)
        self.assertIn("In the last 1 second, come back gradually and exactly to Picture 2.", text)
        self.assertNotIn("The last 0.5 seconds hold Picture 2.", text)
        self.assertIn("The dialog chose no transition", text)
        self.assertTrue(text.endswith("No dissolve, no crossfade, no cut, no new angle, no transition."))
        turned = segment_prompt("story", 2, 4, "Frame 1", "Frame 2", 7.5, cut="once")
        self.assertIn("goes to the scene and the situation that Picture 2 needs", turned)
        self.assertNotIn("The dialog chose no transition", turned)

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


class ParallelLinkTest(unittest.TestCase):
    def _run(self, scenes, generate):
        from utility.story_link import LinkTable, start_link_workers

        done = []
        table = LinkTable()
        with mock.patch("utility.video_segments.video_file_usable", return_value=""), \
                mock.patch("utility.story_link.join_silent", side_effect=lambda paths: "JOIN:" + ">".join(paths)):
            crew = start_link_workers(
                table, ["machine-a", "machine-b"], generate,
                lambda scene, path, error: done.append((scene["name"], path, error)))
            for spec in scenes:
                table.add_scene(spec["name"], spec["name"], spec, spec["parts"])
            table.close()
            crew.join(5)
        return done

    def _parts(self, token, n):
        return [{
            "index": i + 1,
            "label": f"{token}-{i + 1}",
            "prompt": f"Segment {i + 1} of {n} {token}",
            "images": [token],
            "extra": {},
        } for i in range(n)]

    def test_later_segment_can_finish_first_and_join_stays_in_order(self):
        import time

        def generate(prompt, images, extra, server, status):
            time.sleep(0.02 if "Segment 1 " in prompt else 0.001)
            return images[0] + "-" + prompt.split()[1]

        done = self._run([{"name": "场1", "parts": self._parts("场1", 3)}], generate)
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0][0], "场1")
        self.assertEqual(done[0][2], "")
        self.assertEqual(done[0][1], "JOIN:场1-1>场1-2>场1-3")

    def test_a_finished_scene_is_returned_before_the_next_scene_is_done(self):
        import time

        def generate(prompt, images, extra, server, status):
            time.sleep(0.03 if images[0] == "场2" else 0.005)
            return images[0] + "-" + prompt.split()[1]

        done = self._run([
            {"name": "场1", "parts": self._parts("场1", 2)},
            {"name": "场2", "parts": self._parts("场2", 2)},
        ], generate)
        names = [item[0] for item in done]
        self.assertEqual(names, ["场1", "场2"])
        self.assertTrue(done[0][1].startswith("JOIN:场1-1>场1-2"))

    def test_a_failed_scene_does_not_block_the_other_scene(self):
        def generate(prompt, images, extra, server, status):
            if images[0] == "坏场" and "Segment 1 " in prompt:
                raise RuntimeError("这一段失败")
            return images[0] + "-" + prompt.split()[1]

        done = self._run([
            {"name": "坏场", "parts": self._parts("坏场", 2)},
            {"name": "好场", "parts": self._parts("好场", 2)},
        ], generate)
        by_name = {name: (path, err) for name, path, err in done}
        self.assertIn("这一段失败", by_name["坏场"][1])
        self.assertEqual(by_name["坏场"][0], "")
        self.assertEqual(by_name["好场"][0], "JOIN:好场-1>好场-2")
        self.assertEqual(by_name["好场"][1], "")

    def test_third_segment_waits_until_a_machine_is_free(self):
        import threading
        import time

        from utility.story_link import LinkTable, start_link_workers

        started = []
        lock = threading.Lock()
        gates = [threading.Event(), threading.Event(), threading.Event()]

        def generate(prompt, images, extra, server, status):
            with lock:
                n = len(started)
                started.append(prompt)
            gates[min(n, 2)].wait(2)
            return images[0] + "-" + prompt.split()[1]

        table = LinkTable()
        owner = table.open_scene("场1", "场1", {"name": "场1"})
        parts = self._parts("场1", 3)
        with mock.patch("utility.video_segments.video_file_usable", return_value=""), \
                mock.patch("utility.story_link.join_silent", side_effect=lambda paths: "JOIN:" + ">".join(paths)):
            crew = start_link_workers(
                table, ["machine-a", "machine-b"], generate, lambda *args: None)
            self.assertTrue(table.push_hop(owner, parts[0]))
            self.assertTrue(table.push_hop(owner, parts[1]))
            deadline = time.time() + 1
            while len(started) < 2 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(started), 2)
            self.assertFalse(table.wait_free(2, timeout=0.15))
            self.assertEqual(len(started), 2)
            gates[0].set()
            self.assertTrue(table.wait_free(2, timeout=1))
            self.assertTrue(table.push_hop(owner, parts[2]))
            deadline = time.time() + 1
            while len(started) < 3 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(started), 3)
            for gate in gates:
                gate.set()
            table.seal_scene(owner)
            table.close()
            crew.join(2)

    def test_a_scene_is_not_joined_before_every_segment_is_handed_over(self):
        import time

        from utility.story_link import LinkTable, start_link_workers

        done = []

        def generate(prompt, images, extra, server, status):
            return images[0] + "-" + prompt.split()[1]

        table = LinkTable()
        owner = table.open_scene("场1", "场1", {"name": "场1"})
        parts = self._parts("场1", 2)
        with mock.patch("utility.video_segments.video_file_usable", return_value=""), \
                mock.patch("utility.story_link.join_silent", side_effect=lambda paths: "JOIN:" + ">".join(paths)):
            crew = start_link_workers(
                table, ["machine-a"], generate,
                lambda scene, path, error: done.append((path, error)))
            table.push_hop(owner, parts[0])
            deadline = time.time() + 1
            while table.inflight() and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(done, [])
            table.push_hop(owner, parts[1])
            deadline = time.time() + 1
            while table.inflight() and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(done, [])
            table.seal_scene(owner)
            self.assertEqual(done, [("JOIN:场1-1>场1-2", "")])
            table.close()
            crew.join(2)


class ParallelChainTest(unittest.TestCase):
    def test_a_finished_scene_is_reported_without_waiting_for_the_others(self):
        import threading
        import time

        from utility.story_link import ChainTable, start_chain_workers

        done = []
        gates = [threading.Event(), threading.Event()]

        def generate(prompt, images, extra, server, status):
            n = int(prompt)
            gates[n].wait(1)
            return f"video-{n}"

        table = ChainTable()
        with mock.patch("utility.video_segments.video_file_usable", return_value=""):
            crew = start_chain_workers(
                table, ["machine-a", "machine-b"], generate,
                lambda row, path, error: done.append((row["label"], path, error)))
            table.push({"label": "第1节", "scene": {"id": 1}, "prompt": "0", "images": [], "extra": {}})
            table.push({"label": "第2节", "scene": {"id": 2}, "prompt": "1", "images": [], "extra": {}})
            time.sleep(0.05)
            gates[1].set()
            deadline = time.time() + 1
            while not any(item[0] == "第2节" for item in done) and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual([item[0] for item in done], ["第2节"])
            self.assertEqual(done[0][1], "video-1")
            gates[0].set()
            table.close()
            crew.join(2)
        self.assertEqual(sorted(item[0] for item in done), ["第1节", "第2节"])

    def test_third_scene_waits_until_a_machine_is_free(self):
        import threading
        import time

        from utility.story_link import ChainTable, start_chain_workers

        started = []
        gates = [threading.Event(), threading.Event(), threading.Event()]

        def generate(prompt, images, extra, server, status):
            n = int(prompt)
            started.append(n)
            gates[n].wait(2)
            return f"video-{n}"

        table = ChainTable()
        with mock.patch("utility.video_segments.video_file_usable", return_value=""):
            crew = start_chain_workers(table, ["machine-a", "machine-b"], generate, lambda *args: None)
            table.push({"label": "第1节", "scene": {"id": 1}, "prompt": "0", "images": [], "extra": {}})
            table.push({"label": "第2节", "scene": {"id": 2}, "prompt": "1", "images": [], "extra": {}})
            deadline = time.time() + 1
            while len(started) < 2 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(started), 2)
            self.assertFalse(table.wait_free(2, timeout=0.15))
            gates[0].set()
            self.assertTrue(table.wait_free(2, timeout=1))
            table.push({"label": "第3节", "scene": {"id": 3}, "prompt": "2", "images": [], "extra": {}})
            deadline = time.time() + 1
            while len(started) < 3 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(started), 3)
            for gate in gates:
                gate.set()
            table.close()
            crew.join(2)
        self.assertIn("分节表", table.text())

    def test_one_failed_scene_does_not_stop_the_next(self):
        from utility.story_link import ChainTable, start_chain_workers

        done = []

        def generate(prompt, images, extra, server, status):
            if prompt == "bad":
                raise RuntimeError("这一场失败")
            return "video-good"

        table = ChainTable()
        with mock.patch("utility.video_segments.video_file_usable", return_value=""):
            crew = start_chain_workers(
                table, ["machine-a"], generate,
                lambda row, path, error: done.append((row["label"], path, error)))
            table.push({"label": "坏场", "scene": {"id": 1}, "prompt": "bad", "images": [], "extra": {}})
            table.push({"label": "好场", "scene": {"id": 2}, "prompt": "good", "images": [], "extra": {}})
            table.close()
            crew.join(2)
        self.assertEqual([item[0] for item in done], ["坏场", "好场"])
        self.assertIn("这一场失败", done[0][2])
        self.assertEqual(done[1][1], "video-good")
        self.assertEqual(done[1][2], "")


class PlanTalkTest(unittest.TestCase):
    def test_pictures_that_cover_the_audio_still_split_evenly(self):
        plan = plan_talk(30, 3, 15.08)
        self.assertEqual(plan["hops"], 2)
        self.assertAlmostEqual(plan["share_seconds"], 15)
        self.assertFalse(plan["talk_continue"])
        self.assertEqual(plan["continue_spans"], [])

    def test_one_picture_hop_longer_than_the_cap_continues(self):
        plan = plan_talk(40, 2, 15.08)
        self.assertEqual(plan["hops"], 1)
        self.assertTrue(plan["talk_continue"])
        self.assertEqual(len(plan["hop_spans"]), 1)
        self.assertAlmostEqual(plan["hop_spans"][0][1], 15.08)
        self.assertEqual(len(plan["continue_spans"]), 2)
        self.assertAlmostEqual(plan["continue_spans"][0][0], 15.08)
        self.assertAlmostEqual(plan["continue_spans"][-1][1], 40)

    def test_three_hops_cover_forty_seconds_without_continuing(self):
        plan = plan_talk(40, 4, 15.08)
        self.assertEqual(plan["hops"], 3)
        self.assertFalse(plan["talk_continue"])
        self.assertAlmostEqual(plan["share_seconds"], 40 / 3)


class TalkContinueTest(unittest.TestCase):
    def test_continue_uses_the_enhanced_last_frame_as_the_only_first_frame(self):
        calls = []

        def generate(prompt, images, extra, status):
            calls.append((prompt, list(images), dict(extra)))
            return f"hop{len(calls)}.mp4"

        def fake_last(src, out_png):
            with open(out_png, "wb") as fh:
                fh.write(b"png")
            return out_png

        def fake_enhance(frame_path, *, mode="seedvr2", style="", status=None, account=""):
            out = frame_path + ".hd.png"
            with open(out, "wb") as fh:
                fh.write(b"hd")
            return out, True, "SeedVR2"

        def fake_fit(src, start, end, gen, speed_up, hop_dir, tag):
            path = os.path.join(hop_dir, tag + ".wav")
            with open(path, "wb") as fh:
                fh.write(b"h")
            return path, 1.0

        with tempfile.TemporaryDirectory() as folder:
            audio = os.path.join(folder, "scene.wav")
            with open(audio, "wb") as fh:
                fh.write(b"a")
            extra = {
                "story_link_chain": ["a.png", "a.png"],
                "story_link_labels": ["首帧", "尾帧"],
                "story_link_gen_seconds": 15.08,
                "story_link_audio_seconds": 20,
                "picture_hops": True,
                "audio_mode": "talk",
                "scene_audio": audio,
                "hop_audio_dir": folder,
                "talk_hop_spans": [(0.0, 15.08)],
                "talk_continue_spans": [(15.08, 20.0)],
                "talk_total_hops": 2,
                "last_frame_enhance": "seedvr2",
            }
            with mock.patch("utility.video_segments.video_file_usable", return_value=""), \
                    mock.patch("utility.story_link.join_silent", return_value="joined.mp4"), \
                    mock.patch("utility.story_link.fit_hop_audio", side_effect=fake_fit), \
                    mock.patch("utility.minimax_segments.last_frame", side_effect=fake_last), \
                    mock.patch("utility.video_segments.enhance_segment_last_frame", side_effect=fake_enhance):
                out = run_story_link("talk prompt", ["a.png", "a.png"], extra, generate)
        self.assertEqual(out, "joined.mp4")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][2]["frames"], "two")
        self.assertEqual(calls[1][2]["frames"], "one")
        self.assertEqual(len(calls[1][1]), 1)
        self.assertTrue(calls[1][1][0].endswith(".hd.png"))
        self.assertIn("There is no closing still", calls[1][0])
        self.assertIn("Mouths follow the given voice", calls[1][0])


if __name__ == "__main__":
    unittest.main()
